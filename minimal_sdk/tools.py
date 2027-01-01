"""Python-defined tools, served to the model through the server's sdk-tools plugin.

    @tool
    def add(a: float, b: float) -> str:
        "Add two numbers."
        return str(a + b)

    calc = Toolset("calc", [add])
    options = Options(toolsets=[calc], agent=AgentDefinition(prompt="...", toolsets=[calc]))

The model sees `sdk__calc__add`. Tools run in THIS process: the server
pushes each call down a subscription, the SDK runs the function, and the
return value becomes the tool result. A preset opts into a toolset with
`plugins: {sdk-tools: {options: {toolsets: [calc]}}}` (AgentDefinition writes it for you).
"""

from __future__ import annotations

import asyncio
import dataclasses
import enum
import inspect
import json
import logging
import re
import types as pytypes
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Union, get_args, get_origin

from .errors import MinimalError, PluginRefused, VersionMismatch

if TYPE_CHECKING:
    from .client import MinimalClient

log = logging.getLogger("minimal_sdk")

PLUGIN = "sdk-tools"
PROTOCOL = 1
READY_TIMEOUT = 10.0
# A server that refuses a client after `ready` (a lost toolset race) ends its
# subscription right after it: wait this long for that before calling it ready.
READY_SETTLE = 0.3
REFUSAL_RETRY = 3.0  # a restarted client may race its own previous connection
# The sdk-tools plugin's naming rules (minimal's plugins/server/sdk-tools/naming.cpp):
# provider-safe characters, no "__" (the separator), no trailing "_"; the full
# "sdk__<toolset>__<tool>" at most 64 characters.
_NAME = re.compile(r"[A-Za-z0-9_-]+")
MAX_TOOL_NAME = 64


def _check_name(kind: str, name: str) -> None:
    if not _NAME.fullmatch(name) or "__" in name or name.endswith("_"):
        raise ValueError(
            f"invalid {kind} name {name!r}: use [A-Za-z0-9_-], no '__', no trailing '_'"
        )


RECONNECT_BACKOFF = (0.25, 0.5, 1.0, 2.0, 5.0)


@dataclass
class ToolResult:
    """What a tool may return instead of a plain value.

    `content` is text for the model (anything else is JSON-encoded);
    `display` is an optional client-only payload ({"kind": ..., ...}).
    """

    content: Any = ""
    is_error: bool = False
    display: dict[str, Any] | None = None


@dataclass
class ToolCall:
    """Context for a tool that wants it: declare a parameter annotated `ToolCall`."""

    call_id: str
    session_id: str
    tool_use_id: str
    toolset: str
    tool: str


@dataclass
class SdkTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., Any]
    # True: handler(args_dict); False: handler(**args)
    takes_dict: bool = False
    context_param: str | None = None
    # With takes_dict: the parameter the dict is passed to (by keyword, so a
    # ToolCall parameter may come first); None passes it positionally.
    dict_param: str | None = None

    def wire(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


def tool(
    fn: Callable[..., Any] | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    input_schema: dict[str, Any] | None = None,
) -> Any:
    """Make a function a tool. Usable bare (`@tool`) or with arguments.

    The schema comes from the signature's type hints unless `input_schema` is
    given, and the function is called with the arguments as keywords. With an
    explicit `input_schema` it is called with one dict instead. The
    description defaults to the docstring. `Annotated[T, "text"]` describes a
    parameter. A parameter annotated `ToolCall` receives the call's context.
    """

    def wrap(func: Callable[..., Any]) -> SdkTool:
        hints = typing.get_type_hints(func, include_extras=True)
        context_param = next((p for p, h in hints.items() if h is ToolCall and p != "return"), None)
        dict_param = None
        if input_schema is not None:
            schema, takes_dict = dict(input_schema), True
            schema.setdefault("type", "object")
            dict_param = _dict_param(func, context_param)
        else:
            schema, takes_dict = schema_from_signature(func, hints, skip=context_param), False
        doc = inspect.getdoc(func) or ""
        return SdkTool(
            name or func.__name__,
            description or doc,
            schema,
            func,
            takes_dict,
            context_param,
            dict_param,
        )

    return wrap(fn) if fn is not None else wrap


def _dict_param(func: Callable[..., Any], context_param: str | None) -> str | None:
    """The parameter an explicit-schema tool's arguments dict goes to: the
    first one that is not the ToolCall. None (positional) when it is
    positional-only, or the signature can't say."""
    try:
        parameters = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return None
    for parameter in parameters:
        if parameter.name == context_param:
            continue
        if parameter.kind in (parameter.POSITIONAL_OR_KEYWORD, parameter.KEYWORD_ONLY):
            return parameter.name
        return None  # positional-only or *args: pass it positionally
    return None


@dataclass
class Toolset:
    name: str
    tools: list[SdkTool] = field(default_factory=list)

    def __post_init__(self) -> None:
        _check_name("toolset", self.name)
        self.tools = [t if isinstance(t, SdkTool) else tool(t) for t in self.tools]
        names = [t.name for t in self.tools]
        if len(set(names)) != len(names):
            raise ValueError(f"toolset {self.name!r} has duplicate tool names")
        for name in names:
            _check_name("tool", name)
            full = f"sdk__{self.name}__{name}"
            if len(full) > MAX_TOOL_NAME:
                raise ValueError(f"tool name {full!r} is over {MAX_TOOL_NAME} characters")

    def wire(self) -> dict[str, Any]:
        return {"name": self.name, "tools": [t.wire() for t in self.tools]}

    def find(self, name: str) -> SdkTool | None:
        return next((t for t in self.tools if t.name == name), None)


# --- JSON schema from type hints -------------------------------------------------------


def _markers(name: str) -> tuple[Any, ...]:
    """typing's Required/NotRequired (3.11+) and typing_extensions' (what 3.10 code uses)."""
    found = [getattr(typing, name, None)]
    try:
        import typing_extensions

        found.append(getattr(typing_extensions, name, None))
    except ImportError:
        pass
    return tuple(m for m in found if m is not None)


_REQUIRED = _markers("Required")
_NOT_REQUIRED = _markers("NotRequired")
_TYPEDDICT_MARKERS = _REQUIRED + _NOT_REQUIRED


def _is_typeddict(hint: Any) -> bool:
    """typing.is_typeddict does not recognise a typing_extensions.TypedDict
    (a separate class on every Python version); typing_extensions' own check
    recognises both."""
    if typing.is_typeddict(hint):
        return True
    try:
        import typing_extensions
    except ImportError:
        return False
    return bool(typing_extensions.is_typeddict(hint))


# How an object schema treats its fields. None: a tool's parameters (required
# = no default). "input": a JSON contract a value is checked against -- closed
# (no other keys), required = no default. "output": a result contract,
# strict-compatible -- closed, every key required, a field with a default
# nullable instead (null stands for "use the default").
Contract = Literal["input", "output"] | None


def _type_schema(hint: Any, contract: Contract = None) -> dict[str, Any]:
    origin = get_origin(hint)
    if origin in _TYPEDDICT_MARKERS:  # TypedDict's Required[T] / NotRequired[T]
        return _type_schema(get_args(hint)[0], contract)
    if origin is typing.Annotated:
        base, *meta = get_args(hint)
        described = _type_schema(base, contract)
        text = next((m for m in meta if isinstance(m, str)), None)
        if text:
            described["description"] = text
        return described
    if origin in (Union, pytypes.UnionType):
        options = [a for a in get_args(hint) if a is not type(None)]
        if len(options) == 1:
            return _type_schema(options[0], contract)
        return {"anyOf": [_type_schema(a, contract) for a in options]}
    if origin is Literal:
        values = list(get_args(hint))
        return {"enum": values}
    if hint in (list, tuple, set, frozenset):  # bare: an array of anything
        return {"type": "array"}
    if origin in (list, tuple, set, frozenset):
        args = get_args(hint)
        schema: dict[str, Any] = {"type": "array"}
        if origin is tuple and args and not (len(args) == 2 and args[1] is Ellipsis):
            if args == ((),):  # tuple[()]: the empty tuple
                return {**schema, "maxItems": 0}
            # tuple[int, str]: fixed length, one schema per position.
            return {
                **schema,
                "prefixItems": [_type_schema(a, contract) for a in args],
                "minItems": len(args),
                "maxItems": len(args),
            }
        if args and args[0] is not Ellipsis:
            schema["items"] = _type_schema(args[0], contract)
        return schema
    if origin is dict or hint is dict:
        return {"type": "object"}
    if hint is str:
        return {"type": "string"}
    if hint is bool:
        return {"type": "boolean"}
    if hint is int:
        return {"type": "integer"}
    if hint is float:
        return {"type": "number"}
    if isinstance(hint, type) and issubclass(hint, enum.Enum):
        return {"enum": [m.value for m in hint]}
    if dataclasses.is_dataclass(hint) and isinstance(hint, type):
        # include_extras: string annotations (`from __future__ import
        # annotations`) keep their Annotated descriptions.
        field_hints = typing.get_type_hints(hint, include_extras=True)
        return _object_schema(
            [
                (
                    f.name,
                    field_hints.get(f.name, Any),
                    f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING,
                )
                for f in dataclasses.fields(hint)
            ],
            contract,
        )
    if _is_typeddict(hint):
        th = typing.get_type_hints(hint, include_extras=True)
        # __required_keys__ cannot see Required/NotRequired when annotations
        # are strings (`from __future__ import annotations`), so the evaluated
        # hint's own marker decides first.
        declared = getattr(hint, "__required_keys__", set(th))

        def required(key: str, value: Any) -> bool:
            marker = get_origin(value)
            if marker in _NOT_REQUIRED:
                return False
            if marker in _REQUIRED:
                return True
            return key in declared

        return _object_schema([(k, v, required(k, v)) for k, v in th.items()], contract)
    return {}  # Any / unknown: unconstrained


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    if isinstance(schema.get("type"), str):
        return {**schema, "type": [schema["type"], "null"]}
    return {"anyOf": [schema, {"type": "null"}]}


def _object_schema(
    fields: list[tuple[str, Any, bool]], contract: Contract = None
) -> dict[str, Any]:
    """`required` means "no default": the handler needs the argument. An
    Optional with no default is required AND nullable; with a default the
    model may simply omit it. A contract closes the object; an output
    contract also requires every key, a defaulted one nullable."""
    properties = {}
    for name, hint, req in fields:
        prop = _type_schema(hint, contract)
        nullable = _optional(hint) and (req or contract is not None)
        if contract == "output" and not req:
            nullable = True
        properties[name] = _nullable(prop) if nullable and prop else prop
    if contract == "output":
        required = [name for name, _hint, _req in fields]
    else:
        required = [name for name, _hint, req in fields if req]
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    if contract is not None:
        schema["additionalProperties"] = False
    return schema


def _optional(hint: Any) -> bool:
    if get_origin(hint) is typing.Annotated:
        hint = get_args(hint)[0]
    return get_origin(hint) in (Union, pytypes.UnionType) and type(None) in get_args(hint)


def schema_from_signature(
    func: Callable[..., Any], hints: dict[str, Any], skip: str | None = None
) -> dict[str, Any]:
    fields = []
    for param in inspect.signature(func).parameters.values():
        if param.kind is param.POSITIONAL_ONLY:
            # The SDK calls a tool with its arguments as keywords.
            raise TypeError(
                f"tool {getattr(func, '__name__', func)!r}: parameter "
                f"{param.name!r} is positional-only; tools take keyword arguments"
            )
        if param.name == skip or param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        hint = hints.get(param.name, Any)
        fields.append((param.name, hint, param.default is inspect.Parameter.empty))
    return _object_schema(fields)


# --- the tool host ------------------------------------------------------------------------


def _to_result(value: Any) -> ToolResult:
    if isinstance(value, ToolResult):
        return value
    return ToolResult(content=value)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    try:
        return json.dumps(content, default=str)
    except (TypeError, ValueError):  # e.g. non-string dict keys
        return str(content)


def _answer(token: str | None, call_id: str, result: ToolResult) -> dict[str, Any]:
    """The `result` payload; never raises, whatever the tool returned."""
    answer: dict[str, Any] = {
        "token": token,
        "call_id": call_id,
        "content": _content_text(result.content),
        "is_error": bool(result.is_error),
    }
    if result.display is not None:
        try:
            json.dumps(result.display)
            answer["display"] = result.display
        except (TypeError, ValueError):
            log.warning("minimal_sdk: dropping a tool's display payload: not JSON")
    return answer


class ToolHost:
    """Serves toolsets for one client: subscribes, runs calls, answers, binds sessions.

    Started by MinimalClient when Options.toolsets is set. Reconnects (and
    rebinds its sessions) if the subscription drops, e.g. a server restart.
    """

    def __init__(self, client: MinimalClient, toolsets: list[Toolset]) -> None:
        self._client = client
        self._toolsets = {ts.name: ts for ts in toolsets}
        if len(self._toolsets) != len(toolsets):
            raise ValueError("duplicate toolset names")
        self.token: str | None = None
        self._ready = asyncio.Event()
        self._failure: BaseException | None = None
        # Set by the first `ready`: from then on a transport error (a
        # restarted server still down) is retried, not fatal.
        self._was_ready = False
        self._loop_task: asyncio.Task[None] | None = None
        self._calls: dict[str, asyncio.Task[None]] = {}
        self._bound: set[str] = set()
        # Call tasks the server cancelled (as opposed to a handler raising
        # CancelledError itself, which is answered as an error).
        self._cancelled: set[asyncio.Task[Any]] = set()
        self._closing = False

    @property
    def toolsets(self) -> list[Toolset]:
        return list(self._toolsets.values())

    async def start(self) -> None:
        hello = await self._client.plugin_call(PLUGIN, "hello")  # PluginMissing when not loaded
        spoken = hello.get("protocol") if isinstance(hello, dict) else None
        if spoken is not None and spoken != PROTOCOL:
            # Known before serving: a serve would only be refused, and that
            # refusal reads like a (retried) toolset race.
            raise VersionMismatch(
                f"the server's sdk-tools plugin speaks protocol {spoken}, this SDK speaks "
                f"{PROTOCOL}: upgrade the older of the two"
            )
        self._loop_task = asyncio.create_task(self._run(), name="minimal-tool-host")
        ready = asyncio.create_task(self._ready.wait())
        done, _ = await asyncio.wait(
            {ready, self._loop_task}, timeout=READY_TIMEOUT, return_when=asyncio.FIRST_COMPLETED
        )
        if ready not in done:
            ready.cancel()
            await self.close()
            if self._failure is not None:
                raise self._failure
            raise MinimalError("the sdk-tools subscription never became ready")
        # A lost toolset race reads as `ready` followed at once by a clean
        # end of the stream; the reconnect is then refused for good.
        await asyncio.sleep(READY_SETTLE)
        deadline = asyncio.get_running_loop().time() + READY_TIMEOUT
        while self.token is None:
            if self._failure is not None or self._loop_task.done():
                await self.close()
                raise self._failure or MinimalError("the sdk-tools subscription ended")
            if asyncio.get_running_loop().time() > deadline:
                await self.close()
                raise MinimalError("the sdk-tools subscription did not stay ready")
            await asyncio.sleep(0.05)

    async def close(self) -> None:
        self._closing = True  # from here, pushed calls are ignored
        # The subscription first: while it runs it can deliver calls, and a
        # call task started after the snapshot below would outlive close().
        if self._loop_task is not None:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._loop_task = None
        calls = list(self._calls.values())
        for task in calls:
            task.cancel()
        # Wait for them: a call finishing later would answer through a client
        # that has closed (and would reconnect it).
        await asyncio.gather(*calls, return_exceptions=True)

    async def bind(self, session_id: str) -> None:
        if self._failure is not None and self._loop_task is not None and self._loop_task.done():
            raise self._failure  # the server stopped serving these toolsets for good
        self._bound.add(session_id)
        if self.token is not None:
            await self._client.plugin_call(
                PLUGIN, "bind", {"token": self.token, "session_id": session_id}
            )

    async def unbind(self, session_id: str) -> None:
        if session_id not in self._bound:
            return
        self._bound.discard(session_id)
        if self.token is not None:
            try:
                await self._client.plugin_call(
                    PLUGIN, "unbind", {"token": self.token, "session_id": session_id}
                )
            except Exception as error:  # noqa: BLE001 -- the server forgets it at session end
                log.info("minimal_sdk: unbinding %s failed: %s", session_id, error)

    async def _run(self) -> None:
        payload = {"protocol": PROTOCOL, "toolsets": [ts.wire() for ts in self.toolsets]}
        attempt = 0
        refused_since: float | None = None
        loop = asyncio.get_running_loop()
        while not self._closing:
            try:
                async for message in self._client.plugin_subscribe(PLUGIN, "serve", payload):
                    attempt = 0
                    if isinstance(message, dict) and message.get("type") == "ready":
                        refused_since = None
                    if await self._on_message(message) is False:
                        return
                # A clean end: the server dropped this client (shutting down,
                # or it lost a toolset race). Reconnect; a refusal says which.
                if not self._closing:
                    log.info("minimal_sdk: sdk-tools ended this client's subscription")
            except PluginRefused as error:
                # Usually our own previous connection, not yet noticed as gone;
                # past the retry window, another client serves these toolset
                # names with different tools -- fatal, surfaced on bind.
                now = loop.time()
                refused_since = refused_since or now
                if now - refused_since > REFUSAL_RETRY:
                    self._failure = error
                    self.token = None
                    self._ready.clear()
                    log.error("minimal_sdk: sdk-tools refused the toolsets: %s", error)
                    return
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 -- reconnect on transport errors
                if not self._was_ready:
                    self._failure = error  # never served: start() reports it
                    return
                log.warning("minimal_sdk: sdk-tools subscription failed: %s", error)
            if self._closing:
                return
            self.token = None
            self._ready.clear()
            delay = RECONNECT_BACKOFF[min(attempt, len(RECONNECT_BACKOFF) - 1)]
            attempt += 1
            await asyncio.sleep(delay)

    async def _on_message(self, message: Any) -> bool | None:
        """Handle one push; False means stop serving."""
        if not isinstance(message, dict):
            return None
        kind = message.get("type")
        if kind == "ready":
            if message.get("protocol") != PROTOCOL:
                self._failure = MinimalError(
                    f"the server's sdk-tools plugin speaks protocol {message.get('protocol')}, "
                    f"this SDK speaks {PROTOCOL}: upgrade the older of the two"
                )
                return False  # stop: start() reports the failure
            self.token = message["token"]
            for session_id in list(self._bound):  # after a reconnect
                try:
                    await self._client.plugin_call(
                        PLUGIN, "bind", {"token": self.token, "session_id": session_id}
                    )
                except Exception as error:  # noqa: BLE001
                    log.warning("minimal_sdk: rebinding %s failed: %s", session_id, error)
            self._was_ready = True
            self._ready.set()
        elif kind == "call":
            if self._closing:
                return None  # closing: the server fails it when this client goes
            call_id = message["call_id"]
            task = asyncio.create_task(self._serve_call(message), name=f"minimal-tool-{call_id}")
            self._calls[call_id] = task
            task.add_done_callback(self._call_done(call_id))
        elif kind == "cancel":
            running = self._calls.get(message.get("call_id", ""))
            if running is not None:
                self._cancelled.add(running)
                running.cancel()
        return None

    def _call_done(self, call_id: str) -> Callable[[asyncio.Task[None]], None]:
        def forget(task: asyncio.Task[None]) -> None:
            # Only this task's entry: after a reconnect to a restarted server
            # call ids start over, and a newer call may hold the same id.
            if self._calls.get(call_id) is task:
                del self._calls[call_id]
            self._cancelled.discard(task)

        return forget

    async def _serve_call(self, message: dict[str, Any]) -> None:
        token = self.token
        call_id = message["call_id"]
        toolset = self._toolsets.get(message.get("toolset", ""))
        sdk_tool = toolset.find(message.get("tool", "")) if toolset else None
        if sdk_tool is None:
            result = ToolResult(
                f"unknown tool {message.get('toolset')}.{message.get('tool')}", is_error=True
            )
        else:
            try:
                result = _to_result(await self._invoke(sdk_tool, message))
            except asyncio.CancelledError:
                if self._closing or asyncio.current_task() in self._cancelled:
                    raise  # the server cancelled it, or we are closing: no answer
                # The handler raised CancelledError itself: an error like any
                # other, or the turn would wait out the call timeout.
                log.warning("minimal_sdk: tool %s raised CancelledError", sdk_tool.name)
                result = ToolResult("the tool was cancelled", is_error=True)
            except Exception as error:  # user code
                log.exception("minimal_sdk: tool %s raised", sdk_tool.name)
                result = ToolResult(f"{type(error).__name__}: {error}", is_error=True)
        answer = _answer(token, call_id, result)
        try:
            await self._client.plugin_call(PLUGIN, "result", answer)
        except Exception as error:  # noqa: BLE001
            # Usually the call already finished server-side (timed out or cancelled).
            log.info("minimal_sdk: result for %s not delivered: %s", call_id, error)

    async def _invoke(self, sdk_tool: SdkTool, message: dict[str, Any]) -> Any:
        args = message.get("input") or {}
        if sdk_tool.takes_dict and sdk_tool.dict_param is not None:
            call_args: tuple[Any, ...] = ()
            kwargs: dict[str, Any] = {sdk_tool.dict_param: args}
        elif sdk_tool.takes_dict:
            call_args, kwargs = (args,), {}
        else:
            call_args, kwargs = (), dict(args)
        if sdk_tool.context_param is not None:
            kwargs[sdk_tool.context_param] = ToolCall(
                message["call_id"],
                message.get("session_id", ""),
                message.get("tool_use_id", ""),
                message.get("toolset", ""),
                sdk_tool.name,
            )
        handler = sdk_tool.handler
        if inspect.iscoroutinefunction(handler):
            return await handler(*call_args, **kwargs)
        result = await asyncio.to_thread(handler, *call_args, **kwargs)
        if inspect.isawaitable(result):
            result = await result
        return result
