"""AgentDefinition: an agent preset defined in Python, installed as a file.

minimal's presets are markdown files (`agents/<name>.md`, frontmatter plus a
system-prompt body), so an AgentDefinition is rendered to one and written to
the config dir under a content-addressed name (`sdk-<hash>.md`). The server
caches a resolved preset for its lifetime, but a changed definition hashes to
a new name, so a stale copy can never be read. Local servers only: a remote
server reads its own config dir.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import _paths
from .tools import MAX_TOOL_NAME, Toolset, _check_name

# Frontmatter keys the SDK owns: `extra` may not override them (the name must
# equal the file stem, and the rest is what makes the preset work at all).
RESERVED_KEYS = frozenset({"name", "hidden", "tools", "plugins", "tool_sources"})
# tool_config is merged (node schemas go into it), not reserved.


@dataclass
class AgentDefinition:
    """A preset.

    `prompt` is the system prompt. `tools` names built-in tools (by
    permission key, e.g. "bash", or {"bash": "allow"} with a permission
    slice); `plugins` names plugins whose every tool is exposed (e.g.
    "tools-fs"). Neither set means no built-in tools at all (fail-closed).
    `toolsets` are the SDK toolsets the preset may call (Toolset objects or
    names). `model` applies only when the preset is spawned as a subagent.
    `extra` adds other frontmatter fields (e.g. {"steps": 20}); the keys the
    SDK writes itself (name, hidden, tools, plugins, tool_sources) are refused.
    """

    prompt: str
    description: str = "Defined by a minimal-sdk program."
    tools: list[str | dict[str, Any]] = field(default_factory=list)
    plugins: list[str | dict[str, Any]] = field(default_factory=list)
    toolsets: list[Toolset | str] = field(default_factory=list)
    mcp_servers: list[str] = field(default_factory=list)
    model: str | None = None
    # A node (minimal's `node` plugin): the prompt must satisfy input_schema
    # (else the turn is rejected), and the turn ends through submit_result
    # with a result matching output_schema -- or report_failure.
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def toolset_names(self) -> list[str]:
        names = []
        for ts in self.toolsets:
            if isinstance(ts, Toolset):
                names.append(ts.name)  # checked when the Toolset was built
            else:
                _check_name("toolset", ts)  # a name the server would refuse
                names.append(ts)
        return names

    def render(self, name: str) -> str:
        """The preset file's text, named `name` (which must equal the file stem)."""
        tool_sources: dict[str, list[str]] = {}
        if self.toolsets:
            tool_sources["sdk"] = self.toolset_names()
        if self.mcp_servers:
            tool_sources["mcp"] = list(self.mcp_servers)
        front: dict[str, Any] = {
            "name": name,
            "description": self.description,
            "hidden": True,
            "tools": list(self.tools),
            "plugins": list(self.plugins),
            "tool_sources": tool_sources,
        }
        _check_sdk_tools_slices(self.plugins)
        clash = RESERVED_KEYS & set(self.extra)
        if clash:
            raise ValueError(f"AgentDefinition.extra may not set {sorted(clash)}")
        if self.model:
            front["model"] = self.model
        extra = dict(self.extra)
        tool_config = dict(extra.pop("tool_config", None) or {})
        if self.input_schema is not None or self.output_schema is not None:
            node = dict(tool_config.get("node") or {})
            if self.input_schema is not None:
                node["input_schema"] = self.input_schema
            if self.output_schema is not None:
                node["output_schema"] = self.output_schema
                # The turn ends only through a tool call: submit_result or
                # report_failure, never a plain answer.
                extra.setdefault("tool_choice", "final")
            tool_config["node"] = node
        if tool_config:
            front["tool_config"] = tool_config
        front.update(extra)
        # JSON is valid YAML flow style, keys included: no quoting rules to get wrong.
        lines = [f"{json.dumps(str(key))}: {json.dumps(value)}" for key, value in front.items()]
        return "---\n" + "\n".join(lines) + "\n---\n\n" + self.prompt.rstrip() + "\n"

    def preset_name(self) -> str:
        digest = hashlib.sha256(self.render("sdk").encode("utf-8")).hexdigest()[:12]
        return f"sdk-{digest}"

    def install(self, config_dir: str | os.PathLike[str] | None = None) -> str:
        """Write the preset file (if absent or damaged) and return its name."""
        name = self.preset_name()
        directory = Path(config_dir) if config_dir is not None else _paths.config_dir()
        agents = directory / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        path = agents / f"{name}.md"
        text = self.render(name).encode("utf-8")
        try:
            current = path.read_bytes()
        except FileNotFoundError:
            current = None
        if current != text:  # absent, or damaged: (re)write it
            # Atomic: a concurrent reader (or writer of the same hash) never
            # sees a half-written file.
            fd, tmp = tempfile.mkstemp(dir=agents, prefix=f".{name}.", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(text)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp, path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        return name


# The permission modes the server accepts in a rule (minimal's mode names).
PERMISSION_MODES = ("allow", "ask", "deny")


def _check_sdk_tools_slices(plugins: list[str | dict[str, Any]]) -> None:
    """An sdk-tools permission key that matches nothing fails the session on
    the server (minimal 1.2): refuse it here, with the server's rules --
    "tools" keys are whole sdk__<toolset>__<tool> names (no globs),
    "toolsets" keys toolset names; "//" keys are comments."""
    for entry in plugins:
        if not isinstance(entry, dict) or "sdk-tools" not in entry:
            continue
        slice_ = entry["sdk-tools"]
        if slice_ is None:
            continue  # the server reads a null slice as no rules
        if not isinstance(slice_, dict):
            raise ValueError("plugins: sdk-tools takes {toolsets: {...}, tools: {...}}")
        for key in slice_:
            if key not in ("toolsets", "tools") and not str(key).startswith("//"):
                raise ValueError(f"plugins: sdk-tools: unknown key {key!r}")
        for kind in ("toolsets", "tools"):
            rules = slice_.get(kind)
            if rules is not None and not isinstance(rules, dict):
                raise ValueError(f"plugins: sdk-tools {kind} takes a map of "
                                 f"{{name: mode}}, got {type(rules).__name__}")
        for kind in ("toolsets", "tools"):
            for name, mode in (slice_.get(kind) or {}).items():
                if not str(name).startswith("//") and mode not in PERMISSION_MODES:
                    raise ValueError(f"plugins: sdk-tools {kind} {name!r}: mode {mode!r} is not "
                                     f"one of {', '.join(PERMISSION_MODES)}")
        for name in slice_.get("toolsets") or {}:
            if not str(name).startswith("//"):
                _check_name("toolset", str(name))
        for name in slice_.get("tools") or {}:
            name = str(name)
            if name.startswith("//"):
                continue
            parts = name.split("__")
            if len(parts) != 3 or parts[0] != "sdk":
                raise ValueError(f"plugins: sdk-tools tools {name!r}: not an "
                                 "sdk__<toolset>__<tool> name (rules match whole names, no globs)")
            _check_name("toolset", parts[1])
            _check_name("tool", parts[2])
            if len(name) > MAX_TOOL_NAME:
                raise ValueError(f"plugins: sdk-tools tools {name!r}: over {MAX_TOOL_NAME} "
                                 "characters, so it can never match a tool")
