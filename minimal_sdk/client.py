"""MinimalClient: one connection to a minimal server."""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
import logging
import os
import shlex
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import grpc

from . import _convert, _paths, _transport
from . import types as t
from ._proto.minimal.v1 import session_service_pb2 as pb
from ._proto.minimal.v1 import session_service_pb2_grpc as pb_grpc
from ._scope import Role
from .errors import AlreadyExists, MinimalError, ServerUnavailable, from_rpc
from .presets import AgentDefinition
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
    display_name: str = ""  # the name to show (the file stem is `name`); "" = use name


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


def _member(m: pb.SessionStatus) -> t.MemberStatus:
    return t.MemberStatus(
        m.session_id,
        m.launched_by_session_id,
        m.root_session_id,
        m.depth,
        m.group_id,
        m.project_root,
        m.name,
        m.agent_preset,
        m.agent_preset_display_name,
        m.model,
        _convert.enum_name(pb.SessionLiveState, m.live_state, "SESSION_LIVE_STATE_"),
        m.pending_prompt_kind,
        m.pending_prompt_request_id,
        m.paused,
        m.opened_at_unix_ms,
        m.ended_at_unix_ms,
    )


def _group(g: pb.GroupSummary) -> t.GroupInfo:
    options = {k: _convert.parse_json(v) for k, v in g.plugin_options.items()}
    return t.GroupInfo(
        g.group_id,
        g.name,
        g.project_root,
        g.tool,
        g.status,
        g.title,
        g.title_source,
        g.output_path,
        g.retention_class,
        g.launched_by_session_id,
        g.member_count,
        g.failed_count,
        g.live_count,
        g.created_at_unix_ms,
        g.last_activity_unix_ms,
        g.deleted_at_unix_ms,
        options,
    )


def _encode_options(options: dict[str, Any] | None) -> dict[str, str]:
    """plugin_options' wire shape: plugin -> a JSON object as text.

    Each value must be an object (a dict, or JSON text of one): the server
    refuses anything else. To remove a key on update, send it as None inside
    the plugin's object -- {"cost-tracker": {"max_usd": None}}.
    """
    out: dict[str, str] = {}
    for plugin, value in (options or {}).items():
        if value is None:
            raise TypeError(
                f"plugin_options[{plugin!r}] is None; the server takes an object per "
                f"plugin -- to remove a key on update, pass {{{plugin!r}: {{'key': None}}}}"
            )
        if isinstance(value, str):
            out[plugin] = value
        elif isinstance(value, dict):
            out[plugin] = json.dumps(value)
        else:
            raise TypeError(f"plugin_options[{plugin!r}] must be a dict or JSON text")
    return out


def _plugin_option(options: dict[str, Any], plugin: str) -> dict[str, Any]:
    """One plugin's options as a dict to extend (they may be given as JSON text)."""
    value = options.get(plugin)
    if value is None:
        return {}
    if isinstance(value, str):
        parsed = json.loads(value)
        if not isinstance(parsed, dict):
            raise TypeError(f"plugin_options[{plugin!r}] must be a JSON object")
        return parsed
    if isinstance(value, dict):
        return dict(value)
    raise TypeError(f"plugin_options[{plugin!r}] must be a dict or JSON text")


_List = list  # Groups.list shadows the builtin inside the class


class Groups:
    """Run groups: the sessions of one fan-out, with one status, title and
    shared plugin options (e.g. a group budget) that every member inherits."""

    def __init__(self, client: MinimalClient) -> None:
        self._client = client

    async def create(
        self,
        name: str = "",
        *,
        title: str | None = None,
        budget_usd: float | None = None,
        plugin_options: dict[str, Any] | None = None,
        idempotency_key: str = "",
        retention: str = "",
        cwd: str | os.PathLike[str] | None = None,
        tool: str = "sdk",
        launched_by: str = "",
    ) -> tuple[t.GroupInfo, bool]:
        """Create a group (or, with an idempotency_key already used, return
        that one): (group, created). budget_usd caps the whole group's spend
        (cost-tracker's group_max_usd)."""
        options = dict(plugin_options or {})
        if budget_usd is not None:
            cost = _plugin_option(options, "cost-tracker")
            cost["group_max_usd"] = budget_usd
            options["cost-tracker"] = cost
        request = pb.CreateGroupRequest(
            name=name,
            project_root=_project_root(cwd),
            tool=tool,
            idempotency_key=idempotency_key,
            retention_class=retention,
            launched_by_session_id=launched_by,
            plugin_options=_encode_options(options),
        )
        if title is not None:
            request.title = title
        response = await self._client._unary("CreateGroup", request)
        return _group(response.group), response.created

    async def get(self, ref: str, *, cwd: str | os.PathLike[str] | None = None) -> t.GroupInfo:
        """A group by id, name, or "name@/project"."""
        return _group(
            await self._client._unary(
                "GetGroup", pb.GroupRef(ref=ref, project_root=_project_root(cwd))
            )
        )

    async def list(
        self,
        *,
        cwd: str | os.PathLike[str] | None = None,
        all_dirs: bool = False,
        include_deleted: bool = False,
        limit: int = 0,
    ) -> AsyncIterator[t.GroupInfo]:
        """Groups, most recently active first, paging as it goes."""
        request = pb.ListGroupsRequest(
            project_root=_project_root(cwd),
            include_all_dirs=all_dirs,
            include_deleted=include_deleted,
            limit=limit,
        )
        while True:
            response = await self._client._unary("ListGroups", request)
            for group in response.groups:
                yield _group(group)
            if not response.HasField("next_cursor") or not response.groups:
                return
            request.before_last_activity = response.next_cursor.last_activity_unix_ms
            request.before_id = response.next_cursor.group_id

    async def update(
        self,
        ref: str,
        *,
        name: str | None = None,
        title: str | None = None,
        status: str | None = None,
        retention: str | None = None,
        budget_usd: float | None = None,
        plugin_options: dict[str, Any] | None = None,
        add_session_ids: _List[str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> t.GroupInfo:
        """Change what is given. plugin_options merge per plugin, key by key: a
        key given as None is removed ({"cost-tracker": {"max_usd": None}})."""
        options = dict(plugin_options or {})
        if budget_usd is not None:
            cost = _plugin_option(options, "cost-tracker")
            cost["group_max_usd"] = budget_usd
            options["cost-tracker"] = cost
        request = pb.UpdateGroupRequest(
            group=pb.GroupRef(ref=ref, project_root=_project_root(cwd)),
            add_session_ids=list(add_session_ids or []),
            plugin_options=_encode_options(options),
        )
        for field_name, value in (
            ("name", name),
            ("title", title),
            ("status", status),
            ("retention_class", retention),
        ):
            if value is not None:
                setattr(request, field_name, value)
        return _group(await self._client._unary("UpdateGroup", request))

    async def delete(self, ref: str, *, cwd: str | os.PathLike[str] | None = None) -> _List[str]:
        """Delete a group and its sessions (refused while any is live); the ids deleted."""
        response = await self._client._unary(
            "DeleteGroup", pb.GroupRef(ref=ref, project_root=_project_root(cwd))
        )
        return list(response.deleted_session_ids)


def _totals(body: dict[str, Any]) -> t.CostTotals:
    return t.CostTotals(
        session_id=body.get("session_id", ""),
        group_id=body.get("group_id", ""),
        cost=float(body.get("total_cost", 0.0)),
        cost_known=bool(body.get("total_cost_known", True)),
        turns=int(body.get("turns", 0)),
        currency=body.get("currency", "USD"),
        in_flight=bool(body.get("in_flight", False)),
        models=list(body.get("models", [])),
        raw=body,
    )


class Costs:
    """cost-tracker's totals: a session with its subagents, or a run group."""

    def __init__(self, client: MinimalClient) -> None:
        self._client = client

    async def totals(
        self, session_id: str | None = None, *, group: str | None = None
    ) -> t.CostTotals:
        if (session_id is None) == (group is None):
            raise ValueError("totals takes a session_id or a group, not both")
        payload = {"session_id": session_id} if session_id is not None else {"group": group}
        return _totals(await self._client.plugin_call("cost-tracker", "totals", payload))

    async def subscribe(self, session_id: str | None = None) -> AsyncIterator[t.CostTotals]:
        """Totals as they change (every session's, or one session's, its
        ancestors' pushes included when a child spends)."""
        async for push in self._client.plugin_subscribe("cost-tracker", "totals"):
            if not isinstance(push, dict) or push.get("type") != "totals":
                continue
            if session_id is not None and push.get("session_id") != session_id:
                continue
            yield _totals(push)


class Trust:
    """Whether a project directory's own content loads (AGENTS.md, .minimal/).

    An untrusted directory's sessions run without them. The SDK never trusts
    a directory on its own: deciding is the user's call.
    """

    def __init__(self, client: MinimalClient) -> None:
        self._client = client

    async def _call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        answer = await self._client.plugin_call("trust", method, payload)
        if not isinstance(answer, dict):
            raise MinimalError(f"trust {method}: expected an object, got {answer!r}")
        if "error" in answer:
            raise MinimalError(f"trust {method}: {answer['error']}")
        return answer

    async def status(self, cwd: str | os.PathLike[str] | None = None) -> t.TrustStatus:
        a = await self._call("status", {"project_root": _project_root(cwd)})
        return t.TrustStatus(
            a.get("mode", ""), a.get("root", ""), a.get("decision", ""), a.get("found", "")
        )

    async def decide(self, cwd: str | os.PathLike[str] | None, trust: bool) -> str:
        """Record the user's answer for the directory; returns the decision."""
        a = await self._call("decide", {"project_root": _project_root(cwd), "trust": trust})
        return str(a.get("decision", ""))


def _enum_value(enum: Any, prefix: str, name: str) -> Any:
    try:
        return enum.Value(prefix + name.upper())
    except ValueError:
        raise ValueError(f"unknown value {name!r}") from None


def _origin(options: t.Options) -> Any:
    return {"headless": pb.SESSION_ORIGIN_HEADLESS, "interactive": pb.SESSION_ORIGIN_INTERACTIVE}[
        options.origin
    ]


def _run_limits(options: t.Options) -> dict[str, Any]:
    """CreateSessionRequest's per-stream run limits (max_steps, plugin_options)."""
    limits: dict[str, Any] = {}
    plugin_options = dict(options.plugin_options)
    if options.budget_usd is not None:
        if options.budget_usd < 0:
            raise ValueError("budget_usd must be >= 0 (0 = no budget for this run)")
        cost = _plugin_option(plugin_options, "cost-tracker")
        cost["max_usd"] = options.budget_usd
        plugin_options["cost-tracker"] = cost
    if options.max_steps is not None:
        if options.max_steps < 0:
            raise ValueError("max_steps must be >= 0 (0 = the preset's steps)")
        limits["max_steps"] = options.max_steps
    if plugin_options:
        encoded = {}
        for plugin, value in plugin_options.items():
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
        self._stub: Any = None  # a SessionServiceStub once connected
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
            # ONE budget for reaching a server, handovers included, as
            # ConnectAndHold has: every wait for a server to come up or to go
            # is clipped to what is left of it.
            budget_end = time.monotonic() + _transport.STARTUP_TIMEOUT
            for handovers in range(_transport.MAX_HANDOVERS + 1):
                spawned = await _transport.ensure_server(
                    self.target,
                    autospawn=self.options.autospawn,
                    server_bin=self.options.server_bin,
                    deadline=budget_end,
                )
                # Which server a refusal below can come from: this socket file
                # or a later one -- never a successor bound after the hold.
                reached = _transport.socket_file_id(_paths.socket_path_of(self.target))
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
                            f"({draining or 'shutting down'})"
                        ) from None
                    await _transport.wait_for_next_server(self.target, budget_end, reached)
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
                # close() closes the tool host too: a start() that was
                # cancelled mid-way leaves its subscription task running.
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
            self._stub = None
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
                "(AgentDefinition.install(config_dir)) and pass its name instead"
            )
        hosted = self.tool_host.toolsets if self.tool_host else self._served_toolsets(self.options)
        served = {ts.name for ts in hosted}
        missing = [name for name in agent.toolset_names() if name not in served]
        if missing:
            raise MinimalError(
                f"the agent uses toolsets this client does not serve: {', '.join(missing)} "
                "(pass them in Options.toolsets, or as Toolset objects in the "
                "AgentDefinition given to the client)"
            )
        return agent.install()

    async def close(self) -> None:
        """Close every session this client has open, then the channel.

        Sessions this client created or resumed are terminated. Sessions it
        joined -- attach(), a resume() of a live session, a watched session
        (promoted or not) -- are detached: another client may be driving them.
        Every step runs even if an earlier one fails; the first failure is
        raised at the end.
        """
        results = await asyncio.gather(
            *(
                s.close("detach" if s.role is Role.GUEST else "terminate")
                for s in list(self._sessions)
            ),
            return_exceptions=True,
        )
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
        merged = dataclasses.replace(base, **{k: v for k, v in overrides.items() if v is not None})
        # The mutable fields too: replace() alone would share them, and a
        # plugin's own options dict is as mutable as the outer one.
        merged.plugin_options = copy.deepcopy(merged.plugin_options)
        merged.signals = list(merged.signals)
        merged.toolsets = list(merged.toolsets)
        return merged

    async def _unary(
        self,
        rpc: str,
        request: Any,
        timeout: float = UNARY_TIMEOUT,
        *,
        plugin: str | None = None,
        method: str | None = None,
    ) -> Any:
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

    async def _open(
        self,
        summary: pb.SessionSummary,
        options: t.Options,
        *,
        created: bool,
        role: Role = Role.OWNER,
    ) -> Session:
        """Attach a stream to a session. If anything after the stream opens
        fails, the stream is closed -- terminating the session when this call
        `created` it, detaching otherwise -- before the error propagates."""
        session = Session(self, SessionInfo.from_proto(summary), options, role)
        try:
            await session._start()
        except BaseException:
            if created:
                await self._discard(summary.session_id)
            raise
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

    async def _discard(self, session_id: str) -> None:
        """Best effort: remove a session this client just created and cannot
        use, so a failure after its creation leaves nothing behind."""
        try:
            await self._unary("DeleteSession", pb.DeleteSessionRequest(session_id=session_id))
        except Exception as error:  # noqa: BLE001 -- the original failure is what matters
            log.warning(
                "minimal_sdk: could not remove session %s after a failed open: %s",
                session_id,
                error,
            )

    async def create_session(
        self,
        options: t.Options | None = None,
        *,
        agent: str | AgentDefinition | None = None,
        model: str | None = None,
        cwd: str | os.PathLike[str] | None = None,
        name: str | None = None,
    ) -> Session:
        """Create a new session (or, when options.resume is set, resume that one)."""
        opts = self._merged(options, {"agent": agent, "model": model, "cwd": cwd, "name": name})
        if opts.resume:
            return await self.resume(opts.resume, opts)
        request = pb.CreateSessionRequest(
            name=opts.name or "",
            agent_preset=self._agent_name(opts.agent),
            project_root=_project_root(opts.cwd),
            run_mode=run_mode_for(opts),
            model=opts.model or "",
            signals=list(opts.signals),
            origin=_origin(opts),
            retention_class=opts.retention or "",
            group=opts.group or "",
            launched_by_session_id=opts.launched_by or "",
            **_run_limits(opts),
        )
        response = await self._unary("CreateSession", request, CREATE_TIMEOUT)
        return await self._open(response.session, opts, created=True)

    async def resume(
        self,
        session_id: str,
        options: t.Options | None = None,
        *,
        agent: str | AgentDefinition | None = None,
        model: str | None = None,
    ) -> Session:
        """Reopen a stored session, or attach to a live one.

        A stored session's name and project root govern; agent/model, when
        given, replace the stored ones durably. A session that is still live
        on the server (detached, or open in another client) is attached to
        instead -- it keeps running with its own preset, model and run mode,
        except that an explicit `permission_mode` is applied after attaching.
        """
        opts = self._merged(options, {"agent": agent, "model": model})
        request = pb.CreateSessionRequest(
            session_id=session_id,
            agent_preset=self._agent_name(opts.agent),
            model=opts.model or "",
            run_mode=run_mode_for(opts),
            signals=list(opts.signals),
            group=opts.group or "",
            **_run_limits(opts),
        )  # per stream, like signals: re-supplied on resume
        try:
            response = await self._unary("CreateSession", request, CREATE_TIMEOUT)
        except AlreadyExists:
            return await self.attach(session_id, opts)  # live: attach, don't revive
        return await self._open(response.session, opts, created=False)

    async def attach(self, session_id: str, options: t.Options | None = None) -> Session:
        """Attach to a session that is live on the server, without resuming it."""
        opts = self._merged(options, {})
        summary = await self._unary("GetSession", pb.GetSessionRequest(session_id=session_id))
        session = await self._open(summary, opts, created=False, role=Role.GUEST)
        if opts.permission_mode is not None:
            try:
                await session.set_permission_mode(opts.permission_mode)
            except BaseException:
                await session.close("detach")
                raise
        return session

    async def fork(
        self,
        source_session_id: str,
        options: t.Options | None = None,
        *,
        name: str | None = None,
        model: str | None = None,
        agent: str | AgentDefinition | None = None,
        instruction: str | None = None,
    ) -> Session:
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
            source_session_id=source_session_id,
            name=fork_name or "",
            model=fork_model or "",
            agent_preset=self._agent_name(fork_agent),
            instruction=instruction or "",
        )
        if opts.permission_mode is not None or opts.can_use_tool is not None:
            request.run_mode = run_mode_for(opts)
        response = await self._unary("ForkSession", request, CREATE_TIMEOUT)
        summary = response.session
        if opts.retention is not None:
            # ForkSessionRequest carries no retention class (a fork defaults to
            # its own); apply the requested one before anything runs in it.
            try:
                summary = await self._unary(
                    "UpdateSession",
                    pb.UpdateSessionRequest(
                        session_id=summary.session_id, retention_class=opts.retention
                    ),
                )
            except BaseException:
                await self._discard(response.session.session_id)
                raise
        return await self._open(summary, opts, created=True)

    async def get_session(self, session_id: str) -> SessionInfo:
        summary = await self._unary("GetSession", pb.GetSessionRequest(session_id=session_id))
        return SessionInfo.from_proto(summary)

    async def list_sessions(
        self,
        *,
        cwd: str | os.PathLike[str] | None = None,
        all_dirs: bool = False,
        roots_only: bool = False,
        children_of: str | None = None,
        root_session_id: str | None = None,
        group_id: str | None = None,
        live_states: list[str] | None = None,
        outcomes: list[str] | None = None,
        agent_presets: list[str] | None = None,
        include_pruned: bool = False,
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
            project_root=_project_root(cwd),
            include_all_dirs=all_dirs,
            limit=limit,
            roots_only=roots_only,
            children_of=children_of or "",
            root_session_id=root_session_id or "",
            group_id=group_id or "",
            include_pruned=include_pruned,
            agent_presets=list(agent_presets or []),
            live_states=[
                _enum_value(pb.SessionLiveState, "SESSION_LIVE_STATE_", v)
                for v in live_states or []
            ],
            outcomes=[
                _enum_value(pb.SessionOutcome, "SESSION_OUTCOME_", v) for v in outcomes or []
            ],
        )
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
        response = await self._unary(
            "DeleteSession",
            pb.DeleteSessionRequest(session_id=session_id, keep_launched=keep_launched),
        )
        return list(response.deleted_session_ids)

    async def get_messages(
        self,
        session_id: str,
        *,
        limit: int = 0,
        before_seq: int | None = None,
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
            response.pruned,
        )

    # --- catalogs and commands ---------------------------------------------------

    async def list_models(self, *, refresh: bool = False) -> tuple[list[ModelInfo], str]:
        """(models, default_model)."""
        response = await self._unary(
            "ListModels",
            pb.ListModelsRequest(refresh_discovery=refresh),
            30.0 if refresh else UNARY_TIMEOUT,
        )
        return (
            [ModelInfo(m.ref, m.context_window_tokens, m.model_name) for m in response.models],
            response.default_model,
        )

    async def list_agents(
        self, *, cwd: str | os.PathLike[str] | None = None
    ) -> tuple[list[AgentPreset], str]:
        """(presets, default_agent_preset), project-local presets included."""
        response = await self._unary(
            "ListAgentPresets", pb.ListAgentPresetsRequest(project_root=_project_root(cwd))
        )
        return (
            [AgentPreset(p.name, p.description, p.color, p.display_name) for p in response.presets],
            response.default_agent_preset,
        )

    async def list_commands(
        self, *, cwd: str | os.PathLike[str] | None = None, session_id: str = ""
    ) -> list[CommandInfo]:
        response = await self._unary(
            "ListCommands",
            pb.ListCommandsRequest(project_root=_project_root(cwd), session_id=session_id),
        )
        return [
            CommandInfo(
                c.name,
                c.summary,
                _convert.enum_name(pb.CommandKind, c.kind, "COMMAND_KIND_"),
                c.runs_beside_turn,
                c.requires_session,
                c.sensitive_args,
            )
            for c in response.commands
        ]

    async def run_command(self, name: str, *args: str) -> t.CommandResult:
        """Run a sessionless /-command (one that needs no session, e.g. help)."""
        response = await self._unary(
            "RunSessionlessCommand",
            pb.RunSessionlessCommandRequest(
                name=name.lstrip("/"),
                args=pb.CommandArgs(positional=list(args), raw=shlex.join(args)),
            ),
        )
        return _convert.command_result("", response.result)

    # --- monitoring ----------------------------------------------------------------

    async def watch(self, session_id: str, options: t.Options | None = None) -> Session:
        """Follow a live session read-only (an observer, like `minimal watch`).

        It sees everything a driver does, answers nothing, does not block a
        resume elsewhere and follows the session across one (a ResyncRequired
        with reason "resumed", not an end). Writes raise ReadOnly until
        `await session.promote()`. Closing it always detaches.

        Returns once the server has the observer (its first event, the
        late_attach notice, has arrived -- at most WATCH_SYNC_TIMEOUT): the
        server replays nothing to an observer, so a turn that ran before then
        would otherwise be missed.
        """
        from .session import WATCH_SYNC_TIMEOUT

        opts = self._merged(options, {})
        summary = await self._unary("GetSession", pb.GetSessionRequest(session_id=session_id))
        session = Session(self, SessionInfo.from_proto(summary), opts, Role.GUEST, observer=True)
        await session._start()
        self._sessions.append(session)
        try:
            await asyncio.wait_for(session._first_event.wait(), WATCH_SYNC_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning(
                "minimal_sdk: watching %s: the server did not confirm the observer within %.0fs",
                session_id,
                WATCH_SYNC_TIMEOUT,
            )
        return session

    async def watch_status(
        self, *, root_session_id: str | None = None, group: str | None = None
    ) -> AsyncIterator[t.UnitStatus]:
        """The live status of every session in a unit (a root session and all
        it launched) or a run group, as it changes: a UnitStatus after the
        first snapshot and after every change. No transcripts -- to answer a
        member waiting on a prompt, attach() to it and the prompt is replayed.
        """
        if (root_session_id is None) == (group is None):
            raise ValueError("watch_status takes exactly one of root_session_id or group")
        if self._channel is None:
            await self.connect()
        # A oneof: set only the scope given (an empty group_id would select it).
        request = (
            pb.WatchSessionsRequest(root_session_id=root_session_id)
            if root_session_id is not None
            else pb.WatchSessionsRequest(group_id=group)
        )
        call = self._stub.WatchSessions(request)
        members: dict[str, t.MemberStatus] = {}
        truncated = False
        synced = False
        try:
            async for event in call:
                kind = event.WhichOneof("payload")
                if kind == "snapshot":
                    members = {m.session_id: _member(m) for m in event.snapshot.members}
                    truncated = event.snapshot.truncated
                    synced = True
                elif kind == "status":
                    if event.status.removed:
                        members.pop(event.status.session_id, None)
                    else:
                        members[event.status.session_id] = _member(event.status)
                elif kind == "resync":
                    synced = False  # a fresh snapshot follows
                    continue
                if synced:
                    yield t.UnitStatus(list(members.values()), truncated)
        except grpc.aio.AioRpcError as error:
            if error.code() == grpc.StatusCode.CANCELLED:
                return
            raise from_rpc(error) from error
        finally:
            call.cancel()

    # --- retention -----------------------------------------------------------------

    async def retention_classes(self) -> dict[str, int]:
        """The server's retention classes: name -> seconds (-1 forever, 0 purged at end)."""
        response = await self._unary("ListRetentionClasses", pb.ListRetentionClassesRequest())
        return {c.name: c.seconds for c in response.classes}

    async def set_retention(self, session_id: str, retention_class: str) -> SessionInfo:
        """Change a stored session's retention class ("" = back to its default)."""
        summary = await self._unary(
            "UpdateSession",
            pb.UpdateSessionRequest(session_id=session_id, retention_class=retention_class),
        )
        return SessionInfo.from_proto(summary)

    @property
    def groups(self) -> Groups:
        """Run groups: create/get/list/update/delete."""
        return Groups(self)

    @property
    def costs(self) -> Costs:
        """cost-tracker's totals for sessions and groups."""
        return Costs(self)

    @property
    def trust(self) -> Trust:
        """Project-directory trust (whether AGENTS.md / .minimal/ load)."""
        return Trust(self)

    # --- generic plugin channel --------------------------------------------------

    async def plugin_call(
        self, plugin: str, method: str, payload: Any = None, *, timeout: float = PLUGIN_CALL_TIMEOUT
    ) -> Any:
        """Call a server plugin's endpoint. JSON in, parsed JSON (or text) out."""
        request = pb.PluginCallRequest(
            plugin_name=plugin,
            method=method,
            json_payload=json.dumps(payload if payload is not None else {}),
        )
        response = await self._unary("PluginCall", request, timeout, plugin=plugin, method=method)
        return _convert.parse_json(response.payload) if response.payload else None

    async def plugin_subscribe(
        self, plugin: str, method: str, payload: Any = None
    ) -> AsyncIterator[Any]:
        """Subscribe to a server plugin's pushes; each item is parsed JSON (or text)."""
        if self._channel is None:
            await self.connect()
        request = pb.PluginCallRequest(
            plugin_name=plugin,
            method=method,
            json_payload=json.dumps(payload if payload is not None else {}),
        )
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


__all__ = ["MinimalClient", "ServerInfo", "AgentPreset", "ModelInfo", "CommandInfo", "RUN_MODES"]
