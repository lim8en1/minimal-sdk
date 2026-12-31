"""query(): one prompt, one session, streamed -- the SDK's `minimal -p`."""

from __future__ import annotations

import dataclasses
import types
import typing
from collections.abc import AsyncIterator
from typing import Any

from . import types as t
from .client import MinimalClient
from .errors import RunFailed
from .presets import AgentDefinition
from .tools import _type_schema


async def query(prompt: str, options: t.Options | None = None, *,
                output_type: Any = None) -> AsyncIterator[t.Message]:
    """Run `prompt` in a new session (or options.resume) and yield its output.

    Ends with the turn's ResultMessage (or, when the turn spawned subagents or
    background work, at SessionIdle once all of it has settled). On normal
    completion the session is detached -- stored and resumable, like after
    `minimal run`; if the caller stops iterating early, the turn is cancelled
    and the session terminated.

    output_type (a dataclass or TypedDict) asks for a typed result: the agent
    (an AgentDefinition, or a default one) becomes a node whose output_schema
    is built from the type, the model must finish with submit_result, and the
    ResultMessage's `output` is the result as that type. A run that reports
    failure instead raises RunFailed.

        async for message in query("What's in this repo?"):
            if isinstance(message, AssistantMessage):
                print(message.text)

    Prefer `async with contextlib.aclosing(query(...)) as stream:` when you may
    break out early, so cleanup runs promptly.
    """
    options = options or t.Options()
    if output_type is not None:
        options = dataclasses.replace(options, agent=_node_agent(options.agent, output_type))
    async with MinimalClient(options) as client:
        session = await client.create_session(options)
        finished = False
        try:
            await session.query(prompt)
            async for message in session.receive_response():
                if (output_type is not None and isinstance(message, t.ResultMessage)
                        and message.session_id == session.session_id):
                    if message.failure is not None:
                        raise RunFailed(message.failure)
                    if message.result is not None:
                        message.output = build_output(output_type, message.result)
                yield message
            finished = True
        finally:
            if finished or session.ended:
                await session.close("detach")
            else:
                try:
                    await session.interrupt(include_queued=True)
                finally:
                    await session.close("terminate")


async def query_result(prompt: str, output_type: Any,
                       options: t.Options | None = None) -> Any:
    """query() for just the typed result: the run's output as `output_type`."""
    output = None
    async for message in query(prompt, options, output_type=output_type):
        if isinstance(message, t.ResultMessage) and message.output is not None:
            output = message.output
    if output is None:
        raise RunFailed("the run finished without a result")
    return output


def _node_agent(agent: Any, output_type: Any) -> AgentDefinition:
    schema = output_schema_for(output_type)
    if agent is None:
        return AgentDefinition(
            prompt="Do the task. When done, submit the result with submit_result; "
                   "if it cannot be done, report_failure with the reason.",
            description="A typed-result run (minimal-sdk).", output_schema=schema)
    if isinstance(agent, AgentDefinition):
        return dataclasses.replace(agent, output_schema=schema)
    raise ValueError("output_type needs Options.agent to be an AgentDefinition (or unset): "
                     "a named preset's output schema is fixed in its file")


def output_schema_for(output_type: Any) -> dict[str, Any]:
    """The JSON schema for a dataclass or TypedDict (as tools build theirs)."""
    schema = _type_schema(output_type)
    if schema.get("type") != "object":
        raise TypeError(f"output_type must be a dataclass or TypedDict, got {output_type!r}")
    return schema


def build_output(output_type: Any, value: Any) -> Any:
    """Turn a node's JSON result into `output_type` (dataclasses nested; a
    TypedDict stays a dict)."""
    if dataclasses.is_dataclass(output_type) and isinstance(value, dict):
        hints = typing.get_type_hints(output_type)
        kwargs = {}
        for f in dataclasses.fields(output_type):
            if f.name in value:
                kwargs[f.name] = _build_field(hints.get(f.name, Any), value[f.name])
        return typing.cast(Any, output_type)(**kwargs)
    return value


def _build_field(hint: Any, value: Any) -> Any:
    origin = typing.get_origin(hint)
    if dataclasses.is_dataclass(hint):
        return build_output(hint, value)
    if origin in (list, tuple, set) and isinstance(value, list):
        args = typing.get_args(hint)
        item = args[0] if args else Any
        return origin(_build_field(item, v) for v in value)
    if origin in (typing.Union, types.UnionType):
        for arg in typing.get_args(hint):
            if dataclasses.is_dataclass(arg) and isinstance(value, dict):
                return build_output(arg, value)
    return value
