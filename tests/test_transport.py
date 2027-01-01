"""Reaching the server: targets, the binary, the spawn lock, the log."""

from __future__ import annotations

import asyncio
import fcntl
import os
import shutil
import stat
import tempfile

import pytest

from minimal_sdk import (
    ServerUnavailable,
    _paths,
    _transport,
)

from .fake_server import FakeServer


# --- targets and the binary ---------------------------------------------------------------
def test_a_long_unix_uri_is_refused():
    with pytest.raises(ValueError, match="103-byte limit"):
        _paths.resolve_target("unix:///tmp/" + "x" * 120 + ".sock")


def test_an_explicit_server_bin_must_be_an_executable_file(tmp_path, monkeypatch):
    monkeypatch.delenv("MINIMAL_SERVER_BIN", raising=False)
    with pytest.raises(ServerUnavailable, match="not an executable file"):
        _transport.find_server_binary(tmp_path)  # a directory
    plain = tmp_path / "plain"
    plain.write_text("")
    with pytest.raises(ServerUnavailable, match="not an executable file"):
        _transport.find_server_binary(plain)
    plain.chmod(plain.stat().st_mode | stat.S_IXUSR)
    assert _transport.find_server_binary(plain) == plain
    monkeypatch.setenv("MINIMAL_SERVER_BIN", str(tmp_path))
    with pytest.raises(ServerUnavailable, match="MINIMAL_SERVER_BIN"):
        _transport.find_server_binary()


# --- spawning -----------------------------------------------------------------------------
async def test_a_client_that_waited_for_the_spawn_lock_spawns_the_server(monkeypatch):
    root = tempfile.mkdtemp(prefix="msdk-lock-", dir="/tmp")
    socket = f"{root}/s.sock"
    monkeypatch.setenv("MINIMAL_DATA_DIR", root)
    spawned: list[FakeServer] = []

    class Running:
        def poll(self):
            return None

    def fake_spawn(binary, sock, log):
        server = FakeServer()
        server.socket = str(sock)
        spawned.append(server.start())
        read_end, write_end = os.pipe()
        spawned_pipes.append(write_end)
        return Running(), read_end

    spawned_pipes: list[int] = []
    monkeypatch.setattr(_transport, "_spawn", fake_spawn)
    # The first probe must fail fast: with its real 2s timeout the holder had
    # long released the lock, and the wait below was never exercised.
    monkeypatch.setattr(_transport, "PROBE_TIMEOUT", 0.05)
    hold = 1.0
    holder = os.open(f"{socket}.spawn.lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(holder, fcntl.LOCK_EX)  # another client is "spawning" ...
    loop = asyncio.get_running_loop()
    loop.call_later(hold, os.close, holder)  # ... and dies
    started = loop.time()
    try:
        await _transport.ensure_server(f"unix://{socket}", server_bin="/bin/sh")
        assert len(spawned) == 1
        assert loop.time() - started >= hold * 0.9  # it waited for the lock
    finally:
        for server in spawned:
            server.stop()
        for fd in spawned_pipes:
            os.close(fd)
        shutil.rmtree(root, ignore_errors=True)


def test_the_log_tail_keeps_fatal_lines(tmp_path):
    log = tmp_path / "log"
    log.write_text("FATAL: providers.json is broken\n" + "noise line\n" * 2000)
    tail = _transport._log_tail(log, 0)
    assert tail.startswith("FATAL: providers.json is broken") and len(tail) <= 4000
    assert tail.rstrip().endswith("noise line")  # and the most recent lines stay
