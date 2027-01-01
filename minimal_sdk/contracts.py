"""JSON contracts for node runs: schemas from Python types, and values back.

A node (minimal's node plugin) is an agent with JSON contracts: an
`input_schema` its prompt must satisfy, checked before anything runs, and
an `output_schema` its result must satisfy -- the turn ends only through
`submit_result` with a valid result, or `report_failure`.

- output_schema_for(T): T's result contract. Closed and fully required at
  every level (a field with a default is nullable: null means "use the
  default"), so the server sends it strict and the provider enforces it
  while decoding -- as long as T uses only strict-expressible types (no
  `Any`, open `dict`, or fixed-length `tuple`; strict_compatible() tells).
  A contract that is not strict is still enforced, by validation and retry.
- input_schema_for(T): T's input contract. Closed; a field with a default
  may be omitted.
- encode_input(value): the prompt for a JSON input (a dataclass, a dict, ...).
- build_output(T, value): a result back as T.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import types
import typing
from typing import Any

from .tools import _NOT_REQUIRED, _TYPEDDICT_MARKERS, _is_typeddict, _optional, _type_schema


def _is_object_type(cls: Any) -> bool:
    """A bare dataclass or TypedDict class (not Optional[...] or Annotated[...])."""
    return (dataclasses.is_dataclass(cls) and isinstance(cls, type)) or _is_typeddict(cls)


def type_name(cls: Any) -> str:
    return getattr(cls, "__name__", repr(cls))


def output_schema_for(output_type: Any) -> dict[str, Any]:
    """The result contract for a dataclass or TypedDict: closed, every key
    required, a defaulted field nullable."""
    if not _is_object_type(output_type):
        raise TypeError(f"output_type must be a dataclass or TypedDict class, got {output_type!r}")
    return _type_schema(output_type, "output")


def input_schema_for(input_type: Any) -> dict[str, Any]:
    """The input contract for a dataclass or TypedDict: closed, a field with
    a default (or NotRequired) may be omitted."""
    if not _is_object_type(input_type):
        raise TypeError(f"input_type must be a dataclass or TypedDict class, got {input_type!r}")
    return _type_schema(input_type, "input")


# --- strictness, as the server decides it ------------------------------------

# minimal's node plugin (schema_cache.cpp, IsStrictCompatible): the schema is
# sent `strict` only when every level is closed, fully required, has a
# shape, and uses no keyword strict mode lacks.
_UNSUPPORTED = (
    "not",
    "if",
    "then",
    "else",
    "dependentSchemas",
    "dependencies",
    "patternProperties",
    "propertyNames",
    "contains",
    "additionalItems",
    "prefixItems",
    "unevaluatedProperties",
    "unevaluatedItems",
    "oneOf",
    "allOf",
)
_SHAPES = ("type", "anyOf", "$ref", "enum", "const", "items", "properties", "additionalProperties")


def strict_compatible(schema: Any) -> bool:
    """Whether the server sends this output schema to the provider `strict`
    (enforced while decoding). Mirrors the node plugin's own check."""
    return (
        isinstance(schema, dict)
        and schema.get("type") == "object"
        and "anyOf" not in schema
        and _strict_node(schema)
    )


def _strict_node(schema: Any) -> bool:
    if not isinstance(schema, dict):
        return False
    if any(key in schema for key in _UNSUPPORTED):
        return False
    if not any(key in schema for key in _SHAPES):
        return False
    kind = schema.get("type")
    is_object = (
        "properties" in schema
        or "additionalProperties" in schema
        or kind == "object"
        or (isinstance(kind, list) and "object" in kind)
    )
    if is_object and not _strict_object(schema):
        return False
    if "items" in schema and not _strict_node(schema["items"]):
        return False
    if "anyOf" in schema:
        if not isinstance(schema["anyOf"], list):
            return False
        if not all(_strict_node(branch) for branch in schema["anyOf"]):
            return False
    for defs in ("$defs", "definitions"):
        if defs in schema:
            if not isinstance(schema[defs], dict):
                return False
            if not all(_strict_node(d) for d in schema[defs].values()):
                return False
    return True


def _strict_object(schema: dict[str, Any]) -> bool:
    if schema.get("additionalProperties") is not False:
        return False
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(properties, dict) or not isinstance(required, list):
        return False
    return all(name in required and _strict_node(p) for name, p in properties.items())


# --- values ----------------------------------------------------------------------


def encode_input(value: Any) -> str:
    """The prompt for a node's JSON input: a string as is; a dataclass, a
    dict, a list (nested dataclasses and enums included) as JSON."""
    if isinstance(value, str):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    return json.dumps(value, ensure_ascii=False, default=_json_default)


def _json_default(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    raise TypeError(f"{type(value).__name__} is not JSON-serialisable")


def build_output(output_type: Any, value: Any) -> Any:
    """Turn a node's JSON result into `output_type` (dataclasses nested; a
    TypedDict stays a dict). A null for a field with a default, whose type
    takes no None, is that default (the result contract's "omitted").
    Raises TypeError when the value does not fit: not a JSON object, or a
    dataclass's required field missing."""
    if not isinstance(value, dict):
        raise TypeError(f"expected a JSON object, got {type(value).__name__}: {str(value)[:200]!r}")
    if dataclasses.is_dataclass(output_type) and isinstance(output_type, type):
        hints = typing.get_type_hints(output_type, include_extras=True)
        kwargs = {}
        for f in dataclasses.fields(output_type):
            if f.name not in value:
                continue
            hint = hints.get(f.name, Any)
            has_default = (
                f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING
            )
            if value[f.name] is None and has_default and not _optional(hint):
                continue  # null: the default
            kwargs[f.name] = _build_field(hint, value[f.name])
        return typing.cast(Any, output_type)(**kwargs)  # TypeError if a field is missing
    if _is_typeddict(output_type):
        hints = typing.get_type_hints(output_type, include_extras=True)
        declared = getattr(output_type, "__required_keys__", set(hints))
        out = dict(value)
        for key, hint in hints.items():
            if key not in out:
                continue
            optional_key = typing.get_origin(hint) in _NOT_REQUIRED or key not in declared
            if out[key] is None and optional_key and not _optional(_unwrap(hint)):
                del out[key]  # null: not given
            else:
                out[key] = _build_field(hint, out[key])
        return out
    return value


def _unwrap(hint: Any) -> Any:
    """T from Annotated[T, ...], Required[T] and NotRequired[T]."""
    while typing.get_origin(hint) in (typing.Annotated, *_TYPEDDICT_MARKERS):
        hint = typing.get_args(hint)[0]
    return hint


def _build_field(hint: Any, value: Any) -> Any:
    hint = _unwrap(hint)
    origin = typing.get_origin(hint)
    if _is_object_type(hint):
        return build_output(hint, value)  # TypeError unless a JSON object
    if isinstance(hint, type) and issubclass(hint, enum.Enum):
        try:
            return hint(value)
        except ValueError as error:
            raise TypeError(str(error)) from None
    if origin in (list, tuple, set) and isinstance(value, list):
        args = typing.get_args(hint)
        if origin is tuple and args and not (len(args) == 2 and args[1] is Ellipsis):
            # A fixed-length tuple: each position has its own type.
            if len(args) != len(value):
                raise TypeError(f"expected {len(args)} items for {hint!r}, got {len(value)}")
            return tuple(_build_field(a, v) for a, v in zip(args, value, strict=True))
        item = args[0] if args else Any
        return origin(_build_field(item, v) for v in value)
    if origin in (typing.Union, types.UnionType):
        for arg in typing.get_args(hint):
            if _is_object_type(arg) and isinstance(value, dict):
                return build_output(arg, value)
    return value
