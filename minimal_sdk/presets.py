"""AgentDefinition: an agent preset defined in Python, installed as a file.

minimal's presets are markdown files (`agents/<name>.md`, frontmatter plus a
system-prompt body), so an AgentDefinition is rendered to one and written to
the config dir under a content-addressed name (`sdk-<hash>.md`). The server
caches a resolved preset for its lifetime, but a changed definition hashes to
a new name, so a stale copy can never be read. Local servers only: a remote
server reads its own config dir.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import _paths
from .tools import MAX_TOOL_NAME, Toolset, _check_name

# Frontmatter keys the SDK writes itself: `extra` may not set them (the name
# must equal the file stem, and `plugins:` is built from the fields below).
# `tools:` and `tool_sources:` are minimal 1.2's spellings, load errors since:
# AgentDefinition.tools/toolsets/mcp_servers are their homes.
RESERVED_KEYS = frozenset({"name", "hidden", "plugins", "tools", "tool_sources"})
# extra["tool_config"] (1.2's per-plugin settings) is still accepted: each
# namespace becomes that plugin's `options` (see AgentDefinition).

# The built-in tools and the bundled plugin that registers each (minimal's
# docs/CONFIGURATION.md, "plugins:"): a preset offers a tool through its
# plugin's entry. A tool not listed here is named through `plugins=`.
TOOL_PLUGINS: dict[str, str] = {
    "spawn_subagent": "subagents",
    "bash": "tools-bash",
    "read": "tools-fs",
    "write": "tools-fs",
    "edit": "tools-fs",
    "grep": "tools-search",
    "grep_files": "tools-search",
    "glob": "tools-search",
    "web_fetch": "tools-web",
    "web_search": "tools-web",
    "python_exec": "tools-python",
    "python_tasks": "tools-python",
    "python_output": "tools-python",
    "python_input": "tools-python",
    "python_interrupt": "tools-python",
    "python_restart": "tools-python",
    "memory_read": "memory",
    "memory_save": "memory",
    "memory_forget": "memory",
    "skill": "skills",
    "checklist_set": "checklist",
    "checklist_update": "checklist",
    "checklist_view": "checklist",
    "message_session": "signals-message",
    "search_sessions": "signals-message",
    "schedule_prompt_after": "scheduler",
    "schedule_prompt_at": "scheduler",
    "schedule_recurring_prompt": "scheduler",
    "list_schedules": "scheduler",
    "cancel_schedule": "scheduler",
    "ask_user": "tool-ask",
    "submit_result": "node",
    "report_failure": "node",
    "wait_tasks": "tasks",
    "wait_task": "tasks",
}
# The fields of one `plugins:` entry.
ENTRY_FIELDS = ("enabled_tools", "permissions", "options")


@dataclass
class AgentDefinition:
    """A preset.

    `prompt` is the system prompt. What the agent may use is the preset's
    `plugins:` map (one entry per plugin: `enabled_tools`, `permissions`,
    `options`), built from these fields -- nothing set means no tools at all
    (fail-closed):

    - `tools`: built-in tools by name ("read", "bash", "ask_user", ...), or
      {"bash": "ask"} with the tool's permission rule. Each is offered
      through the plugin that registers it (TOOL_PLUGINS).
    - `plugins`: a list of plugin names, each offering every tool that plugin
      registers (e.g. "tools-fs"), or {"tools-bash": {...}} with the plugin's
      permission slice; or the `plugins:` map itself,
      {"tools-python": {"enabled_tools": [], "options": {...}}}, merged as is.
    - `toolsets`: the SDK toolsets the agent may call (Toolset objects or
      names): `sdk-tools: {options: {toolsets: [...]}}`. Its permission slice
      is `plugins=[{"sdk-tools": {"toolsets": {...}, "tools": {...}}}]`.
    - `mcp_servers`: the mcps.json servers whose tools it may call.
    - `subagents`: the presets it may spawn, as the subagents plugin's
      permission list (those start without asking, every other is denied;
      "*" allows every preset the operator's rules leave open; [] none);
      offers spawn_subagent.
    - `input_schema` / `output_schema`: a node (the node plugin's options):
      the prompt must satisfy input_schema, and the turn ends through
      submit_result with a result matching output_schema, or report_failure
      (minimal_sdk.contracts builds both from Python types). A node's
      context is its prompt and the permission rules alone -- no AGENTS.md
      from the directory it runs in, no saved memory -- so it behaves the
      same anywhere (`context_contributors`; set it in `extra` to change
      that). `result_description` is appended to submit_result's
      description: what a good result is.

    `model` applies only when the preset is spawned as a subagent. `extra`
    adds other frontmatter fields (e.g. {"steps": 20}); `extra["tool_config"]`
    (minimal 1.2's spelling) becomes the named plugins' `options`. The keys
    the SDK writes itself (name, hidden, plugins) and 1.2's `tools` and
    `tool_sources` are refused there.
    """

    prompt: str
    description: str = "Defined by a minimal-sdk program."
    tools: list[str | dict[str, Any]] = field(default_factory=list)
    plugins: list[str | dict[str, Any]] | dict[str, Any] = field(default_factory=list)
    toolsets: list[Toolset | str] = field(default_factory=list)
    mcp_servers: list[str] = field(default_factory=list)
    subagents: list[str] | None = None
    model: str | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    result_description: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_node(self) -> bool:
        return self.input_schema is not None or self.output_schema is not None

    def toolset_names(self) -> list[str]:
        names = []
        for ts in self.toolsets:
            if isinstance(ts, Toolset):
                names.append(ts.name)  # checked when the Toolset was built
            else:
                _check_name("toolset", ts)  # a name the server would refuse
                names.append(ts)
        return names

    def plugin_entries(self) -> dict[str, dict[str, Any]]:
        """The preset's `plugins:` map."""
        clash = RESERVED_KEYS & set(self.extra)
        if clash:
            raise ValueError(
                f"AgentDefinition.extra may not set {sorted(clash)}: tools go in "
                "AgentDefinition.tools/plugins, tool sources in toolsets/mcp_servers"
            )
        entries = _Entries()
        for item in self.tools:
            for tool, rule in _named(item, "tools"):
                plugin = TOOL_PLUGINS.get(tool)
                if plugin is None:
                    raise ValueError(
                        f"AgentDefinition.tools: no bundled plugin registers {tool!r}; name it "
                        f"through plugins={{'<plugin>': {{'enabled_tools': [{tool!r}]}}}}"
                    )
                entries.offer(plugin, [tool])
                if rule is not None:
                    entries.permit(plugin, {tool: rule})
        if isinstance(self.plugins, dict):
            for plugin, entry in self.plugins.items():
                entries.merge(str(plugin), entry)
        else:
            for item in self.plugins:
                for plugin, slice_ in _named(item, "plugins"):
                    entries.offer(plugin, None)
                    if slice_ is not None:
                        entries.permit(plugin, slice_)
        if self.toolsets:
            entries.configure("sdk-tools", {"toolsets": self.toolset_names()}, offer=None)
        if self.mcp_servers:
            entries.configure("mcp", {"servers": list(self.mcp_servers)}, offer=None)
        if self.subagents is not None:
            entries.offer("subagents", None)
            entries.permit("subagents", _spawn_targets(self.subagents))
        tool_config = self.extra.get("tool_config")
        if tool_config is not None:
            if not isinstance(tool_config, dict):
                raise ValueError(
                    "AgentDefinition.extra['tool_config'] must be a map of {plugin: options}"
                )
            for plugin, options in tool_config.items():
                # As `minimal-server --migrate-config` does: an entry made for
                # the settings alone offers none of the plugin's tools, and
                # subagents' `allowed` list becomes its permission list.
                if plugin == "subagents" and isinstance(options, dict) and "allowed" in options:
                    options = dict(options)
                    entries.permit("subagents", _spawn_targets(options.pop("allowed")))
                    if not options:
                        entries.offer("subagents", [])
                        continue
                entries.configure(str(plugin), options, offer=[])
        node: dict[str, Any] = {}
        if self.input_schema is not None:
            node["input_schema"] = self.input_schema
        if self.output_schema is not None:
            node["output_schema"] = self.output_schema
        if self.result_description is not None:
            if self.output_schema is None:
                raise ValueError("AgentDefinition.result_description needs an output_schema")
            node["description"] = self.result_description
        if node:
            # A node preset gets submit_result/report_failure without listing
            # them; one with an input contract only offers neither.
            entries.configure("node", node, offer=None if self.output_schema is not None else [])
        out = entries.build()
        _check_sdk_tools_slice(out.get("sdk-tools", {}).get("permissions"))
        return out

    def render(self, name: str) -> str:
        """The preset file's text, named `name` (which must equal the file stem)."""
        front: dict[str, Any] = {
            "name": name,
            "description": self.description,
            "hidden": True,
            "plugins": self.plugin_entries(),
        }
        if self.model:
            front["model"] = self.model
        extra = {k: v for k, v in self.extra.items() if k != "tool_config"}
        if self.output_schema is not None:
            # The turn ends only through a tool call: submit_result or
            # report_failure, never a plain answer.
            extra.setdefault("tool_choice", "final")
        if self.is_node:
            # The contract is the whole prompt, plus the operator's own
            # permission rules: no AGENTS.md or saved memory, which differ
            # from one directory, or one day, to the next.
            extra.setdefault("context_contributors", {"enable": ["permissions-brief"]})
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


def _named(item: Any, where: str) -> list[tuple[str, Any]]:
    """("name", None) for a bare name, each (name, value) of a one-key map."""
    if isinstance(item, str):
        return [(item, None)]
    if isinstance(item, dict):
        return [(str(key), value) for key, value in item.items()]
    raise ValueError(f"AgentDefinition.{where}: {item!r} is neither a name nor a map")


def _spawn_targets(targets: Any) -> list[str]:
    """The subagents plugin's permission list: the presets that may be spawned."""
    if isinstance(targets, str) or not all(isinstance(t, str) and t for t in targets):
        raise ValueError("subagents must be a list of agent preset names")
    return list(dict.fromkeys(targets))


class _Entries:
    """The `plugins:` map being built: each plugin's offered tools (None =
    all of them), permission slice and options, in first-mention order."""

    def __init__(self) -> None:
        self._tools: dict[str, list[str] | None] = {}
        self._permissions: dict[str, Any] = {}
        self._options: dict[str, dict[str, Any]] = {}

    def offer(self, plugin: str, tools: list[str] | None) -> None:
        if plugin not in self._tools:
            self._tools[plugin] = None if tools is None else list(tools)
            return
        current = self._tools[plugin]
        if current is None or tools is None:
            self._tools[plugin] = None  # every tool: the widest offer wins
        else:
            current.extend(t for t in tools if t not in current)

    def permit(self, plugin: str, slice_: Any) -> None:
        current = self._permissions.get(plugin)
        if current is None:
            self._permissions[plugin] = copy.deepcopy(slice_)
        elif isinstance(current, dict) and isinstance(slice_, dict):
            current.update(copy.deepcopy(slice_))
        else:
            raise ValueError(f"plugins: {plugin}: two permission slices that cannot be merged")

    def configure(self, plugin: str, options: Any, *, offer: list[str] | None) -> None:
        if options is None:
            options = {}
        if not isinstance(options, dict):
            raise ValueError(f"plugins: {plugin}: options must be a map")
        if plugin not in self._tools:
            self._tools[plugin] = offer
        self._options.setdefault(plugin, {}).update(copy.deepcopy(options))

    def merge(self, plugin: str, entry: Any) -> None:
        if entry is None:
            entry = {}
        if not isinstance(entry, dict):
            raise ValueError(f"plugins: {plugin} must be a map of {', '.join(ENTRY_FIELDS)}")
        unknown = set(entry) - set(ENTRY_FIELDS)
        if unknown:
            raise ValueError(
                f"plugins: {plugin}: unknown field(s) {sorted(unknown)} "
                f"(an entry takes {', '.join(ENTRY_FIELDS)})"
            )
        tools = entry.get("enabled_tools")
        if tools is not None and (
            not isinstance(tools, list) or not all(isinstance(t, str) for t in tools)
        ):
            raise ValueError(f"plugins: {plugin}: enabled_tools must be a list of tool names")
        if tools is not None and "*" in tools:
            raise ValueError(
                f"plugins: {plugin}: '*' is not a tool name -- leave "
                "enabled_tools out for all of the plugin's tools"
            )
        self.offer(plugin, tools)
        if entry.get("permissions") is not None:
            self.permit(plugin, entry["permissions"])
        if entry.get("options") is not None:
            self.configure(plugin, entry["options"], offer=tools)

    def build(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for plugin, tools in self._tools.items():
            entry: dict[str, Any] = {}
            if tools is not None:
                entry["enabled_tools"] = tools
            if plugin in self._permissions:
                entry["permissions"] = self._permissions[plugin]
            if self._options.get(plugin):
                entry["options"] = self._options[plugin]
            out[plugin] = entry
        for plugin, entry in out.items():
            _no_comment_keys(entry, f"plugins: {plugin}")
        return out


def _no_comment_keys(value: Any, where: str) -> None:
    """minimal's preset parser refuses a `//` key at any depth (YAML comments
    are `#`): refuse it here, naming where it sits."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if str(key).startswith("//"):
                raise ValueError(
                    f"{where}: {key!r}: a '//' key is not a comment in a preset "
                    "(the server refuses it)"
                )
            _no_comment_keys(inner, f"{where}: {key}")
    elif isinstance(value, list):
        for inner in value:
            _no_comment_keys(inner, where)


def _check_sdk_tools_slice(slice_: Any) -> None:
    """An sdk-tools permission key that matches nothing fails the session on
    the server: refuse it here, with the server's rules -- "tools" keys are
    whole sdk__<toolset>__<tool> names (no globs), "toolsets" keys toolset
    names, each mapped to allow/ask/deny."""
    if slice_ is None:
        return  # the server reads a null slice as no rules
    if not isinstance(slice_, dict):
        raise ValueError("plugins: sdk-tools permissions take {toolsets: {...}, tools: {...}}")
    for key in slice_:
        if key not in ("toolsets", "tools"):
            raise ValueError(f"plugins: sdk-tools permissions: unknown key {key!r}")
    for kind in ("toolsets", "tools"):
        rules = slice_.get(kind)
        if rules is not None and not isinstance(rules, dict):
            raise ValueError(
                f"plugins: sdk-tools {kind} takes a map of "
                f"{{name: mode}}, got {type(rules).__name__}"
            )
    for kind in ("toolsets", "tools"):
        for name, mode in (slice_.get(kind) or {}).items():
            if mode not in PERMISSION_MODES:
                raise ValueError(
                    f"plugins: sdk-tools {kind} {name!r}: mode {mode!r} is not "
                    f"one of {', '.join(PERMISSION_MODES)}"
                )
    for name in slice_.get("toolsets") or {}:
        _check_name("toolset", str(name))
    for name in slice_.get("tools") or {}:
        name = str(name)
        parts = name.split("__")
        if len(parts) != 3 or parts[0] != "sdk":
            raise ValueError(
                f"plugins: sdk-tools tools {name!r}: not an "
                "sdk__<toolset>__<tool> name (rules match whole names, no globs)"
            )
        _check_name("toolset", parts[1])
        _check_name("tool", parts[2])
        if len(name) > MAX_TOOL_NAME:
            raise ValueError(
                f"plugins: sdk-tools tools {name!r}: over {MAX_TOOL_NAME} "
                "characters, so it can never match a tool"
            )
