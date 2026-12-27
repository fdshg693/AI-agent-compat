"""Where each agent registers its hooks, and the command that starts a built hook there.

``skill-tools`` writes the same registrations; the two cannot import each other, so their tests
hold the same expected values.
"""

from __future__ import annotations

import sys
from typing import Any

# agent -> (folder of its hooks, file the registration goes into)
REGISTRATION = {
    "claude": (".claude/hooks", ".claude/settings.json"),
    "codex": (".codex/hooks", ".codex/hooks.json"),
    "cursor": (".cursor/hooks", ".cursor/hooks.json"),
    "antigravity": (".agents/hooks", ".agents/hooks.json"),
    "copilot": (".github/hooks/agent-tooling", ".github/hooks/agent-tooling.json"),
}
KILO_PLUGINS = ".kilo/plugin"
# Exit code of a command that cannot start its hook, when the hook must not block
# (``on_error="pass"``). Python exits with 2 when the file is missing, and these agents read
# that as a denial; Copilot denies on any non-zero code. The others get 1, which they show as a
# failure. Antigravity never denies on an exit code. ``skill-tools`` builds the same commands;
# the two cannot import each other, so their tests hold the same expected values.
START_FAILURE_EXIT = {"claude": 1, "codex": 1, "cursor": 1, "copilot": 0}
GIT_ROOT = "$(git rev-parse --show-toplevel)"


def start_guard(exit_code: int) -> str:
    """Python code for ``-c`` that starts a hook file, or ends with ``exit_code`` without one.

    It has no double quote, ``$`` or ``%``, so it can stand in double quotes in any shell.
    ``sys.path[0]`` is the working folder with ``-c``; a ``json.py`` there must not be imported.
    """
    missing = "'hook file not found: '+p"
    stop = f"sys.exit({missing})" if exit_code else f"sys.exit(print({missing},file=sys.stderr))"
    return (
        "import os,sys;p=sys.argv[1];del sys.argv[0];sys.path[0]=os.path.dirname(p);"
        f"os.path.isfile(p) or {stop};"
        "import runpy;runpy.run_path(p,run_name='__main__')"
    )


def command(agent: str, path: str, on_error: str) -> dict[str, Any]:
    """The command part of a registration, the same as ``skill-tools`` writes."""
    windows = sys.platform == "win32"
    python = "python" if windows else "python3"
    failure = START_FAILURE_EXIT.get(agent) if on_error == "pass" else None
    if agent == "claude":
        placed = f"${{CLAUDE_PROJECT_DIR}}/{path}"
        return {
            "type": "command",
            "command": python,
            "args": [placed] if failure is None else ["-c", start_guard(failure), placed],
            # Copilot runs this file's hooks too, but drops ``args``: a bare ``python3`` would
            # fail and deny the tool. It prefers these keys; Claude Code ignores them.
            "bash": "exit 0",
            "powershell": "exit 0",
        }
    if agent != "codex":
        # These run hooks from the top of the repository.
        command = f"{python} {path}"
        if failure is not None:
            # Windows PowerShell 5.1 has no ``||``.
            command = (
                f'{python} -c "{start_guard(failure)}" {path}'
                if windows
                else f"{command} || exit {failure}"
            )
        entry = {"command": command}
        if agent != "cursor":
            entry = {"type": "command", **entry}
        return {**entry, "cwd": "."} if agent == "copilot" else entry
    # Codex runs hooks in the session's folder, so start from the top of the repository.
    # Its Windows command needs no guard: ``powershell -Command`` turns 2 into 1.
    join = f"python (Join-Path (git rev-parse --show-toplevel) '{path}')"
    command = f'python3 "{GIT_ROOT}/{path}"'
    return {
        "type": "command",
        "command": command if failure is None else f"{command} || exit {failure}",
        "commandWindows": f'powershell -NoProfile -Command "{join}"',
    }


def document(
    agent: str, hook_id: str, path: str, registrations: list[dict[str, Any]], on_error: str
) -> Any:
    """The registration in the layout of the agent's own file."""
    events: dict[str, list[dict[str, Any]]] = {}
    for registration in registrations:
        options = {k: v for k, v in registration.items() if k not in ("event", "matcher")}
        matcher = {k: v for k, v in registration.items() if k == "matcher"}
        started = command(agent, path, on_error)
        entry = {**started, **options}
        if agent in ("cursor", "copilot"):
            entry = {**started, **matcher, **options}
        elif matcher or agent != "antigravity":
            entry = {**matcher, "hooks": [entry]}
        events.setdefault(registration["event"], []).append(entry)
    if agent == "antigravity":
        return {hook_id.replace("_", "-"): events}
    return {"version": 1, "hooks": events} if agent in ("cursor", "copilot") else {"hooks": events}
