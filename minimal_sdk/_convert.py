"""Proto -> SDK type conversion, and AssistantMessage assembly from deltas."""

from __future__ import annotations

import json
from typing import Any

from google.protobuf import json_format

from . import types as t
from ._proto.minimal.v1 import common_pb2 as cpb
from ._proto.minimal.v1 import session_service_pb2 as pb


def enum_name(enum_type: Any, value: int, prefix: str) -> str:
    try:
        name: str = enum_type.Name(value)
    except ValueError:
        return "unspecified"
    if name.startswith(prefix):
        name = name[len(prefix) :]
    return name.lower()


def stop_reason(value: int) -> str:
    return enum_name(cpb.StopReason, value, "STOP_REASON_")


def struct_to_dict(struct: Any) -> dict[str, Any]:
    # google.protobuf.Struct carries every number as a double.
    result: dict[str, Any] = json_format.MessageToDict(struct)
    return result


def usage(u: cpb.Usage) -> t.Usage:
    return t.Usage(
        u.input_tokens, u.output_tokens, u.cache_read_input_tokens, u.cache_creation_input_tokens
    )


def content_block(block: cpb.ContentBlock) -> t.ContentBlock:
    kind = block.WhichOneof("block")
    if kind == "text":
        return t.TextBlock(block.text.text)
    if kind == "thinking":
        return t.ThinkingBlock(block.thinking.text, block.thinking.redacted)
    if kind == "tool_use":
        return t.ToolUseBlock(
            block.tool_use.id, block.tool_use.name, struct_to_dict(block.tool_use.input)
        )
    if kind == "tool_result":
        r = block.tool_result
        return t.ToolResultBlock(
            r.tool_use_id,
            [content_block(c) for c in r.content],
            r.is_error,
            r.summary if r.HasField("summary") else None,
            parse_json(r.display_json) if r.HasField("display_json") else None,
        )
    return t.TextBlock("")


def stored_message(session_id: str, stored: pb.StoredMessage) -> t.StoredMessage:
    content = [content_block(c) for c in stored.message.content]
    if stored.message.role == cpb.ROLE_ASSISTANT:
        msg: t.AssistantMessage | t.UserMessage = t.AssistantMessage(
            session_id, content, model=stored.model
        )
    else:
        msg = t.UserMessage(session_id, content)
    return t.StoredMessage(
        stored.seq,
        msg,
        stored.created_at_unix_ms,
        stored.agent_preset,
        stored.model,
        stored.sent_by_session_id,
    )


def error_event(session_id: str, e: cpb.ErrorEvent) -> t.ErrorEvent:
    return t.ErrorEvent(
        session_id,
        e.message,
        enum_name(cpb.LlmErrorCategory, e.category, "LLM_ERROR_CATEGORY_"),
        e.http_status if e.HasField("http_status") else None,
        e.is_retryable,
        e.plugin,
        e.code,
        e.request_id,
    )


def turn_queued(session_id: str, q: pb.TurnQueuedEvent) -> t.TurnQueued:
    return t.TurnQueued(session_id, q.turn_id, q.text, q.steered, q.request_id)


def command_result(session_id: str, r: pb.CommandResult) -> t.CommandResult:
    display = enum_name(pb.CommandDisplay, r.display, "COMMAND_DISPLAY_")
    return t.CommandResult(
        session_id,
        r.request_id,
        enum_name(pb.CommandStatus, r.status, "COMMAND_STATUS_"),
        r.message,
        r.submitted_turn,
        "status" if display == "unspecified" else display,
        r.view_hint,
    )


def compaction(session_id: str, c: pb.CompactionEvent) -> t.Compaction:
    return t.Compaction(
        session_id,
        c.trigger,
        c.folded_messages,
        c.tokens_before,
        c.tokens_after,
        c.summary,
        c.skipped,
        c.warning,
        c.reported_tokens_before,
        c.at_seq,
        c.boundary_seq,
        c.created_at_unix_ms,
    )


def parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text


class Assembler:
    """Rebuilds AssistantMessages from one session's StreamEvents.

    Blocks are keyed by block_index; tool-input JSON fragments are
    concatenated and parsed when the message is flushed (its message_stop,
    the next message_start, or the turn's end), never at content_block_stop.
    """

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self._reset()

    def discard(self) -> None:
        """Drop a half-assembled message (its deltas fell into a stream hole)."""
        self._reset()

    def _reset(self) -> None:
        self._open = False
        self._model = ""
        self._blocks: dict[int, dict[str, Any]] = {}
        self._stop: str | None = None
        self._usage: t.Usage | None = None

    def _block(self, index: int, kind: str) -> dict[str, Any]:
        self._open = True
        return self._blocks.setdefault(index, {"kind": kind, "text": "", "json": ""})

    def feed(self, ev: cpb.StreamEvent) -> t.AssistantMessage | None:
        kind = ev.WhichOneof("event")
        if kind == "message_start":
            flushed = self.flush()
            self._open = True
            self._model = ev.message_start.model
            return flushed
        if kind == "text_delta":
            self._block(ev.text_delta.block_index, "text")["text"] += ev.text_delta.text
        elif kind == "thinking_delta":
            self._block(ev.thinking_delta.block_index, "thinking")["text"] += ev.thinking_delta.text
        elif kind == "tool_use_start":
            b = self._block(ev.tool_use_start.block_index, "tool_use")
            b["id"], b["name"] = ev.tool_use_start.id, ev.tool_use_start.name
        elif kind == "tool_use_input_delta":
            self._block(ev.tool_use_input_delta.block_index, "tool_use")["json"] += (
                ev.tool_use_input_delta.partial_json
            )
        elif kind == "message_delta":
            self._stop = stop_reason(ev.message_delta.stop_reason)
        elif kind == "usage":
            self._usage = usage(ev.usage.usage)
        elif kind == "message_stop":
            return self.flush()
        return None

    def flush(self) -> t.AssistantMessage | None:
        """Emit whatever is open (also used when a turn ends mid-message)."""
        if not self._open:
            return None
        content: list[t.ContentBlock] = []
        for _, b in sorted(self._blocks.items()):
            if b["kind"] == "text":
                content.append(t.TextBlock(b["text"]))
            elif b["kind"] == "thinking":
                content.append(t.ThinkingBlock(b["text"]))
            else:
                raw = b["json"]
                try:
                    tool_input = json.loads(raw) if raw else {}
                except ValueError:
                    tool_input = {"_raw": raw}  # truncated by a cancel
                content.append(t.ToolUseBlock(b.get("id", ""), b.get("name", ""), tool_input))
        msg = t.AssistantMessage(self.session_id, content, self._model, self._stop, self._usage)
        self._reset()
        return msg


def _stream_event_data(ev: cpb.StreamEvent) -> tuple[str, dict[str, Any]]:
    kind = ev.WhichOneof("event") or "unknown"
    payload = getattr(ev, kind) if kind != "unknown" else None
    data = json_format.MessageToDict(payload, preserving_proto_field_name=True) if payload else {}
    if kind == "message_delta":
        data["stop_reason"] = stop_reason(ev.message_delta.stop_reason)
    return kind, data


def server_event(ev: pb.ServerEvent, assembler: Assembler, *, partial: bool) -> list[t.Message]:
    """Convert one ServerEvent to the items a session yields.

    Request payloads (permission/confirmation/plugin prompts) are handled by
    the session, not here.
    """
    sid = ev.session_id
    kind = ev.WhichOneof("payload")
    out: list[t.Message] = []
    if kind == "stream_event":
        if partial:
            name, data = _stream_event_data(ev.stream_event)
            out.append(t.StreamEvent(sid, name, data))
        msg = assembler.feed(ev.stream_event)
        if msg is not None:
            out.append(msg)
    elif kind == "tool_execution":
        e = ev.tool_execution
        out.append(
            t.ToolExecution(
                sid,
                e.tool_use_id,
                e.tool_name,
                e.started,
                e.summary,
                struct_to_dict(e.input) if e.HasField("input") else None,
                e.is_error if e.HasField("is_error") else None,
                e.duration_ms,
                e.backgroundable,
                e.started_at_unix_ms,
                e.command_request_id,
            )
        )
    elif kind == "tool_output_delta":
        out.append(t.ToolOutput(sid, ev.tool_output_delta.tool_use_id, ev.tool_output_delta.chunk))
    elif kind == "command_result":
        r = ev.command_result
        out.append(command_result(sid, r))
    elif kind == "session_launched":
        s = ev.session_launched
        out.append(
            t.SessionLaunched(
                sid,
                s.session_id,
                s.launched_by_session_id,
                s.root_session_id,
                s.depth,
                s.title,
                s.agent_preset,
                s.owned,
                s.focus,
                s.generation,
            )
        )
    elif kind == "session_launch_ended":
        e = ev.session_launch_ended
        out.append(
            t.SessionLaunchEnded(
                sid,
                e.session_id,
                e.launched_by_session_id,
                e.root_session_id,
                stop_reason(e.stop_reason),
                e.session_ended,
                e.generation,
            )
        )
    elif kind == "session_metadata":
        m = ev.session_metadata
        out.append(
            t.SessionMetadata(
                sid,
                m.name,
                m.agent_preset,
                m.model,
                m.permission_mode,
                m.context_window_tokens,
                m.paused,
                m.agent_preset_display_name,
                m.retention_class,
                m.retention_source,
                m.retention_seconds,
                m.retention_unknown,
            )
        )
    elif kind == "error":
        out.append(error_event(sid, ev.error))
    elif kind == "turn_completed":
        flushed = assembler.flush()
        if flushed is not None:
            out.append(flushed)
        c = ev.turn_completed
        out.append(
            t.ResultMessage(
                sid,
                stop_reason(c.stop_reason),
                usage(c.usage),
                c.usage_estimated,
                c.hit_max_turns,
                parse_json(c.result_json) if c.result_json else None,
                c.result_failure or None,
                stop_plugin=c.stop_plugin,
                stop_code=c.stop_code,
                fallback_model=c.fallback_model,
            )
        )
    elif kind == "background_task":
        b = ev.background_task
        state = enum_name(pb.BackgroundTaskEvent.State, b.state, "")
        out.append(t.BackgroundTask(sid, b.tool_use_id, b.tool_name, b.command, state))
    elif kind == "session_rewound":
        # Clears any streaming state (the proto's contract): deltas from
        # before the rewind must never surface as a message after it.
        assembler.discard()
        r = ev.session_rewound
        out.append(t.SessionRewound(sid, r.truncated_to_seq, r.active_last_seq))
    elif kind == "session_ended":
        flushed = assembler.flush()
        if flushed is not None:
            out.append(flushed)
        out.append(t.SessionEndedEvent(sid))
    elif kind == "resync_required":
        assembler.discard()  # deltas on both sides of the hole must not be stitched
        r = ev.resync_required
        snap = None
        if r.HasField("snapshot"):
            snap = t.ResyncSnapshot(
                list(r.snapshot.commands_in_flight),
                [turn_queued(sid, q) for q in r.snapshot.queued_turns],
                list(r.snapshot.open_prompts),
                r.snapshot.last_seq,
            )
        out.append(
            t.ResyncRequired(
                sid,
                r.reason,
                r.turn_in_flight if r.HasField("turn_in_flight") else None,
                r.running_turn_id,
                r.turns_completed,
                snap,
            )
        )
    elif kind == "notice":
        n = ev.notice
        retry = None
        if n.HasField("retry"):
            # The failed attempt's output is superseded by the retry, which
            # streams its response again from message_start.
            assembler.discard()
            retry = t.ProviderRetry(
                error_event(sid, n.retry.error),
                n.retry.attempt,
                n.retry.max_retries,
                n.retry.delay_ms,
            )
        fallback = None
        if n.HasField("fallback"):
            # As for a retry: the other model streams its response anew.
            assembler.discard()
            f = n.fallback
            fallback = t.ProviderFallback(
                error_event(sid, f.error), f.from_model, f.to_model, f.index, f.count
            )
        out.append(t.Notice(sid, n.message, retry, fallback))
    elif kind == "turn_queued":
        out.append(turn_queued(sid, ev.turn_queued))
    elif kind == "turn_canceled":
        out.append(t.TurnCanceled(sid, ev.turn_canceled.turn_id, ev.turn_canceled.removed))
    elif kind == "turn_started":
        out.append(t.TurnStarted(sid, ev.turn_started.turn_id))
    elif kind == "compaction":
        out.append(compaction(sid, ev.compaction))
    elif kind == "session_idle":
        out.append(t.SessionIdle(sid))
    return out


def permission_request(ev: pb.ServerEvent) -> t.PermissionRequest:
    r = ev.permission_request
    return t.PermissionRequest(
        ev.session_id,
        r.request_id,
        r.tool_name,
        r.summary,
        [t.GrantOffer(g.key, g.label) for g in r.grants],
        r.complete,
        r.reason,
        r.preview,
        r.plugin,
    )


def confirmation_request(ev: pb.ServerEvent) -> t.ConfirmationRequest:
    r = ev.confirmation_request
    return t.ConfirmationRequest(
        ev.session_id,
        r.request_id,
        r.kind,
        r.title,
        r.detail,
        list(r.options),
        r.safe_option,
        r.command_request_id,
    )


def plugin_prompt(ev: pb.ServerEvent) -> t.PluginPrompt:
    r = ev.plugin_prompt
    return t.PluginPrompt(ev.session_id, r.request_id, r.kind, parse_json(r.payload_json))
