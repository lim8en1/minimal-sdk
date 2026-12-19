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
from .tools import Toolset


@dataclass
class AgentDefinition:
    """A preset.

    `prompt` is the system prompt. `tools` names built-in tools (by
    permission key, e.g. "bash", or {"bash": "allow"} with a permission
    slice); `plugins` names plugins whose every tool is exposed (e.g.
    "tools-fs"). Neither set means no built-in tools at all (fail-closed).
    `toolsets` are the SDK toolsets the preset may call (Toolset objects or
    names). `model` applies only when the preset is spawned as a subagent.
    `extra` is merged into the frontmatter verbatim.
    """

    prompt: str
    description: str = "Defined by a minimal-sdk program."
    tools: list[str | dict[str, Any]] = field(default_factory=list)
    plugins: list[str | dict[str, Any]] = field(default_factory=list)
    toolsets: list[Toolset | str] = field(default_factory=list)
    mcp_servers: list[str] = field(default_factory=list)
    model: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def toolset_names(self) -> list[str]:
        return [ts.name if isinstance(ts, Toolset) else ts for ts in self.toolsets]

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
        if self.model:
            front["model"] = self.model
        front.update(self.extra)
        # JSON is valid YAML flow style: no quoting rules to get wrong.
        lines = [f"{key}: {json.dumps(value)}" for key, value in front.items()]
        return "---\n" + "\n".join(lines) + "\n---\n\n" + self.prompt.rstrip() + "\n"

    def preset_name(self) -> str:
        digest = hashlib.sha256(self.render("sdk").encode()).hexdigest()[:12]
        return f"sdk-{digest}"

    def install(self, config_dir: str | os.PathLike[str] | None = None) -> str:
        """Write the preset file (if absent) and return its name."""
        name = self.preset_name()
        directory = Path(config_dir) if config_dir is not None else _paths.config_dir()
        agents = directory / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        path = agents / f"{name}.md"
        if not path.exists():
            # Atomic: a concurrent reader (or writer of the same hash) never
            # sees a half-written file.
            fd, tmp = tempfile.mkstemp(dir=agents, prefix=f".{name}.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w") as handle:
                    handle.write(self.render(name))
                os.replace(tmp, path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        return name
