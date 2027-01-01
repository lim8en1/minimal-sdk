"""Which of a SHARED session's events belong to one submission of this client.

A port of minimal's ``OwnTurnScope`` (src/client/own_turn_scope.{hpp,cpp}: v1.2.0,
plus main's later fix to ``Repair``), kept close to the original so the two
can be compared line for line.

Several clients may drive one session, and a stream carries everything the
session does: other clients' turns, prompts and errors included. A scope picks
out one submission's events -- its turn (matched by the request id echoed on
TurnQueued, never by text), the wake turns its own detached work causes, its
CommandResults, and the session's end -- and says when nothing more of it
will come. ``Submission`` adds the reference client's rule for when a run is
done (minimal v1.2.0 src/client/headless.cpp, RunTurn's on_turn_event).
"""

from __future__ import annotations

import enum
import os
import secrets
from dataclasses import dataclass, field

from ._proto.minimal.v1 import session_service_pb2 as pb

_counter = 0


def unique_request_id(prefix: str) -> str:
    """``prefix-pid-random64-counter``: unique across clients sharing a session
    (a per-client counter alone collides), as the C++ client's UniqueRequestId."""
    global _counter
    _counter += 1
    return f"{prefix}-{os.getpid()}-{secrets.randbits(64):016x}-{_counter}"


class Role(enum.Enum):
    GUEST = "guest"  # attached to a session another client has open
    OWNER = "owner"  # the session is this client's own (created or resumed it)


class OwnTurnScope:
    def __init__(self, request_id: str, role: Role = Role.GUEST) -> None:
        self.request_id = request_id
        self._owner = role is Role.OWNER
        self._results: set[str] = set()
        self.turn_id: int | None = None
        self._submitted = False
        self.started = False
        self.own_done = False
        self.in_turn = False
        self._other_turn = False
        self._wake_turn = False
        self._unclaimed_starts: dict[int, bool] = {}
        self._error_in_turn = False
        self._wake_owed = False
        self._foreign_wake_owed = False
        self._own_tasks: set[str] = set()
        self.own_runs: dict[str, bool] = {}
        self._foreign_tasks: set[str] = set()
        self._foreign_runs: dict[str, bool] = {}
        self._own_waiting: set[str] = set()
        self._foreign_waiting: set[str] = set()
        self.refused = False
        self.withdrawn = False
        self.ended_in_gap = False
        self.session_ended = False

    # -- inputs ---------------------------------------------------------------------

    def expect_result(self, request_id: str) -> None:
        self._results.add(request_id)

    def submitted(self) -> None:
        self._submitted = True

    # -- state ----------------------------------------------------------------------

    @property
    def running_turn_id(self) -> int:
        """The turn a cancel should name while in_turn: ours, or 0 for a wake."""
        return 0 if self.own_done else (self.turn_id or 0)

    @property
    def finished(self) -> bool:
        return self.refused or self.withdrawn or self.ended_in_gap or self.session_ended

    def _ambient(self) -> bool:
        return self.in_turn or (self._owner and not self._other_turn)

    def _wake_is_own(self) -> bool:
        if not self.own_done:
            return False
        if self._wake_owed:
            return True
        return self._owner and not self._foreign_wake_owed

    # -- the event fold ---------------------------------------------------------------

    def observe(self, ev: pb.ServerEvent) -> bool:
        """Whether `ev` is this submission's. Updates the state either way."""
        kind = ev.WhichOneof("payload")

        if kind == "session_ended":
            self.session_ended = True
            self.in_turn = False
            self._other_turn = False
            return True

        if kind == "turn_queued":
            if self.request_id and ev.turn_queued.request_id == self.request_id:
                self.turn_id = ev.turn_queued.turn_id
                ended = self._unclaimed_starts.get(self.turn_id)
                if not self.started and not self.finished and ended is not None:
                    self.started = True
                    self._wake_turn = False
                    self.in_turn = not ended
                    self.own_done = ended
                    self._other_turn = False
                self._unclaimed_starts.clear()
                return True
            return False

        if kind == "error":
            refused = ev.error.request_id
            if refused:
                if refused != self.request_id:
                    return False
                self.refused = True
                return True
            if self.in_turn:
                self._error_in_turn = True
            return self._ambient()

        if kind == "turn_canceled":
            if (
                self.turn_id is not None
                and ev.turn_canceled.turn_id == self.turn_id
                and not self.started
            ):
                if ev.turn_canceled.removed:
                    self.withdrawn = True
                return True
            return False

        if kind == "turn_started":
            tid = ev.turn_started.turn_id
            wake_is_own = tid == 0 and self._wake_is_own()
            self._wake_owed = False
            self._foreign_wake_owed = False
            self._error_in_turn = False
            if self.turn_id is not None and tid == self.turn_id and not self.started:
                self.started = True
                self.in_turn = True
                self._wake_turn = False
                self._other_turn = False
                return True
            if wake_is_own:
                self.in_turn = True
                self._wake_turn = True
                self._other_turn = False
                return True
            self.in_turn = False
            self._other_turn = True
            if self._submitted and self.turn_id is None and tid != 0:
                self._unclaimed_starts[tid] = False
            return False

        if kind == "turn_completed":
            if not self.in_turn:
                self._other_turn = False
                if self._unclaimed_starts:
                    self._unclaimed_starts[max(self._unclaimed_starts)] = True
                return False
            self.in_turn = False
            self.own_done = True
            if self._error_in_turn and self._wake_turn:
                self._wake_owed = True
            self._wake_turn = False
            self._error_in_turn = False
            return True

        if kind == "command_result":
            return ev.command_result.request_id in self._results

        if kind == "session_idle":
            return self.own_done and not self.in_turn

        if kind == "background_task":
            task = ev.background_task
            started = task.state == pb.BackgroundTaskEvent.STARTED
            tool_use_id = task.tool_use_id
            if not started and tool_use_id in self._foreign_tasks:
                self._foreign_tasks.discard(tool_use_id)
                self._foreign_wake_owed = True
                return False
            if self.in_turn:
                if started:
                    self._own_tasks.add(tool_use_id)
                    return True
                if tool_use_id in self._own_tasks:
                    self._own_tasks.discard(tool_use_id)
                    self._wake_owed = True
                    return True
                self._foreign_wake_owed = True
                return False
            if tool_use_id in self._own_tasks:
                if not started:
                    self._own_tasks.discard(tool_use_id)
                    self._wake_owed = True
                return True
            if started and self._other_turn:
                self._foreign_tasks.add(tool_use_id)
            return False

        if kind == "session_launched":
            launched = ev.session_launched
            sid, by = launched.session_id, launched.launched_by_session_id
            if sid in self._foreign_runs or by in self._foreign_runs:
                if launched.owned and by not in self._foreign_runs:
                    self._foreign_waiting.add(sid)
                self._foreign_runs[sid] = launched.owned
                return False
            if sid in self.own_runs or by in self.own_runs or self._ambient():
                if launched.owned and by not in self.own_runs:
                    self._own_waiting.add(sid)
                self.own_runs[sid] = launched.owned
                return True
            if self._other_turn:
                if launched.owned:
                    self._foreign_waiting.add(sid)
                self._foreign_runs[sid] = launched.owned
            return False

        if kind == "session_launch_ended":
            ended = ev.session_launch_ended
            sid, by = ended.session_id, ended.launched_by_session_id
            owned = self.own_runs.get(sid)
            if owned is not None:
                if owned and by not in self.own_runs:
                    self._wake_owed = True
                self._own_waiting.discard(sid)
                return True
            if self._foreign_runs.get(sid) and by not in self._foreign_runs:
                self._foreign_wake_owed = True
            self._foreign_waiting.discard(sid)
            return False

        if kind == "resync_required":
            resync = ev.resync_required
            if resync.reason == "late_attach":
                if not self.in_turn and resync.HasField("turn_in_flight") and resync.turn_in_flight:
                    self._other_turn = True
                return False
            self._repair(resync)
            return True

        # Output, tool activity, prompts, notices, metadata.
        return self._ambient()

    def _repair(self, resync: pb.ResyncRequiredEvent) -> None:
        # Nothing of the run's is out yet -- or its end is already known
        # (refused, withdrawn, the session over): a later gap loses none of
        # it, and must not turn that end into a lost one.
        if not self._submitted or self.refused or self.withdrawn or self.session_ended:
            return
        self._unclaimed_starts.clear()
        if not self.own_done:
            self.in_turn = False
            self._other_turn = False
            self._error_in_turn = False
            self._wake_owed = False
            self._foreign_wake_owed = False
            self.ended_in_gap = True
            return
        running = resync.HasField("turn_in_flight") and resync.turn_in_flight
        own_out = self._wake_owed or bool(self._own_tasks) or bool(self._own_waiting)
        foreign_out = (
            self._foreign_wake_owed or bool(self._foreign_tasks) or bool(self._foreign_waiting)
        )
        self.in_turn = (
            running
            and resync.running_turn_id == 0
            and (own_out or (self._owner and not foreign_out))
        )
        self._wake_turn = self.in_turn
        self._other_turn = running and not self.in_turn
        self._error_in_turn = False
        self._wake_owed = False
        self._foreign_wake_owed = False

    def repair_ambient(self, resync: pb.ResyncRequiredEvent) -> None:
        """Re-derive an AMBIENT scope's turn state after a gap.

        Not part of the C++ port: its scopes are all submitted, and _repair
        leaves an unsubmitted one alone. The SDK's ambient scope (what a
        session of ours does outside any submission) is never submitted, so
        without this a gap that swallowed another client's TurnStarted left
        that turn looking like ours -- its prompts answered, its runs
        attached. Rebuilt from the snapshot as _repair's settled branch does:
        a turn in flight is ours only as a wake our own outstanding work
        explains; any other running turn is another client's.
        """
        if self._submitted or resync.reason == "late_attach":
            return  # a submitted scope repairs itself; late_attach is observe()'s
        self._unclaimed_starts.clear()
        running = resync.HasField("turn_in_flight") and resync.turn_in_flight
        own_out = self._wake_owed or bool(self._own_tasks) or bool(self._own_waiting)
        foreign_out = (
            self._foreign_wake_owed or bool(self._foreign_tasks) or bool(self._foreign_waiting)
        )
        self.in_turn = (
            running
            and self.own_done
            and resync.running_turn_id == 0
            and (own_out or (self._owner and not foreign_out))
        )
        self._wake_turn = self.in_turn
        self._other_turn = running and not self.in_turn
        self._error_in_turn = False
        self._wake_owed = False
        self._foreign_wake_owed = False


@dataclass
class Submission:
    """One query() or command() of this client, and when its response is over.

    Done, as the reference client's run: at the submission's own
    TurnCompleted when it started no detached work (a background task, an
    owned launched run), else at its SessionIdle; at the session's end; when
    the scope finishes (refused, withdrawn, lost in a gap); and, for a
    command that submitted no turn, at its CommandResult.
    """

    request_id: str
    kind: str  # "turn" | "command"
    scope: OwnTurnScope
    saw_detached: bool = False
    done: bool = False
    # A cancel asked for before the turn could be named: sent once it can.
    cancel_wanted: bool = False
    cancel_include_queued: bool = False
    cancel_queued_sent: bool = False
    _ids: list[int] = field(default_factory=list)

    @classmethod
    def new(cls, kind: str, role: Role) -> Submission:
        prefix = "turn" if kind == "turn" else "cmd"
        request_id = unique_request_id(prefix)
        scope = OwnTurnScope(request_id, role)
        if kind == "command":
            scope.expect_result(request_id)
        scope.submitted()
        return cls(request_id, kind, scope)

    def observe(self, ev: pb.ServerEvent) -> bool:
        if self.done:
            return False
        own = self.scope.observe(ev)
        kind = ev.WhichOneof("payload")
        if own:
            if kind == "background_task" or (
                kind == "session_launched" and ev.session_launched.owned
            ):
                self.saw_detached = True
            if kind == "turn_completed" and not self.saw_detached:
                self.done = True
            elif kind in ("session_idle", "session_ended"):
                self.done = True
            elif (
                kind == "command_result"
                and self.kind == "command"
                and ev.command_result.request_id == self.request_id
                and not ev.command_result.submitted_turn
            ):
                self.done = True
        if self.scope.finished:
            self.done = True
        return own

    def owns_run(self, session_id: str) -> bool:
        """A run this submission launched and OWNS (an unowned launch it saw
        is its to report, not to follow: only an owned run's end wakes it)."""
        return bool(self.scope.own_runs.get(session_id, False))
