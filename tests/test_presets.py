"""AgentDefinition presets as written to the config dir."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from minimal_sdk import (
    AgentDefinition,
)


# --- rendering and installing -------------------------------------------------------------
def test_presets_are_utf8_escaped_and_guarded(tmp_path):
    agent = AgentDefinition(
        prompt="Réponds en français — merci ✓", extra={"odd: key\nwith newline": 1, "steps": 20}
    )
    # Installed by a process whose locale encoding is ASCII: the locale is
    # read at interpreter start, so setting LC_ALL in this process tested
    # nothing. A write that relied on it fails there.
    env = {
        **os.environ,
        "LC_ALL": "C",
        "LANG": "C",
        "PYTHONUTF8": "0",
        "PYTHONCOERCECLOCALE": "0",
        "PYTHONIOENCODING": "utf-8",
    }
    # The command itself stays ASCII (\u escapes): under the C locale Linux
    # decodes argv as ASCII, so a non-ASCII -c argument never reaches Python.
    code = (
        "import sys; from minimal_sdk import AgentDefinition as A; "
        f"print(A(prompt={agent.prompt!a}, "
        f"extra={agent.extra!a}).install(sys.argv[1]))"
    )
    assert code.isascii()
    run = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert run.returncode == 0, run.stderr
    name = run.stdout.strip()
    assert name == agent.preset_name()
    path = tmp_path / "agents" / f"{name}.md"
    text = path.read_bytes().decode("utf-8")
    assert "merci ✓" in text
    front = text.split("\n---\n", 1)[0].removeprefix("---\n").splitlines()
    keys = [json.JSONDecoder().raw_decode(line)[0] for line in front]  # each key is JSON
    assert "odd: key\nwith newline" in keys and "steps" in keys
    with pytest.raises(ValueError, match="may not set"):
        AgentDefinition(prompt="p", extra={"name": "hijack"}).render("x")

    path.write_text("")  # damaged (e.g. a crash mid-write elsewhere)
    assert agent.install(tmp_path) == name
    assert path.read_bytes().decode("utf-8") == text


# --- the plugins: map (minimal main: one entry per plugin) -------------------------------


def test_tools_are_offered_through_the_plugin_that_registers_them():
    agent = AgentDefinition(prompt="p", tools=["read", "glob", {"write": "deny"}, "wait_task"])
    assert agent.plugin_entries() == {
        "tools-fs": {"enabled_tools": ["read", "write"], "permissions": {"write": "deny"}},
        "tools-search": {"enabled_tools": ["glob"]},
        "tasks": {"enabled_tools": ["wait_task"]},
    }


def test_a_tool_no_bundled_plugin_registers_names_the_plugins_form():
    with pytest.raises(ValueError, match="enabled_tools"):
        AgentDefinition(prompt="p", tools=["frobnicate"]).plugin_entries()


def test_a_whole_plugin_wins_over_single_tools_and_slices_merge():
    agent = AgentDefinition(
        prompt="p", tools=["read"], plugins=["tools-fs", {"tools-bash": {"default": "ask"}}]
    )
    assert agent.plugin_entries() == {
        "tools-fs": {},
        "tools-bash": {"permissions": {"default": "ask"}},
    }


def test_the_plugins_map_is_taken_as_written_and_checked():
    entries = {
        "tools-python": {"enabled_tools": [], "options": {"packages": ["numpy"]}},
        "tool-ask": None,
    }
    assert AgentDefinition(prompt="p", plugins=entries).plugin_entries() == {
        "tools-python": {"enabled_tools": [], "options": {"packages": ["numpy"]}},
        "tool-ask": {},
    }
    with pytest.raises(ValueError, match="unknown field"):
        AgentDefinition(prompt="p", plugins={"tools-fs": {"tools": ["read"]}}).plugin_entries()
    with pytest.raises(ValueError, match="'\\*'"):
        AgentDefinition(prompt="p", plugins={"tools-fs": {"enabled_tools": ["*"]}}).plugin_entries()


def test_sources_subagents_and_nodes_are_plugin_entries():
    agent = AgentDefinition(
        prompt="p",
        toolsets=["calc"],
        mcp_servers=["github"],
        subagents=["explore"],
        input_schema={"type": "object"},
    )
    assert agent.plugin_entries() == {
        "sdk-tools": {"options": {"toolsets": ["calc"]}},
        "mcp": {"options": {"servers": ["github"]}},
        "subagents": {"permissions": ["explore"]},
        # An input contract alone offers neither submit_result nor report_failure.
        "node": {"enabled_tools": [], "options": {"input_schema": {"type": "object"}}},
    }
    # An output contract: the node's tools are implied, and the turn must end in one.
    node = AgentDefinition(prompt="p", output_schema={"type": "object"})
    assert node.plugin_entries() == {"node": {"options": {"output_schema": {"type": "object"}}}}
    assert '"tool_choice": "final"' in node.render("n")


def test_tool_config_from_1_2_becomes_options():
    agent = AgentDefinition(
        prompt="p",
        tools=["spawn_subagent"],
        extra={
            "tool_config": {
                "subagents": {"allowed": ["explore"]},
                "tools-python": {"packages": ["rich"]},
            }
        },
    )
    assert agent.plugin_entries() == {
        "subagents": {"enabled_tools": ["spawn_subagent"], "permissions": ["explore"]},
        # An entry made for the settings alone offers none of the plugin's tools.
        "tools-python": {"enabled_tools": [], "options": {"packages": ["rich"]}},
    }
    assert '"tool_config"' not in agent.render("n")


def test_spawn_targets_are_the_subagents_permission_list():
    entries = AgentDefinition(prompt="p", subagents=["explore", "explore", "*"]).plugin_entries()
    assert entries["subagents"] == {"permissions": ["explore", "*"]}
    # [] spawns nothing: the server then withholds the tool.
    assert AgentDefinition(prompt="p", subagents=[]).plugin_entries()["subagents"] == {
        "permissions": []
    }
    with pytest.raises(ValueError, match="preset names"):
        AgentDefinition(prompt="p", subagents="explore").plugin_entries()  # type: ignore[arg-type]


@pytest.mark.parametrize("key", ["plugins", "tools", "tool_sources", "name", "hidden"])
def test_extra_may_not_write_what_the_sdk_builds(key):
    with pytest.raises(ValueError, match="may not set"):
        AgentDefinition(prompt="p", extra={key: []}).render("n")
