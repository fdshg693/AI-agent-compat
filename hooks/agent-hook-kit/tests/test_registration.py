"""The registrations ``snippet`` prints, and ``check-registrations``."""

from __future__ import annotations

import sys

import pytest

from agent_hook_kit.registration import command

# skill-tools registers the same commands and cannot import this package. Its
# tests/test_hook_registrars.py holds the same values: change both.
GUARD = (
    "import os,sys;p=sys.argv[1];del sys.argv[0];sys.path[0]=os.path.dirname(p);"
    "os.path.isfile(p) or sys.exit('hook file not found: '+p);"
    "import runpy;runpy.run_path(p,run_name='__main__')"
)
GUARD_EXIT_0 = (
    "import os,sys;p=sys.argv[1];del sys.argv[0];sys.path[0]=os.path.dirname(p);"
    "os.path.isfile(p) or sys.exit(print('hook file not found: '+p,file=sys.stderr));"
    "import runpy;runpy.run_path(p,run_name='__main__')"
)
NOT_FOR_COPILOT = {"bash": "exit 0", "powershell": "exit 0"}
CODEX_WINDOWS = (
    'powershell -NoProfile -Command "python (Join-Path (git rev-parse --show-toplevel) '
    "'hooks/x.py')\""
)
PASS_ENTRIES = {
    ("claude", "darwin"): {
        "type": "command",
        "command": "python3",
        "args": ["-c", GUARD, "${CLAUDE_PROJECT_DIR}/hooks/x.py"],
        **NOT_FOR_COPILOT,
    },
    ("claude", "win32"): {
        "type": "command",
        "command": "python",
        "args": ["-c", GUARD, "${CLAUDE_PROJECT_DIR}/hooks/x.py"],
        **NOT_FOR_COPILOT,
    },
    ("codex", "darwin"): {
        "type": "command",
        "command": 'python3 "$(git rev-parse --show-toplevel)/hooks/x.py" || exit 1',
        "commandWindows": CODEX_WINDOWS,
    },
    ("codex", "win32"): {
        "type": "command",
        "command": 'python3 "$(git rev-parse --show-toplevel)/hooks/x.py" || exit 1',
        "commandWindows": CODEX_WINDOWS,
    },
    ("cursor", "darwin"): {"command": "python3 hooks/x.py || exit 1"},
    ("cursor", "win32"): {"command": f'python -c "{GUARD}" hooks/x.py'},
    ("antigravity", "darwin"): {"type": "command", "command": "python3 hooks/x.py"},
    ("antigravity", "win32"): {"type": "command", "command": "python hooks/x.py"},
    ("copilot", "darwin"): {
        "type": "command",
        "command": "python3 hooks/x.py || exit 0",
        "cwd": ".",
    },
    ("copilot", "win32"): {
        "type": "command",
        "command": f'python -c "{GUARD_EXIT_0}" hooks/x.py',
        "cwd": ".",
    },
}


@pytest.mark.parametrize(("agent", "platform"), PASS_ENTRIES)
def test_pass_commands(monkeypatch: pytest.MonkeyPatch, agent: str, platform: str) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    assert command(agent, "hooks/x.py", "pass") == PASS_ENTRIES[agent, platform]


@pytest.mark.parametrize("agent", ["claude", "codex", "cursor", "antigravity", "copilot"])
def test_deny_commands_start_the_file_directly(agent: str) -> None:
    entry = command(agent, "hooks/x.py", "deny")
    assert "-c" not in entry.get("args", []) and "exit" not in entry["command"]
    assert (entry.get("bash") == "exit 0") == (agent == "claude")
