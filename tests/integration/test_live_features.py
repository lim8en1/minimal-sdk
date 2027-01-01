"""Phase 2 features against a real minimal 1.2 server: watching (observer and
unit status), run groups and budgets, typed node results, core switches,
retention, costs and trust."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from minimal_sdk import (
    AgentDefinition,
    AssistantMessage,
    MinimalClient,
    Options,
    PermissionAllow,
    PromptDismissed,
    ReadOnly,
    ResultMessage,
    RpcFailed,
    RunFailed,
    query,
    query_result,
)

ASK = {"questions": [{"question": "Which one?", "options": [{"label": "a"}, {"label": "b"}]}]}


async def collect(agen):
    return [item async for item in agen]


async def test_watch_reads_everything_and_promote_takes_over(live, provider):
    provider.script.extend(["driven by A", "driven by the watcher", "A again"])
    async with MinimalClient(live) as a, MinimalClient(live) as w:
        session = await a.create_session()
        watched = await w.watch(session.session_id)
        assert watched.observing
        await session.query("hello")
        await collect(session.receive_response())

        seen = []
        async for item in watched.receive_messages():   # A's turn, read-only
            if isinstance(item, AssistantMessage) and item.text:
                seen.append(item.text)
            if isinstance(item, ResultMessage):
                break
        assert seen == ["driven by A"]
        with pytest.raises(ReadOnly):
            await watched.query("not allowed")

        await watched.promote()
        await watched.query("now me")
        mine = await collect(watched.receive_response())
        assert [i.text for i in mine if isinstance(i, AssistantMessage) and i.text] == [
            "driven by the watcher"]
        await watched.close()          # detaches: an observer-turned-guest stops nothing
        # Still live, so A drives on: the watcher's close ended nothing.
        await session.query("still there?")
        again = await collect(session.receive_response())
        assert [i.text for i in again if isinstance(i, AssistantMessage) and i.text] == [
            "A again"]
        await session.close("detach")


async def test_unit_status_shows_a_child_waiting_on_a_prompt(live, arena, provider,
                                                            monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    child = AgentDefinition(prompt="Ask the user.", tools=["ask_user"])
    child_name = child.install()
    provider.script.extend([
        [("spawn_subagent", {"agent_preset": child_name, "task": "ask"})],
        [("ask_user", ASK)],
        "child done",
        "parent done",
    ])
    release = asyncio.Event()

    async def on_prompt(prompt):
        await release.wait()  # hold the child in WAITING while we look
        return PromptDismissed

    live.agent = AgentDefinition(prompt="Delegate.", tools=["spawn_subagent"],
                                 extra={"tool_config": {"subagents": {"allowed": [child_name]}}})
    live.can_use_tool = lambda request: PermissionAllow()
    live.on_prompt = on_prompt

    async with MinimalClient(live) as client:
        session = await client.create_session()
        await session.query("go")
        reader = asyncio.create_task(collect(session.receive_response()))
        async def first_waiting():
            # The child's ask_user prompt, not the parent briefly parked on
            # its spawn_subagent permission prompt (answered by can_use_tool).
            async for status in client.watch_status(root_session_id=session.session_id):
                asking = [m for m in status.waiting() if m.pending_prompt_kind == "ask"]
                if asking:
                    return asking[0]
            return None

        waiting = await asyncio.wait_for(first_waiting(), 20)
        release.set()
        items = await asyncio.wait_for(reader, 20)
        await session.close("detach")
    assert waiting is not None
    assert waiting.depth == 1 and waiting.root_session_id == session.session_id
    assert waiting.pending_prompt_kind == "ask"
    assert any(isinstance(i, AssistantMessage) and i.text == "parent done" for i in items)


async def test_groups_round_trip_and_a_group_budget_stops_a_run(live, provider):
    provider.script.extend(["never reached"])
    async with MinimalClient(live) as client:
        group, created = await client.groups.create(
            "budget-test", title="Budget test", budget_usd=0.000001, cwd=live.cwd,
            idempotency_key="k1")
        again, created_again = await client.groups.create("other", idempotency_key="k1",
                                                          cwd=live.cwd)
        assert created and not created_again and again.group_id == group.group_id
        assert group.plugin_options["cost-tracker"]["group_max_usd"] == 0.000001
        assert (await client.groups.get(group.group_id)).title == "Budget test"
        assert group.group_id in [g.group_id async for g in client.groups.list(cwd=live.cwd)]
        renamed = await client.groups.update(group.group_id, title="Renamed")
        assert renamed.title == "Renamed"

        live.group = group.group_id
        session = await client.create_session(live)
        await session.query("spend something")
        items = await collect(session.receive_response())
        result = items[-1]
        assert isinstance(result, ResultMessage) and result.stop_reason == "guarded"
        assert result.stop is not None and result.stop.plugin == "cost-tracker"
        assert result.stop.budget_exceeded  # reached, or unpriceable: fails closed
        # The group's budget, not a run budget: this run set none of its own.
        assert result.stop.code.startswith("group_budget"), result.stop.code
        await session.close("terminate")
        assert session.session_id in await client.groups.delete(group.group_id)


@dataclass
class Verdict:
    ok: bool
    reason: str


async def test_a_typed_result_from_a_node_run(live, arena, provider, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    provider.script.extend([[("submit_result", {"ok": True, "reason": "looks fine"})]])
    verdict = await query_result("judge it", Verdict, live)
    assert verdict == Verdict(ok=True, reason="looks fine")

    provider.script.extend([[("report_failure", {"reason": "cannot judge"})]])
    with pytest.raises(RunFailed, match="cannot judge"):
        [_ async for _ in query("judge it", live, output_type=Verdict)]


async def test_switches_retention_costs_and_trust(live, arena, provider, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    provider.script.extend(["one", "two"])
    async with MinimalClient(live) as client:
        session = await client.create_session()
        assert (await session.set_model("local/m")).status == "ok"
        with pytest.raises(RpcFailed):
            await session.set_model("nope/missing")
        await session.set_agent(AgentDefinition(prompt="Another role."))
        await session.query("hi")
        await collect(session.receive_response())

        classes = await client.retention_classes()
        assert classes and "keep" in classes
        info = await session.set_retention("keep")
        assert info.retention_class == "keep"

        costs = await client.costs.totals(session.session_id)
        assert costs.session_id == session.session_id and costs.turns >= 1

        status = await client.trust.status(live.cwd)
        assert status.mode and status.decision in ("trusted", "declined", "undecided")
        await session.close("detach")


async def test_run_options_reach_the_server(live, provider):
    provider.script.extend(["nested"])
    async with MinimalClient(live) as client:
        parent = await client.create_session()
        options = Options(server=live.server, autospawn=False, cwd=live.cwd,
                          launched_by=parent.session_id, retention="keep", budget_usd=5)
        child = await client.create_session(options)
        info = await client.get_session(child.session_id)
        assert info.launched_by_session_id == parent.session_id
        assert info.retention_class == "keep"
        await child.close("terminate")
        await parent.close("terminate")
