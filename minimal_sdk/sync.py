"""Blocking facade over the async API, for scripts and notebooks.

All async work runs on one private event loop in a daemon thread; these
wrappers submit to it and wait. Callbacks in Options may be plain functions
(they run in a worker thread) or coroutines (they run on the private loop).

    with SyncClient(Options(agent="build")) as client:
        with client.create_session() as session:
            for message in session.run("fix the failing test"):
                print(message)

    for message in query_sync("hello"):
        print(message)
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from concurrent.futures import Future
from typing import Any, AsyncIterator, Awaitable, Iterator, Literal, TypeVar

from . import types as t
from .client import AgentPreset, CommandInfo, MinimalClient, ModelInfo
from .query import query
from .session import Session, SessionInfo

T = TypeVar("T")
log = logging.getLogger("minimal_sdk")


class _Loop:
    _lock = threading.Lock()
    _instance: _Loop | None = None

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever,
                                       name="minimal-sdk-loop", daemon=True)
        self.thread.start()

    @classmethod
    def get(cls) -> _Loop:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def run(self, coro: Awaitable[T]) -> T:
        if threading.current_thread() is self.thread:
            raise RuntimeError("the sync facade cannot be called from its own event loop "
                               "(use the async API inside async callbacks)")
        future: Future[T] = asyncio.run_coroutine_threadsafe(coro, self.loop)  # type: ignore[arg-type]
        return future.result()

    def iterate(self, agen: AsyncIterator[T]) -> Iterator[T]:
        try:
            while True:
                try:
                    yield self.run(agen.__anext__())
                except StopAsyncIteration:
                    return
        finally:
            aclose = getattr(agen, "aclose", None)
            if aclose is not None:
                # Already unwinding (an exception, or the caller broke out --
                # GeneratorExit)? Then a cleanup failure is logged, never
                # allowed to replace what is propagating.
                unwinding = sys.exc_info()[1] is not None
                try:
                    self.run(aclose())
                except Exception:
                    if not unwinding:
                        raise
                    log.warning("minimal_sdk: cleanup after an interrupted iteration failed",
                                exc_info=True)


def _close_quietly_if_unwinding(close: Any, unwinding: bool) -> None:
    """Close; if an exception is already propagating, a close failure is
    logged rather than allowed to replace it."""
    try:
        close()
    except Exception:
        if not unwinding:
            raise
        log.warning("minimal_sdk: closing during an exception failed", exc_info=True)


def _run(coro: Awaitable[T]) -> T:
    return _Loop.get().run(coro)


class SyncSession:
    def __init__(self, session: Session) -> None:
        self._session = session

    @property
    def session_id(self) -> str:
        return self._session.session_id

    @property
    def info(self) -> SessionInfo:
        return self._session.info

    def query(self, prompt: str, *, model: str | None = None, agent: Any = None) -> None:
        _run(self._session.query(prompt, model=model, agent=agent))

    def receive_response(self) -> Iterator[t.Message]:
        return _Loop.get().iterate(self._session.receive_response())

    def receive_messages(self) -> Iterator[t.Message]:
        return _Loop.get().iterate(self._session.receive_messages())

    def run(self, prompt: str, *, model: str | None = None,
            agent: Any = None) -> Iterator[t.Message]:
        """query() then receive_response()."""
        self.query(prompt, model=model, agent=agent)
        return self.receive_response()

    def command(self, name: str, *args: str, raw: str | None = None) -> str:
        return _run(self._session.command(name, *args, raw=raw))

    def interrupt(self, *, include_queued: bool = False) -> None:
        _run(self._session.interrupt(include_queued=include_queued))

    def set_paused(self, paused: bool) -> None:
        _run(self._session.set_paused(paused))

    def set_permission_mode(self, mode: Any) -> None:
        _run(self._session.set_permission_mode(mode))

    def rewind(self, target_seq: int) -> None:
        _run(self._session.rewind(target_seq))

    def messages(self, **kwargs: Any) -> t.MessagePage:
        return _run(self._session.messages(**kwargs))

    def close(self, mode: Literal["terminate", "detach"] = "terminate") -> None:
        _run(self._session.close(mode))

    def __enter__(self) -> SyncSession:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _close_quietly_if_unwinding(lambda: self.close("terminate"), exc is not None)


class SyncClient:
    def __init__(self, options: t.Options | None = None) -> None:
        self._client = MinimalClient(options)

    def connect(self) -> SyncClient:
        _run(self._client.connect())
        return self

    def close(self) -> None:
        _run(self._client.close())

    def __enter__(self) -> SyncClient:
        return self.connect()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _close_quietly_if_unwinding(self.close, exc is not None)

    def create_session(self, options: t.Options | None = None, **kwargs: Any) -> SyncSession:
        return SyncSession(_run(self._client.create_session(options, **kwargs)))

    def resume(self, session_id: str, options: t.Options | None = None,
               **kwargs: Any) -> SyncSession:
        return SyncSession(_run(self._client.resume(session_id, options, **kwargs)))

    def fork(self, source_session_id: str, options: t.Options | None = None,
             **kwargs: Any) -> SyncSession:
        return SyncSession(_run(self._client.fork(source_session_id, options, **kwargs)))

    def get_session(self, session_id: str) -> SessionInfo:
        return _run(self._client.get_session(session_id))

    def list_sessions(self, **kwargs: Any) -> list[SessionInfo]:
        async def collect() -> list[SessionInfo]:
            return [s async for s in self._client.list_sessions(**kwargs)]
        return _run(collect())

    def delete_session(self, session_id: str) -> None:
        _run(self._client.delete_session(session_id))

    def list_models(self, **kwargs: Any) -> tuple[list[ModelInfo], str]:
        return _run(self._client.list_models(**kwargs))

    def list_agents(self, **kwargs: Any) -> tuple[list[AgentPreset], str]:
        return _run(self._client.list_agents(**kwargs))

    def list_commands(self, **kwargs: Any) -> list[CommandInfo]:
        return _run(self._client.list_commands(**kwargs))

    def plugin_call(self, plugin: str, method: str, payload: Any = None, **kwargs: Any) -> Any:
        return _run(self._client.plugin_call(plugin, method, payload, **kwargs))


def query_sync(prompt: str, options: t.Options | None = None) -> Iterator[t.Message]:
    """Blocking query(): yields the same messages."""
    return _Loop.get().iterate(query(prompt, options))
