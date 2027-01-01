from google.protobuf import struct_pb2 as _struct_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Role(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    ROLE_UNSPECIFIED: _ClassVar[Role]
    ROLE_USER: _ClassVar[Role]
    ROLE_ASSISTANT: _ClassVar[Role]

class StopReason(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    STOP_REASON_UNSPECIFIED: _ClassVar[StopReason]
    STOP_REASON_END_TURN: _ClassVar[StopReason]
    STOP_REASON_TOOL_USE: _ClassVar[StopReason]
    STOP_REASON_MAX_TOKENS: _ClassVar[StopReason]
    STOP_REASON_STOP_SEQUENCE: _ClassVar[StopReason]
    STOP_REASON_CONTENT_FILTER: _ClassVar[StopReason]
    STOP_REASON_REFUSAL: _ClassVar[StopReason]
    STOP_REASON_CANCELLED: _ClassVar[StopReason]
    STOP_REASON_PAUSED: _ClassVar[StopReason]
    STOP_REASON_REJECTED: _ClassVar[StopReason]
    STOP_REASON_GUARDED: _ClassVar[StopReason]

class LlmErrorCategory(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    LLM_ERROR_CATEGORY_UNSPECIFIED: _ClassVar[LlmErrorCategory]
    LLM_ERROR_CATEGORY_TRANSPORT: _ClassVar[LlmErrorCategory]
    LLM_ERROR_CATEGORY_RATE_LIMIT: _ClassVar[LlmErrorCategory]
    LLM_ERROR_CATEGORY_SERVER_ERROR: _ClassVar[LlmErrorCategory]
    LLM_ERROR_CATEGORY_AUTH_ERROR: _ClassVar[LlmErrorCategory]
    LLM_ERROR_CATEGORY_REQUEST_ERROR: _ClassVar[LlmErrorCategory]
    LLM_ERROR_CATEGORY_PARSE_ERROR: _ClassVar[LlmErrorCategory]
    LLM_ERROR_CATEGORY_MODEL_UNAVAILABLE: _ClassVar[LlmErrorCategory]
ROLE_UNSPECIFIED: Role
ROLE_USER: Role
ROLE_ASSISTANT: Role
STOP_REASON_UNSPECIFIED: StopReason
STOP_REASON_END_TURN: StopReason
STOP_REASON_TOOL_USE: StopReason
STOP_REASON_MAX_TOKENS: StopReason
STOP_REASON_STOP_SEQUENCE: StopReason
STOP_REASON_CONTENT_FILTER: StopReason
STOP_REASON_REFUSAL: StopReason
STOP_REASON_CANCELLED: StopReason
STOP_REASON_PAUSED: StopReason
STOP_REASON_REJECTED: StopReason
STOP_REASON_GUARDED: StopReason
LLM_ERROR_CATEGORY_UNSPECIFIED: LlmErrorCategory
LLM_ERROR_CATEGORY_TRANSPORT: LlmErrorCategory
LLM_ERROR_CATEGORY_RATE_LIMIT: LlmErrorCategory
LLM_ERROR_CATEGORY_SERVER_ERROR: LlmErrorCategory
LLM_ERROR_CATEGORY_AUTH_ERROR: LlmErrorCategory
LLM_ERROR_CATEGORY_REQUEST_ERROR: LlmErrorCategory
LLM_ERROR_CATEGORY_PARSE_ERROR: LlmErrorCategory
LLM_ERROR_CATEGORY_MODEL_UNAVAILABLE: LlmErrorCategory

class TextBlock(_message.Message):
    __slots__ = ("text",)
    TEXT_FIELD_NUMBER: _ClassVar[int]
    text: str
    def __init__(self, text: _Optional[str] = ...) -> None: ...

class ThinkingBlock(_message.Message):
    __slots__ = ("text", "redacted")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    REDACTED_FIELD_NUMBER: _ClassVar[int]
    text: str
    redacted: bool
    def __init__(self, text: _Optional[str] = ..., redacted: _Optional[bool] = ...) -> None: ...

class ToolUseBlock(_message.Message):
    __slots__ = ("id", "name", "input")
    ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    INPUT_FIELD_NUMBER: _ClassVar[int]
    id: str
    name: str
    input: _struct_pb2.Struct
    def __init__(self, id: _Optional[str] = ..., name: _Optional[str] = ..., input: _Optional[_Union[_struct_pb2.Struct, _Mapping]] = ...) -> None: ...

class ToolResultBlock(_message.Message):
    __slots__ = ("tool_use_id", "content", "is_error", "display_json", "summary")
    TOOL_USE_ID_FIELD_NUMBER: _ClassVar[int]
    CONTENT_FIELD_NUMBER: _ClassVar[int]
    IS_ERROR_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_JSON_FIELD_NUMBER: _ClassVar[int]
    SUMMARY_FIELD_NUMBER: _ClassVar[int]
    tool_use_id: str
    content: _containers.RepeatedCompositeFieldContainer[ContentBlock]
    is_error: bool
    display_json: str
    summary: str
    def __init__(self, tool_use_id: _Optional[str] = ..., content: _Optional[_Iterable[_Union[ContentBlock, _Mapping]]] = ..., is_error: _Optional[bool] = ..., display_json: _Optional[str] = ..., summary: _Optional[str] = ...) -> None: ...

class ContentBlock(_message.Message):
    __slots__ = ("text", "thinking", "tool_use", "tool_result")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    THINKING_FIELD_NUMBER: _ClassVar[int]
    TOOL_USE_FIELD_NUMBER: _ClassVar[int]
    TOOL_RESULT_FIELD_NUMBER: _ClassVar[int]
    text: TextBlock
    thinking: ThinkingBlock
    tool_use: ToolUseBlock
    tool_result: ToolResultBlock
    def __init__(self, text: _Optional[_Union[TextBlock, _Mapping]] = ..., thinking: _Optional[_Union[ThinkingBlock, _Mapping]] = ..., tool_use: _Optional[_Union[ToolUseBlock, _Mapping]] = ..., tool_result: _Optional[_Union[ToolResultBlock, _Mapping]] = ...) -> None: ...

class Message(_message.Message):
    __slots__ = ("role", "content")
    ROLE_FIELD_NUMBER: _ClassVar[int]
    CONTENT_FIELD_NUMBER: _ClassVar[int]
    role: Role
    content: _containers.RepeatedCompositeFieldContainer[ContentBlock]
    def __init__(self, role: _Optional[_Union[Role, str]] = ..., content: _Optional[_Iterable[_Union[ContentBlock, _Mapping]]] = ...) -> None: ...

class Usage(_message.Message):
    __slots__ = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    INPUT_TOKENS_FIELD_NUMBER: _ClassVar[int]
    OUTPUT_TOKENS_FIELD_NUMBER: _ClassVar[int]
    CACHE_READ_INPUT_TOKENS_FIELD_NUMBER: _ClassVar[int]
    CACHE_CREATION_INPUT_TOKENS_FIELD_NUMBER: _ClassVar[int]
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int
    def __init__(self, input_tokens: _Optional[int] = ..., output_tokens: _Optional[int] = ..., cache_read_input_tokens: _Optional[int] = ..., cache_creation_input_tokens: _Optional[int] = ...) -> None: ...

class MessageStartEvent(_message.Message):
    __slots__ = ("id", "model")
    ID_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    id: str
    model: str
    def __init__(self, id: _Optional[str] = ..., model: _Optional[str] = ...) -> None: ...

class TextDeltaEvent(_message.Message):
    __slots__ = ("block_index", "text")
    BLOCK_INDEX_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    block_index: int
    text: str
    def __init__(self, block_index: _Optional[int] = ..., text: _Optional[str] = ...) -> None: ...

class ToolUseStartEvent(_message.Message):
    __slots__ = ("block_index", "id", "name")
    BLOCK_INDEX_FIELD_NUMBER: _ClassVar[int]
    ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    block_index: int
    id: str
    name: str
    def __init__(self, block_index: _Optional[int] = ..., id: _Optional[str] = ..., name: _Optional[str] = ...) -> None: ...

class ToolUseInputDeltaEvent(_message.Message):
    __slots__ = ("block_index", "partial_json")
    BLOCK_INDEX_FIELD_NUMBER: _ClassVar[int]
    PARTIAL_JSON_FIELD_NUMBER: _ClassVar[int]
    block_index: int
    partial_json: str
    def __init__(self, block_index: _Optional[int] = ..., partial_json: _Optional[str] = ...) -> None: ...

class ThinkingDeltaEvent(_message.Message):
    __slots__ = ("block_index", "text")
    BLOCK_INDEX_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    block_index: int
    text: str
    def __init__(self, block_index: _Optional[int] = ..., text: _Optional[str] = ...) -> None: ...

class ContentBlockStopEvent(_message.Message):
    __slots__ = ("block_index",)
    BLOCK_INDEX_FIELD_NUMBER: _ClassVar[int]
    block_index: int
    def __init__(self, block_index: _Optional[int] = ...) -> None: ...

class MessageDeltaEvent(_message.Message):
    __slots__ = ("stop_reason",)
    STOP_REASON_FIELD_NUMBER: _ClassVar[int]
    stop_reason: StopReason
    def __init__(self, stop_reason: _Optional[_Union[StopReason, str]] = ...) -> None: ...

class UsageEvent(_message.Message):
    __slots__ = ("usage",)
    USAGE_FIELD_NUMBER: _ClassVar[int]
    usage: Usage
    def __init__(self, usage: _Optional[_Union[Usage, _Mapping]] = ...) -> None: ...

class MessageStopEvent(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class StreamEvent(_message.Message):
    __slots__ = ("message_start", "text_delta", "tool_use_start", "tool_use_input_delta", "thinking_delta", "content_block_stop", "message_delta", "usage", "message_stop")
    MESSAGE_START_FIELD_NUMBER: _ClassVar[int]
    TEXT_DELTA_FIELD_NUMBER: _ClassVar[int]
    TOOL_USE_START_FIELD_NUMBER: _ClassVar[int]
    TOOL_USE_INPUT_DELTA_FIELD_NUMBER: _ClassVar[int]
    THINKING_DELTA_FIELD_NUMBER: _ClassVar[int]
    CONTENT_BLOCK_STOP_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_DELTA_FIELD_NUMBER: _ClassVar[int]
    USAGE_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_STOP_FIELD_NUMBER: _ClassVar[int]
    message_start: MessageStartEvent
    text_delta: TextDeltaEvent
    tool_use_start: ToolUseStartEvent
    tool_use_input_delta: ToolUseInputDeltaEvent
    thinking_delta: ThinkingDeltaEvent
    content_block_stop: ContentBlockStopEvent
    message_delta: MessageDeltaEvent
    usage: UsageEvent
    message_stop: MessageStopEvent
    def __init__(self, message_start: _Optional[_Union[MessageStartEvent, _Mapping]] = ..., text_delta: _Optional[_Union[TextDeltaEvent, _Mapping]] = ..., tool_use_start: _Optional[_Union[ToolUseStartEvent, _Mapping]] = ..., tool_use_input_delta: _Optional[_Union[ToolUseInputDeltaEvent, _Mapping]] = ..., thinking_delta: _Optional[_Union[ThinkingDeltaEvent, _Mapping]] = ..., content_block_stop: _Optional[_Union[ContentBlockStopEvent, _Mapping]] = ..., message_delta: _Optional[_Union[MessageDeltaEvent, _Mapping]] = ..., usage: _Optional[_Union[UsageEvent, _Mapping]] = ..., message_stop: _Optional[_Union[MessageStopEvent, _Mapping]] = ...) -> None: ...

class ToolExecutionEvent(_message.Message):
    __slots__ = ("tool_use_id", "tool_name", "input", "started", "is_error", "summary", "started_at_unix_ms", "duration_ms", "backgroundable", "command_request_id")
    TOOL_USE_ID_FIELD_NUMBER: _ClassVar[int]
    TOOL_NAME_FIELD_NUMBER: _ClassVar[int]
    INPUT_FIELD_NUMBER: _ClassVar[int]
    STARTED_FIELD_NUMBER: _ClassVar[int]
    IS_ERROR_FIELD_NUMBER: _ClassVar[int]
    SUMMARY_FIELD_NUMBER: _ClassVar[int]
    STARTED_AT_UNIX_MS_FIELD_NUMBER: _ClassVar[int]
    DURATION_MS_FIELD_NUMBER: _ClassVar[int]
    BACKGROUNDABLE_FIELD_NUMBER: _ClassVar[int]
    COMMAND_REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    tool_use_id: str
    tool_name: str
    input: _struct_pb2.Struct
    started: bool
    is_error: bool
    summary: str
    started_at_unix_ms: int
    duration_ms: int
    backgroundable: bool
    command_request_id: str
    def __init__(self, tool_use_id: _Optional[str] = ..., tool_name: _Optional[str] = ..., input: _Optional[_Union[_struct_pb2.Struct, _Mapping]] = ..., started: _Optional[bool] = ..., is_error: _Optional[bool] = ..., summary: _Optional[str] = ..., started_at_unix_ms: _Optional[int] = ..., duration_ms: _Optional[int] = ..., backgroundable: _Optional[bool] = ..., command_request_id: _Optional[str] = ...) -> None: ...

class ToolOutputDeltaEvent(_message.Message):
    __slots__ = ("tool_use_id", "chunk")
    TOOL_USE_ID_FIELD_NUMBER: _ClassVar[int]
    CHUNK_FIELD_NUMBER: _ClassVar[int]
    tool_use_id: str
    chunk: str
    def __init__(self, tool_use_id: _Optional[str] = ..., chunk: _Optional[str] = ...) -> None: ...

class ErrorEvent(_message.Message):
    __slots__ = ("category", "message", "http_status", "is_retryable", "plugin", "code", "request_id")
    CATEGORY_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    HTTP_STATUS_FIELD_NUMBER: _ClassVar[int]
    IS_RETRYABLE_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_FIELD_NUMBER: _ClassVar[int]
    CODE_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    category: LlmErrorCategory
    message: str
    http_status: int
    is_retryable: bool
    plugin: str
    code: str
    request_id: str
    def __init__(self, category: _Optional[_Union[LlmErrorCategory, str]] = ..., message: _Optional[str] = ..., http_status: _Optional[int] = ..., is_retryable: _Optional[bool] = ..., plugin: _Optional[str] = ..., code: _Optional[str] = ..., request_id: _Optional[str] = ...) -> None: ...
