"""Phase 2 client-side logic against the fake server: observers, switches,
run options and budgets, unit status, groups, stop codes and typed results."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass

import pytest

from minimal_sdk import (
    AgentDefinition,
    MinimalClient,
    ReadOnly,
    ResultMessage,
    RpcFailed,
    RunFailed,
    Stop,
    build_output,
    output_schema_for,
    query,
    strict_compatible,
)
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb

from .fake_server import FakeStream, turn_completed


async def collect(agen):
    return [item async for item in agen]


# --- observers ------------------------------------------------------------------------


async def test_a_watched_session_is_read_only_until_promoted(fake, options):
    answered: list[str] = []

    async def script(stream: FakeStream) -> None:
        await stream.send(permission_request=pb.PermissionRequest(request_id="perm-1"))
        while (e := await stream.recv()) is not None:
            if e.WhichOneof("payload") == "permission_response":
                answered.append(e.permission_response.request_id)

    fake.service.scripts["live-1"] = script
    async with MinimalClient(options) as client:
        watched = await client.watch("live-1")
        assert watched.observing
        with pytest.raises(ReadOnly):
            await watched.query("x")
        with pytest.raises(ReadOnly):
            await watched.set_paused(True)
        await asyncio.sleep(0.1)
        await watched.promote()
        assert not watched.observing
        await watched.close()  # promoted: a guest, so the default detaches
    attaches = [
        e.attach.mode for e in fake.service.client_events if e.WhichOneof("payload") == "attach"
    ]
    assert attaches == [pb.Attach.OBSERVER, pb.Attach.DRIVER]
    assert answered == []  # an observer answers nothing
    assert fake.service.ends("live-1") == [pb.EndSession.DETACH]


async def test_closing_an_observer_always_detaches(fake, options):
    async with MinimalClient(options) as client:
        watched = await client.watch("live-2")
        await watched.close("terminate")
    assert fake.service.ends("live-2") == [pb.EndSession.DETACH]


# --- switches ---------------------------------------------------------------------------


async def test_set_model_waits_for_its_result(fake, options):
    async def script(stream: FakeStream) -> None:
        ok = await stream.recv_kind("set_model")
        await stream.send(
            command_result=pb.CommandResult(
                request_id=ok.set_model.request_id, status=pb.COMMAND_STATUS_OK
            )
        )
        bad = await stream.recv_kind("set_agent_preset")
        await stream.send(
            command_result=pb.CommandResult(
                request_id=bad.set_agent_preset.request_id,
                status=pb.COMMAND_STATUS_ERROR,
                message="unknown preset 'nope'",
            )
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        assert (await session.set_model("p/m")).status == "ok"
        with pytest.raises(RpcFailed, match="unknown preset"):
            await session.set_agent("nope")
        await session.close("detach")


# --- run options and budgets ------------------------------------------------------------


async def test_run_options_and_budget_are_sent(fake, options):
    options.budget_usd = 2.5
    options.plugin_options = {"cost-tracker": {"group_max_usd": 9}, "other": '{"a": 1}'}
    options.group, options.retention, options.launched_by = "new:batch", "keep", "parent-1"
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.close("detach")
    request = fake.service.create_requests[-1]
    assert json.loads(request.plugin_options["cost-tracker"]) == {
        "group_max_usd": 9,
        "max_usd": 2.5,
    }
    assert request.plugin_options["other"] == '{"a": 1}'
    assert (request.group, request.retention_class, request.launched_by_session_id) == (
        "new:batch",
        "keep",
        "parent-1",
    )
    assert request.origin == pb.SESSION_ORIGIN_HEADLESS


async def test_a_negative_budget_is_refused(fake, options):
    options.budget_usd = -1
    async with MinimalClient(options) as client:
        with pytest.raises(ValueError, match="budget_usd"):
            await client.create_session()


# --- unit status --------------------------------------------------------------------------


def _status(sid, state, **kw):
    return pb.SessionStatus(session_id=sid, live_state=state, **kw)


async def test_watch_status_applies_snapshots_deltas_and_resyncs(fake, options):
    running, waiting = pb.SESSION_LIVE_STATE_RUNNING, pb.SESSION_LIVE_STATE_WAITING
    fake.service.status_events = [
        pb.SessionStatusEvent(
            snapshot=pb.SessionStatusSnapshot(
                members=[_status("root", running), _status("kid", running, depth=1)]
            )
        ),
        pb.SessionStatusEvent(
            status=_status(
                "kid",
                waiting,
                depth=1,
                pending_prompt_kind="ask",
                pending_prompt_request_id="prompt-1",
            )
        ),
        pb.SessionStatusEvent(resync=pb.SessionStatusResync(reason="overflow")),
        pb.SessionStatusEvent(
            snapshot=pb.SessionStatusSnapshot(
                members=[_status("root", running), _status("kid", waiting, depth=1)]
            )
        ),
        pb.SessionStatusEvent(status=pb.SessionStatus(session_id="kid", removed=True)),
    ]
    async with MinimalClient(options) as client:
        seen = await collect(client.watch_status(root_session_id="root"))
        with pytest.raises(ValueError, match="exactly one"):
            await collect(client.watch_status())
    assert [sorted(m.session_id for m in s.members) for s in seen] == [
        ["kid", "root"],
        ["kid", "root"],
        ["kid", "root"],
        ["root"],
    ]  # no yield on the resync
    kid = seen[1].get("kid")
    assert kid.live_state == "waiting" and kid.pending_prompt_kind == "ask"
    assert seen[1].waiting() == [kid] and seen[0].running()


# --- groups -----------------------------------------------------------------------------


async def test_group_budgets_and_optional_fields(fake, options):
    async with MinimalClient(options) as client:
        group, created = await client.groups.create("batch", budget_usd=10, title="")
        await client.groups.update("g1", status="ok", plugin_options={"x": {"k": None}})
        with pytest.raises(TypeError, match="remove a key"):  # the server refuses a null
            await client.groups.update("g1", plugin_options={"x": None})
    create, update = fake.service.group_requests
    assert json.loads(create.plugin_options["cost-tracker"]) == {"group_max_usd": 10}
    assert create.HasField("title") and create.title == ""  # "" = the user chose none
    assert created and group.plugin_options["cost-tracker"] == {"group_max_usd": 10}
    assert update.HasField("status") and not update.HasField("name")  # only what was given
    assert json.loads(update.plugin_options["x"]) == {"k": None}  # removes key k


# --- stops and typed results ----------------------------------------------------------------


def test_stop_codes():
    assert Stop("cost-tracker", "run_budget").budget_exceeded
    assert Stop("cost-tracker", "group_budget_unchecked").budget_exceeded
    assert Stop("repetition-guard", "repeated_round").looping
    assert not Stop("repetition-guard", "repeated_round").budget_exceeded
    result = ResultMessage(
        "s",
        "guarded",
        None,
        stop_plugin="cost-tracker",  # type: ignore[arg-type]
        stop_code="run_budget",
    )
    assert str(result.stop) == "cost-tracker.run_budget"
    assert ResultMessage("s", "end_turn", None).stop is None  # type: ignore[arg-type]


@dataclass
class Part:
    sku: str
    qty: int


@dataclass
class Order:
    id: str
    parts: list[Part]
    note: str | None = None


def test_output_types_build_and_convert():
    schema = output_schema_for(Order)
    # Closed and fully required, the defaulted field nullable: strict.
    assert schema["required"] == ["id", "parts", "note"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["note"] == {"type": ["string", "null"]}
    assert schema["properties"]["parts"]["items"]["required"] == ["sku", "qty"]
    assert strict_compatible(schema)
    order = build_output(Order, {"id": "o1", "parts": [{"sku": "a", "qty": 2}]})
    assert order == Order("o1", [Part("a", 2)])
    assert build_output(Order, {"id": "o1", "parts": [], "note": None}) == Order("o1", [])
    with pytest.raises(TypeError):
        output_schema_for(int)
    text = AgentDefinition(
        prompt="p",
        output_schema=schema,
        input_schema={"type": "object"},
        extra={"tool_config": {"subagents": {"allowed": ["x"]}}},
    ).render("n")
    front = dict(line.split(": ", 1) for line in text.split("\n---\n")[0].splitlines()[1:])
    plugins = json.loads(front['"plugins"'])
    assert '"tool_config"' not in front  # 1.2's spelling becomes the plugins' options
    # subagents' allow-list is its permission list on minimal main.
    assert plugins["subagents"] == {"enabled_tools": [], "permissions": ["x"]}
    assert plugins["node"] == {
        "options": {"input_schema": {"type": "object"}, "output_schema": schema}
    }
    assert json.loads(front['"tool_choice"']) == "final"


async def test_query_with_an_output_type(fake, options, tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))

    async def ok(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**turn_completed(result_json='{"id": "o2", "parts": []}'))
        await stream.drain()

    fake.service.scripts["s1"] = ok
    items = await collect(query("make an order", options, output_type=Order))
    assert items[-1].output == Order("o2", [])
    name = fake.service.create_requests[-1].agent_preset
    assert name.startswith("sdk-") and (tmp_path / "agents" / f"{name}.md").exists()

    async def failing(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**turn_completed(result_failure="no order possible"))
        await stream.drain()

    fake.service.scripts["s2"] = failing
    with pytest.raises(RunFailed, match="no order possible"):
        await collect(query("make an order", options, output_type=Order))

    # A node preset by name keeps its own contract; the result is converted.
    async def named(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**turn_completed(result_json='{"id": "o3", "parts": []}'))
        await stream.drain()

    fake.service.scripts["s3"] = named
    options.agent = "a-named-preset"
    items = await collect(query("x", options, output_type=Order))
    assert items[-1].output == Order("o3", [])
    assert fake.service.create_requests[-1].agent_preset == "a-named-preset"


async def test_a_fork_gets_the_requested_retention(fake, options):
    # ForkSessionRequest has no retention field: the SDK applies it right after.
    options.retention = "scratch"
    async with MinimalClient(options) as client:
        fork = await client.fork("src")
        assert fork.info.retention_class == "scratch"
        await fork.close("detach")
    assert [(r.session_id, r.retention_class) for r in fake.service.update_requests] == [
        (fork.session_id, "scratch")
    ]
