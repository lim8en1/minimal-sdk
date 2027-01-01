"""Paths, probing and spawning, pinned against the C++ client's rules
(config_paths.cpp, cli_args.cpp, server_spawn.cpp)."""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import shutil
import socket as socketlib
import tempfile
import time
from pathlib import Path

import pytest

from minimal_sdk import MinimalClient, MinimalError, ServerUnavailable, _paths, _transport
from minimal_sdk.client import _encode_options


@pytest.fixture
def short_dir():
    # macOS's tmp_path is longer than a socket path may be.
    path = Path(tempfile.mkdtemp(dir="/tmp", prefix="sdk-"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def no_dir_vars(monkeypatch):
    for var in ("MINIMAL_CONFIG_DIR", "MINIMAL_DATA_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(var, raising=False)


# --- $HOME ---------------------------------------------------------------------------------------


def test_an_unset_or_relative_home_is_refused(no_dir_vars, monkeypatch):
    # Not the passwd entry, not the cwd: the minimal binaries refuse both, and
    # the SDK must not pick a directory they would not.
    monkeypatch.delenv("HOME", raising=False)
    with pytest.raises(MinimalError, match=r"\$HOME is unset"):
        _paths.config_dir()
    monkeypatch.setenv("HOME", "")  # empty is unset
    with pytest.raises(MinimalError, match=r"\$HOME is unset"):
        _paths.data_dir()
    monkeypatch.setenv("HOME", "rel/home")
    with pytest.raises(MinimalError, match=r"\$HOME is relative"):
        _paths.data_dir()


def test_an_xdg_dir_answers_without_home(no_dir_vars, monkeypatch):
    monkeypatch.delenv("HOME", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", "/x/data")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/x/config")
    assert _paths.data_dir() == Path("/x/data/minimal")
    assert _paths.config_dir() == Path("/x/config/minimal")


# --- ~ in a server target ------------------------------------------------------------------------


def test_a_tilde_target_is_expanded(monkeypatch):
    monkeypatch.setenv("HOME", "/h")
    assert _paths.resolve_target("~/x.sock") == "unix:///h/x.sock"
    assert _paths.resolve_target("~/sockdir/x") == "unix:///h/sockdir/x"  # path-shaped now
    assert _paths.resolve_target(Path("~/y.sock")) == "unix:///h/y.sock"
    # ~user is not expanded (as cli_args.cpp): a *.sock stays a relative path.
    assert _paths.resolve_target("~bob/z.sock").endswith("/~bob/z.sock")
    assert _paths.resolve_target("localhost:7000") == "localhost:7000"


# --- the raw socket probe ------------------------------------------------------------------------


def test_the_raw_probe_tells_absent_refused_and_accepting_apart(short_dir):
    assert _transport.socket_state(short_dir / "none.sock") == _transport.ABSENT
    stale = short_dir / "stale.sock"
    dead = socketlib.socket(socketlib.AF_UNIX, socketlib.SOCK_STREAM)
    dead.bind(str(stale))  # bound, never listening: what a dead server leaves
    dead.close()
    assert _transport.socket_state(stale) == _transport.REFUSED
    live = short_dir / "live.sock"
    listener = socketlib.socket(socketlib.AF_UNIX, socketlib.SOCK_STREAM)
    listener.bind(str(live))
    listener.listen()
    try:
        assert _transport.socket_state(live) == _transport.ACCEPTING
    finally:
        listener.close()


async def test_no_server_is_known_at_once_not_after_the_probe_timeout(short_dir):
    # The handshake alone waited out PROBE_TIMEOUT (2s) on every cold start.
    start = time.monotonic()
    with pytest.raises(ServerUnavailable, match="no minimal server"):
        await _transport.ensure_server(f"unix://{short_dir}/s.sock", autospawn=False)
    assert time.monotonic() - start < 0.5


async def test_an_old_listener_is_judged_by_the_raw_connect(short_dir):
    # Lock free, the reached socket file still accepting: the exiting server
    # is waited on even though no gRPC handshake would succeed against it.
    sock = short_dir / "s.sock"
    listener = socketlib.socket(socketlib.AF_UNIX, socketlib.SOCK_STREAM)
    listener.bind(str(sock))
    listener.listen()
    try:
        reached = _transport.socket_file_id(sock)
        with pytest.raises(ServerUnavailable, match="did not finish shutting down"):
            await _transport.wait_for_next_server(f"unix://{sock}", time.monotonic() + 0.4,
                                                  reached)
    finally:
        listener.close()
    # Once it stops accepting, it is gone at once.
    start = time.monotonic()
    await _transport.wait_for_next_server(f"unix://{sock}", time.monotonic() + 2.0, reached)
    assert time.monotonic() - start < 0.5


# --- filesystem errors ---------------------------------------------------------------------------


async def test_an_uncreatable_data_dir_is_server_unavailable(short_dir, monkeypatch):
    blocker = short_dir / "file"
    blocker.write_text("")
    monkeypatch.setenv("MINIMAL_DATA_DIR", str(blocker / "data"))  # under a file
    with pytest.raises(ServerUnavailable, match="cannot create"):
        await _transport.ensure_server(f"unix://{short_dir}/s.sock", server_bin="/bin/sh")


async def test_an_unopenable_spawn_lock_is_server_unavailable(short_dir, monkeypatch):
    monkeypatch.setenv("MINIMAL_DATA_DIR", str(short_dir))

    def refuse(self):
        raise PermissionError(13, "Permission denied", str(self.path))

    monkeypatch.setattr(_transport._SpawnLock, "try_acquire", refuse)
    with pytest.raises(ServerUnavailable, match="spawn lock"):
        await _transport.ensure_server(f"unix://{short_dir}/s.sock", server_bin="/bin/sh")


# --- one startup budget --------------------------------------------------------------------------


async def test_the_lock_wait_and_the_spawn_share_one_budget(short_dir, monkeypatch):
    # Another client holds the spawn lock past the whole budget: the wait ends
    # at the budget -- not at LOCK_WAIT, then a fresh STARTUP_TIMEOUT -- and
    # nothing is spawned after it is spent.
    monkeypatch.setenv("MINIMAL_DATA_DIR", str(short_dir))
    spawned: list[Path] = []
    monkeypatch.setattr(_transport, "_spawn", lambda binary, sock, log: spawned.append(sock))
    sock = short_dir / "s.sock"
    holder = os.open(f"{sock}.spawn.lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(holder, fcntl.LOCK_EX)
    loop = asyncio.get_running_loop()
    loop.call_later(0.8, os.close, holder)  # released after the budget is spent
    start = time.monotonic()
    with pytest.raises(ServerUnavailable, match="did not finish"):
        await _transport.ensure_server(f"unix://{sock}", server_bin="/bin/sh",
                                       deadline=time.monotonic() + 0.5)
    assert time.monotonic() - start < 0.75
    assert spawned == []


async def test_connect_passes_its_one_budget_down(fake, options, monkeypatch):
    deadlines: list[float | None] = []
    real = _transport.ensure_server

    async def spy(target, **kwargs):
        deadlines.append(kwargs.get("deadline"))
        return await real(target, **kwargs)

    monkeypatch.setattr(_transport, "ensure_server", spy)
    before = time.monotonic()
    async with MinimalClient(options):
        pass
    assert deadlines and deadlines[0] is not None
    assert before < deadlines[0] <= time.monotonic() + _transport.STARTUP_TIMEOUT


# --- plugin options ------------------------------------------------------------------------------


def test_a_plugins_options_are_an_object_never_null():
    with pytest.raises(TypeError, match="remove a key"):
        _encode_options({"cost-tracker": None})
    # Removing a key is a null inside the object -- what the server merges.
    assert json.loads(_encode_options({"cost-tracker": {"max_usd": None}})["cost-tracker"]) \
        == {"max_usd": None}


# --- the spawn log -------------------------------------------------------------------------------


def test_the_log_tail_follows_the_cpp_markers_and_drops_noise(tmp_path):
    log = tmp_path / "log"
    log.write_text("[info] loading plugins\n"
                   "[warning] a slow provider\n"
                   "minimal-server: startup aborted: providers.json: bad JSON\n"
                   "plain line\n"
                   "failed to exec /opt/helper\n")
    tail = _transport._log_tail(log, 0)
    assert tail.splitlines() == [
        "minimal-server: startup aborted: providers.json: bad JSON",
        "failed to exec /opt/helper",
        "plain line",
    ]


def test_an_unopenable_spawn_log_falls_back_to_dev_null(tmp_path):
    fd = _transport._open_log(tmp_path / "missing-dir" / "server-spawn.log")
    try:
        assert os.fstat(fd).st_rdev == os.stat(os.devnull).st_rdev
        os.write(fd, b"discarded")
    finally:
        os.close(fd)


# --- presets -------------------------------------------------------------------------------------


async def test_list_agents_keeps_the_display_name(fake, options):
    async with MinimalClient(options) as client:
        presets, default = await client.list_agents()
    assert default == "helper"
    assert [(p.name, p.display_name) for p in presets] == [("rc-analysis", "RC analysis")]
