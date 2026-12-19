"""Exceptions raised by the SDK."""

from __future__ import annotations


class MinimalError(Exception):
    """Base class for every SDK error."""


class ServerUnavailable(MinimalError):
    """No server answered at the target, and none could be started."""


class VersionMismatch(MinimalError):
    """The server speaks a protocol this SDK was not generated against."""


class SessionEnded(MinimalError):
    """The session was terminated server-side, or its stream closed."""


class PluginMissing(MinimalError):
    """A server plugin the SDK needs is not loaded or not enabled."""


class PluginRefused(MinimalError):
    """A server plugin refused a call (FAILED_PRECONDITION) -- the reason is the message."""
