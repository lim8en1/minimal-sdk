"""Client behaviour: paths, spawning, handover, closing, leaks and options."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

import grpc
import pytest

from minimal_sdk import MinimalClient, MinimalError, ServerUnavailable, _paths, _transport
from minimal_sdk import client as client_module
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk.tools import ToolHost, Toolset

# --- paths and binaries --------------------------------------------------------------------------


@pytest.fixture
def short_dir():
    # macOS's tmp_path is longer than a socket path may be.
    path = Path(tempfile.mkdtemp(dir="/tmp", prefix="sdk-"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def test_a_relative_unix_uri_is_made_absolute(short_dir, monkeypatch):
    # A spawned server runs in "/": a relative socket would be another file there.
    monkeypatch.chdir(short_dir)
    here = os.getcwd()
    assert _paths.resolve_target("unix://rel.sock") == f"unix://{here}/rel.sock"
    assert _paths.resolve_target("unix:///abs/x.sock") == "unix:///abs/x.sock"


def test_grpc_unix_colon_targets_are_unix_sockets(short_dir, monkeypatch):
    monkeypatch.chdir(short_dir)
    here = os.getcwd()
    assert _paths.resolve_target("unix:/abs/x.sock") == "unix:///abs/x.sock"
    assert _paths.resolve_target("unix:rel.sock") == f"unix://{here}/rel.sock"


def test_a_relative_server_binary_is_returned_absolute(tmp_path, monkeypatch):
    binary = tmp_path / "srv"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    found = _transport.find_server_binary("srv")
    assert found.is_absolute() and str(found) == os.path.abspath("srv")


# --- spawn lock and spawn failures ---------------------------------------------------------------


def _open_fds() -> int:
    return len(os.listdir("/dev/fd"))


def test_a_failed_flock_closes_its_fd(tmp_path, monkeypatch):
    import fcntl

    def broken(fd, op):
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", broken)
    lock = _transport._SpawnLock(tmp_path / "x.sock")
    before = _open_fds()
    with pytest.raises(OSError, match="No locks available"):
        lock.try_acquire()
    assert _open_fds() == before


async def test_a_spawn_oserror_is_server_unavailable(short_dir, monkeypatch):
    monkeypatch.setenv("MINIMAL_DATA_DIR", str(short_dir))
    monkeypatch.setattr(_transport, "PROBE_TIMEOUT", 0.05)

    def refuse(binary, socket, log):
        raise PermissionError(13, "Permission denied", str(log))

    monkeypatch.setattr(_transport, "_spawn", refuse)
    with pytest.raises(ServerUnavailable, match="could not start"):
        await _transport.ensure_server(f"unix://{short_dir}/s.sock", server_bin="/bin/sh")


# --- handover ------------------------------------------------------------------------------------


async def test_a_successor_server_is_not_waited_on_as_the_draining_one(fake):
    # The lock is free and the socket accepts -- but it is not the socket the
    # turned-away client reached, so it is the next server: no waiting.
    target = f"unix://{fake.socket}"
    start = time.monotonic()
    await _transport.wait_for_next_server(target, time.monotonic() + 2.0, (0, 0, 0))
    assert time.monotonic() - start < 0.5
    # The very socket it reached, still accepting: that is the exiting server.
    reached = _transport.socket_file_id(_paths.socket_path_of(target))
    assert reached is not None
    with pytest.raises(ServerUnavailable, match="did not finish shutting down"):
        await _transport.wait_for_next_server(target, time.monotonic() + 0.6, reached)


# --- presence errors -----------------------------------------------------------------------------


async def test_a_presence_failure_is_a_minimal_error(fake, options):
    fake.service.presence_status = grpc.StatusCode.PERMISSION_DENIED
    with pytest.raises(MinimalError) as raised:
        async with MinimalClient(options):
            pass
    assert not isinstance(raised.value, grpc.aio.AioRpcError)


# --- a cancelled tool host start -----------------------------------------------------------------


async def test_a_cancelled_connect_closes_its_tool_host(fake, options, monkeypatch):
    hosts: list[ToolHost] = []
    started = asyncio.Event()

    class Recording(ToolHost):
        async def start(self) -> None:
            hosts.append(self)
            self._loop_task = asyncio.create_task(asyncio.sleep(3600))
            started.set()
            await asyncio.sleep(3600)

    monkeypatch.setattr(client_module, "ToolHost", Recording)
    options.toolsets = [Toolset("calc", [])]
    client = MinimalClient(options)
    connecting = asyncio.create_task(client.connect())
    await started.wait()
    loop_task = hosts[0]._loop_task
    connecting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await connecting
    assert loop_task is not None and loop_task.cancelled()
    assert client.tool_host is None


# --- closing joined sessions ---------------------------------------------------------------------


async def test_closing_the_client_detaches_sessions_it_joined(fake, options):
    async with MinimalClient(options) as client:
        own = await client.create_session()
        await client.attach("live-1")
        watched = await client.watch("live-2")
        await watched.promote()
    assert fake.service.ends(own.session_id) == [pb.EndSession.TERMINATE]
    assert fake.service.ends("live-1") == [pb.EndSession.DETACH]
    assert fake.service.ends("live-2") == [pb.EndSession.DETACH]


# --- leaks after creation ------------------------------------------------------------------------


async def test_a_fork_whose_retention_fails_is_removed(fake, options):
    fake.service.update_status = grpc.StatusCode.INVALID_ARGUMENT
    options.retention = "no-such-class"
    async with MinimalClient(options) as client:
        with pytest.raises(MinimalError):
            await client.fork("src")
    assert len(fake.service.update_requests) == 1
    assert fake.service.deleted == [fake.service.update_requests[0].session_id]


async def test_a_created_session_that_cannot_be_opened_is_removed(fake, options, monkeypatch):
    from minimal_sdk.session import Session

    async def broken(self):
        raise MinimalError("cannot open the stream")

    monkeypatch.setattr(Session, "_start", broken)
    async with MinimalClient(options) as client:
        with pytest.raises(MinimalError, match="cannot open"):
            await client.create_session()
        with pytest.raises(MinimalError, match="cannot open"):
            await client.attach("live-1")  # not ours: never deleted
    assert fake.service.deleted == ["s1"]


# --- plugin options given as JSON text, costs payloads -------------------------------------------


async def test_a_group_budget_merges_into_json_text_options(fake, options):
    async with MinimalClient(options) as client:
        await client.groups.create("g", budget_usd=2.0,
                                   plugin_options={"cost-tracker": '{"max_usd": 0.5}'})
    sent = json.loads(fake.service.group_requests[0].plugin_options["cost-tracker"])
    assert sent == {"max_usd": 0.5, "group_max_usd": 2.0}


async def test_costs_totals_for_an_empty_session_id_names_the_session(fake, options):
    fake.service.plugin_handler = lambda request: json.dumps(
        {"total_cost": 0, "total_cost_known": True, "turns": 0, "currency": "USD"})
    async with MinimalClient(options) as client:
        await client.costs.totals(session_id="")
    assert json.loads(fake.service.plugin_calls[-1].json_payload) == {"session_id": ""}


# --- session options are copies ------------------------------------------------------------------


async def test_a_sessions_options_do_not_share_mutable_fields(fake, options):
    options.plugin_options = {"cost-tracker": {"max_usd": 1}}
    options.signals = ["a"]
    async with MinimalClient(options) as client:
        session = await client.create_session()
        session.options.plugin_options["other"] = {}
        # A plugin's own options too: a shallow copy shared these.
        session.options.plugin_options["cost-tracker"]["max_usd"] = 99
        session.options.signals.append("b")
        session.options.toolsets.append("x")
        other = await client.create_session()
        assert other.options.plugin_options == {"cost-tracker": {"max_usd": 1}}
    assert options.plugin_options == {"cost-tracker": {"max_usd": 1}}
    assert options.signals == ["a"]
    assert options.toolsets == []
