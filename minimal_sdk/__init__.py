"""Python SDK for the minimal agent harness."""

from .client import AgentPreset, CommandInfo, MinimalClient, ModelInfo, ServerInfo
from .errors import (
    MinimalError,
    PluginMissing,
    PluginRefused,
    ServerUnavailable,
    SessionEnded,
    VersionMismatch,
)
from .presets import AgentDefinition
from .query import query
from .session import Session, SessionInfo
from .sync import SyncClient, SyncSession, query_sync
from .tools import SdkTool, ToolCall, ToolHost, ToolResult, Toolset, tool
from .types import *  # noqa: F403
from .types import __all__ as _types_all  # type: ignore[attr-defined]

__version__ = "0.1.0"

__all__ = [
    "MinimalClient", "Session", "SessionInfo", "ServerInfo", "AgentPreset", "ModelInfo",
    "CommandInfo", "SyncClient", "SyncSession", "query", "query_sync", "MinimalError",
    "ServerUnavailable", "VersionMismatch", "SessionEnded", "PluginMissing", "PluginRefused",
    "AgentDefinition", "tool", "Toolset", "ToolResult", "ToolCall", "SdkTool", "ToolHost",
    *_types_all,
]
