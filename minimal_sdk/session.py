"""A live session: one bidirectional OpenSession stream, plus one per subagent child.

Protocol obligations this class carries for the caller (see the comments in
session_service.proto):

* The first ClientEvent names the stream; we send `attach{}` at open, so a
  session is attached before any turn is sent.
* A subagent child must be attached by a client within ~10 s or the server
  terminates it: on `subagent_started` we open a second stream for the child
  at once, whether or not its output is wanted.
* Permission / confirmation / plugin-prompt requests park the server until
  answered: each is answered exactly once -- by the matching callback, or a
  safe default (deny / decline / unavailable) -- and abandoned if another
  client answers first (`prompt_resolved`).
* Closing never drops the read side: we half-close and drain to EOF, so the
  server's writer is never jammed.
"""

from __future__ import annotations

import asyncio
import collections
import inspect
import json
import shlex
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, AsyncIterator, Awaitable, Callable, Literal

import grpc

from . import _convert
from . import types as t
from ._proto.minimal.v1 import session_service_pb2 as pb
from .errors import SessionEnded

if TYPE_CHECKING:
    from .client import MinimalClient

log = logging.getLogger("minimal_sdk")

DRAIN_TIMEOUT = 5.0
_END = object()

RUN_MODES = {
    t.PermissionMode.ALLOW_ONLY: pb.PERMISSION_RUN_MODE_ALLOW_ONLY,
    t.PermissionMode.NORMAL: pb.PERMISSION_RUN_MODE_NORMAL,
    t.PermissionMode.BYPASS: pb.PERMISSION_RUN_MODE_BYPASS,
}


def run_mode_for(options: t.Options) -> int:
    mode = options.permission_mode
    if mode is None:
        mode = t.PermissionMode.NORMAL if options.can_use_tool else t.PermissionMode.ALLOW_ONLY
    return RUN_MODES[t.PermissionMode(mode)]


@dataclass
class SessionInfo:
    session_id: str
    name: str = ""
    agent_preset: str = ""
    project_root: str = ""
    model: str = ""
    message_count: int = 0
    created_at_unix_ms: int = 0
    updated_at_unix_ms: int = 0
    parent_session_id: str = ""
    forked_from_session_id: str = ""
    is_live: bool = False

    @classmethod
    def from_proto(cls, s: pb.SessionSummary) -> SessionInfo:
        return cls(s.session_id, s.name, s.agent_preset, s.project_root, s.model,
                   s.message_count, s.created_at_unix_ms, s.updated_at_unix_ms,
                   s.parent_session_id, s.forked_from_session_id, s.is_live)


async def _invoke(callback: Callable[[Any], Any], arg: Any) -> Any:
    """Await an async callback; run a sync one in a thread (it may block on input())."""
    if inspect.iscoroutinefunction(callback):
        return await callback(arg)
    result = await asyncio.to_thread(callback, arg)
    if inspect.isawaitable(result):
        result = await result
    return result


class _Stream:
    """One OpenSession call bound to one session id.

    Every write goes through one writer task: callers queue an event and wait
    on a future. grpc.aio cancels the whole RPC when the task suspended in a
    write is cancelled, so no caller's task (an abandoned permission answer,
    a cancelled query()) may ever be the one inside call.write().
    """

    def __init__(self, session: Session, session_id: str, *, child: bool) -> None:
        self.session = session
        self.session_id = session_id
        self.child = child
        self.assembler = _convert.Assembler(session_id)
        self._call: Any = None
        self._outbox: asyncio.Queue[Any] = asyncio.Queue()
        self._half_closed = False
        self.writer: asyncio.Task[None] | None = None
        self.reader: asyncio.Task[None] | None = None

    async def open(self) -> None:
        self._call = self.session._client._stub.OpenSession()
        self.writer = asyncio.create_task(self._write_loop(),
                                          name=f"minimal-write-{self.session_id}")
        try:
            await self.write(pb.ClientEvent(attach=pb.Attach()))
        except BaseException:
            self._call.cancel()
            self.writer.cancel()
            raise
        self.reader = asyncio.create_task(self._read_loop(), name=f"minimal-read-{self.session_id}")

    async def write(self, event: pb.ClientEvent) -> None:
        """Send one event; SessionEnded if the stream is closed or finished."""
        if self._half_closed or self._call is None or self._call.done():
            raise SessionEnded(f"the stream for session {self.session_id} is closed")
        event.session_id = self.session_id
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        # Retrieved even when the caller stopped waiting, so no "never retrieved" noise.
        future.add_done_callback(lambda f: f.cancelled() or f.exception())
        self._outbox.put_nowait((event, future))
        await asyncio.shield(future)

    async def _write_loop(self) -> None:
        while True:
            item = await self._outbox.get()
            if item is None:
                try:
                    await self._call.done_writing()
                except (grpc.aio.AioRpcError, asyncio.InvalidStateError, RuntimeError):
                    pass
                return
            event, future = item
            try:
                await self._call.write(event)
            except (grpc.aio.AioRpcError, asyncio.InvalidStateError, RuntimeError) as error:
                if not future.done():
                    future.set_exception(SessionEnded(
                        f"the stream for session {self.session_id} is closed ({error})"))
                continue
            if not future.done():
                future.set_result(None)

    async def half_close(self) -> None:
        if self._half_closed or self._call is None:
            return
        self._half_closed = True
        self._outbox.put_nowait(None)
        if self.writer is not None and self.writer is not asyncio.current_task():
            try:
                await asyncio.wait_for(asyncio.shield(self.writer), DRAIN_TIMEOUT)
            except asyncio.TimeoutError:
                self.writer.cancel()

    async def close(self, mode: int | None) -> None:
        """Optionally send EndSession, half-close, then drain the read side to EOF."""
        if self._call is None:
            return
        if mode is not None and not self._half_closed:
            try:
                await self.write(pb.ClientEvent(end_session=pb.EndSession(mode=mode)))
            except SessionEnded:
                pass
        await self.half_close()
        if self.reader is not None and self.reader is not asyncio.current_task():
            try:
                await asyncio.wait_for(asyncio.shield(self.reader), DRAIN_TIMEOUT)
            except asyncio.TimeoutError:
                self._call.cancel()
                self.reader.cancel()
            except asyncio.CancelledError:
                if not self.reader.cancelled():
                    raise  # we were cancelled, not the reader

    async def _read_loop(self) -> None:
        try:
            while True:
                event = await self._call.read()
                if event is grpc.aio.EOF:
                    break
                try:
                    await self.session._handle(self, event)
                except asyncio.CancelledError:
                    raise
                except Exception as error:  # noqa: BLE001
                    # One event the SDK could not handle (an enum value newer
                    # than its protos, a broken callback) must not end the stream.
                    log.exception("minimal_sdk: handling an event for %s failed",
                                  self.session_id)
                    self.session._enqueue(t.ErrorEvent(
                        self.session_id, f"the SDK failed to handle an event: {error}", "sdk"))
        except grpc.aio.AioRpcError as error:
            if error.code() != grpc.StatusCode.CANCELLED:
                self.session._enqueue(t.ErrorEvent(
                    self.session_id, f"stream failed: {error.details()}", "transport"))
        except asyncio.CancelledError:
            raise
        finally:
            self.session._stream_finished(self)


class Session:
    """A live session. Create one with MinimalClient.create_session / resume / fork.

    Send turns with `query()`, read with `receive_response()` (one turn's
    output, through its ResultMessage) or `receive_messages()` (everything,
    until the session ends). Use as an async context manager to terminate
    the session on exit; `close(mode="detach")` leaves it running server-side.
    """

    def __init__(self, client: MinimalClient, info: SessionInfo, options: t.Options) -> None:
        self._client = client
        self.info = info
        self.options = options
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._held: collections.deque[Any] = collections.deque()  # read before _queue
        self._main = _Stream(self, info.session_id, child=False)
        self._children: dict[str, _Stream] = {}
        # Keyed by (session id, request id): the server numbers prompts PER
        # SESSION ("perm-1"), so a parent and its subagent can reuse an id.
        self._pending: dict[tuple[str, str], asyncio.Task[None]] = {}
        self._turn_errors: list[str] = []
        self._command_seq = 0
        self._awaiting_commands: set[str] = set()
        self._ended = False
        self._closed = False
        self._background: set[asyncio.Task[None]] = set()

    @property
    def session_id(self) -> str:
        return self.info.session_id

    @property
    def ended(self) -> bool:
        return self._ended

    async def _start(self) -> None:
        await self._main.open()
        self._client._stream_opened()

    # --- sending ------------------------------------------------------------

    async def query(self, prompt: str, *, model: str | None = None,
                    agent: Any = None) -> None:
        """Submit a user turn. Read its output with receive_response()."""
        turn = pb.UserChatTurn(text=prompt)
        if model is not None:
            turn.model = model
        if agent is not None:
            turn.agent_preset = self._client._agent_name(agent)
        await self._main.write(pb.ClientEvent(chat_turn=turn))

    async def command(self, name: str, *args: str, raw: str | None = None) -> str:
        """Run a /-command (name without the '/'). Returns its request id.

        receive_response() then ends at its CommandResult -- or, for a
        command that submits a turn, at that turn's ResultMessage.
        """
        self._command_seq += 1
        request_id = f"sdk-{self._command_seq}"
        name = name.lstrip("/")
        cmd_args = pb.CommandArgs(positional=list(args),
                                  raw=raw if raw is not None else shlex.join(args))
        self._awaiting_commands.add(request_id)
        await self._main.write(pb.ClientEvent(command=pb.CommandInvocation(
            request_id=request_id, name=name, args=cmd_args)))
        return request_id

    async def interrupt(self, *, include_queued: bool = False) -> None:
        """Cancel the running turn (and, optionally, every queued one)."""
        await self._main.write(pb.ClientEvent(cancel=pb.CancelTurn(include_queued=include_queued)))

    async def cancel_queued(self, turn_id: int) -> None:
        await self._main.write(pb.ClientEvent(
            cancel_queued_turn=pb.CancelQueuedTurn(turn_id=turn_id)))

    async def set_paused(self, paused: bool) -> None:
        await self._main.write(pb.ClientEvent(set_paused=pb.SetPausedEvent(paused=paused)))

    async def set_permission_mode(
        self, mode: t.PermissionMode | Literal["allow_only", "normal", "bypass"]
    ) -> None:
        await self._main.write(pb.ClientEvent(set_run_mode=pb.SetRunModeEvent(
            run_mode=RUN_MODES[t.PermissionMode(mode)])))

    async def background_tools(self) -> None:
        """Move every backgroundable running tool call to the background."""
        await self._main.write(pb.ClientEvent(background_tools=pb.BackgroundToolCalls()))

    async def rewind(self, target_seq: int) -> None:
        """Discard the active transcript from the user message at target_seq on."""
        await self._main.write(pb.ClientEvent(rewind=pb.RewindRequest(target_seq=target_seq)))

    async def rewind_step(self) -> None:
        await self._main.write(pb.ClientEvent(rewind=pb.RewindRequest(step=True)))

    async def redo(self) -> None:
        await self._main.write(pb.ClientEvent(rewind=pb.RewindRequest(redo=True)))

    # --- reading ------------------------------------------------------------

    async def _next(self) -> Any:
        if self._held:
            return self._held.popleft()
        return await self._queue.get()

    async def receive_messages(self) -> AsyncIterator[t.Message]:
        """Every item, until the session ends or is closed."""
        while True:
            item = await self._next()
            if item is _END:
                self._held.appendleft(_END)  # later readers end too
                return
            yield item

    async def receive_response(self) -> AsyncIterator[t.Message]:
        """Items through the end of the current turn.

        Ends at the session's ResultMessage -- unless the turn spawned
        subagents or background work, in which case it reads on (more turns
        may run as their results wake the session) until SessionIdle, like
        `minimal -p`; the subagents' own output is all delivered before that
        SessionIdle. Also ends at a CommandResult for a command that did not
        submit a turn, and when the session ends.
        """
        detached = False
        seen_result = False
        active = False
        sid = self.session_id
        while True:
            item = await self._next()
            if item is _END:
                self._held.appendleft(_END)
                return
            if item.session_id != sid:
                yield item
                continue
            if isinstance(item, t.SessionIdle) and active and (seen_result or detached):
                # Subagent output rides its own streams, so it can arrive
                # after the parent's idle: deliver it first.
                async for child_item in self._settle_children():
                    yield child_item
                yield item
                return
            yield item
            if isinstance(item, t.SubagentStarted) or (
                isinstance(item, t.BackgroundTask) and item.state == "started"
            ):
                detached = True
            if isinstance(item, (t.AssistantMessage, t.TurnStarted, t.ErrorEvent,
                                 t.ToolExecution, t.CommandResult)):
                active = True
            if isinstance(item, t.SessionEndedEvent):
                return
            if isinstance(item, t.ResultMessage):
                seen_result = active = True
                if not detached:
                    return
            if isinstance(item, t.CommandResult) and item.request_id in self._awaiting_commands:
                self._awaiting_commands.discard(item.request_id)
                if not item.submitted_turn:
                    return

    async def _settle_children(self) -> AsyncIterator[t.Message]:
        """Wait for the child streams to finish, then yield their queued
        output; everything else stays queued, in order, for the next reader."""
        readers = [c.reader for c in self._children.values() if c.reader is not None]
        if readers:
            await asyncio.wait(readers, timeout=DRAIN_TIMEOUT)
        keep: list[Any] = []
        while not self._queue.empty():
            item = self._queue.get_nowait()
            if item is not _END and item.session_id != self.session_id:
                yield item
            else:
                keep.append(item)
        self._held.extend(keep)

    async def messages(
        self, *, limit: int = 0, before_seq: int | None = None, after_seq: int | None = None
    ) -> t.MessagePage:
        """One page of the stored transcript (see MinimalClient.get_messages)."""
        return await self._client.get_messages(
            self.session_id, limit=limit, before_seq=before_seq, after_seq=after_seq)

    # --- closing ------------------------------------------------------------

    async def close(self, mode: Literal["terminate", "detach"] = "terminate") -> None:
        """End this client's streams. "terminate" stops the session; "detach" leaves it running."""
        if self._closed:
            return
        self._closed = True
        end_mode = pb.EndSession.TERMINATE if mode == "terminate" else pb.EndSession.DETACH
        children = list(self._children)
        try:
            # EndSession first: abandoning a pending answer must never be what
            # decides how the stream ends.
            await self._main.close(None if self._ended else end_mode)
        finally:
            for task in list(self._pending.values()):
                task.cancel()
            await asyncio.gather(*(c.close(None) for c in list(self._children.values())),
                                 return_exceptions=True)
            self._client._forget(self)
            await self._client._session_released([self.session_id, *children])

    async def __aenter__(self) -> Session:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close("terminate")

    # --- internals ----------------------------------------------------------

    def _enqueue(self, item: Any) -> None:
        self._queue.put_nowait(item)

    def _stream_finished(self, stream: _Stream) -> None:
        if stream.child:
            self._children.pop(stream.session_id, None)
            return
        self._ended = True
        self._client._stream_closed()
        self._enqueue(_END)

    async def _handle(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        kind = ev.WhichOneof("payload")
        if kind == "permission_request":
            self._answer_later(stream, ev.permission_request.request_id,
                               self._answer_permission(stream, ev))
            return
        if kind == "confirmation_request":
            self._answer_later(stream, ev.confirmation_request.request_id,
                               self._answer_confirmation(stream, ev))
            return
        if kind == "plugin_prompt":
            self._answer_later(stream, ev.plugin_prompt.request_id,
                               self._answer_prompt(stream, ev))
            return
        if kind == "prompt_resolved":
            task = self._pending.pop((stream.session_id, ev.prompt_resolved.request_id), None)
            if task is not None:
                task.cancel()  # another client answered first
            return
        try:
            items = _convert.server_event(ev, stream.assembler,
                                          partial=self.options.include_partial_messages)
            is_main = not stream.child and ev.session_id in ("", self.session_id)
            for item in items:
                if is_main and isinstance(item, t.ErrorEvent):
                    self._turn_errors.append(item.message)
                if is_main and isinstance(item, t.ResultMessage):
                    item.errors, self._turn_errors = self._turn_errors, []
                if stream.child and not self.options.include_subagent_messages:
                    continue
                self._enqueue(item)
        finally:
            # After its SubagentStarted is queued (the child's output must not
            # precede it), and always: an unattached child is terminated.
            if kind == "subagent_started":
                await self._attach_child(ev.subagent_started.child_session_id)

        if stream.child and kind in ("turn_completed", "session_ended"):
            # Like `minimal -p`: a child is followed through its turn, then
            # detached (the server keeps it, and its result reaches the parent).
            task = asyncio.create_task(stream.close(None))
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    async def _attach_child(self, child_id: str) -> None:
        if child_id in self._children or self._closed:
            return
        child = _Stream(self, child_id, child=True)
        self._children[child_id] = child
        try:
            await child.open()
        except (grpc.aio.AioRpcError, SessionEnded) as error:
            self._children.pop(child_id, None)
            self._enqueue(t.ErrorEvent(self.session_id,
                                       f"could not attach subagent {child_id}: {error}",
                                       "transport"))
            return
        try:
            await self._client._session_attached(child_id, parent=self.session_id)
        except Exception as error:  # noqa: BLE001 -- the child runs; only its SDK tools may not
            log.warning("minimal_sdk: routing subagent %s's tool calls failed: %s",
                        child_id, error)
            self._enqueue(t.ErrorEvent(
                self.session_id,
                f"subagent {child_id}'s SDK tool calls could not be routed here: {error}",
                "sdk"))

    def _answer_later(self, stream: _Stream, request_id: str, coro: Awaitable[None]) -> None:
        key = (stream.session_id, request_id)

        async def run() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                pass
            except SessionEnded:
                pass  # the stream went away; the request dies with it
            except Exception:  # noqa: BLE001 -- a bug here must be visible
                log.exception("minimal_sdk: answering request %s failed", request_id)
            finally:
                if self._pending.get(key) is task:
                    del self._pending[key]

        task = asyncio.create_task(run())
        self._pending[key] = task

    async def _answer_permission(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        request = _convert.permission_request(ev)
        response = pb.PermissionResponse(request_id=request.request_id,
                                         decision=pb.PERMISSION_DECISION_DENY)
        callback = self.options.can_use_tool
        if callback is not None:
            try:
                result = await _invoke(callback, request)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 -- the callback is user code
                log.exception("minimal_sdk: can_use_tool raised")
                result = t.PermissionDeny(message=f"permission callback failed: {error}")
            try:
                if result is True or isinstance(result, t.PermissionAllow):
                    response.decision = pb.PERMISSION_DECISION_ALLOW
                    if isinstance(result, t.PermissionAllow):
                        offered = {g.key for g in request.grants}
                        response.granted_keys.extend(
                            k for k in (result.granted_keys or []) if k in offered)
                elif isinstance(result, t.PermissionDeny):
                    response.deny_message = str(result.message or "")
                    response.stop_turn = bool(result.stop_turn)
            except Exception:  # noqa: BLE001 -- a malformed result denies
                log.exception("minimal_sdk: can_use_tool returned an unusable result")
                response = pb.PermissionResponse(request_id=request.request_id,
                                                 decision=pb.PERMISSION_DECISION_DENY)
        await stream.write(pb.ClientEvent(permission_response=response))

    async def _answer_confirmation(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        request = _convert.confirmation_request(ev)
        chosen = ""
        if self.options.on_confirmation is not None:
            try:
                answer = await _invoke(self.options.on_confirmation, request)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("minimal_sdk: on_confirmation raised")
                answer = None
            if isinstance(answer, str) and answer in request.options:
                chosen = answer
        await stream.write(pb.ClientEvent(confirmation_response=pb.ConfirmationResponse(
            request_id=request.request_id, chosen_option=chosen)))

    async def _answer_prompt(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        request = _convert.plugin_prompt(ev)
        response = pb.PluginPromptResponse(request_id=request.request_id,
                                           outcome=pb.PROMPT_OUTCOME_UNAVAILABLE)
        if self.options.on_prompt is not None:
            try:
                answer = await _invoke(self.options.on_prompt, request)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("minimal_sdk: on_prompt raised")
                answer = None
            if isinstance(answer, t.PromptAnswer):
                try:
                    response.answer_json = json.dumps(answer.answer)
                    response.outcome = pb.PROMPT_OUTCOME_ANSWERED
                except (TypeError, ValueError):
                    log.exception("minimal_sdk: on_prompt's answer is not JSON")
            elif answer is t.PromptDismissed or isinstance(answer, t.PromptDismissed):
                response.outcome = pb.PROMPT_OUTCOME_DISMISSED
        await stream.write(pb.ClientEvent(plugin_prompt_response=response))
