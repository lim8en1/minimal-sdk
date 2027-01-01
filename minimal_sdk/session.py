"""A live session: one bidirectional OpenSession stream, plus one per owned launched run.

Protocol obligations this class carries for the caller (minimal 1.2; see the
comments in session_service.proto):

* The first ClientEvent names the stream: `attach{}` (a driver) at open.
* Several clients may drive one session. Each query()/command() is a
  submission with a unique request id; only its own events -- its turn, the
  wake turns its detached work causes, its results -- end its response, and
  only its own (or, on a session of this client's, ambient) prompts are
  answered here. Another client's turns are seen but never acted on.
* An owned launched run (a subagent of a turn of ours) is attached at once
  on its own stream; one that is not owned has a client of its own.
* Permission / confirmation / plugin-prompt requests park the server until
  answered: each is answered once -- by the callback, or a safe default
  (deny / the request's safe_option / unavailable) -- and abandoned if
  another client answers first (`prompt_resolved`).
* On SessionEnded the stream is half-closed (an open stream holds the server
  up). Closing never drops the read side: half-close, then drain to EOF.
"""

from __future__ import annotations

import asyncio
import collections
import inspect
import json
import logging
import shlex
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import grpc

from . import _convert
from . import types as t
from ._proto.minimal.v1 import session_service_pb2 as pb
from ._scope import OwnTurnScope, Role, Submission
from .errors import EventsLost, ReadOnly, SessionEnded, TurnRefused, TurnWithdrawn

if TYPE_CHECKING:
    from .client import MinimalClient

log = logging.getLogger("minimal_sdk")

DRAIN_TIMEOUT = 5.0
# How long watch() waits for the server to confirm the observer (its
# late_attach notice) before returning anyway.
WATCH_SYNC_TIMEOUT = 5.0
# After a gap, a switch the snapshot no longer lists was answered inside it:
# its CommandResult is lost. Only switches sent at least SWITCH_SENT_GRACE
# before the notice count (one still in flight may simply not be accepted
# yet), and their result may still be queued right behind the notice, so
# they fail only if none arrives within SWITCH_RESULT_GRACE.
SWITCH_SENT_GRACE = 1.0
SWITCH_RESULT_GRACE = 2.0
MAX_SETTLED_SUBMISSIONS = 32
_END = object()

RUN_MODES = {
    t.PermissionMode.ALLOW_ONLY: pb.PERMISSION_RUN_MODE_ALLOW_ONLY,
    t.PermissionMode.NORMAL: pb.PERMISSION_RUN_MODE_NORMAL,
    t.PermissionMode.BYPASS: pb.PERMISSION_RUN_MODE_BYPASS,
}


def run_mode_for(options: t.Options) -> Any:
    mode = options.permission_mode
    if mode is None:
        mode = t.PermissionMode.NORMAL if options.can_use_tool else t.PermissionMode.ALLOW_ONLY
    return RUN_MODES[t.PermissionMode(mode)]


@dataclass
class RunOutcome:
    """The stored record of a session's last turn (survives a purge)."""

    stop_reason: str = ""
    failure: str = ""
    result: Any = None  # parsed result_json; GetSession only
    turn_count: int = 0


@dataclass
class SessionInfo:
    """A stored session (SessionSummary). live_state: "not_live", "idle",
    "running", "waiting" (a prompt, see pending_prompt_kind) or "ended"
    (an owned run whose task finished); "unspecified" from older servers."""

    session_id: str
    name: str = ""
    agent_preset: str = ""
    project_root: str = ""
    model: str = ""
    message_count: int = 0
    created_at_unix_ms: int = 0
    updated_at_unix_ms: int = 0
    forked_from_session_id: str = ""
    is_live: bool = False
    # the unit: launched runs and their roots
    launched_by_session_id: str = ""
    root_session_id: str = ""
    depth: int = 0
    origin: str = ""  # interactive | headless | fork | subagent
    child_count: int = 0
    launched_count: int = 0
    # GetSession only (0 elsewhere): every session a delete takes with this
    # one, recursively, and of those the runs keep_launched keeps.
    subtree_count: int = 0
    subtree_launched_count: int = 0
    # what it is doing / how it ended
    live_state: str = "unspecified"
    pending_prompt_kind: str = ""
    outcome: RunOutcome | None = None
    # retention
    retention_class: str = ""
    retention_source: str = ""
    expires_at_unix_ms: int = 0
    retention_unknown: bool = False
    pruned_at_unix_ms: int = 0
    # run group
    group_id: str = ""
    group_name: str = ""
    group_title: str = ""
    group_project_root: str = ""

    @classmethod
    def from_proto(cls, s: pb.SessionSummary) -> SessionInfo:
        outcome = None
        if s.HasField("outcome"):
            o = s.outcome
            outcome = RunOutcome(
                o.stop_reason,
                o.failure,
                _convert.parse_json(o.result_json) if o.result_json else None,
                o.turn_count,
            )
        return cls(
            s.session_id,
            s.name,
            s.agent_preset,
            s.project_root,
            s.model,
            s.message_count,
            s.created_at_unix_ms,
            s.updated_at_unix_ms,
            s.forked_from_session_id,
            s.is_live,
            s.launched_by_session_id,
            s.root_session_id,
            s.depth,
            s.origin,
            s.child_count,
            s.launched_count,
            s.subtree_count,
            s.subtree_launched_count,
            _convert.enum_name(pb.SessionLiveState, s.live_state, "SESSION_LIVE_STATE_"),
            s.pending_prompt_kind,
            outcome,
            s.retention_class,
            s.retention_source,
            s.expires_at_unix_ms,
            s.retention_unknown,
            s.pruned_at_unix_ms,
            s.group_id,
            s.group_name,
            s.group_title,
            s.group_project_root,
        )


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
        self._writer_gone = False  # the writer exited: nothing more can be sent
        self.detached = False  # a child that started detached work: follow it to its settle
        self.errors: list[str] = []  # a child's ErrorEvents, for its turn's ResultMessage
        self.writer: asyncio.Task[None] | None = None
        self.reader: asyncio.Task[None] | None = None

    async def open(self, mode: Any = pb.Attach.DRIVER) -> None:
        self._call = self.session._client._stub.OpenSession()
        self.writer = asyncio.create_task(
            self._write_loop(), name=f"minimal-write-{self.session_id}"
        )
        try:
            await self.write(pb.ClientEvent(attach=pb.Attach(mode=mode)))
        except BaseException:
            self._call.cancel()
            self.writer.cancel()
            raise
        self.reader = asyncio.create_task(self._read_loop(), name=f"minimal-read-{self.session_id}")

    async def write(self, event: pb.ClientEvent) -> None:
        """Send one event; SessionEnded if the stream is closed or finished."""
        if self._half_closed or self._writer_gone or self._call is None or self._call.done():
            raise SessionEnded(f"the stream for session {self.session_id} is closed")
        event.session_id = self.session_id
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        # Retrieved even when the caller stopped waiting, so no "never retrieved" noise.
        future.add_done_callback(lambda f: f.cancelled() or f.exception())
        self._outbox.put_nowait((event, future))
        await asyncio.shield(future)

    async def _write_loop(self) -> None:
        current: asyncio.Future[None] | None = None
        try:
            while True:
                item = await self._outbox.get()
                if item is None:
                    try:
                        await self._call.done_writing()
                    except (grpc.aio.AioRpcError, asyncio.InvalidStateError, RuntimeError):
                        pass
                    return
                event, current = item
                try:
                    await self._call.write(event)
                except (grpc.aio.AioRpcError, asyncio.InvalidStateError, RuntimeError) as error:
                    if not current.done():
                        current.set_exception(
                            SessionEnded(
                                f"the stream for session {self.session_id} is closed ({error})"
                            )
                        )
                    current = None
                    continue
                if not current.done():
                    current.set_result(None)
                current = None
        finally:
            # However the writer ends -- half-closed, cancelled after
            # DRAIN_TIMEOUT, or killed by an error -- no caller may be left
            # waiting on a write that will never happen.
            self._writer_gone = True
            gone = SessionEnded(f"the stream for session {self.session_id} is closed")
            if current is not None and not current.done():
                current.set_exception(gone)
            while not self._outbox.empty():
                queued = self._outbox.get_nowait()
                if queued is not None and not queued[1].done():
                    queued[1].set_exception(gone)

    async def half_close(self) -> None:
        if self._half_closed or self._call is None:
            return
        self._half_closed = True
        self._outbox.put_nowait(None)
        writer = self.writer
        # A writer already gone (cancelled, or killed by an error) has
        # nothing left to flush: awaiting it would re-raise its end here.
        if writer is not None and writer is not asyncio.current_task() and not writer.done():
            try:
                await asyncio.wait_for(asyncio.shield(writer), DRAIN_TIMEOUT)
            except asyncio.TimeoutError:
                writer.cancel()
            except asyncio.CancelledError:
                if not writer.cancelled():
                    raise  # we were cancelled, not the writer

    async def close(self, mode: Any) -> None:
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
                except Exception as error:
                    # One event the SDK could not handle (an enum value newer
                    # than its protos, a broken callback) must not end the stream.
                    log.exception("minimal_sdk: handling an event for %s failed", self.session_id)
                    self.session._enqueue(
                        t.ErrorEvent(
                            self.session_id, f"the SDK failed to handle an event: {error}", "sdk"
                        ),
                        self.session._stream_owners(self),
                    )
        except grpc.aio.AioRpcError as error:
            if error.code() != grpc.StatusCode.CANCELLED:
                self.session._enqueue(
                    t.ErrorEvent(self.session_id, f"stream failed: {error.details()}", "transport"),
                    self.session._stream_owners(self),
                )
        except asyncio.CancelledError:
            raise
        finally:
            self.session._stream_finished(self)


class _Entry:
    """A queued item and the submissions it belongs to (by request id)."""

    __slots__ = ("item", "owners")

    def __init__(self, item: Any, owners: frozenset[str]) -> None:
        self.item = item
        self.owners = owners


class Session:
    """A live session. Create one with MinimalClient.create_session / resume / fork.

    Send turns with `query()`, read with `receive_response()` (that turn's
    output, through its ResultMessage -- or, when it started detached work,
    its SessionIdle) or `receive_messages()` (everything the stream carries,
    other clients' turns included, until the session ends). Use as an async
    context manager to terminate the session on exit; `close(mode="detach")`
    leaves it running server-side.
    """

    def __init__(
        self,
        client: MinimalClient,
        info: SessionInfo,
        options: t.Options,
        role: Role = Role.OWNER,
        *,
        observer: bool = False,
    ) -> None:
        self._client = client
        # An observer (MinimalClient.watch) reads everything and writes
        # nothing: it answers no prompt and follows no launched run.
        self._observer = observer
        self._result_waiters: dict[str, asyncio.Future[t.CommandResult]] = {}
        self.info = info
        self.options = options
        self.role = role
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._held: collections.deque[Any] = collections.deque()  # read before _queue
        self._main = _Stream(self, info.session_id, child=False)
        self._children: dict[str, _Stream] = {}
        # Owned runs attached now (or being attached). A finished one leaves
        # the set: a continue re-announces the same run, to be followed again.
        self._attached: set[str] = set()
        # Every launched run ever bound for SDK tool calls: released on close.
        self._bound_children: set[str] = set()
        # Launch generations (a server that sends them; 0 = one that does
        # not): per session, the newest launch heard of and the newest end --
        # (generation, the session's own end) -- so a launch heard again on
        # another stream, or the start of one already heard to end, is old
        # news, and a continue (a newer launch) is followed afresh.
        self._launch_gens: dict[str, int] = {}
        self._launch_ends: dict[str, tuple[int, bool]] = {}
        # A newer launch of a run whose previous launch's stream is still
        # closing: attached again once that stream is done.
        self._reattach: set[str] = set()
        # This client's commands still running: a confirmation naming one
        # (ConfirmationRequest.command_request_id) is ours, whatever the scope.
        self._live_commands: set[str] = set()
        # Set at the main stream's first server event (or its end): watch()
        # returns once the server has the observer.
        self._first_event = asyncio.Event()
        self._switch_sent: dict[str, float] = {}  # request id -> loop time it was sent
        # Keyed by (session id, request id): the server numbers prompts PER
        # SESSION ("perm-1"), so a parent and its subagent can reuse an id.
        self._pending: dict[tuple[str, str], asyncio.Task[None]] = {}
        # ErrorEvents per owner (a submission's request id; "" = ambient), so
        # a ResultMessage carries its own turn's errors and no one else's.
        self._turn_errors: dict[str, list[str]] = {}
        # This client's submissions, oldest first, until their response is read.
        self._subs: collections.OrderedDict[str, Submission] = collections.OrderedDict()
        # What happens outside any submission: on a session of ours, events
        # while no other client's turn runs are ours (prompts answered, runs
        # attached). A scope with no request id of its own, its turns done.
        self._ambient = OwnTurnScope("", role)
        self._ambient.own_done = role is Role.OWNER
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
        await self._main.open(pb.Attach.OBSERVER if self._observer else pb.Attach.DRIVER)

    @property
    def observing(self) -> bool:
        """A watched session: read-only until promote()."""
        return self._observer

    async def _write(self, event: pb.ClientEvent) -> None:
        if self._observer:
            raise ReadOnly("this session is watched (read-only): promote() it to drive")
        await self._main.write(event)

    async def promote(self) -> Session:
        """Take a watched session over: attach as a driver on the same stream.

        From here it is a normal session of a client that joined it (another
        client may still be driving it too).
        """
        if self._observer:
            await self._main.write(pb.ClientEvent(attach=pb.Attach(mode=pb.Attach.DRIVER)))
            self._observer = False
            self.role = Role.GUEST
            # A driver's SDK tool calls route here, as for any attached session
            # (a watcher never binds: watching must not take calls away).
            await self._client._session_attached(self.session_id)
        return self

    async def set_model(self, model: str) -> t.CommandResult:
        """Switch the session's model ("<provider>/<model>"; "" = the server
        default). Lands at a turn boundary; raises RpcFailed if refused."""
        return await self._switch(pb.ClientEvent(set_model=pb.SetModel(model=model)), "set_model")

    async def set_agent(self, agent: Any) -> t.CommandResult:
        """Switch the session's preset (a name or an AgentDefinition), keeping
        its model. Lands at a turn boundary; raises RpcFailed if refused."""
        name = self._client._agent_name(agent)
        if not name:
            raise ValueError("set_agent needs a preset")
        return await self._switch(
            pb.ClientEvent(set_agent_preset=pb.SetAgentPreset(name=name)), "set_agent_preset"
        )

    async def _switch(self, event: pb.ClientEvent, field_name: str) -> t.CommandResult:
        from ._scope import unique_request_id
        from .errors import RpcFailed

        request_id = unique_request_id("switch")
        getattr(event, field_name).request_id = request_id
        waiter: asyncio.Future[t.CommandResult] = asyncio.get_running_loop().create_future()
        self._result_waiters[request_id] = waiter
        try:
            await self._write(event)
            self._switch_sent[request_id] = asyncio.get_running_loop().time()
            result = await waiter
        finally:
            self._result_waiters.pop(request_id, None)
            self._switch_sent.pop(request_id, None)
        if result.status != "ok":
            raise RpcFailed(result.message or f"{field_name} was refused")
        return result

    # --- sending ------------------------------------------------------------

    async def query(self, prompt: str, *, model: str | None = None, agent: Any = None) -> str:
        """Submit a user turn of this client's own; returns its request id.

        Read its output with receive_response(). The turn is never steered
        into another client's running turn (own_turn), so it gets a turn --
        and a result -- of its own.
        """
        sub = self._submit("turn")
        turn = pb.UserChatTurn(text=prompt, request_id=sub.request_id, own_turn=True)
        if model is not None:
            turn.model = model
        if agent is not None:
            turn.agent_preset = self._client._agent_name(agent)
        await self._send_submission(sub, pb.ClientEvent(chat_turn=turn))
        return sub.request_id

    async def command(self, name: str, *args: str, raw: str | None = None) -> str:
        """Run a /-command (name without the '/'). Returns its request id.

        receive_response() then ends at its CommandResult -- or, for a
        command that submits a turn, at that turn's end.
        """
        sub = self._submit("command")
        self._live_commands.add(sub.request_id)
        cmd_args = pb.CommandArgs(
            positional=list(args), raw=raw if raw is not None else shlex.join(args)
        )
        await self._send_submission(
            sub,
            pb.ClientEvent(
                command=pb.CommandInvocation(
                    request_id=sub.request_id, name=name.lstrip("/"), args=cmd_args
                )
            ),
        )
        return sub.request_id

    def _submit(self, kind: str) -> Submission:
        self._prune_submissions()
        # A command is scoped as the session's owner whatever this client's
        # role, as the reference client's RunCommand: the prompts it raises
        # outside any turn are its own, and a guest's command must get them
        # answered. Another client's running turn still marks its events
        # foreign (the scope's other-turn state), so those never are.
        sub = Submission.new(kind, self.role if kind == "turn" else Role.OWNER)
        self._subs[sub.request_id] = sub
        return sub

    def _drop_sub(self, request_id: str) -> None:
        self._subs.pop(request_id, None)
        self._turn_errors.pop(request_id, None)

    async def _send_submission(self, sub: Submission, event: pb.ClientEvent) -> None:
        try:
            await self._write(event)
        except BaseException:
            self._drop_sub(sub.request_id)
            raise

    def _prune_submissions(self) -> None:
        settled = [rid for rid, sub in self._subs.items() if sub.done]
        excess = len(settled) - MAX_SETTLED_SUBMISSIONS
        for rid in settled[: max(excess, 0)]:
            self._drop_sub(rid)

    async def interrupt(self, *, include_queued: bool = False) -> None:
        """Cancel this client's current turn, wherever it is.

        Running: cancelled (by its turn id, so another client's turn is never
        hit). Still queued: withdrawn. Not yet acknowledged: cancelled as soon
        as the server names it. include_queued also drops the turns this
        stream queued behind it -- never another client's.
        """
        live = [s for s in self._subs.values() if not s.done]
        if not live:
            return
        sub = live[0]
        sub.cancel_wanted = True
        sub.cancel_include_queued = sub.cancel_include_queued or include_queued
        if include_queued:
            # The server's include_queued flush applies only when the named
            # turn RUNS; a queued one is withdrawn alone. So this client's
            # own later turns not started yet are withdrawn one by one (each
            # as soon as the server names it).
            for later in live[1:]:
                if later.kind == "turn" and not later.scope.started:
                    later.cancel_wanted = True
        for wanted in live:
            if wanted.cancel_wanted:
                await self._send_pending_cancel(wanted)

    async def _send_pending_cancel(self, sub: Submission) -> None:
        if not sub.cancel_wanted or sub.done:
            return
        scope = sub.scope
        if scope.in_turn:
            # Running: cancelled by its id -- done with the cancel.
            sub.cancel_wanted = False
            await self._write(
                pb.ClientEvent(
                    cancel=pb.CancelTurn(
                        include_queued=sub.cancel_include_queued, turn_id=scope.running_turn_id
                    )
                )
            )
        elif scope.turn_id is not None and not scope.started and not sub.cancel_queued_sent:
            # Queued: withdrawn -- unless the worker already popped it (the
            # server answers removed=false), so the cancel stays wanted and
            # follows the turn into its run.
            sub.cancel_queued_sent = True
            await self._write(
                pb.ClientEvent(cancel_queued_turn=pb.CancelQueuedTurn(turn_id=scope.turn_id))
            )
        # Otherwise not named yet: retried as the scope moves.

    async def cancel_queued(self, turn_id: int) -> None:
        await self._write(pb.ClientEvent(cancel_queued_turn=pb.CancelQueuedTurn(turn_id=turn_id)))

    async def set_paused(self, paused: bool) -> None:
        await self._write(pb.ClientEvent(set_paused=pb.SetPausedEvent(paused=paused)))

    async def set_permission_mode(
        self, mode: t.PermissionMode | Literal["allow-only", "allow_only", "normal", "bypass"]
    ) -> None:
        await self._write(
            pb.ClientEvent(
                set_run_mode=pb.SetRunModeEvent(run_mode=RUN_MODES[t.PermissionMode(mode)])
            )
        )

    async def background_tools(self) -> None:
        """Move every backgroundable running tool call to the background."""
        await self._write(pb.ClientEvent(background_tools=pb.BackgroundToolCalls()))

    async def rewind(self, target_seq: int) -> None:
        """Discard the active transcript from the user message at target_seq on."""
        await self._write(pb.ClientEvent(rewind=pb.RewindRequest(target_seq=target_seq)))

    async def rewind_step(self) -> None:
        await self._write(pb.ClientEvent(rewind=pb.RewindRequest(step=True)))

    async def redo(self) -> None:
        await self._write(pb.ClientEvent(rewind=pb.RewindRequest(redo=True)))

    # --- reading ------------------------------------------------------------

    async def _next(self) -> Any:
        if self._held:
            return self._held.popleft()
        return await self._queue.get()

    async def receive_messages(self) -> AsyncIterator[t.Message]:
        """Every item the streams carry, until the session ends or is closed."""
        while True:
            entry = await self._next()
            if entry is _END:
                self._held.appendleft(_END)  # later readers end too
                return
            yield entry.item

    async def receive_response(self) -> AsyncIterator[t.Message]:
        """This client's oldest unread submission's items, through its end.

        Ends after its ResultMessage -- unless its turn started detached work
        (a background task, an owned launched run), in which case it reads on
        through the wake turns that work causes until SessionIdle, like
        `minimal run`; the launched runs' own output is delivered first. Also
        ends at a command's CommandResult (when it submitted no turn) and at
        the session's end. Another client's turns are skipped.

        Raises TurnRefused (the server refused the submission), TurnWithdrawn
        (another client withdrew it before it ran) or EventsLost (a gap in
        the stream swallowed part of it).
        """
        sub = next(iter(self._subs.values()), None)
        if sub is None:
            async for item in self._receive_unscoped():
                yield item
            return
        deferred: list[Any] = []
        try:
            while True:
                # Over with nothing of it left to read (another reader --
                # receive_messages() -- took its last entries): end, don't
                # wait for an entry that will never come.
                if self._sub_finished(sub, None):
                    return
                entry = await self._next()
                if entry is _END:
                    self._held.appendleft(_END)
                    return
                if sub.request_id not in entry.owners:
                    if any(rid in self._subs for rid in entry.owners):
                        deferred.append(entry)  # a later submission's: kept for it
                    continue
                rest = self._rest(entry, sub)
                if rest is not None:
                    deferred.append(rest)  # shared (one SessionIdle ends two): theirs too
                item = entry.item
                if isinstance(item, t.SessionIdle) and item.session_id == self.session_id:
                    async for child_item in self._settle_children(sub):
                        yield child_item
                yield item
                if self._sub_finished(sub, entry):
                    return
        finally:
            for entry in reversed(deferred):
                self._held.appendleft(entry)
            if sub.done or self._ended:
                self._drop_sub(sub.request_id)

    def _rest(self, entry: _Entry, sub: Submission) -> _Entry | None:
        """What of a shared entry is left for this client's other submissions."""
        others = frozenset(
            rid for rid in entry.owners if rid != sub.request_id and rid in self._subs
        )
        return _Entry(entry.item, others) if others else None

    def _sub_finished(self, sub: Submission, entry: _Entry | None) -> bool:
        if not sub.done:
            return False
        # Done: but its last entries may still be queued behind this one.
        if any(sub.request_id in e.owners for e in self._held if e is not _END):
            return False
        if any(
            sub.request_id in e.owners
            for e in self._queue._queue  # type: ignore[attr-defined]
            if e is not _END
        ):
            return False
        scope = sub.scope
        if scope.refused:
            raise TurnRefused(self._refusal_message(entry))
        if scope.withdrawn:
            raise TurnWithdrawn("the turn was withdrawn by another client before it ran")
        if scope.ended_in_gap:
            raise EventsLost(
                "events were lost before the turn's end was seen; "
                "the transcript (messages()) is authoritative"
            )
        return True

    @staticmethod
    def _refusal_message(entry: _Entry | None) -> str:
        item = entry.item if entry is not None else None
        return item.message if isinstance(item, t.ErrorEvent) else "the server refused the turn"

    async def _receive_unscoped(self) -> AsyncIterator[t.Message]:
        """No submission of ours outstanding: read to the session's next turn end."""
        while True:
            entry = await self._next()
            if entry is _END:
                self._held.appendleft(_END)
                return
            yield entry.item
            if (
                isinstance(entry.item, (t.ResultMessage, t.SessionIdle, t.SessionEndedEvent))
                and entry.item.session_id == self.session_id
            ):
                return

    async def _settle_children(self, sub: Submission) -> AsyncIterator[t.Message]:
        """Wait for this submission's launched runs' streams to finish, then
        yield their queued output; everything else stays queued, in order."""
        readers = [
            c.reader
            for sid, c in self._children.items()
            if c.reader is not None and sub.owns_run(sid)
        ]
        if readers:
            await asyncio.wait(readers, timeout=DRAIN_TIMEOUT)
        # Sorted with no yield in between, and everything kept goes back
        # first: a reader that stops while the children's output is being
        # yielded loses none of the other submissions' entries.
        mine: list[Any] = []
        keep: list[Any] = []
        while not self._queue.empty():
            entry = self._queue.get_nowait()
            if (
                entry is not _END
                and sub.request_id in entry.owners
                and entry.item.session_id != self.session_id
            ):
                mine.append(entry.item)
                rest = self._rest(entry, sub)
                if rest is not None:
                    keep.append(rest)
            else:
                keep.append(entry)
        self._held.extend(keep)
        for item in mine:
            yield item

    async def set_retention(self, retention_class: str) -> SessionInfo:
        """Change this session's retention class ("" = back to its default)."""
        self.info = await self._client.set_retention(self.session_id, retention_class)
        return self.info

    async def messages(
        self, *, limit: int = 0, before_seq: int | None = None, after_seq: int | None = None
    ) -> t.MessagePage:
        """One page of the stored transcript (see MinimalClient.get_messages)."""
        return await self._client.get_messages(
            self.session_id, limit=limit, before_seq=before_seq, after_seq=after_seq
        )

    # --- closing ------------------------------------------------------------

    async def close(self, mode: Literal["terminate", "detach"] | None = None) -> None:
        """End this client's streams. "terminate" stops the session; "detach" leaves it
        running. The default depends on whose session it is: one this client
        created or resumed terminates, one it joined (attach(), a live
        resume(), a promoted watch()) detaches -- someone else may be driving
        it. A watched session always detaches: an observer stops nothing."""
        if self._closed:
            return
        self._closed = True
        if mode is None:
            mode = "terminate" if self.role is Role.OWNER else "detach"
        if self._observer:
            mode = "detach"
        self._fail_waiters("the session was closed")
        end_mode = pb.EndSession.TERMINATE if mode == "terminate" else pb.EndSession.DETACH
        try:
            # EndSession first: abandoning a pending answer must never be what
            # decides how the stream ends.
            await self._main.close(None if self._ended else end_mode)
        finally:
            for task in list(self._pending.values()):
                task.cancel()
            await asyncio.gather(
                *(c.close(None) for c in list(self._children.values())), return_exceptions=True
            )
            self._client._forget(self)
            # Every launched run ever bound here, finished ones included.
            await self._client._session_released([self.session_id, *sorted(self._bound_children)])

    async def __aenter__(self) -> Session:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()  # terminates a session of ours, detaches a joined one

    # --- internals ----------------------------------------------------------

    def _enqueue(self, item: Any, owners: frozenset[str] = frozenset()) -> None:
        self._queue.put_nowait(_Entry(item, owners))

    def _stream_owners(self, stream: _Stream) -> frozenset[str]:
        """Whose responses a stream's own failure belongs in: a launched
        run's, the submissions that own it (the main stream's end is _END's)."""
        if not stream.child:
            return frozenset()
        return frozenset(rid for rid, sub in self._subs.items() if sub.owns_run(stream.session_id))

    def _apply_snapshot(self, stream: _Stream, resync: pb.ResyncRequiredEvent) -> None:
        """What a resync's snapshot says the gap settled, for this stream."""
        if not resync.HasField("snapshot"):
            return
        snapshot = resync.snapshot
        # A held prompt the snapshot does not list was answered or withdrawn
        # inside the gap: its callback stops, and no stale answer goes out.
        open_prompts = set(snapshot.open_prompts)
        for key in [
            k for k in self._pending if k[0] == stream.session_id and k[1] not in open_prompts
        ]:
            self._pending.pop(key).cancel()
        if stream.child:
            return
        # A switch no longer listed was answered inside the gap: its result
        # is lost -- unless it is still queued right behind the notice, or
        # the switch was sent too recently for the server to have listed it.
        in_flight = set(snapshot.commands_in_flight)
        loop = asyncio.get_running_loop()
        now = loop.time()
        for request_id, waiter in self._result_waiters.items():
            sent = self._switch_sent.get(request_id)
            if (
                waiter.done()
                or request_id in in_flight
                or sent is None
                or now - sent < SWITCH_SENT_GRACE
            ):
                continue
            loop.call_later(SWITCH_RESULT_GRACE, self._lose_switch, waiter)

    @staticmethod
    def _lose_switch(waiter: asyncio.Future[t.CommandResult]) -> None:
        if not waiter.done():
            waiter.set_exception(
                EventsLost(
                    "the switch's result was lost in a gap in the stream; "
                    "get_session() tells whether it applied"
                )
            )

    def _stream_finished(self, stream: _Stream) -> None:
        # Its prompts can no longer be answered: an answer in flight (a
        # callback waiting on a human) is abandoned, not left to run on.
        for key in [k for k in self._pending if k[0] == stream.session_id]:
            task = self._pending.pop(key)
            task.cancel()
        if stream.child:
            if self._children.get(stream.session_id) is stream:
                self._children.pop(stream.session_id, None)
                # Followed to its end: a continue re-announces it (a new
                # launch of the same session), and is attached afresh.
                self._attached.discard(stream.session_id)
                if stream.session_id in self._reattach:
                    # A newer launch was heard while this stream was closing.
                    self._reattach.discard(stream.session_id)
                    self._spawn(self._attach_child(stream.session_id))
            return
        self._first_event.set()  # watch() stops waiting: there will be none
        self._ended = True
        # A switch waiting for its CommandResult gets none now -- clean EOF,
        # transport failure or close, with or without a SessionEnded first.
        self._fail_waiters("the session's stream ended")
        self._queue.put_nowait(_END)

    def _fail_waiters(self, why: str) -> None:
        for waiter in self._result_waiters.values():
            if not waiter.done():
                waiter.set_exception(SessionEnded(why))

    def _spawn(self, coro: Awaitable[None]) -> None:
        task = asyncio.ensure_future(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _handle(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        kind = ev.WhichOneof("payload")
        if stream.child:
            await self._handle_child(stream, ev, kind)
            return

        self._first_event.set()
        # Every submission (and the ambient scope) folds every event, in order.
        owners = frozenset(sub.request_id for sub in list(self._subs.values()) if sub.observe(ev))
        ambient = self._ambient.observe(ev)
        if kind == "resync_required":
            self._ambient.repair_ambient(ev.resync_required)
            self._apply_snapshot(stream, ev.resync_required)
        ours = bool(owners) or ambient

        if kind in ("permission_request", "confirmation_request", "plugin_prompt"):
            mine = self._confirmation_owner(ev) if kind == "confirmation_request" else None
            if (ours if mine is None else mine) and not self._observer:
                self._answer(stream, ev, kind)
            return
        if kind == "session_launch_ended":
            self._note_launch_end(ev.session_launch_ended)
        if kind == "command_result":
            self._live_commands.discard(ev.command_result.request_id)
            waiter = self._result_waiters.get(ev.command_result.request_id)
            if waiter is not None and not waiter.done():
                waiter.set_result(_convert.command_result(ev.session_id, ev.command_result))
        if kind == "prompt_resolved":
            task = self._pending.pop((stream.session_id, ev.prompt_resolved.request_id), None)
            if task is not None:
                task.cancel()  # another client answered first
            return

        try:
            items = _convert.server_event(
                ev, stream.assembler, partial=self.options.include_partial_messages
            )
            # Per owner: a ResultMessage takes its own turn's errors only.
            # A refusal (ErrorEvent naming a request) has no turn, so never
            # a result to land on: it is the refused submission's to raise.
            # Ambient errors count only inside an ambient turn (a wake of
            # ours): one outside any turn has no result to belong to.
            ambient_key = frozenset({""}) if ambient else frozenset()
            error_keys = owners or (ambient_key if self._ambient.in_turn else frozenset())
            for item in items:
                if isinstance(item, t.ErrorEvent) and not item.request_id:
                    for key in error_keys:
                        self._turn_errors.setdefault(key, []).append(item.message)
                if isinstance(item, t.ResultMessage):
                    errors: list[str] = []
                    for key in sorted(owners or ambient_key):
                        for message in self._turn_errors.pop(key, []):
                            if message not in errors:
                                errors.append(message)
                    item.errors = errors
                self._enqueue(item, owners)
        finally:
            # After the launch is queued (its output must not precede it), and
            # always: an owned run of ours is ours to follow.
            if (
                kind == "session_launched"
                and ev.session_launched.owned
                and ours
                and not self._observer
            ):
                await self._follow_launch(ev.session_launched)

        if kind == "session_ended":
            # A client obligation: an open stream counts as attached and
            # holds the server up. Half-close; the reader drains to EOF.
            self._spawn(self._main.half_close())
            self._fail_waiters("the session ended")
        for sub in list(self._subs.values()):
            if sub.cancel_wanted:
                await self._send_pending_cancel(sub)

    async def _handle_child(self, stream: _Stream, ev: pb.ServerEvent, kind: str | None) -> None:
        if kind in ("permission_request", "confirmation_request", "plugin_prompt"):
            # An owned run of ours: its prompts are ours -- except a question
            # another client's command asks there.
            mine = self._confirmation_owner(ev) if kind == "confirmation_request" else None
            if mine is not False:
                self._answer(stream, ev, kind)
            return
        if kind == "session_launch_ended":
            self._note_launch_end(ev.session_launch_ended)
        if kind == "prompt_resolved":
            task = self._pending.pop((stream.session_id, ev.prompt_resolved.request_id), None)
            if task is not None:
                task.cancel()
            return
        if kind == "resync_required":
            self._apply_snapshot(stream, ev.resync_required)
        # A launch inside the unit is announced on the root's stream too,
        # which queues and attaches it once; only one outside any unit is
        # the child's alone.
        unit_launch = (kind == "session_launched" and ev.session_launched.root_session_id) or (
            kind == "session_launch_ended" and ev.session_launch_ended.root_session_id
        )
        if kind == "background_task" or (kind == "session_launched" and ev.session_launched.owned):
            stream.detached = True
        if not unit_launch and self.options.include_subagent_messages:
            owners = frozenset(
                rid for rid, sub in self._subs.items() if sub.owns_run(stream.session_id)
            )
            for item in _convert.server_event(
                ev, stream.assembler, partial=self.options.include_partial_messages
            ):
                if isinstance(item, t.ErrorEvent) and not item.request_id:
                    stream.errors.append(item.message)
                if isinstance(item, t.ResultMessage):
                    item.errors, stream.errors = stream.errors, []
                self._enqueue(item, owners)
        if kind == "session_launched" and ev.session_launched.owned and not unit_launch:
            await self._follow_launch(ev.session_launched)
        # Followed through its turn (and, if it started detached work, until
        # it settles), then detached: the server keeps it, and its result
        # reaches its launcher.
        if kind in ("session_ended", "session_idle") or (
            kind == "turn_completed" and not stream.detached
        ):
            self._spawn(stream.close(None))

    def _confirmation_owner(self, ev: pb.ServerEvent) -> bool | None:
        """Whose a confirmation is, when the server says (command_request_id):
        True for a command of ours still running, False for anyone else's;
        None when it names no command (or the server predates the field) --
        then the turn scope decides, as before."""
        command = ev.confirmation_request.command_request_id
        if not command:
            return None
        return command in self._live_commands

    def _note_launch_end(self, ended: Any) -> None:
        if not ended.generation:
            return
        previous = self._launch_ends.get(ended.session_id)
        # For one generation, the session's end supersedes its task's.
        if (
            previous is None
            or ended.generation > previous[0]
            or (ended.generation == previous[0] and ended.session_ended)
        ):
            self._launch_ends[ended.session_id] = (ended.generation, ended.session_ended)
        if ended.generation >= self._launch_gens.get(ended.session_id, 0):
            self._reattach.discard(ended.session_id)  # over before it was followed

    async def _follow_launch(self, launched: Any) -> None:
        """Attach to an owned run this client follows -- once per launch.

        With generations (a server that sends them), a launch no newer than
        the newest heard of, or one whose end was already heard (its start
        came late, on another stream), is old news. A newer one is a
        continue: followed afresh -- at once, or once the previous launch's
        stream is done closing. Without them (generation 0) a run is
        followed while attached and again once its stream has finished.
        """
        child_id, generation = launched.session_id, launched.generation
        if generation:
            if generation <= self._launch_gens.get(child_id, 0):
                return
            self._launch_gens[child_id] = generation
            ended = self._launch_ends.get(child_id)
            if ended is not None and generation <= ended[0]:
                return
            stream = self._children.get(child_id)
            if stream is not None and stream._half_closed:
                self._reattach.add(child_id)
                return
        await self._attach_child(child_id)

    async def _attach_child(self, child_id: str) -> None:
        if child_id in self._attached or self._closed:
            return
        self._attached.add(child_id)
        # Reported to whichever of this client's submissions launched it.
        owners = frozenset(rid for rid, sub in self._subs.items() if sub.owns_run(child_id))
        child = _Stream(self, child_id, child=True)
        self._children[child_id] = child
        try:
            await child.open()
        except BaseException as error:
            # Any failure -- not only gRPC's -- leaves no half-registered
            # child behind, and a later announcement of it may try again.
            self._children.pop(child_id, None)
            self._attached.discard(child_id)
            if not isinstance(error, Exception):
                raise  # cancelled: cleaned up, nothing to report
            category = (
                "transport" if isinstance(error, (grpc.aio.AioRpcError, SessionEnded)) else "sdk"
            )
            self._enqueue(
                t.ErrorEvent(
                    self.session_id, f"could not attach launched run {child_id}: {error}", category
                ),
                owners,
            )
            return
        try:
            await self._client._session_attached(child_id, parent=self.session_id)
            self._bound_children.add(child_id)
        except Exception as error:  # noqa: BLE001 -- the child runs; only its SDK tools may not
            log.warning(
                "minimal_sdk: routing launched run %s's tool calls failed: %s", child_id, error
            )
            self._enqueue(
                t.ErrorEvent(
                    self.session_id,
                    f"launched run {child_id}'s SDK tool calls could not be routed here: {error}",
                    "sdk",
                ),
                owners,
            )

    def _answer(self, stream: _Stream, ev: pb.ServerEvent, kind: str) -> None:
        request = getattr(ev, kind)
        key = (stream.session_id, request.request_id)
        if key in self._pending:
            return  # replayed after a resync: already being answered
        if kind == "permission_request":
            coro = self._answer_permission(stream, ev)
        elif kind == "confirmation_request":
            coro = self._answer_confirmation(stream, ev)
        else:
            coro = self._answer_prompt(stream, ev)

        async def run() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                pass
            except SessionEnded:
                pass  # the stream went away; the request dies with it
            except Exception:  # a bug here must be visible
                log.exception("minimal_sdk: answering request %s failed", request.request_id)
            finally:
                if self._pending.get(key) is task:
                    del self._pending[key]

        task = asyncio.create_task(run())
        self._pending[key] = task

    async def _answer_permission(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        request = _convert.permission_request(ev)
        response = pb.PermissionResponse(
            request_id=request.request_id, decision=pb.PERMISSION_DECISION_DENY
        )
        callback = self.options.can_use_tool
        if callback is not None:
            try:
                result = await _invoke(callback, request)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # the callback is user code
                log.exception("minimal_sdk: can_use_tool raised")
                result = t.PermissionDeny(message=f"permission callback failed: {error}")
            try:
                if result is True or isinstance(result, t.PermissionAllow):
                    response.decision = pb.PERMISSION_DECISION_ALLOW
                    if isinstance(result, t.PermissionAllow):
                        offered = {g.key for g in request.grants}
                        response.granted_keys.extend(
                            k for k in (result.granted_keys or []) if k in offered
                        )
                elif isinstance(result, t.PermissionDeny):
                    response.deny_message = str(result.message or "")
                    response.stop_turn = bool(result.stop_turn)
            except Exception:  # a malformed result denies
                log.exception("minimal_sdk: can_use_tool returned an unusable result")
                response = pb.PermissionResponse(
                    request_id=request.request_id, decision=pb.PERMISSION_DECISION_DENY
                )
        await stream.write(pb.ClientEvent(permission_response=response))

    async def _answer_confirmation(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        request = _convert.confirmation_request(ev)
        # No answer is an ERROR now ("was not confirmed"): back out with the
        # request's own safe option unless the callback picks a listed one.
        chosen = request.safe_option
        if self.options.on_confirmation is not None:
            try:
                answer = await _invoke(self.options.on_confirmation, request)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("minimal_sdk: on_confirmation raised")
                answer = None
            if isinstance(answer, str) and answer in request.options:
                chosen = answer
        await stream.write(
            pb.ClientEvent(
                confirmation_response=pb.ConfirmationResponse(
                    request_id=request.request_id, chosen_option=chosen
                )
            )
        )

    async def _answer_prompt(self, stream: _Stream, ev: pb.ServerEvent) -> None:
        request = _convert.plugin_prompt(ev)
        response = pb.PluginPromptResponse(
            request_id=request.request_id, outcome=pb.PROMPT_OUTCOME_UNAVAILABLE
        )
        if self.options.on_prompt is not None:
            try:
                answer = await _invoke(self.options.on_prompt, request)
            except asyncio.CancelledError:
                raise
            except Exception:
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
