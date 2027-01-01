"""Public types: messages, events, callbacks and options.

Everything a session yields is a `Message` -- an assembled `AssistantMessage`,
a per-turn `ResultMessage`, or one of the event dataclasses below. Every
item carries `session_id`, because a session's iterator also carries its
subagent children's output (see `Options.include_subagent_messages`).
"""

from __future__ import annotations

import enum
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

# --- Content blocks -------------------------------------------------------


@dataclass
class TextBlock:
    text: str


@dataclass
class ThinkingBlock:
    text: str
    redacted: bool = False  # the provider redacted it: render a placeholder, no text


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class ToolResultBlock:
    tool_use_id: str
    content: list[ContentBlock]
    is_error: bool = False
    summary: str | None = None
    display: Any = None  # the tool's client-only display payload ({"kind": ...}), parsed


ContentBlock = TextBlock | ThinkingBlock | ToolUseBlock | ToolResultBlock


# --- Messages ------------------------------------------------------------


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass
class AssistantMessage:
    """One provider response, assembled from the stream's deltas."""

    session_id: str
    content: list[ContentBlock]
    model: str = ""
    stop_reason: str | None = None
    usage: Usage | None = None

    @property
    def text(self) -> str:
        return "".join(b.text for b in self.content if isinstance(b, TextBlock))


@dataclass
class UserMessage:
    """A stored user-role message (from `Session.messages()`): a prompt or tool results."""

    session_id: str
    content: list[ContentBlock]


@dataclass
class StoredMessage:
    seq: int
    message: AssistantMessage | UserMessage
    created_at_unix_ms: int = 0
    agent_preset: str = ""
    model: str = ""
    sent_by_session_id: str = ""  # the launcher session that wrote a child's user message


@dataclass
class MessagePage:
    """One page of a stored transcript (MinimalClient.get_messages).

    `messages` are descending by seq, or ascending for an after_seq fetch,
    where `has_more` means newer rows remain. `compactions` are those that ran
    at one of this page's seqs, ascending by at_seq.
    """

    messages: list[StoredMessage]
    has_more: bool
    compactions: list[Compaction] = field(default_factory=list)
    pruned: bool = False  # empty because retention purged the transcript


@dataclass(frozen=True)
class Stop:
    """A plugin's stop: a stable `plugin.code` scripts can match on.

    Bundled codes (minimal 1.2): cost-tracker.run_budget, .run_budget_unchecked,
    .group_budget, .group_budget_unchecked; repetition-guard.repeated_response,
    .repeated_round.
    """

    plugin: str
    code: str

    def __str__(self) -> str:
        return f"{self.plugin}.{self.code}"

    @property
    def budget_exceeded(self) -> bool:
        """A run or group budget was reached (or could not be checked: fails closed)."""
        return self.plugin == "cost-tracker" and self.code.split("_unchecked")[0] in (
            "run_budget",
            "group_budget",
        )

    @property
    def looping(self) -> bool:
        """The model was cut off repeating itself."""
        return self.plugin == "repetition-guard"


@dataclass
class ResultMessage:
    """End of one turn (TurnCompletedEvent).

    stop_reason is the StopReason enum name without its prefix, lower-cased:
    "end_turn", "tool_use", "max_tokens", "cancelled", "paused", "rejected",
    "guarded" (a plugin guard or budget stopped the turn; an ErrorEvent says
    which and why), ...
    `result` is the structured result a tool finished the turn with (parsed
    JSON when it parses); `failure` the reason a tool failed the turn.
    """

    session_id: str
    stop_reason: str
    usage: Usage
    usage_estimated: bool = False
    hit_max_turns: bool = False
    result: Any = None
    failure: str | None = None
    errors: list[str] = field(default_factory=list)
    # With stop_reason "guarded": the plugin that stopped the turn and its
    # stable stop code (e.g. "cost-tracker", "run_budget") -- match on these.
    stop_plugin: str = ""
    stop_code: str = ""
    # "<provider>/<model>" of the fallback model that served the turn, when
    # the session's own model failed (settings.json fallback_models); empty
    # when it did not. The run still succeeded, degraded.
    fallback_model: str = ""
    # query(..., output_type=T): the result converted to T.
    output: Any = None

    @property
    def stop(self) -> Stop | None:
        """Which plugin stopped the turn, and why (stop_reason "guarded")."""
        return Stop(self.stop_plugin, self.stop_code) if self.stop_code else None

    @property
    def is_error(self) -> bool:
        return (
            bool(self.errors)
            or self.failure is not None
            or self.stop_reason in ("rejected", "refusal", "content_filter", "guarded")
        )


# --- Events ----------------------------------------------------------------


@dataclass
class StreamEvent:
    """A raw stream delta; only yielded with Options.include_partial_messages."""

    session_id: str
    type: str  # "text_delta", "thinking_delta", "tool_use_start", ...
    data: dict[str, Any]


@dataclass
class ToolExecution:
    session_id: str
    tool_use_id: str
    tool_name: str
    started: bool
    summary: str = ""
    input: dict[str, Any] | None = None
    is_error: bool | None = None
    duration_ms: int = 0
    backgroundable: bool = False
    started_at_unix_ms: int = 0
    # Non-empty: not a model tool call but a /-command's own work, reported
    # while the command with this request id runs; never part of the transcript.
    command_request_id: str = ""


@dataclass
class ToolOutput:
    """Live (lossy, tail-only) tool output."""

    session_id: str
    tool_use_id: str
    chunk: str


@dataclass
class SessionMetadata:
    session_id: str
    name: str = ""
    agent_preset: str = ""
    model: str = ""
    permission_mode: str = ""
    context_window_tokens: int = 0
    paused: bool = False
    agent_preset_display_name: str = ""
    retention_class: str = ""
    retention_source: str = ""
    retention_seconds: int = 0  # -1 = forever, 0 = purged at end
    retention_unknown: bool = False


@dataclass
class SessionLaunched:
    """A run was launched in this session's unit (a subagent, or a run a
    session's process started). Arrives on every live ancestor's stream.

    session_id is the stream it arrived on; launched_session_id the new run.
    An owned run is held by its launcher while its task runs (the SDK
    attaches to it); one that is not owned has a client of its own.
    """

    session_id: str
    launched_session_id: str
    launched_by_session_id: str
    root_session_id: str = ""
    depth: int = 0
    title: str = ""
    agent_preset: str = ""
    owned: bool = False
    focus: bool = False
    # Increasing over the server's launches (a continue is a new launch); the
    # SDK keeps the highest per session, so a launch heard again on another
    # ancestor's stream is old news. 0 from a server that predates it.
    generation: int = 0


@dataclass
class SessionLaunchEnded:
    """A launched run's task ended (session_ended: the session itself too)."""

    session_id: str
    launched_session_id: str
    launched_by_session_id: str
    root_session_id: str = ""
    stop_reason: str = "unspecified"
    session_ended: bool = False
    generation: int = 0  # the launch it ends (SessionLaunched.generation)


@dataclass
class BackgroundTask:
    session_id: str
    tool_use_id: str
    tool_name: str
    command: str
    state: str  # "started" | "completed" | "failed" | "timed_out" | "killed"


@dataclass
class ErrorEvent:
    """An error on a session's stream.

    category: the server's provider-error category, lowercased --
    "unspecified", "transport", "rate_limit", "server_error", "auth_error",
    "request_error", "parse_error" (LlmErrorCategory) -- or one the SDK
    raises itself: "sdk" (it could not handle an event, attach a launched
    run, or route its tool calls) and "transport" also for a stream that
    failed under the SDK (message "stream failed: ..."). A plugin's stop
    sets plugin/code; a refused submission sets request_id.
    """

    session_id: str
    message: str
    category: str = "unspecified"
    http_status: int | None = None
    is_retryable: bool = False
    plugin: str = ""  # a plugin's stop: which plugin, and its stable code
    code: str = ""
    request_id: str = ""  # set when this refuses a submission (that request)


@dataclass
class ProviderRetry:
    """A provider request failed retryably; attempt `attempt` of `max_retries`
    starts after `delay_ms`."""

    error: ErrorEvent
    attempt: int
    max_retries: int
    delay_ms: int


@dataclass
class ProviderFallback:
    """The turn's model failed past its retries (or is unavailable), and the
    turn continues on another one (settings.json `fallback_models`): fallback
    `index` of `count`."""

    error: ErrorEvent
    from_model: str
    to_model: str
    index: int
    count: int


@dataclass
class Notice:
    """Information, not a failure.

    With `retry` (a provider retry) or `fallback` (the turn moves to another
    model) set, whatever the failed attempt streamed is superseded. The SDK
    drops that attempt's unfinished AssistantMessage itself; raw StreamEvents
    already yielded (include_partial_messages) are not retracted, so discard
    them here.
    """

    session_id: str
    message: str
    retry: ProviderRetry | None = None
    fallback: ProviderFallback | None = None


@dataclass
class CommandResult:
    session_id: str
    request_id: str
    status: str  # "ok" | "error" | "cancelled"
    message: str = ""
    submitted_turn: bool = False
    display: str = "status"  # "status" | "view" | "silent": where a client shows it
    view_hint: str = ""  # display == "view": the client view to open


@dataclass
class TurnQueued:
    session_id: str
    turn_id: int
    text: str
    steered: bool = False
    request_id: str = ""  # the submission's request id (or its command's)


@dataclass
class TurnStarted:
    """A turn started running (every turn, paired with its ResultMessage).
    turn_id is the submission's TurnQueued id; 0 for a turn the server
    started itself (a wake on injected messages, a resume kick)."""

    session_id: str
    turn_id: int


@dataclass
class TurnCanceled:
    session_id: str
    turn_id: int
    removed: bool


@dataclass
class Compaction:
    session_id: str
    trigger: str
    folded_messages: int
    tokens_before: int
    tokens_after: int
    summary: str
    skipped: bool = False
    warning: str = ""
    reported_tokens_before: int = 0  # the backend's own count; 0 = unknown
    at_seq: int = -1  # the last transcript seq when it ran (render after that message)
    boundary_seq: int = -1  # the last seq the summary replaced
    created_at_unix_ms: int = 0


@dataclass
class SessionRewound:
    session_id: str
    truncated_to_seq: int
    active_last_seq: int


@dataclass
class ResyncSnapshot:
    """Session state at a resync: replace, don't merge."""

    commands_in_flight: list[str] = field(default_factory=list)
    queued_turns: list[TurnQueued] = field(default_factory=list)
    open_prompts: list[str] = field(default_factory=list)  # replayed right after
    last_seq: int = -1


@dataclass
class ResyncRequired:
    """Events were missed (or, reason "resumed", the session moved under an
    observer); the transcript (Session.messages()) is authoritative.

    reason: "overflow", "late_attach" or "resumed".
    """

    session_id: str
    reason: str
    turn_in_flight: bool | None = None
    running_turn_id: int = 0
    turns_completed: int = 0
    snapshot: ResyncSnapshot | None = None


@dataclass
class SessionIdle:
    session_id: str


@dataclass
class SessionEndedEvent:
    session_id: str


Message = (
    AssistantMessage
    | ResultMessage
    | StreamEvent
    | ToolExecution
    | ToolOutput
    | SessionMetadata
    | SessionLaunched
    | SessionLaunchEnded
    | BackgroundTask
    | ErrorEvent
    | Notice
    | CommandResult
    | TurnQueued
    | TurnStarted
    | TurnCanceled
    | Compaction
    | SessionRewound
    | ResyncRequired
    | SessionIdle
    | SessionEndedEvent
)


# --- Server requests and callbacks ----------------------------------------


@dataclass
class GrantOffer:
    key: str
    label: str


@dataclass
class PermissionRequest:
    session_id: str
    request_id: str
    tool_name: str
    summary: str
    grants: list[GrantOffer]
    complete: bool
    reason: str = ""
    preview: str = ""
    plugin: str = ""


@dataclass
class PermissionAllow:
    # Grant keys (from PermissionRequest.grants) to remember for this session.
    granted_keys: list[str] = field(default_factory=list)


@dataclass
class PermissionDeny:
    message: str = ""  # reaches the model in the denial's tool result
    stop_turn: bool = False  # end the turn instead of handing the denial back


PermissionResult = PermissionAllow | PermissionDeny


@dataclass
class ConfirmationRequest:
    session_id: str
    request_id: str
    kind: str
    title: str
    detail: str
    options: list[str]
    safe_option: str = ""  # the option that backs out (what "no answer" picks)
    # The request id of the command that asks: a client answers only its own
    # command's question. Empty when no command asks (or an older server).
    command_request_id: str = ""


@dataclass
class PluginPrompt:
    session_id: str
    request_id: str
    kind: str  # which renderer draws it, e.g. "ask"
    payload: Any  # the plugin's JSON request, parsed


@dataclass
class PromptAnswer:
    answer: Any  # JSON-serializable; validated by the tool that asked


class PromptDismissed:
    """Return this from on_prompt to decline (the user pressed Escape)."""


_T = Any
MaybeAwaitable = _T | Awaitable[_T]
CanUseTool = Callable[[PermissionRequest], MaybeAwaitable]
OnConfirmation = Callable[[ConfirmationRequest], MaybeAwaitable]
OnPrompt = Callable[[PluginPrompt], MaybeAwaitable]


class PermissionMode(str, enum.Enum):
    """Mirrors PermissionRunMode, spelled as the server spells it (and as
    SessionMetadata.permission_mode reports it).

    ALLOW_ONLY turns every "ask" into a deny (no human attached); NORMAL
    sends asks to `can_use_tool`; BYPASS auto-approves (configured denies
    still apply). "allow_only" is accepted as an alias.
    """

    ALLOW_ONLY = "allow-only"
    NORMAL = "normal"
    BYPASS = "bypass"

    @classmethod
    def _missing_(cls, value: object) -> PermissionMode | None:
        if isinstance(value, str):
            for member in cls:
                if member.value == value.replace("_", "-"):
                    return member
        return None


# --- Options -----------------------------------------------------------------


@dataclass
class Options:
    """How to connect, and how to run a session.

    Connection: `server` (socket path, host:port or URI; default the local
    socket), `autospawn` (start a local server if none answers) and
    `server_bin`.

    Session: `agent` (a preset name, or an AgentDefinition, installed as a
    preset file on first use), `model` ("<provider>/<model>"), `cwd`
    (the project root; default the current directory), `name`, `signals`,
    and `resume` (a stored session id to reopen instead of creating one).

    Permissions: with `can_use_tool` set the default mode is NORMAL and every
    "ask" reaches it; without one it is ALLOW_ONLY. `on_confirmation` answers
    command confirmations (return an option, or None to decline); `on_prompt`
    answers plugin prompts (return PromptAnswer, PromptDismissed, or None for
    "no human here").

    Tools: `toolsets` (Toolset objects) are served from this process for as
    long as the client is connected, through the server's sdk-tools plugin;
    every session the client opens is bound to it, so its calls run here.
    Toolsets named by an AgentDefinition in `agent` are served too.
    """

    # connection
    server: str | os.PathLike[str] | None = None
    autospawn: bool = True
    server_bin: str | os.PathLike[str] | None = None
    # session
    agent: Any = None  # str | AgentDefinition
    model: str | None = None
    cwd: str | os.PathLike[str] | None = None
    name: str | None = None
    signals: list[str] = field(default_factory=list)
    resume: str | None = None
    # Ceiling on tool rounds per turn, replacing the preset's `steps`.
    max_steps: int | None = None
    # "headless" (default) or "interactive": the server's retention default
    # for the sessions this client creates follows it.
    origin: Literal["headless", "interactive"] = "headless"
    # A retention class (MinimalClient.retention_classes()) for new sessions.
    retention: str | None = None
    # Join a run group: its name or id, "name@/project", or "new:NAME" to create one.
    group: str | None = None
    # Nest new sessions under this one (a launched run that is not owned).
    launched_by: str | None = None
    # A spending limit for each run, in USD (cost-tracker's max_usd): a turn
    # that would pass it stops with stop_reason "guarded", stop.budget_exceeded.
    budget_usd: float | None = None
    # Per-run options for plugins' round gates, by plugin name: a dict (sent
    # as JSON) or a JSON object as text, e.g. {"cost-tracker": {"max_usd": 5}}.
    plugin_options: dict[str, Any] = field(default_factory=dict)
    # permissions and prompts
    permission_mode: (
        PermissionMode | Literal["allow-only", "allow_only", "normal", "bypass"] | None
    ) = None
    can_use_tool: CanUseTool | None = None
    on_confirmation: OnConfirmation | None = None
    on_prompt: OnPrompt | None = None
    # tools served from this process (minimal_sdk.tools.Toolset)
    toolsets: list[Any] = field(default_factory=list)
    # output
    include_partial_messages: bool = False
    include_subagent_messages: bool = True


__all__ = [
    "TextBlock",
    "ThinkingBlock",
    "ToolUseBlock",
    "ToolResultBlock",
    "ContentBlock",
    "Usage",
    "AssistantMessage",
    "UserMessage",
    "StoredMessage",
    "MessagePage",
    "ResultMessage",
    "StreamEvent",
    "ToolExecution",
    "ToolOutput",
    "SessionMetadata",
    "SessionLaunched",
    "SessionLaunchEnded",
    "ResyncSnapshot",
    "BackgroundTask",
    "ErrorEvent",
    "Notice",
    "CommandResult",
    "TurnQueued",
    "TurnStarted",
    "TurnCanceled",
    "Compaction",
    "SessionRewound",
    "ResyncRequired",
    "SessionIdle",
    "ProviderRetry",
    "ProviderFallback",
    "SessionEndedEvent",
    "Message",
    "GrantOffer",
    "PermissionRequest",
    "PermissionAllow",
    "PermissionDeny",
    "PermissionResult",
    "ConfirmationRequest",
    "PluginPrompt",
    "PromptAnswer",
    "PromptDismissed",
    "PermissionMode",
    "Options",
    "Stop",
    "MemberStatus",
    "UnitStatus",
    "GroupInfo",
    "CostTotals",
    "TrustStatus",
]


# --- monitoring, groups, costs, trust (phase 2) ------------------------------------


@dataclass
class MemberStatus:
    """One session of a watched unit or group (WatchSessions)."""

    session_id: str
    launched_by_session_id: str = ""
    root_session_id: str = ""
    depth: int = 0
    group_id: str = ""
    project_root: str = ""
    name: str = ""
    agent_preset: str = ""
    agent_preset_display_name: str = ""
    model: str = ""
    live_state: str = "unspecified"  # not_live | idle | running | waiting | ended
    pending_prompt_kind: str = ""  # with live_state "waiting"
    pending_prompt_request_id: str = ""
    paused: bool = False
    opened_at_unix_ms: int = 0
    ended_at_unix_ms: int = 0


@dataclass
class UnitStatus:
    """The live state of every session in a unit or group, at one moment."""

    members: list[MemberStatus]
    truncated: bool = False  # the server capped the snapshot

    def waiting(self) -> list[MemberStatus]:
        """Members parked on a prompt: attach to one to have it replayed."""
        return [m for m in self.members if m.live_state == "waiting"]

    def running(self) -> list[MemberStatus]:
        return [m for m in self.members if m.live_state == "running"]

    def get(self, session_id: str) -> MemberStatus | None:
        return next((m for m in self.members if m.session_id == session_id), None)


@dataclass
class GroupInfo:
    """A run group: the sessions of one fan-out, with shared options and status."""

    group_id: str
    name: str
    project_root: str = ""
    tool: str = ""
    status: str = ""  # running | ok | partial | failed | done
    title: str = ""
    title_source: str = ""
    output_path: str = ""
    retention_class: str = ""
    launched_by_session_id: str = ""
    member_count: int = 0
    failed_count: int = 0
    live_count: int = 0
    created_at_unix_ms: int = 0
    last_activity_unix_ms: int = 0
    deleted_at_unix_ms: int = 0
    plugin_options: dict[str, Any] = field(default_factory=dict)


@dataclass
class CostTotals:
    """cost-tracker's totals for a session (its subagents included) or a group.

    cost is in `currency` (USD); cost_known is false when some turn had no
    price (the figure is then a lower bound). in_flight: the running turn's
    finished rounds are included. `raw` is the plugin's whole answer.
    """

    session_id: str = ""
    group_id: str = ""
    cost: float = 0.0
    cost_known: bool = True
    turns: int = 0
    currency: str = "USD"
    in_flight: bool = False
    models: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class TrustStatus:
    """Whether a project directory's own content (AGENTS.md, .minimal/) loads.

    mode: "trusted" (ask per directory), or a fixed policy; decision:
    "trusted", "declined" or "undecided"; found: what the directory would load.
    """

    mode: str
    root: str
    decision: str
    found: str = ""
