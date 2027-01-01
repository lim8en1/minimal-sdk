"""A 1:1 port of minimal's tests/own_turn_scope_test.cpp (Catch2) to pytest:
v1.2.0's cases, plus those main added later.

Unit tier for OwnTurnScope: which of a shared session's events are one
headless run's own. Pure state, fed the events a live session's stream
carries in the order the server sends them.

Catch2's CHECK / CHECK_FALSE / REQUIRE all map to plain ``assert`` here.
"""

from __future__ import annotations

from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk._scope import OwnTurnScope, Role

# -- helpers (same builders as the C++ file) -------------------------------------------


def Queued(id: int, request_id: str) -> pb.ServerEvent:
    return pb.ServerEvent(turn_queued=pb.TurnQueuedEvent(turn_id=id, request_id=request_id))


def Started(id: int) -> pb.ServerEvent:
    event = pb.ServerEvent()
    event.turn_started.turn_id = id
    event.turn_started.SetInParent()
    return event


def Completed() -> pb.ServerEvent:
    event = pb.ServerEvent()
    event.turn_completed.stop_reason = cpb.STOP_REASON_END_TURN
    return event


def Delta(text: str) -> pb.ServerEvent:
    return pb.ServerEvent(stream_event=cpb.StreamEvent(text_delta=cpb.TextDeltaEvent(text=text)))


def Prompt() -> pb.ServerEvent:
    event = pb.ServerEvent()
    event.permission_request.request_id = "p-1"
    return event


def Error(request_id: str = "") -> pb.ServerEvent:
    return pb.ServerEvent(error=cpb.ErrorEvent(message="boom", request_id=request_id))


def Idle() -> pb.ServerEvent:
    return pb.ServerEvent(session_idle=pb.SessionIdleEvent())


def TaskStarted(tool_use_id: str = "call-1") -> pb.ServerEvent:
    return pb.ServerEvent(
        background_task=pb.BackgroundTaskEvent(
            tool_use_id=tool_use_id, state=pb.BackgroundTaskEvent.STARTED
        )
    )


def TaskEnded(tool_use_id: str = "call-1") -> pb.ServerEvent:
    return pb.ServerEvent(
        background_task=pb.BackgroundTaskEvent(
            tool_use_id=tool_use_id, state=pb.BackgroundTaskEvent.COMPLETED
        )
    )


def Launched(id: str, by: str, owned: bool = True) -> pb.ServerEvent:
    event = pb.ServerEvent()
    event.session_launched.session_id = id
    event.session_launched.launched_by_session_id = by
    event.session_launched.owned = owned
    event.session_launched.SetInParent()
    return event


def LaunchEnded(id: str, by: str) -> pb.ServerEvent:
    event = pb.ServerEvent()
    event.session_launch_ended.session_id = id
    event.session_launch_ended.launched_by_session_id = by
    event.session_launch_ended.SetInParent()
    return event


def Resync(reason: str) -> pb.ServerEvent:
    event = pb.ServerEvent()
    event.resync_required.reason = reason
    event.resync_required.SetInParent()
    return event


def Gap(
    turn_in_flight: bool, running: int = 0, queued: list[tuple[int, str]] | None = None
) -> pb.ServerEvent:
    event = Resync("overflow")
    resync = event.resync_required
    resync.turn_in_flight = turn_in_flight
    resync.running_turn_id = running
    for id, request in queued or []:
        turn = resync.snapshot.queued_turns.add()
        turn.turn_id = id
        turn.request_id = request
    return event


# -- tests ---------------------------------------------------------------------------


def test_only_the_runs_own_turn_is_its_another_clients_turn_before_and_after_is_not():
    scope = OwnTurnScope("mine")
    # Attached behind another client: its notice, the turn it is running.
    assert not scope.observe(Resync("late_attach"))
    assert not scope.observe(Delta("theirs"))
    assert not scope.observe(Prompt())
    assert not scope.in_turn
    # Someone else queued a turn too; then the run's own is accepted.
    assert not scope.observe(Queued(4, "theirs"))
    assert scope.observe(Queued(5, "mine"))
    assert scope.turn_id == 5
    assert not scope.observe(Error())  # the running turn's, not the run's
    assert not scope.observe(Completed())
    # Theirs runs first (FIFO), then the run's.
    assert not scope.observe(Started(4))
    assert not scope.observe(Delta("theirs again"))
    assert not scope.observe(Completed())
    assert scope.observe(Started(5))
    assert scope.in_turn
    # What its cancel names: its own turn, never the one running after it.
    assert scope.running_turn_id == 5
    assert scope.observe(Delta("mine"))
    assert scope.observe(Prompt())  # the run's to answer
    assert scope.observe(Error())
    assert scope.observe(Completed())
    assert not scope.in_turn
    # A later turn, and the session's settle, without detached work: not its.
    assert not scope.observe(Started(0))
    assert not scope.observe(Delta("a wake for someone else"))
    assert not scope.observe(Completed())
    assert not scope.finished


def test_a_run_whose_turn_started_detached_work_follows_the_wake_turns_and_the_settle():
    scope = OwnTurnScope("mine")
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    assert scope.running_turn_id == 1
    assert scope.observe(TaskStarted())
    assert scope.observe(Completed())
    # Another client's turn in between is still not the run's.
    assert not scope.observe(Started(2))
    assert not scope.observe(Delta("theirs"))
    assert not scope.observe(Completed())
    # Its task ends (the server says so before the result wakes anyone)...
    assert scope.observe(TaskEnded())
    # ...and the wake turn it brings is the run's, a cancel now naming it
    # (0: the server's).
    assert scope.observe(Started(0))
    assert scope.running_turn_id == 0
    assert scope.observe(Delta("woken"))
    assert scope.observe(Completed())
    assert scope.observe(Idle())


# TEST_CASE("a refused, withdrawn or ended turn finishes the run; switch results are its")


def test_finishes__refused_by_its_request_id():
    scope = OwnTurnScope("mine")
    assert not scope.observe(Error("theirs"))
    assert not scope.finished
    assert scope.observe(Error("mine"))
    assert scope.finished


def test_finishes__withdrawn_from_the_queue_before_it_ran():
    scope = OwnTurnScope("mine")
    assert scope.observe(Queued(3, "mine"))
    other = pb.ServerEvent()
    other.turn_canceled.turn_id = 2
    other.turn_canceled.removed = True
    assert not scope.observe(other)
    canceled = pb.ServerEvent()
    canceled.turn_canceled.turn_id = 3
    canceled.turn_canceled.removed = True
    assert scope.observe(canceled)
    assert scope.withdrawn
    assert scope.finished


def test_finishes__the_session_ended():
    scope = OwnTurnScope("mine")
    ended = pb.ServerEvent()
    ended.session_ended.SetInParent()
    assert scope.observe(ended)
    assert scope.finished


def test_finishes__the_switches_results():
    scope = OwnTurnScope("mine")
    scope.expect_result("agent-1")
    result = pb.ServerEvent()
    result.command_result.request_id = "agent-1"
    assert scope.observe(result)
    result.command_result.request_id = "cmd-1"
    assert not scope.observe(result)


# TEST_CASE("a gap before the run's turn ended ends the run; it never guesses")


def test_gap_before_end__queued_another_clients_turn_running():
    scope = OwnTurnScope("mine")
    scope.submitted()
    assert scope.observe(Queued(7, "mine"))
    assert scope.observe(Gap(True, 6))
    assert scope.ended_in_gap
    assert scope.finished
    assert not scope.in_turn


def test_gap_before_end__its_acceptance_not_seen_yet():
    scope = OwnTurnScope("mine")
    scope.submitted()
    assert scope.observe(Gap(True, 2))
    assert scope.finished


def test_gap_before_end__inside_its_own_turn():
    scope = OwnTurnScope("mine")
    scope.submitted()
    assert scope.observe(Queued(7, "mine"))
    assert scope.observe(Started(7))
    assert scope.observe(Gap(True, 7))
    assert scope.finished
    assert not scope.in_turn


def test_gap_before_end__before_its_turn_went_out_a_gap_is_no_ones():
    scope = OwnTurnScope("mine")
    assert scope.observe(Gap(False))
    assert not scope.finished


def test_a_gap_after_the_runs_turn_ended_only_says_whether_a_wake_turn_of_its_runs():
    scope = OwnTurnScope("mine")
    scope.submitted()
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    assert scope.observe(TaskStarted())
    assert scope.observe(Completed())
    # A wake turn started inside the gap: the run's.
    assert scope.observe(Gap(True, 0))
    assert not scope.finished
    assert scope.in_turn
    assert scope.observe(Delta("woken"))
    # It ended inside the next one: the settle is still the run's to wait for.
    assert scope.observe(Gap(False))
    assert not scope.in_turn
    assert scope.observe(Idle())
    # Another client's turn running at a gap is not the run's.
    assert scope.observe(Gap(True, 9))
    assert not scope.in_turn
    assert not scope.finished


def test_a_wake_turn_is_the_runs_only_when_its_own_work_brought_it():
    scope = OwnTurnScope("mine")
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    assert scope.observe(TaskStarted("mine-task"))
    assert scope.observe(Completed())
    # Another client's turn starts work of its own; its end, and the wake
    # it brings, are not the run's.
    assert not scope.observe(Started(2))
    assert not scope.observe(TaskStarted("their-task"))
    assert not scope.observe(Completed())
    assert not scope.observe(TaskEnded("their-task"))
    assert not scope.observe(Started(0))
    assert not scope.observe(Delta("their wake"))
    assert not scope.observe(Completed())
    # The run's task ends while another client's turn is queued: that turn
    # takes the result with it, and owes the run no wake after it.
    assert scope.observe(TaskEnded("mine-task"))
    assert not scope.observe(Started(3))
    assert not scope.observe(Completed())
    assert not scope.observe(Started(0))
    assert not scope.observe(Completed())


def test_the_run_follows_its_owned_runs_ends_and_the_rewake_of_its_failed_wake_turn():
    scope = OwnTurnScope("mine")
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    assert scope.observe(Launched("child", "root"))
    assert scope.observe(Completed())
    # The child's own run is the run's to hear of; its end wakes the child,
    # not this session.
    assert scope.observe(Launched("grandchild", "child"))
    assert scope.observe(LaunchEnded("grandchild", "child"))
    assert not scope.observe(Started(0))
    assert not scope.observe(Completed())
    # Another client's child is not the run's.
    assert not scope.observe(Started(2))
    assert not scope.observe(Launched("theirs", "root"))
    assert not scope.observe(Completed())
    assert not scope.observe(LaunchEnded("theirs", "root"))
    # The run's child ends: its wake is the run's; it fails, and the
    # server's rewake is the run's too.
    assert scope.observe(LaunchEnded("child", "root"))
    assert scope.observe(Started(0))
    assert scope.observe(Error())
    assert scope.observe(Completed())
    assert scope.observe(Started(0))
    assert scope.observe(Delta("recovered"))
    assert scope.observe(Completed())
    assert scope.observe(Idle())


def test_on_a_session_of_its_own_the_run_has_what_no_other_clients_turn_brings():
    scope = OwnTurnScope("mine", Role.OWNER)
    scope.submitted()
    # Before its turn: the session's own notices are the run's.
    assert scope.observe(Delta("a notice-like event outside any turn"))
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    assert scope.observe(TaskStarted("mine-task"))
    assert scope.observe(Completed())
    assert scope.observe(Prompt())  # outside any turn: the run's to answer
    # A client joined and ran a turn: not the run's, nor its prompts.
    assert not scope.observe(Queued(2, "theirs"))
    assert not scope.observe(Started(2))
    assert not scope.observe(Delta("BRAVO"))
    assert not scope.observe(Prompt())
    assert not scope.observe(Error())
    assert not scope.observe(Completed())
    # A wake nothing of another client's brought (a signal the run
    # subscribed to) is the run's on its own session.
    assert scope.observe(Started(0))
    assert scope.observe(Completed())
    # One another client's work brought is not.
    assert not scope.observe(Started(3))
    assert not scope.observe(TaskStarted("their-task"))
    assert not scope.observe(Completed())
    assert not scope.observe(TaskEnded("their-task"))
    assert not scope.observe(Started(0))
    assert not scope.observe(Completed())
    # The run's own task ending brings its wake back.
    assert scope.observe(TaskEnded("mine-task"))
    assert scope.observe(Started(0))
    assert scope.observe(Delta("woken"))
    assert scope.observe(Completed())
    assert scope.observe(Idle())


def test_another_clients_work_stays_theirs_when_it_ends_or_grows_during_the_runs_turn():
    scope = OwnTurnScope("mine", Role.OWNER)
    scope.submitted()
    # Another client's turn first: a task and an owned child of theirs.
    assert not scope.observe(Started(7))
    assert not scope.observe(TaskStarted("their-task"))
    assert not scope.observe(Launched("their-child", "root"))
    assert not scope.observe(Completed())
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    # Inside the run's turn: their task ends, their child launches its
    # own -- neither is the run's.
    assert not scope.observe(TaskEnded("their-task"))
    assert not scope.observe(Launched("their-grandchild", "their-child"))
    assert scope.observe(Completed())
    assert not scope.observe(LaunchEnded("their-grandchild", "their-child"))
    # Their task's result wakes the session for them, after the run's turn.
    assert not scope.observe(TaskEnded("their-task"))  # a repeat: still theirs
    assert not scope.observe(LaunchEnded("their-child", "root"))
    assert not scope.observe(Started(0))
    assert not scope.observe(Completed())


def test_a_launch_outside_any_turn_of_an_owned_session_is_the_runs_unowned_end_wakes_nothing():
    scope = OwnTurnScope("mine", Role.OWNER)
    scope.submitted()
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    # A run its process launched (not owned): shown, but it hands back no
    # result, so its end owes no wake.
    assert scope.observe(Launched("process-run", "root", owned=False))
    assert scope.observe(Completed())
    assert scope.observe(LaunchEnded("process-run", "root"))
    # A wake nothing of the run's brought is still the run's on its own
    # session (nobody else's work is pending) -- but no more than that one.
    assert scope.observe(Launched("later", "root"))  # outside any turn: the run's
    assert scope.observe(LaunchEnded("later", "root"))
    assert scope.observe(Started(0))
    assert scope.observe(Completed())

    # Attached to another's session, where a wake is the run's only when its
    # work brought it: an unowned run's end brings none.
    guest = OwnTurnScope("mine")
    assert guest.observe(Queued(1, "mine"))
    assert guest.observe(Started(1))
    assert guest.observe(Launched("process-run", "root", owned=False))
    assert guest.observe(Completed())
    assert guest.observe(LaunchEnded("process-run", "root"))
    assert not guest.observe(Started(0))
    assert not guest.observe(Completed())


def test_a_failed_submitted_turn_owes_no_rewake_and_a_task_the_run_never_saw_start_is_not_its():
    scope = OwnTurnScope("mine", Role.OWNER)
    scope.submitted()
    assert scope.observe(Queued(1, "mine"))
    assert scope.observe(Started(1))
    assert scope.observe(TaskStarted("mine-task"))
    # A task from before (no start seen here) ends inside the run's turn.
    assert not scope.observe(TaskEnded("unseen"))
    assert scope.observe(Error())  # the run's turn fails...
    assert scope.observe(Completed())
    # ...holding no results, so the server owes it no rewake: the next wake
    # the unseen task's result brings is not the run's.
    assert not scope.observe(Started(0))
    assert not scope.observe(Completed())
    # Its own task's wake is.
    assert scope.observe(TaskEnded("mine-task"))
    assert scope.observe(Started(0))
    assert scope.observe(Completed())


def test_a_turn_already_running_when_the_run_attached_is_another_clients():
    scope = OwnTurnScope("mine", Role.OWNER)
    late = Resync("late_attach")
    late.resync_required.turn_in_flight = True
    late.resync_required.running_turn_id = 9
    assert not scope.observe(late)
    # No start of it follows: its output, prompts and errors are not the
    # run's, nor is the work it starts.
    assert not scope.observe(Delta("theirs"))
    assert not scope.observe(Prompt())
    assert not scope.observe(TaskStarted("their-task"))
    assert not scope.observe(Completed())
    scope.submitted()
    assert scope.observe(Queued(10, "mine"))
    assert scope.observe(Started(10))
    assert scope.observe(Completed())
    assert not scope.observe(TaskEnded("their-task"))
    assert not scope.observe(Started(0))


def test_the_runs_turn_started_ahead_of_its_acceptance_is_still_the_runs():
    # The server announces TurnQueued after it lets the turn go: an idle
    # worker can start it first. The start went by unclaimed, and the run
    # waited for one that had already come -- never finishing.
    scope = OwnTurnScope("mine", Role.GUEST)
    scope.submitted()
    assert not scope.observe(Started(7))
    assert scope.observe(Queued(7, "mine"))
    assert scope.in_turn
    assert scope.started
    assert scope.observe(Delta("mine"))
    assert scope.observe(Completed())
    assert not scope.in_turn
    assert scope.observe(Idle())  # the settle is the run's: its turn ended

    # A start that was not the run's stays another client's.
    other = OwnTurnScope("mine", Role.GUEST)
    other.submitted()
    assert not other.observe(Started(3))
    assert other.observe(Queued(4, "mine"))
    assert not other.in_turn
    assert not other.observe(Delta("theirs"))
    assert not other.observe(Completed())
    assert other.observe(Started(4))
    assert other.in_turn


def test_the_runs_turn_run_whole_before_its_acceptance_is_done_not_waited_on():
    # One slot, reset by any end: a turn that started and ended before its
    # TurnQueued was forgotten, and the run waited on an end already come.
    scope = OwnTurnScope("mine", Role.GUEST)
    scope.submitted()
    assert not scope.observe(Started(7))
    assert not scope.observe(Completed())
    assert scope.observe(Queued(7, "mine"))
    assert scope.started
    assert not scope.in_turn
    assert scope.observe(Idle())  # its settle: the run is over

    # Two starts before the announcement: the one it names is the run's.
    two = OwnTurnScope("mine", Role.GUEST)
    two.submitted()
    assert not two.observe(Started(3))
    assert not two.observe(Completed())
    assert not two.observe(Started(4))
    assert two.observe(Queued(4, "mine"))
    assert two.in_turn


# -- ported from minimal main (after v1.2.0): Repair keeps a known end --------------


def test_a_gap_after_a_refused_or_withdrawn_end_leaves_that_end_as_it_was__refused():
    scope = OwnTurnScope("mine")
    scope.submitted()
    assert scope.observe(Error("mine"))
    scope.observe(Gap(True, 2))
    assert scope.finished
    assert not scope.ended_in_gap


def test_a_gap_after_a_refused_or_withdrawn_end_leaves_that_end_as_it_was__withdrawn():
    scope = OwnTurnScope("mine")
    scope.submitted()
    assert scope.observe(Queued(3, "mine"))
    canceled = pb.ServerEvent()
    canceled.turn_canceled.turn_id = 3
    canceled.turn_canceled.removed = True
    assert scope.observe(canceled)
    scope.observe(Gap(False))
    assert scope.withdrawn
    assert not scope.ended_in_gap


def test_a_gap_after_a_refused_or_withdrawn_end_leaves_that_end_as_it_was__session_ended():
    scope = OwnTurnScope("mine")
    scope.submitted()
    ended = pb.ServerEvent()
    ended.session_ended.SetInParent()
    assert scope.observe(ended)
    scope.observe(Gap(False))
    assert not scope.ended_in_gap
