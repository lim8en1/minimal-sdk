from minimal_sdk._proto.minimal.v1 import common_pb2 as _common_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class PermissionDecision(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    PERMISSION_DECISION_UNSPECIFIED: _ClassVar[PermissionDecision]
    PERMISSION_DECISION_ALLOW: _ClassVar[PermissionDecision]
    PERMISSION_DECISION_DENY: _ClassVar[PermissionDecision]

class PromptOutcome(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    PROMPT_OUTCOME_UNSPECIFIED: _ClassVar[PromptOutcome]
    PROMPT_OUTCOME_ANSWERED: _ClassVar[PromptOutcome]
    PROMPT_OUTCOME_DISMISSED: _ClassVar[PromptOutcome]
    PROMPT_OUTCOME_UNAVAILABLE: _ClassVar[PromptOutcome]

class CommandStatus(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    COMMAND_STATUS_UNSPECIFIED: _ClassVar[CommandStatus]
    COMMAND_STATUS_OK: _ClassVar[CommandStatus]
    COMMAND_STATUS_ERROR: _ClassVar[CommandStatus]
    COMMAND_STATUS_CANCELLED: _ClassVar[CommandStatus]

class CommandKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    COMMAND_KIND_UNSPECIFIED: _ClassVar[CommandKind]
    COMMAND_KIND_HARNESS: _ClassVar[CommandKind]
    COMMAND_KIND_LLM: _ClassVar[CommandKind]
    COMMAND_KIND_PROMPT_SHORTHAND: _ClassVar[CommandKind]

class CommandDisplay(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    COMMAND_DISPLAY_UNSPECIFIED: _ClassVar[CommandDisplay]
    COMMAND_DISPLAY_STATUS: _ClassVar[CommandDisplay]
    COMMAND_DISPLAY_VIEW: _ClassVar[CommandDisplay]
    COMMAND_DISPLAY_SILENT: _ClassVar[CommandDisplay]

class SessionLiveState(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SESSION_LIVE_STATE_UNSPECIFIED: _ClassVar[SessionLiveState]
    SESSION_LIVE_STATE_NOT_LIVE: _ClassVar[SessionLiveState]
    SESSION_LIVE_STATE_IDLE: _ClassVar[SessionLiveState]
    SESSION_LIVE_STATE_RUNNING: _ClassVar[SessionLiveState]
    SESSION_LIVE_STATE_WAITING: _ClassVar[SessionLiveState]
    SESSION_LIVE_STATE_ENDED: _ClassVar[SessionLiveState]

class SessionOutcome(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SESSION_OUTCOME_UNSPECIFIED: _ClassVar[SessionOutcome]
    SESSION_OUTCOME_NONE: _ClassVar[SessionOutcome]
    SESSION_OUTCOME_DONE: _ClassVar[SessionOutcome]
    SESSION_OUTCOME_FAILED: _ClassVar[SessionOutcome]
    SESSION_OUTCOME_CUT_OFF: _ClassVar[SessionOutcome]

class PermissionRunMode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    PERMISSION_RUN_MODE_UNSPECIFIED: _ClassVar[PermissionRunMode]
    PERMISSION_RUN_MODE_ALLOW_ONLY: _ClassVar[PermissionRunMode]
    PERMISSION_RUN_MODE_NORMAL: _ClassVar[PermissionRunMode]
    PERMISSION_RUN_MODE_BYPASS: _ClassVar[PermissionRunMode]

class SessionOrigin(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SESSION_ORIGIN_UNSPECIFIED: _ClassVar[SessionOrigin]
    SESSION_ORIGIN_INTERACTIVE: _ClassVar[SessionOrigin]
    SESSION_ORIGIN_HEADLESS: _ClassVar[SessionOrigin]
PERMISSION_DECISION_UNSPECIFIED: PermissionDecision
PERMISSION_DECISION_ALLOW: PermissionDecision
PERMISSION_DECISION_DENY: PermissionDecision
PROMPT_OUTCOME_UNSPECIFIED: PromptOutcome
PROMPT_OUTCOME_ANSWERED: PromptOutcome
PROMPT_OUTCOME_DISMISSED: PromptOutcome
PROMPT_OUTCOME_UNAVAILABLE: PromptOutcome
COMMAND_STATUS_UNSPECIFIED: CommandStatus
COMMAND_STATUS_OK: CommandStatus
COMMAND_STATUS_ERROR: CommandStatus
COMMAND_STATUS_CANCELLED: CommandStatus
COMMAND_KIND_UNSPECIFIED: CommandKind
COMMAND_KIND_HARNESS: CommandKind
COMMAND_KIND_LLM: CommandKind
COMMAND_KIND_PROMPT_SHORTHAND: CommandKind
COMMAND_DISPLAY_UNSPECIFIED: CommandDisplay
COMMAND_DISPLAY_STATUS: CommandDisplay
COMMAND_DISPLAY_VIEW: CommandDisplay
COMMAND_DISPLAY_SILENT: CommandDisplay
SESSION_LIVE_STATE_UNSPECIFIED: SessionLiveState
SESSION_LIVE_STATE_NOT_LIVE: SessionLiveState
SESSION_LIVE_STATE_IDLE: SessionLiveState
SESSION_LIVE_STATE_RUNNING: SessionLiveState
SESSION_LIVE_STATE_WAITING: SessionLiveState
SESSION_LIVE_STATE_ENDED: SessionLiveState
SESSION_OUTCOME_UNSPECIFIED: SessionOutcome
SESSION_OUTCOME_NONE: SessionOutcome
SESSION_OUTCOME_DONE: SessionOutcome
SESSION_OUTCOME_FAILED: SessionOutcome
SESSION_OUTCOME_CUT_OFF: SessionOutcome
PERMISSION_RUN_MODE_UNSPECIFIED: PermissionRunMode
PERMISSION_RUN_MODE_ALLOW_ONLY: PermissionRunMode
PERMISSION_RUN_MODE_NORMAL: PermissionRunMode
PERMISSION_RUN_MODE_BYPASS: PermissionRunMode
SESSION_ORIGIN_UNSPECIFIED: SessionOrigin
SESSION_ORIGIN_INTERACTIVE: SessionOrigin
SESSION_ORIGIN_HEADLESS: SessionOrigin

class UserChatTurn(_message.Message):
    __slots__ = ("text", "model", "agent_preset", "request_id", "own_turn")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    OWN_TURN_FIELD_NUMBER: _ClassVar[int]
    text: str
    model: str
    agent_preset: str
    request_id: str
    own_turn: bool
    def __init__(self, text: _Optional[str] = ..., model: _Optional[str] = ..., agent_preset: _Optional[str] = ..., request_id: _Optional[str] = ..., own_turn: _Optional[bool] = ...) -> None: ...

class CommandArgs(_message.Message):
    __slots__ = ("positional", "raw")
    POSITIONAL_FIELD_NUMBER: _ClassVar[int]
    RAW_FIELD_NUMBER: _ClassVar[int]
    positional: _containers.RepeatedScalarFieldContainer[str]
    raw: str
    def __init__(self, positional: _Optional[_Iterable[str]] = ..., raw: _Optional[str] = ...) -> None: ...

class CommandInvocation(_message.Message):
    __slots__ = ("request_id", "name", "args")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    ARGS_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    name: str
    args: CommandArgs
    def __init__(self, request_id: _Optional[str] = ..., name: _Optional[str] = ..., args: _Optional[_Union[CommandArgs, _Mapping]] = ...) -> None: ...

class PermissionResponse(_message.Message):
    __slots__ = ("request_id", "decision", "granted_keys", "deny_message", "stop_turn")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    DECISION_FIELD_NUMBER: _ClassVar[int]
    GRANTED_KEYS_FIELD_NUMBER: _ClassVar[int]
    DENY_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    STOP_TURN_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    decision: PermissionDecision
    granted_keys: _containers.RepeatedScalarFieldContainer[str]
    deny_message: str
    stop_turn: bool
    def __init__(self, request_id: _Optional[str] = ..., decision: _Optional[_Union[PermissionDecision, str]] = ..., granted_keys: _Optional[_Iterable[str]] = ..., deny_message: _Optional[str] = ..., stop_turn: _Optional[bool] = ...) -> None: ...

class ConfirmationResponse(_message.Message):
    __slots__ = ("request_id", "chosen_option")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    CHOSEN_OPTION_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    chosen_option: str
    def __init__(self, request_id: _Optional[str] = ..., chosen_option: _Optional[str] = ...) -> None: ...

class PluginPromptRequest(_message.Message):
    __slots__ = ("request_id", "kind", "payload_json")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    PAYLOAD_JSON_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    kind: str
    payload_json: str
    def __init__(self, request_id: _Optional[str] = ..., kind: _Optional[str] = ..., payload_json: _Optional[str] = ...) -> None: ...

class PluginPromptResponse(_message.Message):
    __slots__ = ("request_id", "outcome", "answer_json")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    ANSWER_JSON_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    outcome: PromptOutcome
    answer_json: str
    def __init__(self, request_id: _Optional[str] = ..., outcome: _Optional[_Union[PromptOutcome, str]] = ..., answer_json: _Optional[str] = ...) -> None: ...

class CancelTurn(_message.Message):
    __slots__ = ("include_queued", "turn_id")
    INCLUDE_QUEUED_FIELD_NUMBER: _ClassVar[int]
    TURN_ID_FIELD_NUMBER: _ClassVar[int]
    include_queued: bool
    turn_id: int
    def __init__(self, include_queued: _Optional[bool] = ..., turn_id: _Optional[int] = ...) -> None: ...

class CancelQueuedTurn(_message.Message):
    __slots__ = ("turn_id",)
    TURN_ID_FIELD_NUMBER: _ClassVar[int]
    turn_id: int
    def __init__(self, turn_id: _Optional[int] = ...) -> None: ...

class Attach(_message.Message):
    __slots__ = ("mode",)
    class Mode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        MODE_UNSPECIFIED: _ClassVar[Attach.Mode]
        DRIVER: _ClassVar[Attach.Mode]
        OBSERVER: _ClassVar[Attach.Mode]
    MODE_UNSPECIFIED: Attach.Mode
    DRIVER: Attach.Mode
    OBSERVER: Attach.Mode
    MODE_FIELD_NUMBER: _ClassVar[int]
    mode: Attach.Mode
    def __init__(self, mode: _Optional[_Union[Attach.Mode, str]] = ...) -> None: ...

class RewindRequest(_message.Message):
    __slots__ = ("target_seq", "redo", "step")
    TARGET_SEQ_FIELD_NUMBER: _ClassVar[int]
    REDO_FIELD_NUMBER: _ClassVar[int]
    STEP_FIELD_NUMBER: _ClassVar[int]
    target_seq: int
    redo: bool
    step: bool
    def __init__(self, target_seq: _Optional[int] = ..., redo: _Optional[bool] = ..., step: _Optional[bool] = ...) -> None: ...

class EndSession(_message.Message):
    __slots__ = ("mode",)
    class Mode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        MODE_UNSPECIFIED: _ClassVar[EndSession.Mode]
        TERMINATE: _ClassVar[EndSession.Mode]
        DETACH: _ClassVar[EndSession.Mode]
    MODE_UNSPECIFIED: EndSession.Mode
    TERMINATE: EndSession.Mode
    DETACH: EndSession.Mode
    MODE_FIELD_NUMBER: _ClassVar[int]
    mode: EndSession.Mode
    def __init__(self, mode: _Optional[_Union[EndSession.Mode, str]] = ...) -> None: ...

class ClientEvent(_message.Message):
    __slots__ = ("session_id", "chat_turn", "command", "permission_response", "confirmation_response", "plugin_prompt_response", "cancel", "attach", "rewind", "end_session", "set_run_mode", "cancel_queued_turn", "set_paused", "background_tools", "set_agent_preset", "set_model")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    CHAT_TURN_FIELD_NUMBER: _ClassVar[int]
    COMMAND_FIELD_NUMBER: _ClassVar[int]
    PERMISSION_RESPONSE_FIELD_NUMBER: _ClassVar[int]
    CONFIRMATION_RESPONSE_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_PROMPT_RESPONSE_FIELD_NUMBER: _ClassVar[int]
    CANCEL_FIELD_NUMBER: _ClassVar[int]
    ATTACH_FIELD_NUMBER: _ClassVar[int]
    REWIND_FIELD_NUMBER: _ClassVar[int]
    END_SESSION_FIELD_NUMBER: _ClassVar[int]
    SET_RUN_MODE_FIELD_NUMBER: _ClassVar[int]
    CANCEL_QUEUED_TURN_FIELD_NUMBER: _ClassVar[int]
    SET_PAUSED_FIELD_NUMBER: _ClassVar[int]
    BACKGROUND_TOOLS_FIELD_NUMBER: _ClassVar[int]
    SET_AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    SET_MODEL_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    chat_turn: UserChatTurn
    command: CommandInvocation
    permission_response: PermissionResponse
    confirmation_response: ConfirmationResponse
    plugin_prompt_response: PluginPromptResponse
    cancel: CancelTurn
    attach: Attach
    rewind: RewindRequest
    end_session: EndSession
    set_run_mode: SetRunModeEvent
    cancel_queued_turn: CancelQueuedTurn
    set_paused: SetPausedEvent
    background_tools: BackgroundToolCalls
    set_agent_preset: SetAgentPreset
    set_model: SetModel
    def __init__(self, session_id: _Optional[str] = ..., chat_turn: _Optional[_Union[UserChatTurn, _Mapping]] = ..., command: _Optional[_Union[CommandInvocation, _Mapping]] = ..., permission_response: _Optional[_Union[PermissionResponse, _Mapping]] = ..., confirmation_response: _Optional[_Union[ConfirmationResponse, _Mapping]] = ..., plugin_prompt_response: _Optional[_Union[PluginPromptResponse, _Mapping]] = ..., cancel: _Optional[_Union[CancelTurn, _Mapping]] = ..., attach: _Optional[_Union[Attach, _Mapping]] = ..., rewind: _Optional[_Union[RewindRequest, _Mapping]] = ..., end_session: _Optional[_Union[EndSession, _Mapping]] = ..., set_run_mode: _Optional[_Union[SetRunModeEvent, _Mapping]] = ..., cancel_queued_turn: _Optional[_Union[CancelQueuedTurn, _Mapping]] = ..., set_paused: _Optional[_Union[SetPausedEvent, _Mapping]] = ..., background_tools: _Optional[_Union[BackgroundToolCalls, _Mapping]] = ..., set_agent_preset: _Optional[_Union[SetAgentPreset, _Mapping]] = ..., set_model: _Optional[_Union[SetModel, _Mapping]] = ...) -> None: ...

class SetAgentPreset(_message.Message):
    __slots__ = ("request_id", "name")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    name: str
    def __init__(self, request_id: _Optional[str] = ..., name: _Optional[str] = ...) -> None: ...

class SetModel(_message.Message):
    __slots__ = ("request_id", "model")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    model: str
    def __init__(self, request_id: _Optional[str] = ..., model: _Optional[str] = ...) -> None: ...

class BackgroundToolCalls(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class SetPausedEvent(_message.Message):
    __slots__ = ("paused",)
    PAUSED_FIELD_NUMBER: _ClassVar[int]
    paused: bool
    def __init__(self, paused: _Optional[bool] = ...) -> None: ...

class SetRunModeEvent(_message.Message):
    __slots__ = ("run_mode",)
    RUN_MODE_FIELD_NUMBER: _ClassVar[int]
    run_mode: PermissionRunMode
    def __init__(self, run_mode: _Optional[_Union[PermissionRunMode, str]] = ...) -> None: ...

class GrantOffer(_message.Message):
    __slots__ = ("key", "label")
    KEY_FIELD_NUMBER: _ClassVar[int]
    LABEL_FIELD_NUMBER: _ClassVar[int]
    key: str
    label: str
    def __init__(self, key: _Optional[str] = ..., label: _Optional[str] = ...) -> None: ...

class PermissionRequest(_message.Message):
    __slots__ = ("request_id", "tool_name", "summary", "grants", "complete", "reason", "preview", "plugin")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    TOOL_NAME_FIELD_NUMBER: _ClassVar[int]
    SUMMARY_FIELD_NUMBER: _ClassVar[int]
    GRANTS_FIELD_NUMBER: _ClassVar[int]
    COMPLETE_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    PREVIEW_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    tool_name: str
    summary: str
    grants: _containers.RepeatedCompositeFieldContainer[GrantOffer]
    complete: bool
    reason: str
    preview: str
    plugin: str
    def __init__(self, request_id: _Optional[str] = ..., tool_name: _Optional[str] = ..., summary: _Optional[str] = ..., grants: _Optional[_Iterable[_Union[GrantOffer, _Mapping]]] = ..., complete: _Optional[bool] = ..., reason: _Optional[str] = ..., preview: _Optional[str] = ..., plugin: _Optional[str] = ...) -> None: ...

class ConfirmationRequest(_message.Message):
    __slots__ = ("request_id", "kind", "title", "detail", "options", "safe_option", "command_request_id")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    DETAIL_FIELD_NUMBER: _ClassVar[int]
    OPTIONS_FIELD_NUMBER: _ClassVar[int]
    SAFE_OPTION_FIELD_NUMBER: _ClassVar[int]
    COMMAND_REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    kind: str
    title: str
    detail: str
    options: _containers.RepeatedScalarFieldContainer[str]
    safe_option: str
    command_request_id: str
    def __init__(self, request_id: _Optional[str] = ..., kind: _Optional[str] = ..., title: _Optional[str] = ..., detail: _Optional[str] = ..., options: _Optional[_Iterable[str]] = ..., safe_option: _Optional[str] = ..., command_request_id: _Optional[str] = ...) -> None: ...

class CommandResult(_message.Message):
    __slots__ = ("request_id", "status", "message", "display", "view_hint", "submitted_turn")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_FIELD_NUMBER: _ClassVar[int]
    VIEW_HINT_FIELD_NUMBER: _ClassVar[int]
    SUBMITTED_TURN_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    status: CommandStatus
    message: str
    display: CommandDisplay
    view_hint: str
    submitted_turn: bool
    def __init__(self, request_id: _Optional[str] = ..., status: _Optional[_Union[CommandStatus, str]] = ..., message: _Optional[str] = ..., display: _Optional[_Union[CommandDisplay, str]] = ..., view_hint: _Optional[str] = ..., submitted_turn: _Optional[bool] = ...) -> None: ...

class CommandInfo(_message.Message):
    __slots__ = ("name", "summary", "kind", "runs_beside_turn", "requires_session", "sensitive_args")
    NAME_FIELD_NUMBER: _ClassVar[int]
    SUMMARY_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    RUNS_BESIDE_TURN_FIELD_NUMBER: _ClassVar[int]
    REQUIRES_SESSION_FIELD_NUMBER: _ClassVar[int]
    SENSITIVE_ARGS_FIELD_NUMBER: _ClassVar[int]
    name: str
    summary: str
    kind: CommandKind
    runs_beside_turn: bool
    requires_session: bool
    sensitive_args: bool
    def __init__(self, name: _Optional[str] = ..., summary: _Optional[str] = ..., kind: _Optional[_Union[CommandKind, str]] = ..., runs_beside_turn: _Optional[bool] = ..., requires_session: _Optional[bool] = ..., sensitive_args: _Optional[bool] = ...) -> None: ...

class RunSessionlessCommandRequest(_message.Message):
    __slots__ = ("name", "args")
    NAME_FIELD_NUMBER: _ClassVar[int]
    ARGS_FIELD_NUMBER: _ClassVar[int]
    name: str
    args: CommandArgs
    def __init__(self, name: _Optional[str] = ..., args: _Optional[_Union[CommandArgs, _Mapping]] = ...) -> None: ...

class RunSessionlessCommandResponse(_message.Message):
    __slots__ = ("result",)
    RESULT_FIELD_NUMBER: _ClassVar[int]
    result: CommandResult
    def __init__(self, result: _Optional[_Union[CommandResult, _Mapping]] = ...) -> None: ...

class ListCommandsRequest(_message.Message):
    __slots__ = ("project_root", "session_id")
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    project_root: str
    session_id: str
    def __init__(self, project_root: _Optional[str] = ..., session_id: _Optional[str] = ...) -> None: ...

class ListCommandsResponse(_message.Message):
    __slots__ = ("commands",)
    COMMANDS_FIELD_NUMBER: _ClassVar[int]
    commands: _containers.RepeatedCompositeFieldContainer[CommandInfo]
    def __init__(self, commands: _Optional[_Iterable[_Union[CommandInfo, _Mapping]]] = ...) -> None: ...

class SessionLaunchedEvent(_message.Message):
    __slots__ = ("session_id", "launched_by_session_id", "root_session_id", "depth", "title", "agent_preset", "owned", "focus", "generation")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    ROOT_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    DEPTH_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    OWNED_FIELD_NUMBER: _ClassVar[int]
    FOCUS_FIELD_NUMBER: _ClassVar[int]
    GENERATION_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    launched_by_session_id: str
    root_session_id: str
    depth: int
    title: str
    agent_preset: str
    owned: bool
    focus: bool
    generation: int
    def __init__(self, session_id: _Optional[str] = ..., launched_by_session_id: _Optional[str] = ..., root_session_id: _Optional[str] = ..., depth: _Optional[int] = ..., title: _Optional[str] = ..., agent_preset: _Optional[str] = ..., owned: _Optional[bool] = ..., focus: _Optional[bool] = ..., generation: _Optional[int] = ...) -> None: ...

class SessionLaunchEndedEvent(_message.Message):
    __slots__ = ("session_id", "launched_by_session_id", "root_session_id", "stop_reason", "session_ended", "generation")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    ROOT_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    STOP_REASON_FIELD_NUMBER: _ClassVar[int]
    SESSION_ENDED_FIELD_NUMBER: _ClassVar[int]
    GENERATION_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    launched_by_session_id: str
    root_session_id: str
    stop_reason: _common_pb2.StopReason
    session_ended: bool
    generation: int
    def __init__(self, session_id: _Optional[str] = ..., launched_by_session_id: _Optional[str] = ..., root_session_id: _Optional[str] = ..., stop_reason: _Optional[_Union[_common_pb2.StopReason, str]] = ..., session_ended: _Optional[bool] = ..., generation: _Optional[int] = ...) -> None: ...

class SessionMetadataEvent(_message.Message):
    __slots__ = ("session_id", "name", "agent_preset", "model", "permission_mode", "context_window_tokens", "paused", "retention_class", "retention_source", "retention_seconds", "retention_unknown", "agent_preset_display_name")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    PERMISSION_MODE_FIELD_NUMBER: _ClassVar[int]
    CONTEXT_WINDOW_TOKENS_FIELD_NUMBER: _ClassVar[int]
    PAUSED_FIELD_NUMBER: _ClassVar[int]
    RETENTION_CLASS_FIELD_NUMBER: _ClassVar[int]
    RETENTION_SOURCE_FIELD_NUMBER: _ClassVar[int]
    RETENTION_SECONDS_FIELD_NUMBER: _ClassVar[int]
    RETENTION_UNKNOWN_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_DISPLAY_NAME_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    name: str
    agent_preset: str
    model: str
    permission_mode: str
    context_window_tokens: int
    paused: bool
    retention_class: str
    retention_source: str
    retention_seconds: int
    retention_unknown: bool
    agent_preset_display_name: str
    def __init__(self, session_id: _Optional[str] = ..., name: _Optional[str] = ..., agent_preset: _Optional[str] = ..., model: _Optional[str] = ..., permission_mode: _Optional[str] = ..., context_window_tokens: _Optional[int] = ..., paused: _Optional[bool] = ..., retention_class: _Optional[str] = ..., retention_source: _Optional[str] = ..., retention_seconds: _Optional[int] = ..., retention_unknown: _Optional[bool] = ..., agent_preset_display_name: _Optional[str] = ...) -> None: ...

class TurnCompletedEvent(_message.Message):
    __slots__ = ("stop_reason", "usage", "hit_max_turns", "usage_estimated", "result_json", "result_failure", "stop_plugin", "stop_code", "fallback_model")
    STOP_REASON_FIELD_NUMBER: _ClassVar[int]
    USAGE_FIELD_NUMBER: _ClassVar[int]
    HIT_MAX_TURNS_FIELD_NUMBER: _ClassVar[int]
    USAGE_ESTIMATED_FIELD_NUMBER: _ClassVar[int]
    RESULT_JSON_FIELD_NUMBER: _ClassVar[int]
    RESULT_FAILURE_FIELD_NUMBER: _ClassVar[int]
    STOP_PLUGIN_FIELD_NUMBER: _ClassVar[int]
    STOP_CODE_FIELD_NUMBER: _ClassVar[int]
    FALLBACK_MODEL_FIELD_NUMBER: _ClassVar[int]
    stop_reason: _common_pb2.StopReason
    usage: _common_pb2.Usage
    hit_max_turns: bool
    usage_estimated: bool
    result_json: str
    result_failure: str
    stop_plugin: str
    stop_code: str
    fallback_model: str
    def __init__(self, stop_reason: _Optional[_Union[_common_pb2.StopReason, str]] = ..., usage: _Optional[_Union[_common_pb2.Usage, _Mapping]] = ..., hit_max_turns: _Optional[bool] = ..., usage_estimated: _Optional[bool] = ..., result_json: _Optional[str] = ..., result_failure: _Optional[str] = ..., stop_plugin: _Optional[str] = ..., stop_code: _Optional[str] = ..., fallback_model: _Optional[str] = ...) -> None: ...

class BackgroundTaskEvent(_message.Message):
    __slots__ = ("tool_use_id", "command", "state", "tool_name")
    class State(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        STARTED: _ClassVar[BackgroundTaskEvent.State]
        COMPLETED: _ClassVar[BackgroundTaskEvent.State]
        FAILED: _ClassVar[BackgroundTaskEvent.State]
        TIMED_OUT: _ClassVar[BackgroundTaskEvent.State]
        KILLED: _ClassVar[BackgroundTaskEvent.State]
    STARTED: BackgroundTaskEvent.State
    COMPLETED: BackgroundTaskEvent.State
    FAILED: BackgroundTaskEvent.State
    TIMED_OUT: BackgroundTaskEvent.State
    KILLED: BackgroundTaskEvent.State
    TOOL_USE_ID_FIELD_NUMBER: _ClassVar[int]
    COMMAND_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    TOOL_NAME_FIELD_NUMBER: _ClassVar[int]
    tool_use_id: str
    command: str
    state: BackgroundTaskEvent.State
    tool_name: str
    def __init__(self, tool_use_id: _Optional[str] = ..., command: _Optional[str] = ..., state: _Optional[_Union[BackgroundTaskEvent.State, str]] = ..., tool_name: _Optional[str] = ...) -> None: ...

class SessionRewoundEvent(_message.Message):
    __slots__ = ("truncated_to_seq", "active_last_seq")
    TRUNCATED_TO_SEQ_FIELD_NUMBER: _ClassVar[int]
    ACTIVE_LAST_SEQ_FIELD_NUMBER: _ClassVar[int]
    truncated_to_seq: int
    active_last_seq: int
    def __init__(self, truncated_to_seq: _Optional[int] = ..., active_last_seq: _Optional[int] = ...) -> None: ...

class SessionEndedEvent(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class ResyncRequiredEvent(_message.Message):
    __slots__ = ("reason", "turn_in_flight", "running_turn_id", "turns_completed", "snapshot")
    REASON_FIELD_NUMBER: _ClassVar[int]
    TURN_IN_FLIGHT_FIELD_NUMBER: _ClassVar[int]
    RUNNING_TURN_ID_FIELD_NUMBER: _ClassVar[int]
    TURNS_COMPLETED_FIELD_NUMBER: _ClassVar[int]
    SNAPSHOT_FIELD_NUMBER: _ClassVar[int]
    reason: str
    turn_in_flight: bool
    running_turn_id: int
    turns_completed: int
    snapshot: ResyncSnapshot
    def __init__(self, reason: _Optional[str] = ..., turn_in_flight: _Optional[bool] = ..., running_turn_id: _Optional[int] = ..., turns_completed: _Optional[int] = ..., snapshot: _Optional[_Union[ResyncSnapshot, _Mapping]] = ...) -> None: ...

class ResyncSnapshot(_message.Message):
    __slots__ = ("commands_in_flight", "queued_turns", "open_prompts", "last_seq")
    COMMANDS_IN_FLIGHT_FIELD_NUMBER: _ClassVar[int]
    QUEUED_TURNS_FIELD_NUMBER: _ClassVar[int]
    OPEN_PROMPTS_FIELD_NUMBER: _ClassVar[int]
    LAST_SEQ_FIELD_NUMBER: _ClassVar[int]
    commands_in_flight: _containers.RepeatedScalarFieldContainer[str]
    queued_turns: _containers.RepeatedCompositeFieldContainer[TurnQueuedEvent]
    open_prompts: _containers.RepeatedScalarFieldContainer[str]
    last_seq: int
    def __init__(self, commands_in_flight: _Optional[_Iterable[str]] = ..., queued_turns: _Optional[_Iterable[_Union[TurnQueuedEvent, _Mapping]]] = ..., open_prompts: _Optional[_Iterable[str]] = ..., last_seq: _Optional[int] = ...) -> None: ...

class PromptResolvedEvent(_message.Message):
    __slots__ = ("request_id",)
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    def __init__(self, request_id: _Optional[str] = ...) -> None: ...

class NoticeEvent(_message.Message):
    __slots__ = ("message", "retry", "fallback")
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    RETRY_FIELD_NUMBER: _ClassVar[int]
    FALLBACK_FIELD_NUMBER: _ClassVar[int]
    message: str
    retry: ProviderRetry
    fallback: ProviderFallback
    def __init__(self, message: _Optional[str] = ..., retry: _Optional[_Union[ProviderRetry, _Mapping]] = ..., fallback: _Optional[_Union[ProviderFallback, _Mapping]] = ...) -> None: ...

class ProviderRetry(_message.Message):
    __slots__ = ("error", "attempt", "max_retries", "delay_ms")
    ERROR_FIELD_NUMBER: _ClassVar[int]
    ATTEMPT_FIELD_NUMBER: _ClassVar[int]
    MAX_RETRIES_FIELD_NUMBER: _ClassVar[int]
    DELAY_MS_FIELD_NUMBER: _ClassVar[int]
    error: _common_pb2.ErrorEvent
    attempt: int
    max_retries: int
    delay_ms: int
    def __init__(self, error: _Optional[_Union[_common_pb2.ErrorEvent, _Mapping]] = ..., attempt: _Optional[int] = ..., max_retries: _Optional[int] = ..., delay_ms: _Optional[int] = ...) -> None: ...

class ProviderFallback(_message.Message):
    __slots__ = ("error", "from_model", "to_model", "index", "count")
    ERROR_FIELD_NUMBER: _ClassVar[int]
    FROM_MODEL_FIELD_NUMBER: _ClassVar[int]
    TO_MODEL_FIELD_NUMBER: _ClassVar[int]
    INDEX_FIELD_NUMBER: _ClassVar[int]
    COUNT_FIELD_NUMBER: _ClassVar[int]
    error: _common_pb2.ErrorEvent
    from_model: str
    to_model: str
    index: int
    count: int
    def __init__(self, error: _Optional[_Union[_common_pb2.ErrorEvent, _Mapping]] = ..., from_model: _Optional[str] = ..., to_model: _Optional[str] = ..., index: _Optional[int] = ..., count: _Optional[int] = ...) -> None: ...

class ServerEvent(_message.Message):
    __slots__ = ("session_id", "stream_event", "tool_execution", "tool_output_delta", "permission_request", "confirmation_request", "command_result", "session_metadata", "error", "turn_completed", "background_task", "session_rewound", "session_ended", "resync_required", "prompt_resolved", "plugin_prompt", "turn_queued", "turn_canceled", "compaction", "turn_started", "session_idle", "notice", "session_launched", "session_launch_ended")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    STREAM_EVENT_FIELD_NUMBER: _ClassVar[int]
    TOOL_EXECUTION_FIELD_NUMBER: _ClassVar[int]
    TOOL_OUTPUT_DELTA_FIELD_NUMBER: _ClassVar[int]
    PERMISSION_REQUEST_FIELD_NUMBER: _ClassVar[int]
    CONFIRMATION_REQUEST_FIELD_NUMBER: _ClassVar[int]
    COMMAND_RESULT_FIELD_NUMBER: _ClassVar[int]
    SESSION_METADATA_FIELD_NUMBER: _ClassVar[int]
    ERROR_FIELD_NUMBER: _ClassVar[int]
    TURN_COMPLETED_FIELD_NUMBER: _ClassVar[int]
    BACKGROUND_TASK_FIELD_NUMBER: _ClassVar[int]
    SESSION_REWOUND_FIELD_NUMBER: _ClassVar[int]
    SESSION_ENDED_FIELD_NUMBER: _ClassVar[int]
    RESYNC_REQUIRED_FIELD_NUMBER: _ClassVar[int]
    PROMPT_RESOLVED_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_PROMPT_FIELD_NUMBER: _ClassVar[int]
    TURN_QUEUED_FIELD_NUMBER: _ClassVar[int]
    TURN_CANCELED_FIELD_NUMBER: _ClassVar[int]
    COMPACTION_FIELD_NUMBER: _ClassVar[int]
    TURN_STARTED_FIELD_NUMBER: _ClassVar[int]
    SESSION_IDLE_FIELD_NUMBER: _ClassVar[int]
    NOTICE_FIELD_NUMBER: _ClassVar[int]
    SESSION_LAUNCHED_FIELD_NUMBER: _ClassVar[int]
    SESSION_LAUNCH_ENDED_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    stream_event: _common_pb2.StreamEvent
    tool_execution: _common_pb2.ToolExecutionEvent
    tool_output_delta: _common_pb2.ToolOutputDeltaEvent
    permission_request: PermissionRequest
    confirmation_request: ConfirmationRequest
    command_result: CommandResult
    session_metadata: SessionMetadataEvent
    error: _common_pb2.ErrorEvent
    turn_completed: TurnCompletedEvent
    background_task: BackgroundTaskEvent
    session_rewound: SessionRewoundEvent
    session_ended: SessionEndedEvent
    resync_required: ResyncRequiredEvent
    prompt_resolved: PromptResolvedEvent
    plugin_prompt: PluginPromptRequest
    turn_queued: TurnQueuedEvent
    turn_canceled: TurnCanceledEvent
    compaction: CompactionEvent
    turn_started: TurnStartedEvent
    session_idle: SessionIdleEvent
    notice: NoticeEvent
    session_launched: SessionLaunchedEvent
    session_launch_ended: SessionLaunchEndedEvent
    def __init__(self, session_id: _Optional[str] = ..., stream_event: _Optional[_Union[_common_pb2.StreamEvent, _Mapping]] = ..., tool_execution: _Optional[_Union[_common_pb2.ToolExecutionEvent, _Mapping]] = ..., tool_output_delta: _Optional[_Union[_common_pb2.ToolOutputDeltaEvent, _Mapping]] = ..., permission_request: _Optional[_Union[PermissionRequest, _Mapping]] = ..., confirmation_request: _Optional[_Union[ConfirmationRequest, _Mapping]] = ..., command_result: _Optional[_Union[CommandResult, _Mapping]] = ..., session_metadata: _Optional[_Union[SessionMetadataEvent, _Mapping]] = ..., error: _Optional[_Union[_common_pb2.ErrorEvent, _Mapping]] = ..., turn_completed: _Optional[_Union[TurnCompletedEvent, _Mapping]] = ..., background_task: _Optional[_Union[BackgroundTaskEvent, _Mapping]] = ..., session_rewound: _Optional[_Union[SessionRewoundEvent, _Mapping]] = ..., session_ended: _Optional[_Union[SessionEndedEvent, _Mapping]] = ..., resync_required: _Optional[_Union[ResyncRequiredEvent, _Mapping]] = ..., prompt_resolved: _Optional[_Union[PromptResolvedEvent, _Mapping]] = ..., plugin_prompt: _Optional[_Union[PluginPromptRequest, _Mapping]] = ..., turn_queued: _Optional[_Union[TurnQueuedEvent, _Mapping]] = ..., turn_canceled: _Optional[_Union[TurnCanceledEvent, _Mapping]] = ..., compaction: _Optional[_Union[CompactionEvent, _Mapping]] = ..., turn_started: _Optional[_Union[TurnStartedEvent, _Mapping]] = ..., session_idle: _Optional[_Union[SessionIdleEvent, _Mapping]] = ..., notice: _Optional[_Union[NoticeEvent, _Mapping]] = ..., session_launched: _Optional[_Union[SessionLaunchedEvent, _Mapping]] = ..., session_launch_ended: _Optional[_Union[SessionLaunchEndedEvent, _Mapping]] = ...) -> None: ...

class SessionIdleEvent(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class CompactionEvent(_message.Message):
    __slots__ = ("at_seq", "boundary_seq", "folded_messages", "tokens_before", "tokens_after", "summary", "trigger", "created_at_unix_ms", "warning", "skipped", "reported_tokens_before")
    AT_SEQ_FIELD_NUMBER: _ClassVar[int]
    BOUNDARY_SEQ_FIELD_NUMBER: _ClassVar[int]
    FOLDED_MESSAGES_FIELD_NUMBER: _ClassVar[int]
    TOKENS_BEFORE_FIELD_NUMBER: _ClassVar[int]
    TOKENS_AFTER_FIELD_NUMBER: _ClassVar[int]
    SUMMARY_FIELD_NUMBER: _ClassVar[int]
    TRIGGER_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    WARNING_FIELD_NUMBER: _ClassVar[int]
    SKIPPED_FIELD_NUMBER: _ClassVar[int]
    REPORTED_TOKENS_BEFORE_FIELD_NUMBER: _ClassVar[int]
    at_seq: int
    boundary_seq: int
    folded_messages: int
    tokens_before: int
    tokens_after: int
    summary: str
    trigger: str
    created_at_unix_ms: int
    warning: str
    skipped: bool
    reported_tokens_before: int
    def __init__(self, at_seq: _Optional[int] = ..., boundary_seq: _Optional[int] = ..., folded_messages: _Optional[int] = ..., tokens_before: _Optional[int] = ..., tokens_after: _Optional[int] = ..., summary: _Optional[str] = ..., trigger: _Optional[str] = ..., created_at_unix_ms: _Optional[int] = ..., warning: _Optional[str] = ..., skipped: _Optional[bool] = ..., reported_tokens_before: _Optional[int] = ...) -> None: ...

class TurnQueuedEvent(_message.Message):
    __slots__ = ("turn_id", "text", "steered", "request_id")
    TURN_ID_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    STEERED_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    turn_id: int
    text: str
    steered: bool
    request_id: str
    def __init__(self, turn_id: _Optional[int] = ..., text: _Optional[str] = ..., steered: _Optional[bool] = ..., request_id: _Optional[str] = ...) -> None: ...

class TurnCanceledEvent(_message.Message):
    __slots__ = ("turn_id", "removed")
    TURN_ID_FIELD_NUMBER: _ClassVar[int]
    REMOVED_FIELD_NUMBER: _ClassVar[int]
    turn_id: int
    removed: bool
    def __init__(self, turn_id: _Optional[int] = ..., removed: _Optional[bool] = ...) -> None: ...

class TurnStartedEvent(_message.Message):
    __slots__ = ("turn_id",)
    TURN_ID_FIELD_NUMBER: _ClassVar[int]
    turn_id: int
    def __init__(self, turn_id: _Optional[int] = ...) -> None: ...

class StoredMessage(_message.Message):
    __slots__ = ("seq", "message", "token_count", "created_at_unix_ms", "agent_preset", "model", "sent_by_session_id")
    SEQ_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    TOKEN_COUNT_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    SENT_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    seq: int
    message: _common_pb2.Message
    token_count: int
    created_at_unix_ms: int
    agent_preset: str
    model: str
    sent_by_session_id: str
    def __init__(self, seq: _Optional[int] = ..., message: _Optional[_Union[_common_pb2.Message, _Mapping]] = ..., token_count: _Optional[int] = ..., created_at_unix_ms: _Optional[int] = ..., agent_preset: _Optional[str] = ..., model: _Optional[str] = ..., sent_by_session_id: _Optional[str] = ...) -> None: ...

class GetMessagesRequest(_message.Message):
    __slots__ = ("session_id", "before_seq", "limit", "after_seq")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    BEFORE_SEQ_FIELD_NUMBER: _ClassVar[int]
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    AFTER_SEQ_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    before_seq: int
    limit: int
    after_seq: int
    def __init__(self, session_id: _Optional[str] = ..., before_seq: _Optional[int] = ..., limit: _Optional[int] = ..., after_seq: _Optional[int] = ...) -> None: ...

class GetMessagesResponse(_message.Message):
    __slots__ = ("messages", "has_more", "compactions", "pruned")
    MESSAGES_FIELD_NUMBER: _ClassVar[int]
    HAS_MORE_FIELD_NUMBER: _ClassVar[int]
    COMPACTIONS_FIELD_NUMBER: _ClassVar[int]
    PRUNED_FIELD_NUMBER: _ClassVar[int]
    messages: _containers.RepeatedCompositeFieldContainer[StoredMessage]
    has_more: bool
    compactions: _containers.RepeatedCompositeFieldContainer[CompactionEvent]
    pruned: bool
    def __init__(self, messages: _Optional[_Iterable[_Union[StoredMessage, _Mapping]]] = ..., has_more: _Optional[bool] = ..., compactions: _Optional[_Iterable[_Union[CompactionEvent, _Mapping]]] = ..., pruned: _Optional[bool] = ...) -> None: ...

class SuggestPathsRequest(_message.Message):
    __slots__ = ("session_id", "prefix", "limit", "project_root")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    PREFIX_FIELD_NUMBER: _ClassVar[int]
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    prefix: str
    limit: int
    project_root: str
    def __init__(self, session_id: _Optional[str] = ..., prefix: _Optional[str] = ..., limit: _Optional[int] = ..., project_root: _Optional[str] = ...) -> None: ...

class SuggestPathsResponse(_message.Message):
    __slots__ = ("paths",)
    PATHS_FIELD_NUMBER: _ClassVar[int]
    paths: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, paths: _Optional[_Iterable[str]] = ...) -> None: ...

class SessionSummary(_message.Message):
    __slots__ = ("session_id", "name", "agent_preset", "project_root", "message_count", "created_at_unix_ms", "updated_at_unix_ms", "is_live", "forked_from_session_id", "model", "launched_by_session_id", "origin", "retention_class", "retention_source", "expires_at_unix_ms", "retention_unknown", "pruned_at_unix_ms", "child_count", "outcome", "group_id", "group_name", "group_project_root", "launched_count", "group_title", "live_state", "pending_prompt_kind", "root_session_id", "depth", "subtree_count", "subtree_launched_count")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_COUNT_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    UPDATED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    IS_LIVE_FIELD_NUMBER: _ClassVar[int]
    FORKED_FROM_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    ORIGIN_FIELD_NUMBER: _ClassVar[int]
    RETENTION_CLASS_FIELD_NUMBER: _ClassVar[int]
    RETENTION_SOURCE_FIELD_NUMBER: _ClassVar[int]
    EXPIRES_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    RETENTION_UNKNOWN_FIELD_NUMBER: _ClassVar[int]
    PRUNED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    CHILD_COUNT_FIELD_NUMBER: _ClassVar[int]
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    GROUP_ID_FIELD_NUMBER: _ClassVar[int]
    GROUP_NAME_FIELD_NUMBER: _ClassVar[int]
    GROUP_PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_COUNT_FIELD_NUMBER: _ClassVar[int]
    GROUP_TITLE_FIELD_NUMBER: _ClassVar[int]
    LIVE_STATE_FIELD_NUMBER: _ClassVar[int]
    PENDING_PROMPT_KIND_FIELD_NUMBER: _ClassVar[int]
    ROOT_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    DEPTH_FIELD_NUMBER: _ClassVar[int]
    SUBTREE_COUNT_FIELD_NUMBER: _ClassVar[int]
    SUBTREE_LAUNCHED_COUNT_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    name: str
    agent_preset: str
    project_root: str
    message_count: int
    created_at_unix_ms: int
    updated_at_unix_ms: int
    is_live: bool
    forked_from_session_id: str
    model: str
    launched_by_session_id: str
    origin: str
    retention_class: str
    retention_source: str
    expires_at_unix_ms: int
    retention_unknown: bool
    pruned_at_unix_ms: int
    child_count: int
    outcome: RunOutcome
    group_id: str
    group_name: str
    group_project_root: str
    launched_count: int
    group_title: str
    live_state: SessionLiveState
    pending_prompt_kind: str
    root_session_id: str
    depth: int
    subtree_count: int
    subtree_launched_count: int
    def __init__(self, session_id: _Optional[str] = ..., name: _Optional[str] = ..., agent_preset: _Optional[str] = ..., project_root: _Optional[str] = ..., message_count: _Optional[int] = ..., created_at_unix_ms: _Optional[int] = ..., updated_at_unix_ms: _Optional[int] = ..., is_live: _Optional[bool] = ..., forked_from_session_id: _Optional[str] = ..., model: _Optional[str] = ..., launched_by_session_id: _Optional[str] = ..., origin: _Optional[str] = ..., retention_class: _Optional[str] = ..., retention_source: _Optional[str] = ..., expires_at_unix_ms: _Optional[int] = ..., retention_unknown: _Optional[bool] = ..., pruned_at_unix_ms: _Optional[int] = ..., child_count: _Optional[int] = ..., outcome: _Optional[_Union[RunOutcome, _Mapping]] = ..., group_id: _Optional[str] = ..., group_name: _Optional[str] = ..., group_project_root: _Optional[str] = ..., launched_count: _Optional[int] = ..., group_title: _Optional[str] = ..., live_state: _Optional[_Union[SessionLiveState, str]] = ..., pending_prompt_kind: _Optional[str] = ..., root_session_id: _Optional[str] = ..., depth: _Optional[int] = ..., subtree_count: _Optional[int] = ..., subtree_launched_count: _Optional[int] = ...) -> None: ...

class SessionCursor(_message.Message):
    __slots__ = ("updated_at_unix_ms", "session_id")
    UPDATED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    updated_at_unix_ms: int
    session_id: str
    def __init__(self, updated_at_unix_ms: _Optional[int] = ..., session_id: _Optional[str] = ...) -> None: ...

class RunOutcome(_message.Message):
    __slots__ = ("stop_reason", "failure", "result_json", "turn_count")
    STOP_REASON_FIELD_NUMBER: _ClassVar[int]
    FAILURE_FIELD_NUMBER: _ClassVar[int]
    RESULT_JSON_FIELD_NUMBER: _ClassVar[int]
    TURN_COUNT_FIELD_NUMBER: _ClassVar[int]
    stop_reason: str
    failure: str
    result_json: str
    turn_count: int
    def __init__(self, stop_reason: _Optional[str] = ..., failure: _Optional[str] = ..., result_json: _Optional[str] = ..., turn_count: _Optional[int] = ...) -> None: ...

class GroupSummary(_message.Message):
    __slots__ = ("group_id", "name", "project_root", "tool", "status", "output_path", "retention_class", "launched_by_session_id", "created_at_unix_ms", "last_activity_unix_ms", "member_count", "failed_count", "live_count", "deleted_at_unix_ms", "title", "title_source", "plugin_options")
    class PluginOptionsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    GROUP_ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    TOOL_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    OUTPUT_PATH_FIELD_NUMBER: _ClassVar[int]
    RETENTION_CLASS_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    LAST_ACTIVITY_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    MEMBER_COUNT_FIELD_NUMBER: _ClassVar[int]
    FAILED_COUNT_FIELD_NUMBER: _ClassVar[int]
    LIVE_COUNT_FIELD_NUMBER: _ClassVar[int]
    DELETED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    TITLE_SOURCE_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_OPTIONS_FIELD_NUMBER: _ClassVar[int]
    group_id: str
    name: str
    project_root: str
    tool: str
    status: str
    output_path: str
    retention_class: str
    launched_by_session_id: str
    created_at_unix_ms: int
    last_activity_unix_ms: int
    member_count: int
    failed_count: int
    live_count: int
    deleted_at_unix_ms: int
    title: str
    title_source: str
    plugin_options: _containers.ScalarMap[str, str]
    def __init__(self, group_id: _Optional[str] = ..., name: _Optional[str] = ..., project_root: _Optional[str] = ..., tool: _Optional[str] = ..., status: _Optional[str] = ..., output_path: _Optional[str] = ..., retention_class: _Optional[str] = ..., launched_by_session_id: _Optional[str] = ..., created_at_unix_ms: _Optional[int] = ..., last_activity_unix_ms: _Optional[int] = ..., member_count: _Optional[int] = ..., failed_count: _Optional[int] = ..., live_count: _Optional[int] = ..., deleted_at_unix_ms: _Optional[int] = ..., title: _Optional[str] = ..., title_source: _Optional[str] = ..., plugin_options: _Optional[_Mapping[str, str]] = ...) -> None: ...

class GroupRef(_message.Message):
    __slots__ = ("ref", "project_root")
    REF_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    ref: str
    project_root: str
    def __init__(self, ref: _Optional[str] = ..., project_root: _Optional[str] = ...) -> None: ...

class CreateGroupRequest(_message.Message):
    __slots__ = ("name", "project_root", "tool", "idempotency_key", "retention_class", "launched_by_session_id", "title", "plugin_options")
    class PluginOptionsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    NAME_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    TOOL_FIELD_NUMBER: _ClassVar[int]
    IDEMPOTENCY_KEY_FIELD_NUMBER: _ClassVar[int]
    RETENTION_CLASS_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_OPTIONS_FIELD_NUMBER: _ClassVar[int]
    name: str
    project_root: str
    tool: str
    idempotency_key: str
    retention_class: str
    launched_by_session_id: str
    title: str
    plugin_options: _containers.ScalarMap[str, str]
    def __init__(self, name: _Optional[str] = ..., project_root: _Optional[str] = ..., tool: _Optional[str] = ..., idempotency_key: _Optional[str] = ..., retention_class: _Optional[str] = ..., launched_by_session_id: _Optional[str] = ..., title: _Optional[str] = ..., plugin_options: _Optional[_Mapping[str, str]] = ...) -> None: ...

class CreateGroupResponse(_message.Message):
    __slots__ = ("group", "created")
    GROUP_FIELD_NUMBER: _ClassVar[int]
    CREATED_FIELD_NUMBER: _ClassVar[int]
    group: GroupSummary
    created: bool
    def __init__(self, group: _Optional[_Union[GroupSummary, _Mapping]] = ..., created: _Optional[bool] = ...) -> None: ...

class ListGroupsRequest(_message.Message):
    __slots__ = ("project_root", "include_all_dirs", "include_deleted", "limit", "before_last_activity", "before_id")
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    INCLUDE_ALL_DIRS_FIELD_NUMBER: _ClassVar[int]
    INCLUDE_DELETED_FIELD_NUMBER: _ClassVar[int]
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    BEFORE_LAST_ACTIVITY_FIELD_NUMBER: _ClassVar[int]
    BEFORE_ID_FIELD_NUMBER: _ClassVar[int]
    project_root: str
    include_all_dirs: bool
    include_deleted: bool
    limit: int
    before_last_activity: int
    before_id: str
    def __init__(self, project_root: _Optional[str] = ..., include_all_dirs: _Optional[bool] = ..., include_deleted: _Optional[bool] = ..., limit: _Optional[int] = ..., before_last_activity: _Optional[int] = ..., before_id: _Optional[str] = ...) -> None: ...

class GroupCursor(_message.Message):
    __slots__ = ("last_activity_unix_ms", "group_id")
    LAST_ACTIVITY_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    GROUP_ID_FIELD_NUMBER: _ClassVar[int]
    last_activity_unix_ms: int
    group_id: str
    def __init__(self, last_activity_unix_ms: _Optional[int] = ..., group_id: _Optional[str] = ...) -> None: ...

class ListGroupsResponse(_message.Message):
    __slots__ = ("groups", "next_cursor")
    GROUPS_FIELD_NUMBER: _ClassVar[int]
    NEXT_CURSOR_FIELD_NUMBER: _ClassVar[int]
    groups: _containers.RepeatedCompositeFieldContainer[GroupSummary]
    next_cursor: GroupCursor
    def __init__(self, groups: _Optional[_Iterable[_Union[GroupSummary, _Mapping]]] = ..., next_cursor: _Optional[_Union[GroupCursor, _Mapping]] = ...) -> None: ...

class UpdateGroupRequest(_message.Message):
    __slots__ = ("group", "name", "status", "output_path", "retention_class", "add_session_ids", "title", "plugin_options")
    class PluginOptionsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    GROUP_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    OUTPUT_PATH_FIELD_NUMBER: _ClassVar[int]
    RETENTION_CLASS_FIELD_NUMBER: _ClassVar[int]
    ADD_SESSION_IDS_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_OPTIONS_FIELD_NUMBER: _ClassVar[int]
    group: GroupRef
    name: str
    status: str
    output_path: str
    retention_class: str
    add_session_ids: _containers.RepeatedScalarFieldContainer[str]
    title: str
    plugin_options: _containers.ScalarMap[str, str]
    def __init__(self, group: _Optional[_Union[GroupRef, _Mapping]] = ..., name: _Optional[str] = ..., status: _Optional[str] = ..., output_path: _Optional[str] = ..., retention_class: _Optional[str] = ..., add_session_ids: _Optional[_Iterable[str]] = ..., title: _Optional[str] = ..., plugin_options: _Optional[_Mapping[str, str]] = ...) -> None: ...

class DeleteGroupResponse(_message.Message):
    __slots__ = ("deleted_session_ids",)
    DELETED_SESSION_IDS_FIELD_NUMBER: _ClassVar[int]
    deleted_session_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, deleted_session_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class UpdateSessionRequest(_message.Message):
    __slots__ = ("session_id", "retention_class")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    RETENTION_CLASS_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    retention_class: str
    def __init__(self, session_id: _Optional[str] = ..., retention_class: _Optional[str] = ...) -> None: ...

class PruneSessionsRequest(_message.Message):
    __slots__ = ("dry_run", "older_than_seconds", "classes", "agent_presets", "project_root", "include_all_dirs", "records", "limit", "page_token")
    DRY_RUN_FIELD_NUMBER: _ClassVar[int]
    OLDER_THAN_SECONDS_FIELD_NUMBER: _ClassVar[int]
    CLASSES_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESETS_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    INCLUDE_ALL_DIRS_FIELD_NUMBER: _ClassVar[int]
    RECORDS_FIELD_NUMBER: _ClassVar[int]
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    PAGE_TOKEN_FIELD_NUMBER: _ClassVar[int]
    dry_run: bool
    older_than_seconds: int
    classes: _containers.RepeatedScalarFieldContainer[str]
    agent_presets: _containers.RepeatedScalarFieldContainer[str]
    project_root: str
    include_all_dirs: bool
    records: bool
    limit: int
    page_token: str
    def __init__(self, dry_run: _Optional[bool] = ..., older_than_seconds: _Optional[int] = ..., classes: _Optional[_Iterable[str]] = ..., agent_presets: _Optional[_Iterable[str]] = ..., project_root: _Optional[str] = ..., include_all_dirs: _Optional[bool] = ..., records: _Optional[bool] = ..., limit: _Optional[int] = ..., page_token: _Optional[str] = ...) -> None: ...

class ListRetentionClassesRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class RetentionClass(_message.Message):
    __slots__ = ("name", "seconds")
    NAME_FIELD_NUMBER: _ClassVar[int]
    SECONDS_FIELD_NUMBER: _ClassVar[int]
    name: str
    seconds: int
    def __init__(self, name: _Optional[str] = ..., seconds: _Optional[int] = ...) -> None: ...

class ListRetentionClassesResponse(_message.Message):
    __slots__ = ("classes",)
    CLASSES_FIELD_NUMBER: _ClassVar[int]
    classes: _containers.RepeatedCompositeFieldContainer[RetentionClass]
    def __init__(self, classes: _Optional[_Iterable[_Union[RetentionClass, _Mapping]]] = ...) -> None: ...

class PruneSessionsResponse(_message.Message):
    __slots__ = ("purged_session_ids", "deleted_session_ids", "skipped_live_session_ids", "closed_group_ids", "next_page_token")
    PURGED_SESSION_IDS_FIELD_NUMBER: _ClassVar[int]
    DELETED_SESSION_IDS_FIELD_NUMBER: _ClassVar[int]
    SKIPPED_LIVE_SESSION_IDS_FIELD_NUMBER: _ClassVar[int]
    CLOSED_GROUP_IDS_FIELD_NUMBER: _ClassVar[int]
    NEXT_PAGE_TOKEN_FIELD_NUMBER: _ClassVar[int]
    purged_session_ids: _containers.RepeatedScalarFieldContainer[str]
    deleted_session_ids: _containers.RepeatedScalarFieldContainer[str]
    skipped_live_session_ids: _containers.RepeatedScalarFieldContainer[str]
    closed_group_ids: _containers.RepeatedScalarFieldContainer[str]
    next_page_token: str
    def __init__(self, purged_session_ids: _Optional[_Iterable[str]] = ..., deleted_session_ids: _Optional[_Iterable[str]] = ..., skipped_live_session_ids: _Optional[_Iterable[str]] = ..., closed_group_ids: _Optional[_Iterable[str]] = ..., next_page_token: _Optional[str] = ...) -> None: ...

class ListSessionsRequest(_message.Message):
    __slots__ = ("project_root", "include_all_dirs", "limit", "before_updated_at", "before_id", "roots_only", "children_of", "group_id", "include_pruned", "live_states", "outcomes", "agent_presets", "root_session_id")
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    INCLUDE_ALL_DIRS_FIELD_NUMBER: _ClassVar[int]
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    BEFORE_UPDATED_AT_FIELD_NUMBER: _ClassVar[int]
    BEFORE_ID_FIELD_NUMBER: _ClassVar[int]
    ROOTS_ONLY_FIELD_NUMBER: _ClassVar[int]
    CHILDREN_OF_FIELD_NUMBER: _ClassVar[int]
    GROUP_ID_FIELD_NUMBER: _ClassVar[int]
    INCLUDE_PRUNED_FIELD_NUMBER: _ClassVar[int]
    LIVE_STATES_FIELD_NUMBER: _ClassVar[int]
    OUTCOMES_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESETS_FIELD_NUMBER: _ClassVar[int]
    ROOT_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    project_root: str
    include_all_dirs: bool
    limit: int
    before_updated_at: int
    before_id: str
    roots_only: bool
    children_of: str
    group_id: str
    include_pruned: bool
    live_states: _containers.RepeatedScalarFieldContainer[SessionLiveState]
    outcomes: _containers.RepeatedScalarFieldContainer[SessionOutcome]
    agent_presets: _containers.RepeatedScalarFieldContainer[str]
    root_session_id: str
    def __init__(self, project_root: _Optional[str] = ..., include_all_dirs: _Optional[bool] = ..., limit: _Optional[int] = ..., before_updated_at: _Optional[int] = ..., before_id: _Optional[str] = ..., roots_only: _Optional[bool] = ..., children_of: _Optional[str] = ..., group_id: _Optional[str] = ..., include_pruned: _Optional[bool] = ..., live_states: _Optional[_Iterable[_Union[SessionLiveState, str]]] = ..., outcomes: _Optional[_Iterable[_Union[SessionOutcome, str]]] = ..., agent_presets: _Optional[_Iterable[str]] = ..., root_session_id: _Optional[str] = ...) -> None: ...

class ListSessionsResponse(_message.Message):
    __slots__ = ("sessions", "next_cursor")
    SESSIONS_FIELD_NUMBER: _ClassVar[int]
    NEXT_CURSOR_FIELD_NUMBER: _ClassVar[int]
    sessions: _containers.RepeatedCompositeFieldContainer[SessionSummary]
    next_cursor: SessionCursor
    def __init__(self, sessions: _Optional[_Iterable[_Union[SessionSummary, _Mapping]]] = ..., next_cursor: _Optional[_Union[SessionCursor, _Mapping]] = ...) -> None: ...

class WatchSessionsRequest(_message.Message):
    __slots__ = ("root_session_id", "group_id")
    ROOT_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    GROUP_ID_FIELD_NUMBER: _ClassVar[int]
    root_session_id: str
    group_id: str
    def __init__(self, root_session_id: _Optional[str] = ..., group_id: _Optional[str] = ...) -> None: ...

class SessionStatus(_message.Message):
    __slots__ = ("session_id", "launched_by_session_id", "root_session_id", "depth", "group_id", "project_root", "name", "agent_preset", "agent_preset_display_name", "model", "live_state", "pending_prompt_kind", "pending_prompt_request_id", "paused", "opened_at_unix_ms", "ended_at_unix_ms", "removed")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    ROOT_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    DEPTH_FIELD_NUMBER: _ClassVar[int]
    GROUP_ID_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_DISPLAY_NAME_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    LIVE_STATE_FIELD_NUMBER: _ClassVar[int]
    PENDING_PROMPT_KIND_FIELD_NUMBER: _ClassVar[int]
    PENDING_PROMPT_REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    PAUSED_FIELD_NUMBER: _ClassVar[int]
    OPENED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    ENDED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    REMOVED_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    launched_by_session_id: str
    root_session_id: str
    depth: int
    group_id: str
    project_root: str
    name: str
    agent_preset: str
    agent_preset_display_name: str
    model: str
    live_state: SessionLiveState
    pending_prompt_kind: str
    pending_prompt_request_id: str
    paused: bool
    opened_at_unix_ms: int
    ended_at_unix_ms: int
    removed: bool
    def __init__(self, session_id: _Optional[str] = ..., launched_by_session_id: _Optional[str] = ..., root_session_id: _Optional[str] = ..., depth: _Optional[int] = ..., group_id: _Optional[str] = ..., project_root: _Optional[str] = ..., name: _Optional[str] = ..., agent_preset: _Optional[str] = ..., agent_preset_display_name: _Optional[str] = ..., model: _Optional[str] = ..., live_state: _Optional[_Union[SessionLiveState, str]] = ..., pending_prompt_kind: _Optional[str] = ..., pending_prompt_request_id: _Optional[str] = ..., paused: _Optional[bool] = ..., opened_at_unix_ms: _Optional[int] = ..., ended_at_unix_ms: _Optional[int] = ..., removed: _Optional[bool] = ...) -> None: ...

class SessionStatusSnapshot(_message.Message):
    __slots__ = ("members", "truncated")
    MEMBERS_FIELD_NUMBER: _ClassVar[int]
    TRUNCATED_FIELD_NUMBER: _ClassVar[int]
    members: _containers.RepeatedCompositeFieldContainer[SessionStatus]
    truncated: bool
    def __init__(self, members: _Optional[_Iterable[_Union[SessionStatus, _Mapping]]] = ..., truncated: _Optional[bool] = ...) -> None: ...

class SessionStatusResync(_message.Message):
    __slots__ = ("reason",)
    REASON_FIELD_NUMBER: _ClassVar[int]
    reason: str
    def __init__(self, reason: _Optional[str] = ...) -> None: ...

class SessionStatusEvent(_message.Message):
    __slots__ = ("snapshot", "status", "resync")
    SNAPSHOT_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    RESYNC_FIELD_NUMBER: _ClassVar[int]
    snapshot: SessionStatusSnapshot
    status: SessionStatus
    resync: SessionStatusResync
    def __init__(self, snapshot: _Optional[_Union[SessionStatusSnapshot, _Mapping]] = ..., status: _Optional[_Union[SessionStatus, _Mapping]] = ..., resync: _Optional[_Union[SessionStatusResync, _Mapping]] = ...) -> None: ...

class GetSessionRequest(_message.Message):
    __slots__ = ("session_id",)
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    def __init__(self, session_id: _Optional[str] = ...) -> None: ...

class AgentPresetSummary(_message.Message):
    __slots__ = ("name", "description", "color", "display_name")
    NAME_FIELD_NUMBER: _ClassVar[int]
    DESCRIPTION_FIELD_NUMBER: _ClassVar[int]
    COLOR_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_FIELD_NUMBER: _ClassVar[int]
    name: str
    description: str
    color: str
    display_name: str
    def __init__(self, name: _Optional[str] = ..., description: _Optional[str] = ..., color: _Optional[str] = ..., display_name: _Optional[str] = ...) -> None: ...

class ListAgentPresetsRequest(_message.Message):
    __slots__ = ("project_root",)
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    project_root: str
    def __init__(self, project_root: _Optional[str] = ...) -> None: ...

class ListAgentPresetsResponse(_message.Message):
    __slots__ = ("presets", "default_agent_preset")
    PRESETS_FIELD_NUMBER: _ClassVar[int]
    DEFAULT_AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    presets: _containers.RepeatedCompositeFieldContainer[AgentPresetSummary]
    default_agent_preset: str
    def __init__(self, presets: _Optional[_Iterable[_Union[AgentPresetSummary, _Mapping]]] = ..., default_agent_preset: _Optional[str] = ...) -> None: ...

class ModelSummary(_message.Message):
    __slots__ = ("ref", "context_window_tokens", "model_name")
    REF_FIELD_NUMBER: _ClassVar[int]
    CONTEXT_WINDOW_TOKENS_FIELD_NUMBER: _ClassVar[int]
    MODEL_NAME_FIELD_NUMBER: _ClassVar[int]
    ref: str
    context_window_tokens: int
    model_name: str
    def __init__(self, ref: _Optional[str] = ..., context_window_tokens: _Optional[int] = ..., model_name: _Optional[str] = ...) -> None: ...

class ListModelsRequest(_message.Message):
    __slots__ = ("refresh_discovery", "refresh_discovery_in_background")
    REFRESH_DISCOVERY_FIELD_NUMBER: _ClassVar[int]
    REFRESH_DISCOVERY_IN_BACKGROUND_FIELD_NUMBER: _ClassVar[int]
    refresh_discovery: bool
    refresh_discovery_in_background: bool
    def __init__(self, refresh_discovery: _Optional[bool] = ..., refresh_discovery_in_background: _Optional[bool] = ...) -> None: ...

class ListModelsResponse(_message.Message):
    __slots__ = ("models", "default_model")
    MODELS_FIELD_NUMBER: _ClassVar[int]
    DEFAULT_MODEL_FIELD_NUMBER: _ClassVar[int]
    models: _containers.RepeatedCompositeFieldContainer[ModelSummary]
    default_model: str
    def __init__(self, models: _Optional[_Iterable[_Union[ModelSummary, _Mapping]]] = ..., default_model: _Optional[str] = ...) -> None: ...

class DeleteSessionRequest(_message.Message):
    __slots__ = ("session_id", "keep_launched")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    KEEP_LAUNCHED_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    keep_launched: bool
    def __init__(self, session_id: _Optional[str] = ..., keep_launched: _Optional[bool] = ...) -> None: ...

class DeleteSessionResponse(_message.Message):
    __slots__ = ("deleted_session_ids",)
    DELETED_SESSION_IDS_FIELD_NUMBER: _ClassVar[int]
    deleted_session_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, deleted_session_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class CreateSessionRequest(_message.Message):
    __slots__ = ("name", "agent_preset", "project_root", "run_mode", "model", "session_id", "signals", "remembered_selection", "max_steps", "plugin_options", "launched_by_session_id", "retention_class", "group", "origin")
    class PluginOptionsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    NAME_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    PROJECT_ROOT_FIELD_NUMBER: _ClassVar[int]
    RUN_MODE_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    SIGNALS_FIELD_NUMBER: _ClassVar[int]
    REMEMBERED_SELECTION_FIELD_NUMBER: _ClassVar[int]
    MAX_STEPS_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_OPTIONS_FIELD_NUMBER: _ClassVar[int]
    LAUNCHED_BY_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    RETENTION_CLASS_FIELD_NUMBER: _ClassVar[int]
    GROUP_FIELD_NUMBER: _ClassVar[int]
    ORIGIN_FIELD_NUMBER: _ClassVar[int]
    name: str
    agent_preset: str
    project_root: str
    run_mode: PermissionRunMode
    model: str
    session_id: str
    signals: _containers.RepeatedScalarFieldContainer[str]
    remembered_selection: bool
    max_steps: int
    plugin_options: _containers.ScalarMap[str, str]
    launched_by_session_id: str
    retention_class: str
    group: str
    origin: SessionOrigin
    def __init__(self, name: _Optional[str] = ..., agent_preset: _Optional[str] = ..., project_root: _Optional[str] = ..., run_mode: _Optional[_Union[PermissionRunMode, str]] = ..., model: _Optional[str] = ..., session_id: _Optional[str] = ..., signals: _Optional[_Iterable[str]] = ..., remembered_selection: _Optional[bool] = ..., max_steps: _Optional[int] = ..., plugin_options: _Optional[_Mapping[str, str]] = ..., launched_by_session_id: _Optional[str] = ..., retention_class: _Optional[str] = ..., group: _Optional[str] = ..., origin: _Optional[_Union[SessionOrigin, str]] = ...) -> None: ...

class CreateSessionResponse(_message.Message):
    __slots__ = ("session",)
    SESSION_FIELD_NUMBER: _ClassVar[int]
    session: SessionSummary
    def __init__(self, session: _Optional[_Union[SessionSummary, _Mapping]] = ...) -> None: ...

class ForkSessionRequest(_message.Message):
    __slots__ = ("source_session_id", "name", "model", "agent_preset", "run_mode", "instruction")
    SOURCE_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    AGENT_PRESET_FIELD_NUMBER: _ClassVar[int]
    RUN_MODE_FIELD_NUMBER: _ClassVar[int]
    INSTRUCTION_FIELD_NUMBER: _ClassVar[int]
    source_session_id: str
    name: str
    model: str
    agent_preset: str
    run_mode: PermissionRunMode
    instruction: str
    def __init__(self, source_session_id: _Optional[str] = ..., name: _Optional[str] = ..., model: _Optional[str] = ..., agent_preset: _Optional[str] = ..., run_mode: _Optional[_Union[PermissionRunMode, str]] = ..., instruction: _Optional[str] = ...) -> None: ...

class ForkSessionResponse(_message.Message):
    __slots__ = ("session",)
    SESSION_FIELD_NUMBER: _ClassVar[int]
    session: SessionSummary
    def __init__(self, session: _Optional[_Union[SessionSummary, _Mapping]] = ...) -> None: ...

class PluginCallRequest(_message.Message):
    __slots__ = ("plugin_name", "method", "json_payload")
    PLUGIN_NAME_FIELD_NUMBER: _ClassVar[int]
    METHOD_FIELD_NUMBER: _ClassVar[int]
    JSON_PAYLOAD_FIELD_NUMBER: _ClassVar[int]
    plugin_name: str
    method: str
    json_payload: str
    def __init__(self, plugin_name: _Optional[str] = ..., method: _Optional[str] = ..., json_payload: _Optional[str] = ...) -> None: ...

class PluginCallResponse(_message.Message):
    __slots__ = ("payload",)
    PAYLOAD_FIELD_NUMBER: _ClassVar[int]
    payload: str
    def __init__(self, payload: _Optional[str] = ...) -> None: ...

class PresenceRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class PresenceEvent(_message.Message):
    __slots__ = ("model_metadata_fetches", "model_catalog_generation")
    MODEL_METADATA_FETCHES_FIELD_NUMBER: _ClassVar[int]
    MODEL_CATALOG_GENERATION_FIELD_NUMBER: _ClassVar[int]
    model_metadata_fetches: _containers.RepeatedScalarFieldContainer[str]
    model_catalog_generation: int
    def __init__(self, model_metadata_fetches: _Optional[_Iterable[str]] = ..., model_catalog_generation: _Optional[int] = ...) -> None: ...

class GetServerInfoRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class ServerInfo(_message.Message):
    __slots__ = ("version", "abi_tag", "pid")
    VERSION_FIELD_NUMBER: _ClassVar[int]
    ABI_TAG_FIELD_NUMBER: _ClassVar[int]
    PID_FIELD_NUMBER: _ClassVar[int]
    version: str
    abi_tag: str
    pid: int
    def __init__(self, version: _Optional[str] = ..., abi_tag: _Optional[str] = ..., pid: _Optional[int] = ...) -> None: ...
