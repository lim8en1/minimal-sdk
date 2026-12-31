"""Channel creation, server autospawn and the build check.

The autospawn path ports src/client/server_spawn.cpp: probe, take the spawn
lock (so concurrent clients start one server, not several), start
`minimal-server --listen <sock> --spawn-status-fd <fd>` detached, and wait
for it to accept connections -- failing early, with the spawn log's tail, if
the liveness pipe reports the server died during startup.
"""

from __future__ import annotations

import asyncio
import os
import select
import shutil
import stat
import subprocess
import threading
import time
import warnings
from pathlib import Path
from typing import Any

import grpc

from . import _paths
from ._proto.minimal.v1 import session_service_pb2 as pb
from ._proto.minimal.v1 import session_service_pb2_grpc as pb_grpc
from .errors import ServerUnavailable, VersionMismatch, from_rpc

MAX_MESSAGE_BYTES = 64 << 20  # kMaxWireMessageBytes
PROBE_TIMEOUT = 2.0  # kServerProbeTimeout
STARTUP_TIMEOUT = 25.0  # kServerStartupTimeout
LOCK_WAIT = 25.0
POLL_INTERVAL = 0.25
PRESENCE_CONFIRM = 5.0  # kPresenceConfirmDeadline
MAX_HANDOVERS = 2  # kMaxServerHandovers
DRAINING_DETAIL = "minimal.server.draining"  # common::kServerDrainingDetail

CHANNEL_OPTIONS = [
    ("grpc.max_receive_message_length", MAX_MESSAGE_BYTES),
    ("grpc.max_send_message_length", MAX_MESSAGE_BYTES),
]


def make_channel(target: str) -> grpc.aio.Channel:
    return grpc.aio.insecure_channel(target, options=CHANNEL_OPTIONS)


async def _probe(target: str, timeout: float) -> bool:
    channel = make_channel(target)
    try:
        await asyncio.wait_for(channel.channel_ready(), timeout)
        return True
    except (asyncio.TimeoutError, grpc.aio.AioRpcError):
        return False
    finally:
        await channel.close()


def _executable_file(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find_server_binary(explicit: str | os.PathLike[str] | None = None) -> Path:
    """server_bin=, else $MINIMAL_SERVER_BIN, else minimal-server on PATH.

    A binary named explicitly (argument or env) that is not an executable
    file is an error, never silently replaced by another candidate. The path
    returned is absolute: it is checked here, in this process's directory,
    and run from "/".
    """
    for source, candidate in (("server_bin", explicit),
                              ("$MINIMAL_SERVER_BIN", os.environ.get("MINIMAL_SERVER_BIN"))):
        if candidate:
            if not _executable_file(str(candidate)):
                raise ServerUnavailable(f"{source} {str(candidate)!r} is not an executable file")
            return Path(os.path.abspath(candidate))
    on_path = shutil.which("minimal-server")
    if on_path:
        return Path(os.path.abspath(on_path))
    raise ServerUnavailable(
        "cannot find minimal-server: pass server_bin=, set $MINIMAL_SERVER_BIN, "
        "or put it on PATH"
    )


def _log_tail(log: Path, start: int, limit: int = 4000) -> str:
    """What the server logged since `start`: its FATAL lines first (they say
    why it died), then the tail, within `limit` characters."""
    try:
        with log.open("rb") as handle:
            handle.seek(start)
            text = handle.read().decode(errors="replace")
    except OSError:
        return ""
    fatal = "\n".join(line for line in text.splitlines() if "FATAL" in line)[-limit // 2:]
    room = max(limit - len(fatal) - 1, 0)
    tail = text[-room:] if room else ""
    return (fatal + "\n" + tail).strip() if fatal else tail.strip()


class _SpawnLock:
    """flock on <socket>.spawn.lock; the file is never unlinked (like the C++ client)."""

    def __init__(self, socket: Path) -> None:
        self.path = socket.with_name(socket.name + ".spawn.lock")
        self.fd: int | None = None

    def try_acquire(self) -> bool:
        import fcntl  # POSIX only; imported here so the SDK imports everywhere

        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd
        return True

    def release(self) -> None:
        if self.fd is not None:
            os.close(self.fd)  # closing drops the flock
            self.fd = None


def _spawn(binary: Path, socket: Path, log: Path) -> tuple[subprocess.Popen, int]:
    read_end, write_end = os.pipe()  # pass_fds makes the write end the child's alone
    try:
        with open(os.devnull, "rb") as devnull:
            log_fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                process = subprocess.Popen(
                    [str(binary), "--listen", str(socket),
                     "--spawn-status-fd", str(write_end)],
                    stdin=devnull, stdout=log_fd, stderr=log_fd,
                    pass_fds=(write_end,), cwd="/", start_new_session=True,
                )
            finally:
                os.close(log_fd)
    except BaseException:
        os.close(read_end)
        raise
    finally:
        os.close(write_end)
    # Reap it whenever it exits (no zombie, no ResourceWarning); the server
    # outlives this process happily -- start_new_session detached it.
    threading.Thread(target=process.wait, name="minimal-server-reaper", daemon=True).start()
    return process, read_end


def _pipe_closed(read_end: int) -> bool:
    readable, _, _ = select.select([read_end], [], [], 0)
    if not readable:
        return False
    return os.read(read_end, 1) == b""


async def ensure_server(
    target: str,
    *,
    autospawn: bool = True,
    server_bin: str | os.PathLike[str] | None = None,
) -> bool:
    """Return once `target` accepts connections, spawning a server if allowed.

    Returns whether this call started the server.
    """
    if await _probe(target, PROBE_TIMEOUT):
        return False
    socket = _paths.socket_path_of(target)
    if not autospawn or socket is None:
        raise ServerUnavailable(f"no minimal server is reachable at {target}")

    binary = find_server_binary(server_bin)
    data = _paths.data_dir()
    data.mkdir(parents=True, exist_ok=True)
    socket.parent.mkdir(parents=True, exist_ok=True)

    lock = _SpawnLock(socket)
    if not lock.try_acquire():
        # Another client is spawning. Wait for its lock; once we hold it, the
        # re-probe below finds its server -- or, if it failed or died, we
        # spawn one ourselves (as the C++ client does).
        deadline = time.monotonic() + LOCK_WAIT
        while not lock.try_acquire():
            if time.monotonic() >= deadline:
                raise ServerUnavailable(
                    f"another client's server start at {socket} did not finish within "
                    f"{LOCK_WAIT:.0f}s (log: {data / 'server-spawn.log'})")
            await asyncio.sleep(POLL_INTERVAL)

    try:
        # Re-probe under the lock: the previous holder may have just finished.
        # No socket file means nothing listens -- skip the probe's timeout.
        if socket.exists() and await _probe(target, PROBE_TIMEOUT):
            return False
        log = data / "server-spawn.log"
        log_start = log.stat().st_size if log.exists() else 0
        try:
            process, read_end = _spawn(binary, socket, log)
        except OSError as error:  # an unwritable log, a binary that will not exec, ...
            raise ServerUnavailable(f"could not start {binary}: {error}") from error
        try:
            deadline = time.monotonic() + STARTUP_TIMEOUT
            while time.monotonic() < deadline:
                if await _probe(target, POLL_INTERVAL):
                    return True
                if _pipe_closed(read_end) or process.poll() is not None:
                    raise ServerUnavailable(
                        f"minimal-server exited during startup:\n{_log_tail(log, log_start)}"
                    )
            raise ServerUnavailable(
                f"minimal-server did not accept connections within {STARTUP_TIMEOUT:.0f}s "
                f"(log: {log}):\n{_log_tail(log, log_start)}"
            )
        finally:
            os.close(read_end)
    finally:
        lock.release()


class ServerDraining(Exception):
    """The server turned the hold away: it is shutting down (or already gone)."""


async def hold_presence(stub: pb_grpc.SessionServiceStub) -> Any:
    """Open the Presence stream and wait for its one confirming event.

    The returned call must be held for the client's lifetime: the server
    stays up while a client holds Presence, and exits soon after the last
    one goes. UNAVAILABLE ("minimal.server.draining", or nothing there any
    more) raises ServerDraining; UNIMPLEMENTED means a server older than 1.2.
    """
    call = stub.Presence(pb.PresenceRequest())
    try:
        first = await asyncio.wait_for(call.read(), PRESENCE_CONFIRM)
    except asyncio.TimeoutError:
        call.cancel()
        raise ServerUnavailable("the server did not confirm this client's presence") from None
    except grpc.aio.AioRpcError as error:
        if error.code() == grpc.StatusCode.UNIMPLEMENTED:
            raise VersionMismatch("the server predates minimal 1.2 (no Presence); "
                                  "this SDK needs minimal 1.2 or later") from error
        if error.code() == grpc.StatusCode.UNAVAILABLE:
            raise ServerDraining(error.details() or "") from error
        raise from_rpc(error) from error
    if first is grpc.aio.EOF:
        raise ServerDraining("the presence stream closed at once")
    return call


def socket_file_id(socket: Path | None) -> tuple[int, int, int] | None:
    """Which socket file is at `socket` (device, inode, change time), or None.

    The change time tells a new socket apart from an old one that got the
    freed inode back; a server never touches its socket file once it is up.
    """
    if socket is None:
        return None
    try:
        st = os.lstat(socket)
    except OSError:
        return None
    if not stat.S_ISSOCK(st.st_mode):
        return None
    return (st.st_dev, st.st_ino, st.st_ctime_ns)


async def wait_for_next_server(target: str, budget_end: float,
                               reached: tuple[int, int, int] | None) -> None:
    """After a hold was turned away: wait until the exiting server is gone.

    An exiting server holds the spawn lock until it is gone, so once the lock
    is free the socket names nothing or the next server; ensure_server then
    reaches or starts it. If the lock frees while the old listener still
    accepts (a shutdown that gave up waiting for it), wait for that socket to
    stop accepting too -- that one only: `reached` is the socket file the
    turned-away client connected through (socket_file_id, taken before the
    channel existed), so a successor bound meanwhile is not waited on.
    """
    socket = _paths.socket_path_of(target)
    if socket is None:
        raise ServerUnavailable(f"the server at {target} is shutting down")
    lock = _SpawnLock(socket)
    while not lock.try_acquire():
        if time.monotonic() >= budget_end:
            raise ServerUnavailable(f"the server at {target} did not finish shutting down")
        await asyncio.sleep(POLL_INTERVAL)
    lock.release()
    while (reached is not None and socket_file_id(socket) == reached
           and await _probe(target, POLL_INTERVAL)):
        if time.monotonic() >= budget_end:
            raise ServerUnavailable(f"the server at {target} did not finish shutting down")
        await asyncio.sleep(POLL_INTERVAL)


async def check_server(stub: pb_grpc.SessionServiceStub) -> pb.ServerInfo | None:
    """GetServerInfo. UNIMPLEMENTED means a server older than this protocol.

    The C++ client compares abi_tag (compiler + git revision) for equality; a
    Python client cannot reproduce that tag, so anything other than
    UNIMPLEMENTED is accepted, and an unreachable answer is only a warning.
    """
    try:
        return await stub.GetServerInfo(pb.GetServerInfoRequest(), timeout=PROBE_TIMEOUT)
    except grpc.aio.AioRpcError as error:
        if error.code() == grpc.StatusCode.UNIMPLEMENTED:
            raise VersionMismatch(
                "the server predates GetServerInfo; it is older than this SDK's protocol"
            ) from error
        warnings.warn(f"could not verify the server build: {error.details()}", stacklevel=3)
        return None
