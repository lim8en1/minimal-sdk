"""The blocking API: cleanup never masks the caller's own error."""

from __future__ import annotations

import pytest

from minimal_sdk import (
    SyncClient,
    query_sync,
)
from minimal_sdk.session import Session


# --- cleanup ------------------------------------------------------------------------------
def test_a_sync_iterators_cleanup_failure_does_not_mask_the_callers_error(
        fake, options, monkeypatch):
    async def broken_close(self, mode="terminate"):
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(Session, "close", broken_close)
    # Thrown INTO the iterator, so its cleanup runs while the caller's error
    # propagates. (Raising in a for-loop body is not enough: the generator is
    # finalized later, and a cleanup error there is only an unraisable warning.)
    it = query_sync("hi", options)
    next(it)
    with pytest.raises(ValueError, match="mine"):
        it.throw(ValueError("mine"))


def test_sync_context_exits_do_not_mask_the_callers_error(fake, options, monkeypatch):
    async def broken_close(self, mode="terminate"):
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(Session, "close", broken_close)
    with pytest.raises(ValueError, match="mine"):
        with SyncClient(options) as client:
            with client.create_session():
                raise ValueError("mine")
