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
import subprocess
import threading
import time
import warnings
from pathlib import Path

import grpc

from . import _paths
from ._proto.minimal.v1 import session_service_pb2 as pb
from ._proto.minimal.v1 import session_service_pb2_grpc as pb_grpc
from .errors import ServerUnavailable, VersionMismatch

MAX_MESSAGE_BYTES = 64 << 20  # kMaxWireMessageBytes
PROBE_TIMEOUT = 2.0  # kServerProbeTimeout
STARTUP_TIMEOUT = 25.0  # kServerStartupTimeout
LOCK_WAIT = 25.0
POLL_INTERVAL = 0.25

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
    file is an error, never silently replaced by another candidate.
    """
    for source, candidate in (("server_bin", explicit),
                              ("$MINIMAL_SERVER_BIN", os.environ.get("MINIMAL_SERVER_BIN"))):
        if candidate:
            if not _executable_file(str(candidate)):
                raise ServerUnavailable(f"{source} {str(candidate)!r} is not an executable file")
            return Path(candidate)
    on_path = shutil.which("minimal-server")
    if on_path:
        return Path(on_path)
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
) -> None:
    """Return once `target` accepts connections, spawning a server if allowed."""
    if await _probe(target, PROBE_TIMEOUT):
        return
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
            return
        log = data / "server-spawn.log"
        log_start = log.stat().st_size if log.exists() else 0
        process, read_end = _spawn(binary, socket, log)
        try:
            deadline = time.monotonic() + STARTUP_TIMEOUT
            while time.monotonic() < deadline:
                if await _probe(target, POLL_INTERVAL):
                    return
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
