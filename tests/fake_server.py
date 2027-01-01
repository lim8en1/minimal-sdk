"""A scripted fake SessionService for unit tests.

Runs a grpc.aio server on a unix socket in its own thread and event loop (so
sync-facade tests, which block the calling thread, work too). Each OpenSession
stream is driven by a script -- `async def script(stream)` -- registered per
session id; the default script echoes every chat turn as a text reply.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import threading
from collections.abc import Awaitable, Callable
from typing import Any

import grpc

from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk._proto.minimal.v1 import session_service_pb2_grpc as pb_grpc

Script = Callable[["FakeStream"], Awaitable[None]]


def text_reply(text: str, stop: int = cpb.STOP_REASON_END_TURN) -> list[dict[str, Any]]:
    """The stream events of one provider response carrying `text`."""
    se = cpb.StreamEvent
    return [
        {"stream_event": se(message_start=cpb.MessageStartEvent(id="m1", model="fake/m"))},
        {"stream_event": se(text_delta=cpb.TextDeltaEvent(block_index=0, text=text[:3]))},
        {"stream_event": se(text_delta=cpb.TextDeltaEvent(block_index=0, text=text[3:]))},
        {"stream_event": se(content_block_stop=cpb.ContentBlockStopEvent(block_index=0))},
        {"stream_event": se(message_delta=cpb.MessageDeltaEvent(stop_reason=stop))},
        {
            "stream_event": se(
                usage=cpb.UsageEvent(usage=cpb.Usage(input_tokens=3, output_tokens=2))
            )
        },
        {"stream_event": se(message_stop=cpb.MessageStopEvent())},
    ]


def launched(
    child: str,
    by: str = "s1",
    *,
    owned: bool = True,
    root: str = "s1",
    depth: int = 1,
    generation: int = 0,
) -> dict[str, Any]:
    """A SessionLaunchedEvent payload: `child` launched by `by` (owned by default;
    generation 0 is a server that predates launch generations)."""
    return {
        "session_launched": pb.SessionLaunchedEvent(
            session_id=child,
            launched_by_session_id=by,
            root_session_id=root,
            depth=depth,
            owned=owned,
            generation=generation,
        )
    }


def turn_completed(stop: int = cpb.STOP_REASON_END_TURN, **kw: Any) -> dict[str, Any]:
    return {
        "turn_completed": pb.TurnCompletedEvent(
            stop_reason=stop, usage=cpb.Usage(input_tokens=3, output_tokens=2), **kw
        )
    }


class FakeStream:
    def __init__(self, service: FakeService, context: Any, first: pb.ClientEvent) -> None:
        self.service = service
        self.context = context
        self.first = first
        self.session_id = first.session_id
        self.received: list[pb.ClientEvent] = [first]
        # Like the real server: a chat turn read is announced (TurnQueued,
        # echoing its request id) and started (TurnStarted) before the script
        # sees it. A script testing other orderings turns this off.
        self.auto_turn = True
        self.turn_id = 0  # the last announced turn's id

    async def recv(self) -> pb.ClientEvent | None:
        event = await self.context.read()
        if event is grpc.aio.EOF:
            return None
        self.received.append(event)
        self.service.client_events.append(event)
        if self.auto_turn and event.WhichOneof("payload") == "chat_turn":
            await self.announce_turn(event)
        return event

    async def announce_turn(self, event: pb.ClientEvent, *, start: bool = True) -> int:
        self.service.turn_ids[self.session_id] = self.service.turn_ids.get(self.session_id, 0) + 1
        self.turn_id = self.service.turn_ids[self.session_id]
        await self.send(
            turn_queued=pb.TurnQueuedEvent(
                turn_id=self.turn_id,
                text=event.chat_turn.text,
                request_id=event.chat_turn.request_id,
            )
        )
        if start:
            await self.send(turn_started=pb.TurnStartedEvent(turn_id=self.turn_id))
        return self.turn_id

    async def recv_kind(self, kind: str) -> pb.ClientEvent:
        while True:
            event = await self.recv()
            assert event is not None, f"stream ended while waiting for {kind}"
            if event.WhichOneof("payload") == kind:
                return event

    async def send(self, session_id: str | None = None, **payload: Any) -> None:
        await self.context.write(
            pb.ServerEvent(session_id=session_id or self.session_id, **payload)
        )

    async def send_all(self, events: list[dict[str, Any]]) -> None:
        for event in events:
            await self.send(**event)

    async def drain(self) -> None:
        """Read until the client half-closes."""
        while await self.recv() is not None:
            pass


async def echo_script(stream: FakeStream) -> None:
    while True:
        event = await stream.recv()
        if event is None:
            return
        kind = event.WhichOneof("payload")
        if kind == "chat_turn":
            await stream.send_all(text_reply("echo: " + event.chat_turn.text))
            await stream.send(**turn_completed())
        elif kind == "end_session":
            if event.end_session.mode == pb.EndSession.TERMINATE:
                await stream.send(session_ended=pb.SessionEndedEvent())
            return


class FakeService(pb_grpc.SessionServiceServicer):
    def __init__(self) -> None:
        self.scripts: dict[str, Script] = {}
        self.default_script: Script = echo_script
        self.create_requests: list[pb.CreateSessionRequest] = []
        self.client_events: list[pb.ClientEvent] = []
        self.streams: list[FakeStream] = []
        self.turn_ids: dict[str, int] = {}  # per-session turn counter
        self.presence_holds = 0
        self.plugin_calls: list[pb.PluginCallRequest] = []
        self.plugin_handler: Callable[[pb.PluginCallRequest], str] | None = None
        # A scripted sdk-tools plugin: subscribers to "serve", calls by method.
        self.sdk_tools = FakeSdkTools()
        self.stored: dict[str, list[pb.StoredMessage]] = {}
        self.fork_requests: list[pb.ForkSessionRequest] = []
        self.listed: list[pb.SessionSummary] = []
        self.status_events: list[pb.SessionStatusEvent] = []
        self.group_requests: list[Any] = []
        self.update_requests: list[pb.UpdateSessionRequest] = []
        self.delete_requests: list[pb.DeleteSessionRequest] = []
        self.update_status: grpc.StatusCode | None = None  # fail UpdateSession
        self.deleted: list[str] = []  # DeleteSession ids
        self.server_info_status: grpc.StatusCode | None = None
        self.presence_status: grpc.StatusCode | None = None
        self.presence_details = ""
        self.plugin_status: grpc.StatusCode | None = None
        self._next = 0
        self.observer_notice = True  # an observer's stream opens with late_attach
        # Exceptions raised inside scripts; the `fake` fixture fails the test on them.
        self.script_errors: list[BaseException] = []

    def ends(self, session_id: str) -> list[int]:
        """EndSession modes the client sent for a session."""
        return [
            e.end_session.mode
            for e in self.client_events
            if e.session_id == session_id and e.WhichOneof("payload") == "end_session"
        ]

    async def CreateSession(self, request: pb.CreateSessionRequest, context: Any) -> Any:
        self.create_requests.append(request)
        if request.session_id:
            sid = request.session_id
        else:
            self._next += 1
            sid = f"s{self._next}"
        return pb.CreateSessionResponse(
            session=pb.SessionSummary(
                session_id=sid,
                name=request.name,
                agent_preset=request.agent_preset or "main",
                project_root=request.project_root,
                model=request.model,
                is_live=True,
            )
        )

    async def ForkSession(self, request: pb.ForkSessionRequest, context: Any) -> Any:
        self.fork_requests.append(request)
        self._next += 1
        return pb.ForkSessionResponse(
            session=pb.SessionSummary(
                session_id=f"s{self._next}", forked_from_session_id=request.source_session_id
            )
        )

    async def OpenSession(self, request_iterator: Any, context: Any) -> None:
        first = await context.read()
        if first is grpc.aio.EOF:
            return
        self.client_events.append(first)
        stream = FakeStream(self, context, first)
        self.streams.append(stream)
        if first.attach.mode == pb.Attach.OBSERVER and self.observer_notice:
            # As the server: an observer's stream opens with a late_attach
            # notice (nothing earlier is replayed to it).
            await context.write(
                pb.ServerEvent(
                    session_id=first.session_id,
                    resync_required=pb.ResyncRequiredEvent(reason="late_attach"),
                )
            )
        script = self.scripts.get(first.session_id, self.default_script)
        try:
            await script(stream)
        except grpc.aio.AbortError:
            raise  # a scripted abort is the script's answer, not a failure
        except Exception as error:  # recorded; the fixture re-raises it
            # Without this a failing assert in a script only ended the RPC with
            # UNKNOWN (an SDK ErrorEvent), and a test that did not read to the
            # end passed with its traceback lost.
            self.script_errors.append(error)
            raise

    async def PluginSubscribe(self, request: pb.PluginCallRequest, context: Any) -> Any:
        tools = self.sdk_tools
        if request.plugin_name != "sdk-tools" or not tools.enabled or request.method != "serve":
            await context.abort(grpc.StatusCode.NOT_FOUND, "no such subscription")
        if tools.refuse_serve:
            await context.abort(grpc.StatusCode.FAILED_PRECONDITION, tools.refuse_serve)
        if tools.fail_serves > 0:
            tools.fail_serves -= 1
            await context.abort(grpc.StatusCode.UNAVAILABLE, "scripted: server restarting")
        if tools.lose_race:
            # The 1.2 plugin's lost race: `ready`, then a clean end of the
            # stream; every later serve is refused.
            if tools.serves:
                await context.abort(grpc.StatusCode.FAILED_PRECONDITION, tools.lose_race)
            tools.serves.append(json.loads(request.json_payload))
            yield pb.PluginCallResponse(
                payload=json.dumps({"type": "ready", "token": "lost", "protocol": 1})
            )
            return
        tools.serves.append(json.loads(request.json_payload))
        queue: asyncio.Queue = asyncio.Queue()
        tools.queues.append(queue)
        token = f"tok{len(tools.queues)}"
        yield pb.PluginCallResponse(
            payload=json.dumps({"type": "ready", "token": token, "protocol": tools.ready_protocol})
        )
        while True:
            message = await queue.get()
            if message is None:
                return
            yield pb.PluginCallResponse(payload=json.dumps(message))

    async def GetSession(self, request: pb.GetSessionRequest, context: Any) -> Any:
        return pb.SessionSummary(
            session_id=request.session_id, is_live=True, live_state=pb.SESSION_LIVE_STATE_IDLE
        )

    async def WatchSessions(self, request: pb.WatchSessionsRequest, context: Any) -> Any:
        for event in self.status_events:
            yield event

    async def CreateGroup(self, request: pb.CreateGroupRequest, context: Any) -> Any:
        self.group_requests.append(request)
        return pb.CreateGroupResponse(
            created=True,
            group=pb.GroupSummary(
                group_id="g1",
                name=request.name or "group",
                title=request.title,
                plugin_options=dict(request.plugin_options),
            ),
        )

    async def UpdateGroup(self, request: pb.UpdateGroupRequest, context: Any) -> Any:
        self.group_requests.append(request)
        return pb.GroupSummary(group_id=request.group.ref, name="group")

    async def DeleteSession(self, request: pb.DeleteSessionRequest, context: Any) -> Any:
        self.delete_requests.append(request)
        self.deleted.append(request.session_id)
        deleted = [request.session_id] + (
            [] if request.keep_launched else [f"{request.session_id}-child"]
        )
        return pb.DeleteSessionResponse(deleted_session_ids=deleted)

    async def ListAgentPresets(self, request: Any, context: Any) -> Any:
        return pb.ListAgentPresetsResponse(
            default_agent_preset="helper",
            presets=[
                pb.AgentPresetSummary(
                    name="rc-analysis", description="root causes", display_name="RC analysis"
                )
            ],
        )

    async def UpdateSession(self, request: pb.UpdateSessionRequest, context: Any) -> Any:
        self.update_requests.append(request)
        if self.update_status is not None:
            await context.abort(self.update_status, "scripted failure")
        return pb.SessionSummary(
            session_id=request.session_id, retention_class=request.retention_class
        )

    async def GetServerInfo(self, request: Any, context: Any) -> Any:
        if self.server_info_status is not None:
            await context.abort(self.server_info_status, "scripted failure")
        return pb.ServerInfo(version="test", abi_tag="fake", pid=1)

    async def Presence(self, request: Any, context: Any) -> Any:
        if self.presence_status is not None:
            await context.abort(self.presence_status, self.presence_details)
        self.presence_holds += 1
        try:
            yield pb.PresenceEvent()
            await asyncio.Event().wait()  # held until the client goes
        finally:
            self.presence_holds -= 1

    async def GetMessages(self, request: pb.GetMessagesRequest, context: Any) -> Any:
        rows = self.stored.get(request.session_id, [])
        compactions = (
            [pb.CompactionEvent(at_seq=1, boundary_seq=0, summary="folded", trigger="auto")]
            if rows
            else []
        )
        return pb.GetMessagesResponse(
            messages=list(reversed(rows)), has_more=False, compactions=compactions
        )

    async def ListSessions(self, request: pb.ListSessionsRequest, context: Any) -> Any:
        # Like the real server: the page size is capped (here at 2).
        ordered = sorted(self.listed, key=lambda s: (-s.updated_at_unix_ms, s.session_id))
        if request.HasField("before_id"):
            cursor = (-request.before_updated_at, request.before_id)
            ordered = [s for s in ordered if (-s.updated_at_unix_ms, s.session_id) > cursor]
        page = ordered[: min(request.limit or 2, 2)]
        response = pb.ListSessionsResponse(sessions=page)
        if len(ordered) > len(page):  # only next_cursor says there is more
            response.next_cursor.updated_at_unix_ms = page[-1].updated_at_unix_ms
            response.next_cursor.session_id = page[-1].session_id
        return response

    async def ListCommands(self, request: Any, context: Any) -> Any:
        return pb.ListCommandsResponse(
            commands=[
                pb.CommandInfo(
                    name="secret",
                    summary="set a secret",
                    sensitive_args=True,
                    kind=pb.COMMAND_KIND_HARNESS,
                    requires_session=False,
                )
            ]
        )

    async def PluginCall(self, request: pb.PluginCallRequest, context: Any) -> Any:
        self.plugin_calls.append(request)
        if self.plugin_status is not None:
            await context.abort(self.plugin_status, "scripted failure")
        if request.plugin_name == "sdk-tools" and self.sdk_tools.enabled:
            return pb.PluginCallResponse(payload=await self.sdk_tools.call(request, context))
        if self.plugin_handler is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, f"no plugin {request.plugin_name}")
        return pb.PluginCallResponse(payload=self.plugin_handler(request))


class FakeSdkTools:
    """Stands in for the server's sdk-tools plugin (see minimal's plugins/server/sdk-tools)."""

    def __init__(self) -> None:
        self.enabled = False
        self.serves: list[dict] = []  # serve payloads, in order
        self.queues: list[asyncio.Queue] = []  # one push queue per subscription
        self.results: dict[str, dict] = {}  # call_id -> result payload
        self.binds: list[tuple[str, str]] = []  # (token, session_id)
        self.unbinds: list[tuple[str, str]] = []
        self.fail_bind: Callable[[str], bool] = lambda session_id: False
        self.result_event: asyncio.Event | None = None
        self.refuse_serve: str | None = None
        self.lose_race: str | None = None  # the refusal text, when set
        self.ready_protocol = 1
        self.hello_protocol = 1
        self.fail_serves = 0  # the next N serves fail with UNAVAILABLE

    async def call(self, request: pb.PluginCallRequest, context: Any) -> str:
        payload = json.loads(request.json_payload or "{}")
        if request.method == "hello":
            return json.dumps({"plugin": "sdk-tools", "protocol": self.hello_protocol})
        if request.method == "result":
            self.results[payload["call_id"]] = payload
            if self.result_event is not None:
                self.result_event.set()
            return "{}"
        if request.method == "bind":
            if self.fail_bind(payload["session_id"]):
                await context.abort(grpc.StatusCode.INTERNAL, "bind exploded")
            self.binds.append((payload["token"], payload["session_id"]))
            return "{}"
        if request.method == "unbind":
            self.unbinds.append((payload["token"], payload["session_id"]))
            return "{}"
        await context.abort(grpc.StatusCode.FAILED_PRECONDITION, "no such call")
        return ""

    async def push(self, message: dict, index: int = -1) -> None:
        await self.queues[index].put(message)

    async def wait_result(self, call_id: str, timeout: float = 5.0) -> dict:
        deadline = asyncio.get_running_loop().time() + timeout
        while call_id not in self.results:
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError(call_id)
            await asyncio.sleep(0.01)
        return self.results[call_id]


class FakeServer:
    """The FakeService on a temp unix socket, served from a background thread."""

    def __init__(self) -> None:
        self.service = FakeService()
        # macOS caps unix socket paths at 104 bytes; pytest's tmp_path is too long.
        self.dir = tempfile.mkdtemp(prefix="msdk-", dir="/tmp")
        self.socket = f"{self.dir}/s.sock"
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self._server: grpc.aio.Server | None = None

    def start(self) -> FakeServer:
        self.thread.start()
        asyncio.run_coroutine_threadsafe(self._start(), self.loop).result(10)
        return self

    async def _start(self) -> None:
        self._server = grpc.aio.server()
        pb_grpc.add_SessionServiceServicer_to_server(self.service, self._server)
        self._server.add_insecure_port(f"unix://{self.socket}")
        await self._server.start()

    def stop(self) -> None:
        if self._server is not None:
            asyncio.run_coroutine_threadsafe(self._server.stop(0.5), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)
        shutil.rmtree(self.dir, ignore_errors=True)
