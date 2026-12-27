"""Where each agent registers its hooks, and the command that starts a built hook there.

``skill-tools`` writes the same registrations; the two cannot import each other, so their tests
hold the same expected values.
"""

from __future__ import annotations

import re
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
_SHELL_SPECIAL = re.compile(r"[\s&|;<>()*?!#~{}\[\]^,]")
# No quoting keeps these literal in every shell a registration may run in.
UNQUOTABLE = frozenset("\"'`$%\\")


def start_guard(runner: str, exit_code: int) -> str:
    """Python code for ``-c`` that starts a hook file, or ends with ``exit_code`` without one.

    It has no double quote, ``$`` or ``%``, so it can stand in double quotes in any shell.
    ``sys.path[0]`` is the working folder with ``-c``; a ``json.py`` there must not be imported.
    For uv the arguments are its whole command line, which ends with the file.
    """
    missing = "'hook file not found: '+p"
    stop = f"sys.exit({missing})" if exit_code else f"sys.exit(print({missing},file=sys.stderr))"
    if runner == "python":
        return (
            "import os,sys;p=sys.argv[1];del sys.argv[0];sys.path[0]=os.path.dirname(p);"
            f"os.path.isfile(p) or {stop};"
            "import runpy;runpy.run_path(p,run_name='__main__')"
        )
    return (
        f"import os,sys;del sys.path[0];import subprocess;p=sys.argv[-1];os.path.isfile(p) or {stop};"
        f"sys.exit(subprocess.call(sys.argv[1:]) and {exit_code})"
    )


def _starter(runner: str, python: str, root: str) -> list[str]:
    """The words in front of the file. ``root``: the top of the repository, for uv-project."""
    if runner == "uv-script":
        return ["uv", "run", "--script"]
    if runner == "uv-project":
        return ["uv", "run", "--project", root]
    return [python]


def _guarded(runner: str, python: str, code: str, words: list[str]) -> list[str]:
    return [python, "-c", code, *(words[1:] if runner == "python" else words)]


def _claude_command(path: str, runner: str, python: str, failure: int | None) -> dict[str, Any]:
    root = "${CLAUDE_PROJECT_DIR}"
    words = [*_starter(runner, python, root), f"{root}/{path}"]
    if failure is not None:
        words = _guarded(runner, python, start_guard(runner, failure), words)
    return {
        "type": "command",
        "command": words[0],
        "args": words[1:],
        # Copilot runs this file's hooks too, but drops ``args``: a bare ``python3`` would
        # fail and deny the tool. It prefers these keys; Claude Code ignores them.
        "bash": "exit 0",
        "powershell": "exit 0",
    }


def _codex_command(path: str, runner: str, failure: int | None) -> dict[str, Any]:
    # Codex runs hooks in the session's folder, so start from the top of the repository.
    # Its Windows command needs no guard: ``powershell -Command`` turns 2 into 1.
    posix = " ".join([*_starter(runner, "python3", f'"{GIT_ROOT}"'), f'"{GIT_ROOT}/{path}"'])
    windows_root = "(git rev-parse --show-toplevel)"
    file = f"(Join-Path {windows_root} '{path}')"
    windows = " ".join([*_starter(runner, "python", windows_root), file])
    return {
        "type": "command",
        "command": posix if failure is None else f"{posix} || exit {failure}",
        "commandWindows": f'powershell -NoProfile -Command "{windows}"',
    }


def command(agent: str, path: str, on_error: str, runner: str = "python") -> dict[str, Any]:
    """The command part of a registration, the same as ``skill-tools`` writes.

    ``path``: the built file, from the top of the repository.
    """
    windows = sys.platform == "win32"
    python = "python" if windows else "python3"
    failure = START_FAILURE_EXIT.get(agent) if on_error == "pass" else None
    if agent == "claude":
        return _claude_command(path, runner, python, failure)
    if agent == "codex":
        return _codex_command(path, runner, failure)
    # The others run hooks from the top of the repository.
    words = [*_starter(runner, python, "."), f'"{path}"' if _SHELL_SPECIAL.search(path) else path]
    if failure is not None:
        # Windows PowerShell 5.1 has no ``||``.
        words = (
            _guarded(runner, python, f'"{start_guard(runner, failure)}"', words)
            if windows
            else [*words, f"|| exit {failure}"]
        )
    entry = {"command": " ".join(words)}
    if agent != "cursor":
        entry = {"type": "command", **entry}
    return {**entry, "cwd": "."} if agent == "copilot" else entry


def document(
    agent: str,
    hook_id: str,
    path: str,
    registrations: list[dict[str, Any]],
    on_error: str,
    runner: str,
) -> Any:
    """The registration in the layout of the agent's own file."""
    events: dict[str, list[dict[str, Any]]] = {}
    for registration in registrations:
        options = {k: v for k, v in registration.items() if k not in ("event", "matcher")}
        matcher = {k: v for k, v in registration.items() if k == "matcher"}
        started = command(agent, path, on_error, runner)
        entry = {**started, **options}
        if agent in ("cursor", "copilot"):
            entry = {**started, **matcher, **options}
        elif matcher or agent != "antigravity":
            entry = {**matcher, "hooks": [entry]}
        events.setdefault(registration["event"], []).append(entry)
    if agent == "antigravity":
        return {hook_id.replace("_", "-"): events}
    return {"version": 1, "hooks": events} if agent in ("cursor", "copilot") else {"hooks": events}
