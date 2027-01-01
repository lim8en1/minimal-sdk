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
    agent = AgentDefinition(prompt="Réponds en français — merci ✓",
                            extra={"odd: key\nwith newline": 1, "steps": 20})
    # Installed by a process whose locale encoding is ASCII: the locale is
    # read at interpreter start, so setting LC_ALL in this process tested
    # nothing. A write that relied on it fails there.
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0",
           "PYTHONCOERCECLOCALE": "0", "PYTHONIOENCODING": "utf-8"}
    code = ("import sys; from minimal_sdk import AgentDefinition as A; "
            "print(A(prompt='Réponds en français — merci ✓', "
            "extra={'odd: key\\nwith newline': 1, 'steps': 20}).install(sys.argv[1]))")
    run = subprocess.run([sys.executable, "-c", code, str(tmp_path)], env=env,
                         capture_output=True, text=True, encoding="utf-8")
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
