from __future__ import annotations

from pathlib import Path

import pytest

from minimal_sdk import (
    AssistantMessage,
    ResultMessage,
    ServerUnavailable,
    SyncClient,
    _paths,
    query_sync,
)
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb


def test_query_sync(fake, options):
    items = list(query_sync("sync", options))
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["echo: sync"]
    assert isinstance(items[-1], ResultMessage)


def test_sync_client_session(fake, options):
    with SyncClient(options) as client:
        with client.create_session() as session:
            texts = [i.text for i in session.run("one") if isinstance(i, AssistantMessage)]
            assert texts == ["echo: one"]
            texts = [i.text for i in session.run("two") if isinstance(i, AssistantMessage)]
            assert texts == ["echo: two"]
    assert fake.service.ends("s1") == [pb.EndSession.TERMINATE]


def test_sync_callback_runs_in_thread(fake, options):
    import threading

    from minimal_sdk import PermissionAllow

    from .fake_server import turn_completed

    async def script(stream):
        await stream.recv_kind("chat_turn")
        await stream.send(permission_request=pb.PermissionRequest(request_id="p",
                                                                  tool_name="t"))
        await stream.recv_kind("permission_response")
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    threads = []

    def can_use_tool(request):
        threads.append(threading.current_thread().name)
        return PermissionAllow()

    options.can_use_tool = can_use_tool
    list(query_sync("x", options))
    assert threads and threads[0] != "minimal-sdk-loop"


def test_no_server_no_autospawn(fake):
    from minimal_sdk import Options

    with pytest.raises(ServerUnavailable):
        list(query_sync("x", Options(server=f"{fake.dir}/none.sock", autospawn=False)))


def test_overlong_socket_path_is_refused():
    with pytest.raises(ValueError, match="103-byte limit"):
        _paths.resolve_target("/tmp/" + "x" * 120 + ".sock")


@pytest.mark.parametrize("given, expected", [
    ("localhost:5000", "localhost:5000"),
    ("dns:///host:1", "dns:///host:1"),
    ("/var/empty/x.sock", f"unix://{Path('/var/empty/x.sock').resolve()}"),
])
def test_resolve_target(given, expected):
    assert _paths.resolve_target(given) == expected


def test_resolve_target_relative_and_default(monkeypatch, fake):
    tmp_path = Path(fake.dir)  # short: macOS caps socket paths at 103 bytes
    monkeypatch.chdir(tmp_path)
    assert _paths.resolve_target("./a.sock") == f"unix://{Path.cwd() / 'a.sock'}"
    monkeypatch.setenv("MINIMAL_DATA_DIR", str(tmp_path / "d"))
    assert _paths.resolve_target(None) == f"unix://{tmp_path / 'd' / 'server.sock'}"
    with pytest.raises(ValueError):
        _paths.resolve_target("bareword")


def test_relative_dirs_are_ignored_like_the_cpp_client(monkeypatch, tmp_path):
    # review: the binaries ignore a relative dir with a warning; raising made
    # the SDK fail where `minimal` works.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", "relative")
    with pytest.warns(UserWarning, match="relative"):
        assert _paths.config_dir() == tmp_path / ".config" / "minimal"
    monkeypatch.delenv("MINIMAL_DATA_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", "also/relative")
    with pytest.warns(UserWarning, match="relative"):
        assert _paths.data_dir() == tmp_path / ".local" / "share" / "minimal"
