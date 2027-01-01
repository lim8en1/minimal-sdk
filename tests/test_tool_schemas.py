"""Tool definitions: names and the input schemas built from type hints."""

from __future__ import annotations

from typing import Literal, TypedDict

try:
    from typing import NotRequired, Required
except ImportError:  # Python 3.10
    from typing_extensions import NotRequired, Required

import pytest

from minimal_sdk import (
    ToolCall,
    Toolset,
    tool,
)


# --- names --------------------------------------------------------------------------------
def test_toolset_and_tool_names_follow_the_plugins_rules():
    with pytest.raises(ValueError, match="toolset"):
        Toolset("bad__name")
    with pytest.raises(ValueError, match="toolset"):
        Toolset("trailing_")

    def fine() -> str:
        return ""

    with pytest.raises(ValueError, match="over 64"):
        Toolset("t", [tool(fine, name="x" * 60)])
    with pytest.raises(ValueError, match="tool name"):
        Toolset("t", [tool(fine, name="has space")])


# --- schemas ------------------------------------------------------------------------------
def test_schema_scalar_types_and_unions_exactly():
    @tool
    def f(count: int, flag: bool, ratio: float, mode: int | str,
          kind: Literal[1, 2]) -> str:
        "x"
        return ""

    props = f.input_schema["properties"]
    assert props["count"] == {"type": "integer"}
    assert props["flag"] == {"type": "boolean"}
    assert props["ratio"] == {"type": "number"}
    assert props["mode"] == {"anyOf": [{"type": "integer"}, {"type": "string"}]}
    assert props["kind"] == {"enum": [1, 2]}


def test_optional_without_a_default_is_required_and_nullable():
    @tool
    def f(note: str | None, tag: str | None = None) -> str:
        "x"
        return ""

    assert f.input_schema["required"] == ["note"]
    assert f.input_schema["properties"]["note"] == {"type": ["string", "null"]}
    assert f.input_schema["properties"]["tag"] == {"type": "string"}


class Partial(TypedDict):
    a: str
    b: NotRequired[int]


class Optional_(TypedDict, total=False):
    a: Required[str]
    b: int


def test_typeddict_required_and_notrequired_are_unwrapped():
    @tool
    def g(p: Partial) -> str:
        "x"
        return ""

    schema = g.input_schema["properties"]["p"]
    assert schema["properties"]["b"] == {"type": "integer"}
    assert schema["required"] == ["a"]

    @tool
    def h(p: Optional_) -> str:
        "x"
        return ""

    schema = h.input_schema["properties"]["p"]
    assert schema["properties"]["a"] == {"type": "string"}  # Required[...] unwrapped
    assert schema["required"] == ["a"]  # total=False: only the Required field


def test_return_annotation_is_not_a_context_parameter():
    @tool
    def h(x: int) -> ToolCall:  # type: ignore[return-value]
        "x"

    assert h.context_param is None
