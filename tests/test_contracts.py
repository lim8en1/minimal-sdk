"""JSON contracts: strict output schemas, input schemas and values, and the
typed query path's errors (rejected input, partial and missing results)."""

from __future__ import annotations

import enum
import json
from dataclasses import dataclass, field
from typing import Any, Literal

import pytest
import typing_extensions

from minimal_sdk import (
    AgentDefinition,
    InputRejected,
    PartialResult,
    RunFailed,
    build_output,
    encode_input,
    input_schema_for,
    output_schema_for,
    query,
    query_result,
    strict_compatible,
)
from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb

from .fake_server import FakeStream, turn_completed


class Currency(enum.Enum):
    EUR = "EUR"
    USD = "USD"


@dataclass
class Line:
    sku: str
    qty: int


@dataclass
class Invoice:
    currency: Currency
    total: float
    lines: list[Line]
    kind: Literal["invoice", "credit"] = "invoice"
    note: str | None = None
    tags: list[str] = field(default_factory=list)
    supplier: Line | None = None


class Summary(typing_extensions.TypedDict):
    title: str
    words: typing_extensions.NotRequired[int]


# --- output schemas are strict --------------------------------------------------------


def test_an_output_schema_is_closed_and_fully_required_at_every_level():
    schema = output_schema_for(Invoice)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["currency", "total", "lines", "kind", "note", "tags", "supplier"]
    props = schema["properties"]
    assert props["currency"] == {"enum": ["EUR", "USD"]}
    assert props["kind"] == {"anyOf": [{"enum": ["invoice", "credit"]}, {"type": "null"}]}
    assert props["note"] == {"type": ["string", "null"]}  # null kept, not lost
    assert props["tags"] == {"type": ["array", "null"], "items": {"type": "string"}}
    line = props["lines"]["items"]
    assert line["additionalProperties"] is False and line["required"] == ["sku", "qty"]
    supplier = props["supplier"]
    assert supplier["type"] == ["object", "null"] and supplier["additionalProperties"] is False
    assert strict_compatible(schema)

    summary = output_schema_for(Summary)
    assert summary["required"] == ["title", "words"]
    assert summary["properties"]["words"] == {"type": ["integer", "null"]}
    assert strict_compatible(summary)


@dataclass
class Loose:
    data: dict[str, Any]


@dataclass
class Anything:
    value: Any


@dataclass
class Pair:
    pair: tuple[int, str]


def test_types_strict_mode_cannot_express_are_reported_not_strict():
    # Still enforced by the server's validation, just not while decoding.
    for cls in (Loose, Anything, Pair):
        assert not strict_compatible(output_schema_for(cls)), cls


@pytest.mark.parametrize(
    ("schema", "strict"),
    [
        ({"type": "object", "properties": {}, "additionalProperties": False}, True),
        ({"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}, False),
        (
            {
                "type": "object",
                "properties": {"a": {"type": "string"}},
                "additionalProperties": False,
            },
            False,  # a not required
        ),
        (
            {
                "type": "object",
                "properties": {"a": {}},
                "required": ["a"],
                "additionalProperties": False,
            },
            False,  # a subschema with no shape
        ),
        (
            {
                "type": "object",
                "properties": {"a": {"oneOf": [{"type": "string"}]}},
                "required": ["a"],
                "additionalProperties": False,
            },
            False,
        ),
        ({"anyOf": [{"type": "object", "additionalProperties": False}]}, False),  # root anyOf
        ({"type": "string"}, False),  # not an object root
        (
            {
                "type": "object",
                "properties": {"m": {"type": "object", "additionalProperties": {"type": "string"}}},
                "required": ["m"],
                "additionalProperties": False,
            },
            False,  # an open map
        ),
        (
            {
                "type": "object",
                "properties": {"x": {"$ref": "#/$defs/X"}},
                "required": ["x"],
                "additionalProperties": False,
                "$defs": {"X": {"type": "object", "properties": {}}},
            },
            False,  # a $defs entry that is not closed
        ),
    ],
)
def test_strict_compatible_mirrors_the_servers_check(schema, strict):
    assert strict_compatible(schema) is strict


# --- input schemas and values ------------------------------------------------------------


def test_an_input_schema_is_closed_and_a_defaulted_field_optional():
    schema = input_schema_for(Invoice)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["currency", "total", "lines"]
    assert schema["properties"]["note"] == {"type": ["string", "null"]}
    with pytest.raises(TypeError, match="dataclass or TypedDict"):
        input_schema_for(str)


def test_an_input_value_is_sent_as_json():
    invoice = Invoice(Currency.EUR, 12.5, [Line("bolt", 2)], note="é")
    doc = json.loads(encode_input(invoice))
    assert doc["currency"] == "EUR" and doc["lines"] == [{"sku": "bolt", "qty": 2}]
    assert "é" in encode_input(invoice)  # not \\u-escaped
    assert encode_input({"text": "x", "ids": (1, 2)}) == '{"text": "x", "ids": [1, 2]}'
    assert encode_input("free text") == "free text"
    with pytest.raises(TypeError, match="not JSON"):
        encode_input({"when": object()})


def test_a_result_comes_back_typed_and_null_means_the_default():
    value = {
        "currency": "USD",
        "total": 3,
        "lines": [{"sku": "nut", "qty": 1}],
        "kind": None,
        "note": None,
        "tags": None,
        "supplier": {"sku": "acme", "qty": 0},
    }
    invoice = build_output(Invoice, value)
    assert invoice == Invoice(Currency.USD, 3, [Line("nut", 1)], supplier=Line("acme", 0))
    assert invoice.kind == "invoice" and invoice.tags == []
    with pytest.raises(TypeError, match="GBP"):
        build_output(Invoice, {**value, "currency": "GBP"})
    assert build_output(Summary, {"title": "t", "words": None}) == {"title": "t"}


# --- presets ---------------------------------------------------------------------------------


def _front(agent: AgentDefinition) -> dict[str, Any]:
    text = agent.render("n").split("\n---\n")[0].removeprefix("---\n")
    return {
        json.loads(k): json.loads(v) for k, v in (line.split(": ", 1) for line in text.splitlines())
    }


def test_a_node_preset_runs_on_its_contract_alone():
    front = _front(AgentDefinition(prompt="p", output_schema=output_schema_for(Line)))
    assert front["context_contributors"] == {"enable": ["permissions-brief"]}
    assert front["tool_choice"] == "final"
    front = _front(AgentDefinition(prompt="p", input_schema={"type": "object"}))
    assert front["context_contributors"] == {"enable": ["permissions-brief"]}
    assert "tool_choice" not in front
    # A plain agent keeps the usual context; extra overrides a node's.
    assert "context_contributors" not in _front(AgentDefinition(prompt="p"))
    mine = {"enable": ["permissions-brief", "project-context"]}
    front = _front(
        AgentDefinition(
            prompt="p",
            output_schema=output_schema_for(Line),
            extra={"context_contributors": mine},
        )
    )
    assert front["context_contributors"] == mine


def test_a_result_description_is_the_nodes():
    front = _front(
        AgentDefinition(
            prompt="p",
            output_schema=output_schema_for(Line),
            result_description="One line per part.",
        )
    )
    assert front["plugins"]["node"]["options"]["description"] == "One line per part."
    with pytest.raises(ValueError, match="needs an output_schema"):
        AgentDefinition(prompt="p", result_description="x").render("n")


# --- the typed query path ------------------------------------------------------------------


async def test_a_typed_input_is_sent_as_json_under_its_contract(
    fake, options, tmp_path, monkeypatch
):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))
    seen: list[str] = []

    async def script(stream: FakeStream) -> None:
        event = await stream.recv_kind("chat_turn")
        seen.append(event.chat_turn.text)
        await stream.send(**turn_completed(result_json='{"sku": "bolt", "qty": 2}'))
        await stream.drain()

    fake.service.scripts["s1"] = script
    line = await query_result(Line("bolt", 1), Line, options, input_type=Line)
    assert line == Line("bolt", 2)
    assert json.loads(seen[0]) == {"sku": "bolt", "qty": 1}
    name = fake.service.create_requests[-1].agent_preset
    text = (tmp_path / "agents" / f"{name}.md").read_text()
    assert '"input_schema"' in text and '"output_schema"' in text


async def test_a_rejected_input_raises_with_the_gates_reason(fake, options, tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))
    reason = "prompt rejected: input does not match the agent's input schema:\n/qty: not an integer"

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(error=cpb.ErrorEvent(message=reason))
        await stream.send(**turn_completed(stop=cpb.STOP_REASON_REJECTED))
        await stream.drain()

    fake.service.scripts["s1"] = script
    with pytest.raises(InputRejected, match="/qty: not an integer") as raised:
        await query_result({"sku": "x", "qty": "two"}, Line, options, input_type=Line)
    assert isinstance(raised.value, RunFailed)


async def test_a_result_on_the_last_round_is_partial(fake, options, tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(
            **turn_completed(result_json='{"sku": "bolt", "qty": 2}', hit_max_turns=True)
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    fake.service.scripts["s2"] = script
    with pytest.raises(PartialResult, match="last round") as raised:
        await query_result("count bolts", Line, options)
    assert raised.value.output == Line("bolt", 2) and raised.value.session_id == "s1"
    assert await query_result("count bolts", Line, options, allow_partial=True) == Line("bolt", 2)
    # query() itself yields it, flagged.
    fake.service.scripts["s3"] = script
    items = [m async for m in query("count bolts", options, output_type=Line)]
    assert items[-1].hit_max_turns and items[-1].output == Line("bolt", 2)


async def test_no_result_says_how_the_run_ended(fake, options, tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(
            **turn_completed(
                stop=cpb.STOP_REASON_GUARDED, stop_plugin="cost-tracker", stop_code="run_budget"
            )
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    with pytest.raises(RunFailed, match="stop reason guarded, cost-tracker: run_budget"):
        await query_result("count bolts", Line, options)
