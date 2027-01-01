"""Channel creation, server autospawn and the build check.

The autospawn path ports src/client/server_spawn.cpp: probe, take the spawn
lock (so concurrent clients start one server, not several), start
`minimal-server --listen <sock> --spawn-status-fd <fd>` detached, and wait
for it to accept connections -- failing early, with the spawn log's tail, if
the liveness pipe reports the server died during startup.
"""

from __future__ import annotations

import asyncio
import errno
import os
import select
import shutil
import socket as socketlib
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
    """The gRPC handshake: does a server answer on `target` within `timeout`."""
    channel = make_channel(target)
    try:
        await asyncio.wait_for(channel.channel_ready(), timeout)
        return True
    except (asyncio.TimeoutError, grpc.aio.AioRpcError):
        return False
    finally:
        await channel.close()


ACCEPTING, ABSENT, REFUSED, UNKNOWN = "accepting", "absent", "refused", "unknown"


def socket_state(path: Path) -> str:
    """What a plain non-blocking connect() to the socket file says (ProbeSocket).

    gRPC cannot tell "nothing there" from "not yet": against a missing or
    dead socket the handshake retries until its timeout. ENOENT (absent) and
    ECONNREFUSED (a stale file a dead server left) answer at once; EAGAIN /
    EINPROGRESS (a full backlog) mean something listens, for the handshake to
    judge; anything else is unknown.
    """
    sock = socketlib.socket(socketlib.AF_UNIX, socketlib.SOCK_STREAM)
    try:
        sock.setblocking(False)
        sock.connect(str(path))
        return ACCEPTING
    except (BlockingIOError, InterruptedError):
        return ACCEPTING
    except OSError as error:
        if error.errno == errno.ENOENT:
            return ABSENT
        if error.errno == errno.ECONNREFUSED:
            return REFUSED
        return UNKNOWN
    finally:
        sock.close()


async def server_answers(target: str, timeout: float) -> bool:
    """Whether a server answers on `target` (ServerAnswers): the raw connect
    rules out an absent or dead socket at once; only one that accepts -- or
    one it cannot judge -- gets the handshake and its timeout."""
    sock = _paths.socket_path_of(target)
    if sock is not None and socket_state(sock) in (ABSENT, REFUSED):
        return False
    return await _probe(target, timeout)


def _executable_file(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find_server_binary(explicit: str | os.PathLike[str] | None = None) -> Path:
    """server_bin=, else $MINIMAL_SERVER_BIN, else minimal-server on PATH.

    A binary named explicitly (argument or env) that is not an executable
    file is an error, never silently replaced by another candidate. The path
    returned is absolute: it is checked here, in this process's directory,
    and run from "/".
    """
    for source, candidate in (
        ("server_bin", explicit),
        ("$MINIMAL_SERVER_BIN", os.environ.get("MINIMAL_SERVER_BIN")),
    ):
        if candidate:
            if not _executable_file(str(candidate)):
                raise ServerUnavailable(f"{source} {str(candidate)!r} is not an executable file")
            return Path(os.path.abspath(candidate))
    on_path = shutil.which("minimal-server")
    if on_path:
        return Path(os.path.abspath(on_path))
    raise ServerUnavailable(
        "cannot find minimal-server: pass server_bin=, set $MINIMAL_SERVER_BIN, or put it on PATH"
    )


FATAL_MARKERS = ("FATAL", "startup aborted", "failed to exec")  # NewLogTail's
NOISE_MARKERS = ("[info]", "[warning]")


def _log_tail(log: Path, start: int, limit: int = 4000) -> str:
    """What the server logged since `start` (NewLogTail): its fatal lines
    first -- FATAL, "startup aborted", "failed to exec": they say why it died
    -- then the most recent other lines, info and warning noise left out,
    within `limit` characters."""
    try:
        with log.open("rb") as handle:
            handle.seek(start)
            text = handle.read().decode(errors="replace")
    except OSError:
        return ""
    fatal_lines: list[str] = []
    rest_lines: list[str] = []
    for line in text.splitlines():
        if any(marker in line for marker in FATAL_MARKERS):
            fatal_lines.append(line)
        elif not any(marker in line for marker in NOISE_MARKERS):
            rest_lines.append(line)
    fatal = "\n".join(fatal_lines)[-limit // 2 :]
    rest = "\n".join(rest_lines)
    room = max(limit - len(fatal) - 1, 0)
    tail = rest[-room:] if room else ""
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


def _open_log(log: Path) -> int:
    """The spawn log for the server's output; /dev/null when it will not open
    (as the C++ client does): a missing log must not stop the server."""
    try:
        return os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    except OSError:
        return os.open(os.devnull, os.O_WRONLY)


def _spawn(binary: Path, socket: Path, log: Path) -> tuple[subprocess.Popen[bytes], int]:
    read_end, write_end = os.pipe()  # pass_fds makes the write end the child's alone
    try:
        with open(os.devnull, "rb") as devnull:
            log_fd = _open_log(log)
            try:
                process = subprocess.Popen(
                    [str(binary), "--listen", str(socket), "--spawn-status-fd", str(write_end)],
                    stdin=devnull,
                    stdout=log_fd,
                    stderr=log_fd,
                    pass_fds=(write_end,),
                    cwd="/",
                    start_new_session=True,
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


def _acquire(lock: _SpawnLock) -> bool:
    """try_acquire, with a filesystem failure (a read-only dir, no fds left)
    reported as ServerUnavailable naming the lock file."""
    try:
        return lock.try_acquire()
    except OSError as error:
        raise ServerUnavailable(f"cannot open the spawn lock {lock.path}: {error}") from error


def _left(deadline: float) -> float:
    return deadline - time.monotonic()


def _probe_timeout(deadline: float) -> float:
    """A probe within what is left of the budget; floored, so a caller with
    almost none left still gets one real handshake."""
    return min(max(_left(deadline), POLL_INTERVAL), PROBE_TIMEOUT)


async def ensure_server(
    target: str,
    *,
    autospawn: bool = True,
    server_bin: str | os.PathLike[str] | None = None,
    deadline: float | None = None,
) -> bool:
    """Return once `target` accepts connections, spawning a server if allowed.

    ONE budget -- `deadline` (time.monotonic()), else STARTUP_TIMEOUT from
    now -- covers every wait here, as EnsureServerRunning's does: another
    client's start (the spawn lock) and our own. Nothing is spawned once it
    is spent: a server started after the failure was reported would outlive
    it. Returns whether this call started the server.
    """
    if deadline is None:
        deadline = time.monotonic() + STARTUP_TIMEOUT
    budget = f"{STARTUP_TIMEOUT:.0f}s"
    if await server_answers(target, _probe_timeout(deadline)):
        return False
    socket = _paths.socket_path_of(target)
    if not autospawn or socket is None:
        raise ServerUnavailable(f"no minimal server is reachable at {target}")

    binary = find_server_binary(server_bin)
    data = _paths.data_dir()
    log = data / "server-spawn.log"
    # The log's and the lock's directories exist before anything opens them.
    for directory in (data, socket.parent):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ServerUnavailable(f"cannot create {directory}: {error}") from error

    lock = _SpawnLock(socket)
    waited = False  # on another client's start: what a spent budget went to
    if not _acquire(lock):
        # Another client is spawning. Wait for its lock; once we hold it, the
        # re-probe below finds its server -- or, if it failed or died, we
        # spawn one ourselves (as the C++ client does).
        waited = True
        while not _acquire(lock):
            if time.monotonic() >= deadline:
                raise ServerUnavailable(
                    f"another client's server start at {socket} did not finish within "
                    f"{budget} (log: {log})"
                )
            await asyncio.sleep(min(POLL_INTERVAL, max(_left(deadline), 0.0)))

    try:
        # Re-probed under the lock: the previous holder may have just finished.
        # Free on the common path -- the raw connect answers an absent or dead
        # socket at once.
        if await server_answers(target, _probe_timeout(deadline)):
            return False
        if time.monotonic() >= deadline:
            raise ServerUnavailable(
                f"another client's server start at {socket} did not finish within {budget} "
                f"(log: {log})"
                if waited
                else f"no server answered at {target} within the startup budget ({budget}); "
                "none was started"
            )
        try:
            log_start = log.stat().st_size
        except OSError:
            log_start = 0  # no log yet (or unreadable): its tail is read from the top
        try:
            process, read_end = _spawn(binary, socket, log)
        except OSError as error:  # a binary that will not exec, no fds left, ...
            raise ServerUnavailable(f"could not start {binary}: {error}") from error
        try:
            # The socket appears only once the server is up. Polled with the
            # raw connect (instant), then one handshake within what is left of
            # the budget; an exit (the liveness pipe) is noticed between polls.
            while True:
                if socket_state(socket) in (ACCEPTING, UNKNOWN):
                    left = _left(deadline)
                    if left > 0 and await _probe(target, min(left, PROBE_TIMEOUT)):
                        return True
                if _pipe_closed(read_end) or process.poll() is not None:
                    raise ServerUnavailable(
                        f"minimal-server exited during startup:\n{_log_tail(log, log_start)}"
                    )
                if time.monotonic() >= deadline:
                    break
                await asyncio.sleep(min(POLL_INTERVAL, max(_left(deadline), 0.0)))
            raise ServerUnavailable(
                f"minimal-server did not accept connections within {budget} "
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
            raise VersionMismatch(
                "the server predates minimal 1.2 (no Presence); this SDK needs minimal 1.2 or later"
            ) from error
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


async def wait_for_next_server(
    target: str, budget_end: float, reached: tuple[int, int, int] | None
) -> None:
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
    while not _acquire(lock):
        if time.monotonic() >= budget_end:
            raise ServerUnavailable(f"the server at {target} did not finish shutting down")
        await asyncio.sleep(min(POLL_INTERVAL, max(_left(budget_end), 0.0)))
    lock.release()
    # The old listener is judged by the raw connect alone (accepting or not),
    # as the C++ client does: a handshake that fails for another reason must
    # not count an old server that still accepts as gone.
    while (
        reached is not None
        and socket_file_id(socket) == reached
        and socket_state(socket) == ACCEPTING
    ):
        if time.monotonic() >= budget_end:
            raise ServerUnavailable(f"the server at {target} did not finish shutting down")
        await asyncio.sleep(min(POLL_INTERVAL, max(_left(budget_end), 0.0)))


async def check_server(stub: pb_grpc.SessionServiceStub) -> pb.ServerInfo | None:
    """GetServerInfo. UNIMPLEMENTED means a server older than this protocol.

    The C++ client compares abi_tag (compiler + git revision) for equality; a
    Python client cannot reproduce that tag, so anything other than
    UNIMPLEMENTED is accepted, and an unreachable answer is only a warning.
    """
    try:
        info: pb.ServerInfo = await stub.GetServerInfo(
            pb.GetServerInfoRequest(), timeout=PROBE_TIMEOUT
        )
        return info
    except grpc.aio.AioRpcError as error:
        if error.code() == grpc.StatusCode.UNIMPLEMENTED:
            raise VersionMismatch(
                "the server predates GetServerInfo; it is older than this SDK's protocol"
            ) from error
        warnings.warn(f"could not verify the server build: {error.details()}", stacklevel=3)
        return None
