"""Exceptions raised by the SDK.

Every failure the SDK raises is a MinimalError; a server status that has no
more specific class arrives as RpcFailed, with the gRPC status in `.code`.
"""

from __future__ import annotations

from typing import Any

import grpc


class MinimalError(Exception):
    """Base class for every SDK error."""

    code: Any = None  # the grpc.StatusCode, when the error came from the server


class ServerUnavailable(MinimalError):
    """No server answered at the target, and none could be started."""


class VersionMismatch(MinimalError):
    """The server speaks a protocol this SDK was not generated against."""


class SessionEnded(MinimalError):
    """The session's stream is closed: the session ended server-side, or was closed here."""


class TurnRefused(MinimalError):
    """The server refused this client's submission (its ErrorEvent says why)."""


class TurnWithdrawn(MinimalError):
    """This client's queued turn was withdrawn by another client before it ran."""


class EventsLost(MinimalError):
    """A gap in the stream swallowed part of this client's turn; what it did is
    in the stored transcript (Session.messages())."""


class ReadOnly(MinimalError):
    """A write on a watched (observer) session: promote() it to drive."""


class RunFailed(MinimalError):
    """A node run ended without a usable result: it reported failure
    (report_failure), or its result does not fit the output type. The
    subclasses say which other way it failed."""


class InputRejected(RunFailed):
    """The node's input gate refused the prompt (not JSON, or not its
    input_schema) before the model ran; the message lists the violations."""


class PartialResult(RunFailed):
    """The node submitted its result on the last round its step limit
    allowed, so it may be incomplete (`minimal run` exits 2). `output` is
    the result as the output type; `session_id` resumes the task."""

    def __init__(self, message: str, output: object, session_id: str) -> None:
        super().__init__(message)
        self.output = output
        self.session_id = session_id


class NotFound(MinimalError):
    """The server has no such thing (a session id, typically)."""


class AlreadyExists(MinimalError):
    """The server refused to create something that exists (e.g. a live session)."""


class InvalidRequest(MinimalError):
    """The server rejected the request's arguments."""


class Timeout(MinimalError):
    """The server did not answer within the call's deadline."""


class RpcFailed(MinimalError):
    """Any other server-side failure; `.code` holds the gRPC status."""


class PluginMissing(MinimalError):
    """A server plugin the SDK needs is not loaded or not enabled."""


class PluginRefused(MinimalError):
    """A server plugin refused a call (FAILED_PRECONDITION) -- the reason is the message."""


_BY_CODE: dict[Any, type[MinimalError]] = {
    grpc.StatusCode.UNAVAILABLE: ServerUnavailable,
    grpc.StatusCode.NOT_FOUND: NotFound,
    grpc.StatusCode.ALREADY_EXISTS: AlreadyExists,
    grpc.StatusCode.INVALID_ARGUMENT: InvalidRequest,
    grpc.StatusCode.DEADLINE_EXCEEDED: Timeout,
    grpc.StatusCode.UNIMPLEMENTED: VersionMismatch,
}


def from_rpc(
    error: grpc.aio.AioRpcError, *, plugin: str | None = None, method: str | None = None
) -> MinimalError:
    """The MinimalError for a failed call (chain it: `raise from_rpc(e) from e`)."""
    code = error.code()
    details = error.details() or code.name
    cls: type[MinimalError]
    if plugin is not None and code == grpc.StatusCode.NOT_FOUND:
        cls = PluginMissing
        details = (
            f"server plugin {plugin!r} has no method {method!r} "
            f"(is the plugin installed and enabled?): {details}"
        )
    elif plugin is not None and code == grpc.StatusCode.FAILED_PRECONDITION:
        cls = PluginRefused
    else:
        cls = _BY_CODE.get(code, RpcFailed)
        if cls is RpcFailed:
            details = f"{code.name}: {details}"
    result = cls(details)
    result.code = code
    return result
