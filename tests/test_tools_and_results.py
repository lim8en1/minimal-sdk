"""Tools, typed results, the sync API, presets and the examples' helpers."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import subprocess
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Optional

import pytest
import typing_extensions

from minimal_sdk import (
    AgentDefinition,
    MinimalClient,
    RunFailed,
    SyncClient,
    Toolset,
    query,
    tool,
)
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk.query import build_output, output_schema_for
from minimal_sdk.session import Session
from minimal_sdk.sync import SyncClient as _SyncClient
from minimal_sdk.sync import SyncSession, _Loop
from minimal_sdk.tools import ToolHost, _type_schema

from .fake_server import FakeStream, turn_completed

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def on_fake(fake, coro):
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, fake.loop))


async def collect(agen):
    return [item async for item in agen]


@dataclass
class Part:
    sku: str
    qty: int


@dataclass
class Order:
    id: str
    parts: list[Part]


# --- typed results -------------------------------------------------------------------------------


def _ended_modes(fake) -> dict[str, list[int]]:
    ids = {e.session_id for e in fake.service.client_events if e.session_id}
    return {sid: fake.service.ends(sid) for sid in ids}


@pytest.mark.parametrize(
    "result",
    [
        {"result_failure": "no order possible"},  # report_failure
        {"result_json": '"just some text"'},  # not an object
        {"result_json": '["o1"]'},  # not an object
        {"result_json": '{"parts": []}'},  # a required field missing
        {"result_json": '{"id": "o1", "parts": ["not-a-part"]}'},  # a nested field wrong
    ],
)
async def test_a_typed_run_that_fails_raises_and_is_detached(
    fake, options, tmp_path, monkeypatch, result
):
    # RunFailed, never a str/list "as" the type -- and the finished
    # turn's session is detached (kept, resumable), not interrupted/terminated.
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**turn_completed(**result))
        await stream.drain()

    fake.service.scripts["s1"] = script
    with pytest.raises(RunFailed):
        await collect(query("make an order", options, output_type=Order))
    assert _ended_modes(fake) == {"s1": [pb.EndSession.DETACH]}
    kinds = [e.WhichOneof("payload") for e in fake.service.client_events]
    assert "cancel" not in kinds and "cancel_queued_turn" not in kinds


def test_build_output_refuses_what_does_not_fit():
    with pytest.raises(TypeError, match="JSON object"):
        build_output(Order, "text")
    with pytest.raises(TypeError):
        build_output(Order, {"parts": []})
    assert build_output(Order, {"id": "o", "parts": [{"sku": "a", "qty": 1}]}) == Order(
        "o", [Part("a", 1)]
    )


def test_output_type_must_be_a_bare_dataclass_or_typeddict():
    # These schema-build fine but would come back as raw dicts. typing.Optional
    # on purpose: it is a different object from `Order | None`.
    for wrapped in (Optional[Order], Annotated[Order, "an order"], Order | None):  # noqa: UP045
        with pytest.raises(TypeError, match="dataclass or TypedDict"):
            output_schema_for(wrapped)
    assert output_schema_for(Order)["required"] == ["id", "parts"]


# --- schemas -------------------------------------------------------------------------------------


class ExtTD(typing_extensions.TypedDict, total=False):
    name: typing_extensions.Required[str]
    note: str


def test_a_typing_extensions_typeddict_gets_its_schema():
    schema = _type_schema(ExtTD)
    assert schema == {
        "type": "object",
        "properties": {"name": {"type": "string"}, "note": {"type": "string"}},
        "required": ["name"],
    }
    assert output_schema_for(ExtTD) == {
        "type": "object",
        "properties": {"name": {"type": "string"}, "note": {"type": ["string", "null"]}},
        "required": ["name", "note"],
        "additionalProperties": False,
    }


def test_bare_containers_and_fixed_tuples():
    for bare in (list, tuple, set, frozenset):
        assert _type_schema(bare) == {"type": "array"}
    assert _type_schema(tuple[int, str]) == {
        "type": "array",
        "prefixItems": [{"type": "integer"}, {"type": "string"}],
        "minItems": 2,
        "maxItems": 2,
    }
    assert _type_schema(tuple[int, ...]) == {"type": "array", "items": {"type": "integer"}}
    assert _type_schema(list[str]) == {"type": "array", "items": {"type": "string"}}


@dataclass
class Described:  # string annotations here (from __future__ import annotations)
    count: Annotated[int, "how many"]


def test_dataclass_fields_keep_annotated_descriptions():
    assert _type_schema(Described)["properties"]["count"] == {
        "type": "integer",
        "description": "how many",
    }


def test_a_positional_only_tool_is_refused_up_front():
    def add(a: int, b: int, /) -> int:
        return a + b

    with pytest.raises(TypeError, match="positional-only"):
        tool(add)


# --- the tool host -------------------------------------------------------------------------------


@tool
async def gives_up() -> str:
    """Raises CancelledError itself."""
    raise asyncio.CancelledError


@tool
async def waits(seconds: float) -> str:
    """Sleeps."""
    await asyncio.sleep(seconds)
    return "done"


HOST_TOOLS = Toolset("host", [gives_up, waits])


def _call(call_id: str, tool_name: str, args: dict, session_id: str = "s1") -> dict:
    return {
        "type": "call",
        "call_id": call_id,
        "session_id": session_id,
        "tool_use_id": "tu",
        "toolset": "host",
        "tool": tool_name,
        "input": args,
    }


async def test_a_handlers_own_cancellederror_is_answered_but_a_server_cancel_is_not(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [HOST_TOOLS]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        await on_fake(fake, tools.push(_call("c1", "gives_up", {})))
        answer = await on_fake(fake, tools.wait_result("c1"))
        assert answer["is_error"] and "cancelled" in answer["content"]

        await on_fake(fake, tools.push(_call("c2", "waits", {"seconds": 30})))
        await asyncio.sleep(0.1)
        await on_fake(fake, tools.push({"type": "cancel", "call_id": "c2"}))
        await asyncio.sleep(0.1)
        assert "c2" not in tools.results and "c2" not in client.tool_host._calls
        assert not client.tool_host._cancelled


async def test_closing_ignores_calls_and_stops_the_subscription_first(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [HOST_TOOLS]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        host = client.tool_host
        await on_fake(fake, tools.push(_call("c1", "waits", {"seconds": 30})))
        await asyncio.sleep(0.1)
        running = host._calls["c1"]
        loop_task = host._loop_task
        await host.close()
        assert loop_task.done() and host._loop_task is None
        assert running.done() and not host._calls
        # A call pushed after close started is never served.
        await host._on_message(_call("c2", "waits", {"seconds": 0}))
        assert not host._calls
    assert "c1" not in tools.results and "c2" not in tools.results


async def test_a_reused_call_id_keeps_the_newer_calls_entry():
    host = ToolHost(None, [HOST_TOOLS])  # type: ignore[arg-type]
    old = asyncio.create_task(asyncio.sleep(0))
    new = asyncio.create_task(asyncio.sleep(10))
    host._calls["c1"] = new
    host._call_done("c1")(old)  # the earlier call with that id finishing
    assert host._calls["c1"] is new
    host._call_done("c1")(new)
    assert "c1" not in host._calls
    new.cancel()
    await asyncio.gather(old, new, return_exceptions=True)


# --- the sync API --------------------------------------------------------------------------------


def _public(cls) -> set[str]:
    return {n for n in dir(cls) if not n.startswith("_")}


@pytest.mark.parametrize(
    "name", ["ended", "cancel_queued", "background_tools", "rewind_step", "redo", "query"]
)
def test_sync_session_mirrors_session(name):
    mine, theirs = getattr(SyncSession, name), getattr(Session, name)
    if isinstance(theirs, property):
        assert isinstance(mine, property)
        return
    assert list(inspect.signature(mine).parameters) == list(inspect.signature(theirs).parameters)


@pytest.mark.parametrize(
    "name", ["attach", "get_messages", "run_command", "plugin_subscribe", "delete_session"]
)
def test_sync_client_mirrors_client(name):
    mine, theirs = (
        inspect.signature(getattr(_SyncClient, name)),
        inspect.signature(getattr(MinimalClient, name)),
    )
    assert [(p.name, p.kind, p.default) for p in mine.parameters.values()] == [
        (p.name, p.kind, p.default) for p in theirs.parameters.values()
    ]
    assert "server_info" in _public(_SyncClient)


def test_sync_delete_query_and_server_info(fake, options):
    with SyncClient(options) as client:
        assert client.server_info is not None
        assert client.delete_session("gone") == ["gone", "gone-child"]
        assert client.delete_session("gone", keep_launched=True) == ["gone"]
        assert [r.keep_launched for r in fake.service.delete_requests] == [False, True]
        with client.create_session() as session:
            request_id = session.query("hello")
            assert isinstance(request_id, str) and request_id
            session.close("detach")


def test_the_sync_loop_closes_a_coroutine_it_refuses():
    loop = _Loop.get()

    async def inner() -> None:
        pass

    async def reenter() -> types.CoroutineType:
        coro = inner()
        with pytest.raises(RuntimeError, match="its own event loop"):
            loop.run(coro)
        return coro

    coro = loop.run(reenter())
    assert inspect.getcoroutinestate(coro) == inspect.CORO_CLOSED


# --- presets -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slice_", "match"),
    [
        ({"toolsets": "calc"}, "map"),
        ({"tools": ["sdk__calc__add"]}, "map"),
        ({"tools": {"sdk__" + "t" * 30 + "__" + "x" * 30: "allow"}}, "64"),
    ],
)
def test_bad_sdk_tools_slices_are_refused(slice_, match):
    with pytest.raises(ValueError, match=match):
        AgentDefinition(prompt="p", plugins=[{"sdk-tools": slice_}]).render("n")


# --- examples ------------------------------------------------------------------------------------


def _example(name: str):
    sys.path.insert(0, str(EXAMPLES))
    try:
        spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / name)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(EXAMPLES))


@pytest.mark.parametrize(
    ("command", "complete", "allowed"),
    [
        ("ls", True, True),
        ("ls -la", True, True),
        ("grep -r TODO .", True, True),
        ("rm notes.txt", True, False),
        ("ls && rm notes.txt", True, False),
        ("ls; rm notes.txt", True, False),
        ("cat a > notes.txt", True, False),
        ("cat $(rm notes.txt)", True, False),
        ("cat `rm notes.txt`", True, False),
        ("ls | xargs rm", True, False),
        ("ls\nrm notes.txt", True, False),
        ("find . -delete", True, False),
        ("find . -exec rm {} ;", True, False),
        ("cat notes.txt", False, False),  # the server could not name all of it
    ],
)
def test_the_permissions_example_fails_closed(command, complete, allowed):
    example = _example("04_permissions.py")
    request = types.SimpleNamespace(tool_name="bash", summary=f"bash: {command}", complete=complete)
    decision = example.can_use_tool(request)
    assert (type(decision).__name__ == "PermissionAllow") is allowed


def test_run_all_refuses_a_selector_that_matches_nothing():
    run = subprocess.run(
        [sys.executable, str(EXAMPLES / "run_all.py"), "99"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 2 and "99" in run.stderr and "===" not in run.stdout


def test_examples_keep_means_the_keep_class():
    common = _example("_common.py")
    args = types.SimpleNamespace(model="m", server=None, keep=True)
    assert common.options(args, Path("/tmp")).retention == "keep"
    args.keep = False
    assert common.options(args, Path("/tmp")).retention == "scratch"
