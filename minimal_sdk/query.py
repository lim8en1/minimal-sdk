"""query(): one prompt, one session, streamed -- the SDK's `minimal run`."""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import types
import typing
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

from . import types as t
from .client import MinimalClient
from .errors import RunFailed
from .presets import AgentDefinition
from .tools import _is_typeddict, _type_schema

log = logging.getLogger("minimal_sdk")


async def query(
    prompt: str, options: t.Options | None = None, *, output_type: Any = None
) -> AsyncIterator[t.Message]:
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
    failure, or whose result does not fit the type, raises RunFailed; the
    session is still detached (stored, resumable), as after any finished turn.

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
            # Closed with the generator: an early exit (or RunFailed) ends
            # the response's iteration now, before the session closes.
            response = typing.cast(AsyncGenerator[t.Message, None], session.receive_response())
            async with contextlib.aclosing(response) as stream:
                async for message in stream:
                    if (
                        output_type is not None
                        and isinstance(message, t.ResultMessage)
                        and message.session_id == session.session_id
                    ):
                        # The turn is over either way: a failure below detaches
                        # the session (kept, resumable) instead of terminating it.
                        if message.failure is not None:
                            finished = True
                            raise RunFailed(message.failure)
                        if message.result is not None:
                            try:
                                message.output = build_output(output_type, message.result)
                            except (TypeError, ValueError) as error:
                                finished = True
                                raise RunFailed(
                                    f"the run's result does not fit {_type_name(output_type)}: "
                                    f"{error}"
                                ) from error
                    yield message
            finished = True
        except BaseException:
            # Something is propagating (RunFailed, the caller's exit,
            # cancellation): a cleanup failure is logged, never raised over it.
            await _end(session, finished, quiet=True)
            raise
        await _end(session, finished, quiet=False)


async def _end(session: Any, finished: bool, *, quiet: bool) -> None:
    """Detach a finished run (stored, resumable); cancel and terminate an
    abandoned one."""
    try:
        if finished or session.ended:
            await session.close("detach")
        else:
            try:
                await session.interrupt(include_queued=True)
            finally:
                await session.close("terminate")
    except Exception as error:  # only when something else propagates
        if not quiet:
            raise
        log.warning("minimal_sdk: cleaning up after query() failed: %s", error)


async def query_result(prompt: str, output_type: Any, options: t.Options | None = None) -> Any:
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
            description="A typed-result run (minimal-sdk).",
            output_schema=schema,
        )
    if isinstance(agent, AgentDefinition):
        return dataclasses.replace(agent, output_schema=schema)
    raise ValueError(
        "output_type needs Options.agent to be an AgentDefinition (or unset): "
        "a named preset's output schema is fixed in its file"
    )


def _type_name(output_type: Any) -> str:
    return getattr(output_type, "__name__", repr(output_type))


def _is_object_type(output_type: Any) -> bool:
    """A bare dataclass or TypedDict class (not Optional[...] or Annotated[...])."""
    return (
        dataclasses.is_dataclass(output_type) and isinstance(output_type, type)
    ) or _is_typeddict(output_type)


def output_schema_for(output_type: Any) -> dict[str, Any]:
    """The JSON schema for a dataclass or TypedDict (as tools build theirs)."""
    if not _is_object_type(output_type):
        raise TypeError(f"output_type must be a dataclass or TypedDict class, got {output_type!r}")
    return _type_schema(output_type)


def build_output(output_type: Any, value: Any) -> Any:
    """Turn a node's JSON result into `output_type` (dataclasses nested; a
    TypedDict stays a dict). Raises TypeError when the value does not fit:
    not a JSON object, or a dataclass's required field missing."""
    if not isinstance(value, dict):
        raise TypeError(f"expected a JSON object, got {type(value).__name__}: {str(value)[:200]!r}")
    if dataclasses.is_dataclass(output_type) and isinstance(output_type, type):
        hints = typing.get_type_hints(output_type)
        kwargs = {}
        for f in dataclasses.fields(output_type):
            if f.name in value:
                kwargs[f.name] = _build_field(hints.get(f.name, Any), value[f.name])
        return typing.cast(Any, output_type)(**kwargs)  # TypeError if a field is missing
    return value


def _build_field(hint: Any, value: Any) -> Any:
    origin = typing.get_origin(hint)
    if dataclasses.is_dataclass(hint) and isinstance(hint, type):
        return build_output(hint, value)
    if origin in (list, tuple, set) and isinstance(value, list):
        args = typing.get_args(hint)
        if origin is tuple and args and not (len(args) == 2 and args[1] is Ellipsis):
            # A fixed-length tuple: each position has its own type.
            if len(args) != len(value):
                raise TypeError(f"expected {len(args)} items for {hint!r}, got {len(value)}")
            return tuple(_build_field(a, v) for a, v in zip(args, value, strict=True))
        item = args[0] if args else Any
        return origin(_build_field(item, v) for v in value)
    if origin in (typing.Union, types.UnionType):
        for arg in typing.get_args(hint):
            if dataclasses.is_dataclass(arg) and isinstance(value, dict):
                return build_output(arg, value)
    return value
