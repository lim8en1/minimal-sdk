"""query(): one prompt, one session, streamed -- the SDK's `minimal run`."""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import typing
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

from . import types as t
from .client import MinimalClient
from .contracts import (
    build_output,
    encode_input,
    input_schema_for,
    output_schema_for,
    type_name,
)
from .errors import InputRejected, PartialResult, RunFailed
from .presets import AgentDefinition

__all__ = ["build_output", "output_schema_for", "query", "query_result"]

log = logging.getLogger("minimal_sdk")


async def query(
    prompt: Any,
    options: t.Options | None = None,
    *,
    output_type: Any = None,
    input_type: Any = None,
) -> AsyncIterator[t.Message]:
    """Run `prompt` in a new session (or options.resume) and yield its output.

    Ends with the turn's ResultMessage (or, when the turn spawned subagents or
    background work, at SessionIdle once all of it has settled). On normal
    completion the session is detached -- stored and resumable, like after
    `minimal run`; if the caller stops iterating early, the turn is cancelled
    and the session terminated.

    A node run (JSON contracts; see minimal_sdk.contracts):

    - output_type (a dataclass or TypedDict) asks for a typed result: the
      agent (an AgentDefinition, or a default one) becomes a node whose
      output_schema is built from the type -- strict, so the provider
      enforces it while decoding -- the model must finish with
      submit_result, and the ResultMessage's `output` is the result as that
      type. With a named preset (Options.agent="node-extract") its own
      contract applies, and the result is converted to the type.
    - input_type (a dataclass or TypedDict) gives the node an input_schema
      from the type. The prompt may then be a value (a dataclass instance, a
      dict): it is sent as JSON. The server checks it before the model runs.
    - A prompt that is not a string is sent as JSON either way.

    In a node run, a rejected input raises InputRejected, a reported failure
    (or a result that does not fit output_type) RunFailed. A result submitted
    on the last round the step limit allowed is yielded with `hit_max_turns`
    set (query_result() raises PartialResult for it). The session is still
    detached (stored, resumable), as after any finished turn.

        async for message in query("What's in this repo?"):
            if isinstance(message, AssistantMessage):
                print(message.text)

    Prefer `async with contextlib.aclosing(query(...)) as stream:` when you may
    break out early, so cleanup runs promptly.
    """
    options = options or t.Options()
    node = output_type is not None or input_type is not None or not isinstance(prompt, str)
    if output_type is not None or input_type is not None:
        options = dataclasses.replace(
            options, agent=_node_agent(options.agent, input_type, output_type)
        )
    text = encode_input(prompt)
    async with MinimalClient(options) as client:
        session = await client.create_session(options)
        finished = False
        try:
            await session.query(text)
            # Closed with the generator: an early exit (or RunFailed) ends
            # the response's iteration now, before the session closes.
            response = typing.cast(AsyncGenerator[t.Message, None], session.receive_response())
            async with contextlib.aclosing(response) as stream:
                async for message in stream:
                    if (
                        node
                        and isinstance(message, t.ResultMessage)
                        and message.session_id == session.session_id
                    ):
                        # The turn is over either way: a failure below detaches
                        # the session (kept, resumable) instead of terminating it.
                        finished = True
                        _check_node_result(message, output_type)
                    yield message
            finished = True
        except BaseException:
            # Something is propagating (RunFailed, the caller's exit,
            # a cancel): a finished turn is detached, anything else ended.
            await _end(session, finished, quiet=True)
            raise
        await _end(session, finished, quiet=False)


def _check_node_result(message: t.ResultMessage, output_type: Any) -> None:
    """Raise what a node run's ResultMessage says went wrong; set `output`."""
    if message.stop_reason == "rejected":
        raise InputRejected("; ".join(message.errors) or "the node's input was rejected")
    if message.failure is not None:
        raise RunFailed(message.failure)
    if output_type is not None and message.result is not None:
        try:
            message.output = build_output(output_type, message.result)
        except (TypeError, ValueError) as error:
            raise RunFailed(
                f"the run's result does not fit {type_name(output_type)}: {error}"
            ) from error


async def query_result(
    prompt: Any,
    output_type: Any,
    options: t.Options | None = None,
    *,
    input_type: Any = None,
    allow_partial: bool = False,
) -> Any:
    """query() for just the typed result: the run's output as `output_type`.

    Raises InputRejected, RunFailed as query() does; RunFailed also when the
    run ends with no result at all (it stopped in prose, or a guard or budget
    stopped it). A result submitted on the last round the step limit allowed
    raises PartialResult (carrying the output and the session to resume),
    unless allow_partial.
    """
    result: t.ResultMessage | None = None  # the one that carried the output
    ended: t.ResultMessage | None = None  # the last turn end, for the error
    async for message in query(prompt, options, output_type=output_type, input_type=input_type):
        if isinstance(message, t.ResultMessage):
            ended = message
            if message.output is not None:
                result = message
    if result is None:
        raise RunFailed(f"the run finished without a result{_how(ended)}")
    if result.hit_max_turns and not allow_partial:
        raise PartialResult(
            "the result was submitted on the last round the step limit allowed, "
            "and may be incomplete (allow_partial=True accepts it)",
            result.output,
            result.session_id,
        )
    return result.output


def _how(ended: t.ResultMessage | None) -> str:
    if ended is None:
        return ""
    why = f" (stop reason {ended.stop_reason}"
    if ended.stop_code:
        why += f", {ended.stop_plugin}: {ended.stop_code}"
    if ended.errors:
        why += f": {'; '.join(ended.errors)}"
    return why + ")"


def _node_agent(agent: Any, input_type: Any, output_type: Any) -> Any:
    """The agent for a typed run: the contracts put on an AgentDefinition (or
    a default one); a named preset keeps its own."""
    if isinstance(agent, str):
        return agent  # a node preset by name: its file holds the contract
    if agent is None:
        agent = AgentDefinition(
            prompt="Do the task. When done, submit the result with submit_result; "
            "if it cannot be done, report_failure with the reason.",
            description="A typed-result run (minimal-sdk).",
        )
    if not isinstance(agent, AgentDefinition):
        raise ValueError(
            "a typed run needs Options.agent to be an AgentDefinition, a preset name, or unset"
        )
    changes: dict[str, Any] = {}
    if output_type is not None:
        changes["output_schema"] = output_schema_for(output_type)
    if input_type is not None:
        changes["input_schema"] = input_schema_for(input_type)
    return dataclasses.replace(agent, **changes)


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
