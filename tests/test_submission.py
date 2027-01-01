"""Submission: when one query()/command() of this client is over (the reference
client's run-completion rule), and which launched runs it owns."""

from __future__ import annotations

from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk._scope import Role, Submission

from .test_scope import (
    Completed,
    Error,
    Gap,
    Idle,
    Launched,
    LaunchEnded,
    Queued,
    Started,
    TaskEnded,
    TaskStarted,
)


def turn(role: Role = Role.OWNER) -> Submission:
    sub = Submission.new("turn", role)
    assert sub.observe(Queued(1, sub.request_id))
    assert sub.observe(Started(1))
    return sub


def result(request_id: str, *, submitted_turn: bool = False) -> pb.ServerEvent:
    return pb.ServerEvent(
        command_result=pb.CommandResult(request_id=request_id, submitted_turn=submitted_turn)
    )


def test_a_turn_with_no_detached_work_is_done_at_its_turn_completed():
    sub = turn()
    assert not sub.done
    assert sub.observe(Completed())
    assert sub.done
    assert not sub.observe(Idle())  # over: nothing more is its


def test_a_turn_that_started_a_background_task_is_done_at_session_idle():
    sub = turn()
    assert sub.observe(TaskStarted("t1"))
    assert sub.observe(Completed())
    assert not sub.done  # its task still runs
    assert sub.observe(TaskEnded("t1"))
    assert sub.observe(Started(0))  # the wake turn its task brought
    assert sub.observe(Completed())
    assert not sub.done
    assert sub.observe(Idle())
    assert sub.done


def test_an_owned_launch_is_detached_work_and_the_run_is_owned():
    sub = turn()
    assert sub.observe(Launched("kid", "s1", owned=True))
    assert sub.owns_run("kid")
    assert sub.observe(Completed())
    assert not sub.done
    assert sub.observe(LaunchEnded("kid", "s1"))
    assert sub.observe(Idle())
    assert sub.done


def test_an_unowned_launch_is_reported_but_neither_owned_nor_waited_for():
    sub = turn()
    assert sub.observe(Launched("proc", "s1", owned=False))  # its to report
    assert not sub.owns_run("proc")  # not its to follow
    assert not sub.owns_run("never-seen")
    assert sub.observe(Completed())
    assert sub.done  # an unowned launch is no detached work of its


def test_a_command_is_done_at_its_result_unless_it_submitted_a_turn():
    plain = Submission.new("command", Role.OWNER)
    assert not plain.observe(result("someone-else"))
    assert plain.observe(result(plain.request_id))
    assert plain.done

    submitting = Submission.new("command", Role.OWNER)
    assert submitting.observe(result(submitting.request_id, submitted_turn=True))
    assert not submitting.done  # its turn is still to come
    assert submitting.observe(pb.ServerEvent(session_ended=pb.SessionEndedEvent()))
    assert submitting.done


def test_a_turn_ends_when_refused_lost_in_a_gap_or_with_the_session():
    refused = Submission.new("turn", Role.OWNER)
    assert refused.observe(Error(refused.request_id))
    assert refused.done and refused.scope.refused

    lost = turn()
    assert lost.observe(Gap(True, 1))
    assert lost.done and lost.scope.ended_in_gap

    ended = turn()
    assert ended.observe(pb.ServerEvent(session_ended=pb.SessionEndedEvent()))
    assert ended.done and ended.scope.session_ended


def test_another_clients_turn_never_ends_ours():
    sub = Submission.new("turn", Role.GUEST)
    assert sub.observe(Queued(2, sub.request_id))
    assert not sub.observe(Started(1))  # another client's turn runs first
    assert not sub.observe(Completed())
    assert not sub.done
    assert sub.observe(Started(2))
    assert sub.observe(Completed())
    assert sub.done
