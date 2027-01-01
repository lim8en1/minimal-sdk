"""Python SDK for the minimal agent harness."""

from .client import (
    AgentPreset,
    CommandInfo,
    Costs,
    Groups,
    MinimalClient,
    ModelInfo,
    ServerInfo,
    Trust,
)
from .contracts import (
    build_output,
    encode_input,
    input_schema_for,
    output_schema_for,
    strict_compatible,
)
from .errors import (
    AlreadyExists,
    EventsLost,
    InputRejected,
    InvalidRequest,
    MinimalError,
    NotFound,
    PartialResult,
    PluginMissing,
    PluginRefused,
    ReadOnly,
    RpcFailed,
    RunFailed,
    ServerUnavailable,
    SessionEnded,
    Timeout,
    TurnRefused,
    TurnWithdrawn,
    VersionMismatch,
)
from .presets import AgentDefinition
from .query import query, query_result
from .session import RunOutcome, Session, SessionInfo
from .sync import SyncClient, SyncSession, query_result_sync, query_sync
from .tools import SdkTool, ToolCall, ToolHost, ToolResult, Toolset, tool
from .types import *  # noqa: F403
from .types import __all__ as _types_all

__version__ = "1.3.0.dev0"

__all__ = [
    "MinimalClient",
    "Session",
    "SessionInfo",
    "ServerInfo",
    "AgentPreset",
    "ModelInfo",
    "CommandInfo",
    "SyncClient",
    "SyncSession",
    "query",
    "query_sync",
    "MinimalError",
    "ServerUnavailable",
    "VersionMismatch",
    "SessionEnded",
    "PluginMissing",
    "PluginRefused",
    "NotFound",
    "AlreadyExists",
    "InvalidRequest",
    "Timeout",
    "RpcFailed",
    "TurnRefused",
    "TurnWithdrawn",
    "EventsLost",
    "RunOutcome",
    "ReadOnly",
    "RunFailed",
    "InputRejected",
    "PartialResult",
    "query_result",
    "output_schema_for",
    "input_schema_for",
    "strict_compatible",
    "encode_input",
    "build_output",
    "Groups",
    "Costs",
    "Trust",
    "query_result_sync",
    "AgentDefinition",
    "tool",
    "Toolset",
    "ToolResult",
    "ToolCall",
    "SdkTool",
    "ToolHost",
    *_types_all,
]
