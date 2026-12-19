"""MinimalClient: one connection to a minimal server."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
from pathlib import Path
from typing import Any, AsyncIterator, Literal

import grpc

from . import _convert, _paths, _transport
from . import types as t
from ._proto.minimal.v1 import session_service_pb2 as pb
from ._proto.minimal.v1 import session_service_pb2_grpc as pb_grpc
from .errors import MinimalError, PluginMissing, PluginRefused, ServerUnavailable
from .presets import AgentDefinition
from .session import RUN_MODES, Session, SessionInfo, run_mode_for
from .tools import ToolHost, Toolset

UNARY_TIMEOUT = 2.0
CREATE_TIMEOUT = 5.0
PLUGIN_CALL_TIMEOUT = 5.0
PING_INTERVAL = 2.0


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
    read_only: bool
    requires_session: bool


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
        self._open_streams = 0
        self._ping_task: asyncio.Task[None] | None = None
        self._sessions: list[Session] = []
        self.tool_host: ToolHost | None = None

    # --- connection -----------------------------------------------------------

    async def connect(self) -> MinimalClient:
        if self._channel is not None:
            return self
        await _transport.ensure_server(self.target, autospawn=self.options.autospawn,
                                       server_bin=self.options.server_bin)
        self._channel = _transport.make_channel(self.target)
        self._stub = pb_grpc.SessionServiceStub(self._channel)
        info = await _transport.check_server(self._stub)
        if info is not None:
            self.server_info = ServerInfo(info.version, info.abi_tag, info.pid)
        self._ping_task = asyncio.create_task(self._ping_loop(), name="minimal-ping")
        toolsets = self._served_toolsets(self.options)
        if toolsets:
            self.tool_host = ToolHost(self, toolsets)
            try:
                await self.tool_host.start()
            except BaseException:
                self.tool_host = None
                await self.close()
                raise
        return self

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
        served = {ts.name for ts in (self.tool_host.toolsets if self.tool_host else [])}
        missing = [name for name in agent.toolset_names() if name not in served]
        if missing:
            raise MinimalError(
                f"the agent uses toolsets this client does not serve: {', '.join(missing)} "
                "(pass them in Options.toolsets, or as Toolset objects in the "
                "AgentDefinition given to the client)")
        return agent.install()

    async def close(self) -> None:
        """Close every session this client opened (terminating them), then the channel."""
        for session in list(self._sessions):
            await session.close("terminate")
        if self.tool_host is not None:
            await self.tool_host.close()
            self.tool_host = None
        if self._ping_task is not None:
            self._ping_task.cancel()
            self._ping_task = None
        if self._channel is not None:
            await self._channel.close()
            self._channel = None

    async def __aenter__(self) -> MinimalClient:
        return await self.connect()

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def _ping_loop(self) -> None:
        # Presence heartbeat: only needed while we hold no stream, so the
        # server's idle reaper does not take "no attached streams" for "nobody here".
        while True:
            await asyncio.sleep(PING_INTERVAL)
            if self._open_streams == 0:
                try:
                    await self._stub.Ping(pb.PingRequest(), timeout=1.0)
                except grpc.aio.AioRpcError:
                    pass

    def _stream_opened(self) -> None:
        self._open_streams += 1

    def _stream_closed(self) -> None:
        self._open_streams = max(0, self._open_streams - 1)

    def _forget(self, session: Session) -> None:
        if session in self._sessions:
            self._sessions.remove(session)

    async def _session_attached(self, session_id: str, *, parent: str | None = None) -> None:
        """Every session this client attaches to (children included) routes its
        SDK tool calls here."""
        if self.tool_host is not None:
            await self.tool_host.bind(session_id)

    def _merged(self, options: t.Options | None, overrides: dict[str, Any]) -> t.Options:
        base = options or self.options
        fields = {k: v for k, v in overrides.items() if v is not None}
        return dataclasses.replace(base, **fields) if fields else base

    async def _unary(self, method: Any, request: Any, timeout: float = UNARY_TIMEOUT) -> Any:
        if self._channel is None:
            await self.connect()
        try:
            return await method(request, timeout=timeout)
        except grpc.aio.AioRpcError as error:
            if error.code() == grpc.StatusCode.UNAVAILABLE:
                raise ServerUnavailable(error.details()) from error
            raise

    # --- sessions --------------------------------------------------------------

    async def _open(self, summary: pb.SessionSummary, options: t.Options) -> Session:
        session = Session(self, SessionInfo.from_proto(summary), options)
        await session._start()
        self._sessions.append(session)
        await self._session_attached(session.session_id)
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
            model=opts.model or "", signals=list(opts.signals))
        response = await self._unary(self._stub.CreateSession, request, CREATE_TIMEOUT)
        return await self._open(response.session, opts)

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
            model=opts.model or "", run_mode=run_mode_for(opts), signals=list(opts.signals))
        try:
            response = await self._unary(self._stub.CreateSession, request, CREATE_TIMEOUT)
        except grpc.aio.AioRpcError as error:
            if error.code() != grpc.StatusCode.ALREADY_EXISTS:
                raise
            return await self.attach(session_id, opts)
        return await self._open(response.session, opts)

    async def attach(self, session_id: str, options: t.Options | None = None) -> Session:
        """Attach to a session that is live on the server, without resuming it."""
        opts = options or self.options
        summary = await self._unary(self._stub.GetSession,
                                    pb.GetSessionRequest(session_id=session_id))
        session = await self._open(summary, opts)
        if opts.permission_mode is not None:
            await session.set_permission_mode(opts.permission_mode)
        return session

    async def fork(self, source_session_id: str, options: t.Options | None = None, *,
                   name: str | None = None, model: str | None = None,
                   agent: str | AgentDefinition | None = None, instruction: str | None = None) -> Session:
        """A new session seeded with the source's transcript (the source is untouched).

        A non-empty `instruction` is submitted as the fork's first turn.
        """
        opts = self._merged(options, {"model": model, "agent": agent})
        request = pb.ForkSessionRequest(
            source_session_id=source_session_id, name=name or "", model=model or "",
            agent_preset=self._agent_name(agent), instruction=instruction or "")
        if opts.permission_mode is not None or opts.can_use_tool is not None:
            request.run_mode = run_mode_for(opts)
        response = await self._unary(self._stub.ForkSession, request, CREATE_TIMEOUT)
        return await self._open(response.session, opts)

    async def get_session(self, session_id: str) -> SessionInfo:
        summary = await self._unary(self._stub.GetSession,
                                    pb.GetSessionRequest(session_id=session_id))
        return SessionInfo.from_proto(summary)

    async def list_sessions(self, *, cwd: str | os.PathLike[str] | None = None,
                            all_dirs: bool = False, include_subagents: bool = False,
                            limit: int = 0) -> AsyncIterator[SessionInfo]:
        """Stored sessions, most recently active first, paging as it goes."""
        before: tuple[int, str] | None = None
        while True:
            request = pb.ListSessionsRequest(
                project_root=_project_root(cwd), include_all_dirs=all_dirs,
                include_subagents=include_subagents, limit=limit)
            if before is not None:
                request.before_updated_at, request.before_id = before
            response = await self._unary(self._stub.ListSessions, request)
            if not response.sessions:
                return
            for summary in response.sessions:
                yield SessionInfo.from_proto(summary)
            last = response.sessions[-1]
            before = (last.updated_at_unix_ms, last.session_id)
            if limit and len(response.sessions) < limit:
                return

    async def delete_session(self, session_id: str) -> None:
        await self._unary(self._stub.DeleteSession,
                          pb.DeleteSessionRequest(session_id=session_id))

    async def get_messages(
        self, session_id: str, *, limit: int = 0, before_seq: int | None = None,
        after_seq: int | None = None,
    ) -> tuple[list[t.StoredMessage], bool]:
        """One page of a stored transcript: (messages, has_more).

        Default: the newest page, descending by seq. after_seq: the rows after
        it, ascending (has_more then means newer rows remain).
        """
        request = pb.GetMessagesRequest(session_id=session_id, limit=limit)
        if before_seq is not None:
            request.before_seq = before_seq
        if after_seq is not None:
            request.after_seq = after_seq
        response = await self._unary(self._stub.GetMessages, request)
        return ([_convert.stored_message(session_id, m) for m in response.messages],
                response.has_more)

    # --- catalogs and commands ---------------------------------------------------

    async def list_models(self, *, refresh: bool = False) -> tuple[list[ModelInfo], str]:
        """(models, default_model)."""
        response = await self._unary(self._stub.ListModels,
                                     pb.ListModelsRequest(refresh_discovery=refresh),
                                     30.0 if refresh else UNARY_TIMEOUT)
        return ([ModelInfo(m.ref, m.context_window_tokens, m.model_name)
                 for m in response.models], response.default_model)

    async def list_agents(self, *, cwd: str | os.PathLike[str] | None = None
                          ) -> tuple[list[AgentPreset], str]:
        """(presets, default_agent_preset), project-local presets included."""
        response = await self._unary(
            self._stub.ListAgentPresets,
            pb.ListAgentPresetsRequest(project_root=_project_root(cwd)))
        return ([AgentPreset(p.name, p.description, p.color) for p in response.presets],
                response.default_agent_preset)

    async def list_commands(self, *, cwd: str | os.PathLike[str] | None = None,
                            session_id: str = "") -> list[CommandInfo]:
        response = await self._unary(self._stub.ListCommands, pb.ListCommandsRequest(
            project_root=_project_root(cwd), session_id=session_id))
        return [CommandInfo(c.name, c.summary,
                            _convert.enum_name(pb.CommandKind, c.kind, "COMMAND_KIND_"),
                            c.read_only, c.requires_session) for c in response.commands]

    async def run_command(self, name: str, *args: str) -> t.CommandResult:
        """Run a sessionless /-command (one that needs no session, e.g. help)."""
        response = await self._unary(self._stub.RunSessionlessCommand,
                                     pb.RunSessionlessCommandRequest(
                                         name=name.lstrip("/"),
                                         args=pb.CommandArgs(positional=list(args),
                                                             raw=" ".join(args))))
        r = response.result
        return t.CommandResult("", r.request_id,
                               _convert.enum_name(pb.CommandStatus, r.status, "COMMAND_STATUS_"),
                               r.message, r.submitted_turn)

    # --- generic plugin channel --------------------------------------------------

    async def plugin_call(self, plugin: str, method: str, payload: Any = None, *,
                          timeout: float = PLUGIN_CALL_TIMEOUT) -> Any:
        """Call a server plugin's endpoint. JSON in, parsed JSON (or text) out."""
        request = pb.PluginCallRequest(plugin_name=plugin, method=method,
                                       json_payload=json.dumps(payload if payload is not None
                                                               else {}))
        try:
            response = await self._unary(self._stub.PluginCall, request, timeout)
        except grpc.aio.AioRpcError as error:
            raise _plugin_error(plugin, method, error) from error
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
            raise _plugin_error(plugin, method, error) from error
        finally:
            call.cancel()


def _plugin_error(plugin: str, method: str, error: grpc.aio.AioRpcError) -> Exception:
    code = error.code()
    if code == grpc.StatusCode.NOT_FOUND:
        return PluginMissing(f"server plugin {plugin!r} has no method {method!r} "
                             f"(is the plugin installed and enabled?): {error.details()}")
    if code == grpc.StatusCode.FAILED_PRECONDITION:
        return PluginRefused(error.details() or f"{plugin}.{method} refused")
    if code == grpc.StatusCode.UNAVAILABLE:
        return ServerUnavailable(error.details())
    return error


__all__ = ["MinimalClient", "ServerInfo", "AgentPreset", "ModelInfo", "CommandInfo",
           "RUN_MODES"]
