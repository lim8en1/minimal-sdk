"""MinimalClient: one connection to a minimal server."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
import json
import os
import shlex
from pathlib import Path
from typing import Any, AsyncIterator

import grpc

from . import _convert, _paths, _transport
from . import types as t
from ._proto.minimal.v1 import session_service_pb2 as pb
from ._proto.minimal.v1 import session_service_pb2_grpc as pb_grpc
from .errors import AlreadyExists, MinimalError, ServerUnavailable, from_rpc
from .presets import AgentDefinition
from ._scope import Role
from .session import RUN_MODES, Session, SessionInfo, run_mode_for
from .tools import ToolHost, Toolset

log = logging.getLogger("minimal_sdk")

UNARY_TIMEOUT = 2.0
CREATE_TIMEOUT = 5.0
PLUGIN_CALL_TIMEOUT = 5.0
CONNECT_TIMEOUT = 5.0  # kChannelConnectTimeout


@dataclasses.dataclass
class ServerInfo:
    version: str
    abi_tag: str
    pid: int


@dataclasses.dataclass
class AgentPreset:
    name: str
    description: str = ""
    color: str = ""


@dataclasses.dataclass
class ModelInfo:
    ref: str
    context_window_tokens: int = 0
    model_name: str = ""


@dataclasses.dataclass
class CommandInfo:
    name: str
    summary: str
    kind: str
    runs_beside_turn: bool  # answers while a turn is in flight (scheduling only)
    requires_session: bool
    # The arguments may carry a credential: never persist the command line.
    sensitive_args: bool = False


def _enum_value(enum: Any, prefix: str, name: str) -> int:
    try:
        return enum.Value(prefix + name.upper())
    except ValueError:
        raise ValueError(f"unknown value {name!r}") from None


def _origin(options: t.Options) -> int:
    return {"headless": pb.SESSION_ORIGIN_HEADLESS,
            "interactive": pb.SESSION_ORIGIN_INTERACTIVE}[options.origin]


def _run_limits(options: t.Options) -> dict[str, Any]:
    """CreateSessionRequest's per-stream run limits (max_steps, plugin_options)."""
    limits: dict[str, Any] = {}
    if options.max_steps is not None:
        if options.max_steps < 0:
            raise ValueError("max_steps must be >= 0 (0 = the preset's steps)")
        limits["max_steps"] = options.max_steps
    if options.plugin_options:
        encoded = {}
        for plugin, value in options.plugin_options.items():
            if isinstance(value, str):
                encoded[plugin] = value  # already a JSON object as text
            elif isinstance(value, dict):
                encoded[plugin] = json.dumps(value)
            else:
                raise TypeError(f"plugin_options[{plugin!r}] must be a dict or JSON text")
        limits["plugin_options"] = encoded
    return limits


def _project_root(cwd: str | os.PathLike[str] | None) -> str:
    return str(Path(cwd).resolve() if cwd is not None else Path.cwd())


class MinimalClient:
    """A connection to a minimal server.

        async with MinimalClient(Options(...)) as client:
            async with await client.create_session() as session:
                await session.query("hello")
                async for message in session.receive_response():
                    ...

    Options given here are the defaults for every session the client opens;
    each factory method takes overrides.
    """

    def __init__(self, options: t.Options | None = None) -> None:
        self.options = options or t.Options()
        self.target = _paths.resolve_target(self.options.server)
        self.server_info: ServerInfo | None = None
        self._channel: grpc.aio.Channel | None = None
        self._stub: pb_grpc.SessionServiceStub = None  # type: ignore[assignment]
        self._presence: Any = None  # the held Presence call
        self._presence_task: asyncio.Task[None] | None = None
        self._sessions: list[Session] = []
        self.tool_host: ToolHost | None = None
        self._connect_lock = asyncio.Lock()

    # --- connection -----------------------------------------------------------

    async def connect(self) -> MinimalClient:
        """Connect (starting a local server if allowed) and hold the server.

        As the 1.2 client does: reach or spawn a server, hold its Presence
        stream for the client's lifetime (the server stays up while a client
        holds it), then check its build. A server that is shutting down hands
        over to the next one (at most twice). Idempotent and all-or-nothing:
        a failure leaves the client unconnected, and a later call retries.
        """
        async with self._connect_lock:
            if self._channel is not None:
                return self
            toolsets = self._served_toolsets(self.options)  # validate before any I/O
            budget_end = asyncio.get_running_loop().time() + _transport.STARTUP_TIMEOUT
            for handovers in range(_transport.MAX_HANDOVERS + 1):
                spawned = await _transport.ensure_server(
                    self.target, autospawn=self.options.autospawn,
                    server_bin=self.options.server_bin)
                self._channel = _transport.make_channel(self.target)
                self._stub = pb_grpc.SessionServiceStub(self._channel)
                try:
                    self._presence = await _transport.hold_presence(self._stub)
                    break
                except _transport.ServerDraining as draining:
                    await self._drop_channel()
                    if spawned or handovers == _transport.MAX_HANDOVERS:
                        raise ServerUnavailable(
                            f"the server at {self.target} turned this client away "
                            f"({draining or 'shutting down'})") from None
                    await _transport.wait_for_next_server(
                        self.target, time.monotonic()
                        + max(0.0, budget_end - asyncio.get_running_loop().time()))
                except BaseException:
                    await self._drop_channel()
                    raise
            try:
                self._presence_task = asyncio.create_task(self._hold(), name="minimal-presence")
                info = await _transport.check_server(self._stub)
                if info is not None:
                    self.server_info = ServerInfo(info.version, info.abi_tag, info.pid)
                if toolsets:
                    self.tool_host = ToolHost(self, toolsets)
                    await self.tool_host.start()
            except BaseException:
                self.tool_host = None
                await self.close()
                raise
        return self

    async def _hold(self) -> None:
        """Keep reading Presence; its end means the server went away."""
        try:
            while True:
                event = await self._presence.read()
                if event is grpc.aio.EOF:
                    break
        except asyncio.CancelledError:
            raise
        except grpc.aio.AioRpcError as error:
            if error.code() == grpc.StatusCode.CANCELLED:
                return
            log.warning("minimal_sdk: lost the server's presence stream: %s", error.details())
            return
        log.warning("minimal_sdk: the server ended this client's presence")

    async def _drop_channel(self) -> None:
        if self._presence is not None:
            self._presence.cancel()
            self._presence = None
        if self._channel is not None:
            channel, self._channel = self._channel, None
            self._stub = None  # type: ignore[assignment]
            await channel.close()

    @staticmethod
    def _served_toolsets(options: t.Options) -> list[Toolset]:
        found: dict[str, Toolset] = {}
        candidates = list(options.toolsets)
        if isinstance(options.agent, AgentDefinition):
            candidates += [ts for ts in options.agent.toolsets if isinstance(ts, Toolset)]
        for toolset in candidates:
            if not isinstance(toolset, Toolset):
                raise TypeError(f"Options.toolsets takes Toolset objects, got {toolset!r}")
            other = found.get(toolset.name)
            if other is not None and other is not toolset:
                raise ValueError(f"two different toolsets are named {toolset.name!r}")
            found[toolset.name] = toolset
        return list(found.values())

    def _agent_name(self, agent: Any) -> str:
        """A preset name for `agent`, installing an AgentDefinition's preset file."""
        if agent is None:
            return ""
        if isinstance(agent, str):
            return agent
        if not isinstance(agent, AgentDefinition):
            raise TypeError(f"agent must be a preset name or an AgentDefinition, got {agent!r}")
        if _paths.socket_path_of(self.target) is None:
            raise MinimalError(
                "an AgentDefinition is installed as a preset file in the local config dir, "
                f"which a remote server ({self.target}) cannot read: install it there "
                "(AgentDefinition.install(config_dir)) and pass its name instead")
        hosted = self.tool_host.toolsets if self.tool_host else self._served_toolsets(self.options)
        served = {ts.name for ts in hosted}
        missing = [name for name in agent.toolset_names() if name not in served]
        if missing:
            raise MinimalError(
                f"the agent uses toolsets this client does not serve: {', '.join(missing)} "
                "(pass them in Options.toolsets, or as Toolset objects in the "
                "AgentDefinition given to the client)")
        return agent.install()

    async def close(self) -> None:
        """Close every session this client opened (terminating them), then the channel.

        Every step runs even if an earlier one fails; the first failure is
        raised at the end.
        """
        results = await asyncio.gather(*(s.close("terminate") for s in list(self._sessions)),
                                       return_exceptions=True)
        self._sessions.clear()
        try:
            if self.tool_host is not None:
                host, self.tool_host = self.tool_host, None
                await host.close()
        finally:
            if self._presence_task is not None:
                task, self._presence_task = self._presence_task, None
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await self._drop_channel()
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError):
                raise result

    async def __aenter__(self) -> MinimalClient:
        return await self.connect()

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    def _forget(self, session: Session) -> None:
        if session in self._sessions:
            self._sessions.remove(session)

    async def _session_attached(self, session_id: str, *, parent: str | None = None) -> None:
        """Every session this client attaches to (children included) routes its
        SDK tool calls here."""
        if self.tool_host is not None:
            await self.tool_host.bind(session_id)

    async def _session_released(self, session_ids: list[str]) -> None:
        """A closed session (and its children) no longer routes tool calls here."""
        if self.tool_host is not None:
            for session_id in session_ids:
                await self.tool_host.unbind(session_id)

    def _merged(self, options: t.Options | None, overrides: dict[str, Any]) -> t.Options:
        """A session's own copy of its options: changing session.options never
        changes the client's defaults or another session's."""
        base = options or self.options
        return dataclasses.replace(base, **{k: v for k, v in overrides.items() if v is not None})

    async def _unary(self, rpc: str, request: Any, timeout: float = UNARY_TIMEOUT, *,
                     plugin: str | None = None, method: str | None = None) -> Any:
        """Call one unary RPC by name, connecting first if needed.

        Every gRPC failure becomes a MinimalError (see errors.from_rpc).
        """
        if self._channel is None:
            await self.connect()
        try:
            return await getattr(self._stub, rpc)(request, timeout=timeout)
        except grpc.aio.AioRpcError as error:
            raise from_rpc(error, plugin=plugin, method=method) from error

    # --- sessions --------------------------------------------------------------

    async def _open(self, summary: pb.SessionSummary, options: t.Options, *,
                    created: bool, role: Role = Role.OWNER) -> Session:
        """Attach a stream to a session. If anything after the stream opens
        fails, the stream is closed -- terminating the session when this call
        `created` it, detaching otherwise -- before the error propagates."""
        session = Session(self, SessionInfo.from_proto(summary), options, role)
        await session._start()
        self._sessions.append(session)
        try:
            await self._session_attached(session.session_id)
        except BaseException:
            try:
                await session.close("terminate" if created else "detach")
            except Exception:  # noqa: BLE001 -- the original failure is what matters
                pass
            raise
        return session

    async def create_session(self, options: t.Options | None = None, *,
                             agent: str | AgentDefinition | None = None, model: str | None = None,
                             cwd: str | os.PathLike[str] | None = None,
                             name: str | None = None) -> Session:
        """Create a new session (or, when options.resume is set, resume that one)."""
        opts = self._merged(options, {"agent": agent, "model": model, "cwd": cwd, "name": name})
        if opts.resume:
            return await self.resume(opts.resume, opts)
        request = pb.CreateSessionRequest(
            name=opts.name or "", agent_preset=self._agent_name(opts.agent),
            project_root=_project_root(opts.cwd), run_mode=run_mode_for(opts),
            model=opts.model or "", signals=list(opts.signals), origin=_origin(opts),
            **_run_limits(opts))
        response = await self._unary("CreateSession", request, CREATE_TIMEOUT)
        return await self._open(response.session, opts, created=True)

    async def resume(self, session_id: str, options: t.Options | None = None, *,
                     agent: str | AgentDefinition | None = None, model: str | None = None) -> Session:
        """Reopen a stored session, or attach to a live one.

        A stored session's name and project root govern; agent/model, when
        given, replace the stored ones durably. A session that is still live
        on the server (detached, or open in another client) is attached to
        instead -- it keeps running with its own preset, model and run mode,
        except that an explicit `permission_mode` is applied after attaching.
        """
        opts = self._merged(options, {"agent": agent, "model": model})
        request = pb.CreateSessionRequest(
            session_id=session_id, agent_preset=self._agent_name(opts.agent),
            model=opts.model or "", run_mode=run_mode_for(opts), signals=list(opts.signals),
            **_run_limits(opts))  # per stream, like signals: re-supplied on resume
        try:
            response = await self._unary("CreateSession", request, CREATE_TIMEOUT)
        except AlreadyExists:
            return await self.attach(session_id, opts)  # live: attach, don't revive
        return await self._open(response.session, opts, created=False)

    async def attach(self, session_id: str, options: t.Options | None = None) -> Session:
        """Attach to a session that is live on the server, without resuming it."""
        opts = self._merged(options, {})
        summary = await self._unary("GetSession",
                                    pb.GetSessionRequest(session_id=session_id))
        session = await self._open(summary, opts, created=False, role=Role.GUEST)
        if opts.permission_mode is not None:
            try:
                await session.set_permission_mode(opts.permission_mode)
            except BaseException:
                await session.close("detach")
                raise
        return session

    async def fork(self, source_session_id: str, options: t.Options | None = None, *,
                   name: str | None = None, model: str | None = None,
                   agent: str | AgentDefinition | None = None, instruction: str | None = None) -> Session:
        """A new session seeded with the source's transcript (the source is untouched).

        name/model/agent come from the arguments, else from `options` when
        given; otherwise the fork keeps the SOURCE's model and preset (the
        client's default Options do not override them). A non-empty
        `instruction` is submitted as the fork's first turn.
        """
        opts = self._merged(options, {"model": model, "agent": agent, "name": name})
        explicit = options if options is not None else t.Options()
        fork_name = name if name is not None else explicit.name
        fork_model = model if model is not None else explicit.model
        fork_agent = agent if agent is not None else explicit.agent
        request = pb.ForkSessionRequest(
            source_session_id=source_session_id, name=fork_name or "", model=fork_model or "",
            agent_preset=self._agent_name(fork_agent), instruction=instruction or "")
        if opts.permission_mode is not None or opts.can_use_tool is not None:
            request.run_mode = run_mode_for(opts)
        response = await self._unary("ForkSession", request, CREATE_TIMEOUT)
        return await self._open(response.session, opts, created=True)

    async def get_session(self, session_id: str) -> SessionInfo:
        summary = await self._unary("GetSession",
                                    pb.GetSessionRequest(session_id=session_id))
        return SessionInfo.from_proto(summary)

    async def list_sessions(
        self, *, cwd: str | os.PathLike[str] | None = None, all_dirs: bool = False,
        roots_only: bool = False, children_of: str | None = None,
        root_session_id: str | None = None, group_id: str | None = None,
        live_states: list[str] | None = None, outcomes: list[str] | None = None,
        agent_presets: list[str] | None = None, include_pruned: bool = False,
        limit: int = 0,
    ) -> AsyncIterator[SessionInfo]:
        """Stored sessions, most recently active first, paging as it goes.

        Child sessions (launched runs) are listed like any run: roots_only
        hides them, children_of / root_session_id select one parent's runs or
        a whole unit. live_states ("idle", "running", "waiting", "ended",
        "not_live") and outcomes ("none", "done", "failed", "cut_off") filter,
        any of a list, all filters together.
        """
        request = pb.ListSessionsRequest(
            project_root=_project_root(cwd), include_all_dirs=all_dirs, limit=limit,
            roots_only=roots_only, children_of=children_of or "",
            root_session_id=root_session_id or "", group_id=group_id or "",
            include_pruned=include_pruned, agent_presets=list(agent_presets or []),
            live_states=[_enum_value(pb.SessionLiveState, "SESSION_LIVE_STATE_", v)
                         for v in live_states or []],
            outcomes=[_enum_value(pb.SessionOutcome, "SESSION_OUTCOME_", v)
                      for v in outcomes or []])
        while True:
            response = await self._unary("ListSessions", request)
            for summary in response.sessions:
                yield SessionInfo.from_proto(summary)
            # Only next_cursor says whether there is more (a full page can be the last).
            if not response.HasField("next_cursor") or not response.sessions:
                return
            request.before_updated_at = response.next_cursor.updated_at_unix_ms
            request.before_id = response.next_cursor.session_id

    async def delete_session(self, session_id: str, *, keep_launched: bool = False) -> list[str]:
        """Delete a stored session -- and, unless keep_launched, every run it
        launched, recursively. Refused if any of them is live. Returns the
        ids deleted."""
        response = await self._unary("DeleteSession", pb.DeleteSessionRequest(
            session_id=session_id, keep_launched=keep_launched))
        return list(response.deleted_session_ids)

    async def get_messages(
        self, session_id: str, *, limit: int = 0, before_seq: int | None = None,
        after_seq: int | None = None,
    ) -> t.MessagePage:
        """One page of a stored transcript, with the compactions that ran in it.

        Default: the newest page, descending by seq. before_seq: the page
        before it (paging back). after_seq: every row after it, ascending
        (has_more then means newer rows remain). before_seq and after_seq are
        mutually exclusive. limit 0 takes the server's page size.
        """
        if before_seq is not None and after_seq is not None:
            raise ValueError("before_seq and after_seq are mutually exclusive")
        request = pb.GetMessagesRequest(session_id=session_id, limit=limit)
        if before_seq is not None:
            request.before_seq = before_seq
        if after_seq is not None:
            request.after_seq = after_seq
        response = await self._unary("GetMessages", request)
        return t.MessagePage(
            [_convert.stored_message(session_id, m) for m in response.messages],
            response.has_more,
            [_convert.compaction(session_id, c) for c in response.compactions],
            response.pruned)

    # --- catalogs and commands ---------------------------------------------------

    async def list_models(self, *, refresh: bool = False) -> tuple[list[ModelInfo], str]:
        """(models, default_model)."""
        response = await self._unary("ListModels",
                                     pb.ListModelsRequest(refresh_discovery=refresh),
                                     30.0 if refresh else UNARY_TIMEOUT)
        return ([ModelInfo(m.ref, m.context_window_tokens, m.model_name)
                 for m in response.models], response.default_model)

    async def list_agents(self, *, cwd: str | os.PathLike[str] | None = None
                          ) -> tuple[list[AgentPreset], str]:
        """(presets, default_agent_preset), project-local presets included."""
        response = await self._unary("ListAgentPresets",
            pb.ListAgentPresetsRequest(project_root=_project_root(cwd)))
        return ([AgentPreset(p.name, p.description, p.color) for p in response.presets],
                response.default_agent_preset)

    async def list_commands(self, *, cwd: str | os.PathLike[str] | None = None,
                            session_id: str = "") -> list[CommandInfo]:
        response = await self._unary("ListCommands", pb.ListCommandsRequest(
            project_root=_project_root(cwd), session_id=session_id))
        return [CommandInfo(c.name, c.summary,
                            _convert.enum_name(pb.CommandKind, c.kind, "COMMAND_KIND_"),
                            c.runs_beside_turn, c.requires_session, c.sensitive_args)
                for c in response.commands]

    async def run_command(self, name: str, *args: str) -> t.CommandResult:
        """Run a sessionless /-command (one that needs no session, e.g. help)."""
        response = await self._unary("RunSessionlessCommand",
                                     pb.RunSessionlessCommandRequest(
                                         name=name.lstrip("/"),
                                         args=pb.CommandArgs(positional=list(args),
                                                             raw=shlex.join(args))))
        return _convert.command_result("", response.result)

    # --- generic plugin channel --------------------------------------------------

    async def plugin_call(self, plugin: str, method: str, payload: Any = None, *,
                          timeout: float = PLUGIN_CALL_TIMEOUT) -> Any:
        """Call a server plugin's endpoint. JSON in, parsed JSON (or text) out."""
        request = pb.PluginCallRequest(plugin_name=plugin, method=method,
                                       json_payload=json.dumps(payload if payload is not None
                                                               else {}))
        response = await self._unary("PluginCall", request, timeout, plugin=plugin,
                                     method=method)
        return _convert.parse_json(response.payload) if response.payload else None

    async def plugin_subscribe(self, plugin: str, method: str,
                               payload: Any = None) -> AsyncIterator[Any]:
        """Subscribe to a server plugin's pushes; each item is parsed JSON (or text)."""
        if self._channel is None:
            await self.connect()
        request = pb.PluginCallRequest(plugin_name=plugin, method=method,
                                       json_payload=json.dumps(payload if payload is not None
                                                               else {}))
        call = self._stub.PluginSubscribe(request)
        try:
            async for response in call:
                yield _convert.parse_json(response.payload)
        except grpc.aio.AioRpcError as error:
            if error.code() == grpc.StatusCode.CANCELLED:
                return
            raise from_rpc(error, plugin=plugin, method=method) from error
        finally:
            call.cancel()


__all__ = ["MinimalClient", "ServerInfo", "AgentPreset", "ModelInfo", "CommandInfo",
           "RUN_MODES"]
