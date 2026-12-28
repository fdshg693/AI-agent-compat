"""Where each agent registers its hooks, the command that starts a built hook there, and a check
of what is registered.

``skill-tools`` writes the same registrations; the two cannot import each other, so their tests
hold the same expected values.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .build.builder import Build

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


# --- check-registrations ---

# Parts of an entry that say how to start the hook; the rest are values such as ``timeout``.
_COMMAND_KEYS = frozenset(
    {"type", "command", "args", "commandWindows", "bash", "powershell", "cwd", "shell"}
)
# Ways to write the top of the repository in a command.
_ROOT = r"""\$\{?(?:env:)?\w*PROJECT_DIR\}?|%\w*PROJECT_DIR%|\$\(git rev-parse --show-toplevel\)"""
_UV = re.compile(r"""(?:^|[\s"'/])uv(?:\.exe)?["']?\s+run\b""")
_OR_EXIT = re.compile(r"\|\|\s*(?:exit\s+(\d+)|true|:)\s*$")


@dataclass(frozen=True)
class Problem:
    message: str
    # A command, or what to do by hand.
    fix: str


@dataclass(frozen=True)
class _Entry:
    """One registered command."""

    file: str
    event: str
    matcher: str | None
    values: dict[str, Any]

    @property
    def where(self) -> str:
        return f"{self.file}: {self.event}"

    @property
    def options(self) -> dict[str, Any]:
        return {k: v for k, v in self.values.items() if k not in _COMMAND_KEYS | {"matcher"}}

    @property
    def command(self) -> str:
        args = self.values.get("args")
        words = [self.values.get("command"), *(args if isinstance(args, list) else [])]
        return " ".join(word for word in words if isinstance(word, str))

    @property
    def commands(self) -> list[str]:
        """Every form of the command: some agents have one for each system."""
        others = (self.values.get(key) for key in ("commandWindows", "bash", "powershell"))
        return [self.command, *(text for text in others if isinstance(text, str))]


@dataclass(frozen=True)
class _Use:
    """A registration of a hook that the build makes."""

    entry: _Entry
    in_place: bool


@dataclass
class Report:
    problems: list[Problem] = field(default_factory=list)
    # agent -> ids of the hooks that are registered there
    registered: dict[str, list[str]] = field(default_factory=dict)


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _entries(agent: str, file: str, data: dict[str, Any]) -> Iterator[_Entry]:
    """Every command in one settings file; the reverse of ``document``."""
    containers = list(data.values()) if agent == "antigravity" else [data.get("hooks")]
    for container in containers:
        if not isinstance(container, dict):
            continue
        for event, items in container.items():
            for item in _dicts(items):
                matcher = item.get("matcher")
                inner = _dicts(item["hooks"]) if "hooks" in item else [item]
                for values in inner:
                    yield _Entry(file, event, matcher, values)


def _settings_files(repository: Path, agent: str) -> list[str]:
    file = REGISTRATION[agent][1]
    if agent == "claude":
        return [file, ".claude/settings.local.json"]
    if agent == "copilot":
        # Copilot reads every file here.
        folder = Path(file).parent
        found = (repository / folder).glob("*.json")
        return sorted((folder / path.name).as_posix() for path in found)
    return [file]


def _same(path: Path, data: bytes) -> bool:
    # Text files may be checked out with CRLF on Windows.
    return path.read_bytes().replace(b"\r\n", b"\n") == data.replace(b"\r\n", b"\n")


def _lets_tools_run(agent: str, text: str) -> bool:
    """Whether the command ends without a denial when the hook file is missing."""
    code = START_FAILURE_EXIT[agent]
    if any(start_guard(runner, code) in text for runner in ("python", "uv-script")):
        return True
    match = _OR_EXIT.search(text)
    if match is None:
        return False
    ending = int(match.group(1) or 0)
    return ending == 0 if agent == "copilot" else ending != 2


def _described(matcher: str | None, options: dict[str, Any]) -> str:
    values = {} if matcher is None else {"matcher": matcher}
    return json.dumps({**values, **options}, ensure_ascii=False)


class _Checker:
    def __init__(self, repository: Path, generated: str, build: Build, project_option: str) -> None:
        self.repository = repository
        self.generated = generated
        self.build = build
        self.project_option = project_option
        self.report = Report()
        # Path in the generated folder -> its hook and agent
        self.built = {r["files"][0]["path"]: key for key, r in build.records.items()}

    def problem(self, message: str, fix: str) -> None:
        problem = Problem(message, fix)
        if problem not in self.report.problems:
            self.report.problems.append(problem)

    def snippet(self, hook_id: str, agent: str, in_place: bool = False) -> str:
        option = " --in-place" if in_place else ""
        return f"agent-hook-kit snippet {hook_id} --agent {agent}{option}{self.project_option}"

    def _named(self, text: str, folder: str) -> str | None:
        """The first file in ``folder`` that a command names, relative to it."""
        roots = f"{_ROOT}|{re.escape(self.repository.as_posix())}"
        text = re.sub(f"[\"']?(?:{roots})[\"']?/+", " ", text.replace("\\", "/"))
        pattern = rf"""(?:^|[\s"'=(])(?:\./)?{re.escape(folder)}/([^\s"'`;|&<>()]+)"""
        match = re.search(pattern, text)
        # A path the shell still has to expand is unknown.
        return None if match is None or set("$*?{%") & set(match.group(1)) else match.group(1)

    def _built_use(self, agent: str, entry: _Entry, path: str) -> tuple[str, str] | None:
        """The hook of a file in the generated folder, when its registration can work."""
        full = f"{self.generated}/{path}"
        if path not in self.build.files:
            self.problem(
                f"{entry.where}: the build does not make {full}",
                f"remove this registration from {entry.file}",
            )
            return None
        key = self.built.get(path)
        if key is None:
            return None
        hook_id, built_for = key
        if built_for != agent:
            known = (hook_id, agent) in self.build.records
            self.problem(
                f"{entry.where}: {full} is built for {built_for}, not for {agent}",
                self.snippet(hook_id, agent, True)
                if known
                else f"remove this registration from {entry.file}",
            )
            return None
        if self.build.records[key]["seedFiles"]:
            self.problem(
                f"{entry.where}: {full} needs its seed_files next to it and cannot run in place",
                self.snippet(hook_id, agent),
            )
        return key

    def _copied_use(self, agent: str, entry: _Entry, path: str) -> tuple[str, str] | None:
        """The hook of a file in the agent's own hook folder."""
        for key, record in self.build.records.items():
            if key[1] == agent and record["main"] == path:
                return key
        full = f"{REGISTRATION[agent][0]}/{path}"
        if not (self.repository / full).exists():
            self.problem(
                f"{entry.where}: {full} does not exist",
                f"restore the file, or remove this registration from {entry.file}",
            )
        return None

    def _uses(self, agent: str, entry: _Entry) -> dict[tuple[str, str], _Use]:
        uses = {}
        for text in entry.commands:
            path = self._named(text, self.generated)
            if path is not None:
                key, in_place = self._built_use(agent, entry, path), True
            else:
                path = self._named(text, REGISTRATION[agent][0])
                if path is None:
                    continue
                key, in_place = self._copied_use(agent, entry, path), False
            if key is not None:
                uses[key] = _Use(entry, in_place)
        return uses

    def _read(self, agent: str, file: str) -> list[_Entry]:
        path = self.repository / file
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            self.problem(f"{file}: cannot be read as JSON: {exc}", f"repair {file}")
            return []
        return list(_entries(agent, file, data)) if isinstance(data, dict) else []

    def _files(self, key: tuple[str, str], folder: str) -> None:
        """Compare the copies of a hook in ``folder`` with the build."""
        record = self.build.records[key]
        for item in record["files"]:
            path = self.repository / folder / item["installPath"]
            shown = f"{folder}/{item['installPath']}"
            if not path.is_file():
                self.problem(f"{shown} does not exist", self.snippet(*key))
            elif not _same(path, self.build.files[item["path"]]):
                self.problem(f"{shown} is not what the build makes now", self.snippet(*key))
        for item in record["seedFiles"]:
            # Its content belongs to the user.
            if not (self.repository / folder / item["installPath"]).is_file():
                self.problem(f"{folder}/{item['installPath']} does not exist", self.snippet(*key))

    def _in_place_file(self, key: tuple[str, str]) -> None:
        name = self.build.records[key]["files"][0]["path"]
        path = self.repository / self.generated / name
        if not path.is_file() or not _same(path, self.build.files[name]):
            what = "is not what the build makes now" if path.is_file() else "does not exist"
            self.problem(
                f"{self.generated}/{name} {what}", f"agent-hook-kit build{self.project_option}"
            )

    def _start(self, key: tuple[str, str], use: _Use) -> None:
        """How the registered command starts the hook."""
        hook_id, agent = key
        record = self.build.records[key]
        where = f"{use.entry.where}: {hook_id}"
        fix = self.snippet(hook_id, agent, use.in_place)
        text = use.entry.command
        with_uv = _UV.search(text) is not None
        if with_uv != (record["runner"] != "python"):
            wanted = "python3" if with_uv else f"uv (runner {record['runner']})"
            self.problem(f"{where} must be started with {wanted}", fix)
        if agent in START_FAILURE_EXIT:
            passes = _lets_tools_run(agent, text)
            if not passes and record["onError"] == "pass":
                self.problem(f"{where} can block the agent when its file is missing", fix)
            elif passes and record["onError"] == "deny":
                self.problem(f"{where} lets tools run when its file is missing", fix)
        if agent == "claude" and not {"bash", "powershell"} <= set(use.entry.values):
            self.problem(
                f'{where} has no "bash" and "powershell"; Copilot CLI runs it too and fails', fix
            )

    def _registrations(self, key: tuple[str, str], uses: list[_Use]) -> None:
        """Compare events, matchers and values with what the build registers."""
        hook_id, agent = key
        fix = self.snippet(hook_id, agent, all(use.in_place for use in uses))
        wanted = [
            (
                item["event"],
                item.get("matcher"),
                {k: v for k, v in item.items() if k not in ("event", "matcher")},
            )
            for item in self.build.records[key]["registrations"]
        ]
        left = [use.entry for use in uses]
        missing = []
        for event, matcher, options in wanted:
            for entry in left:
                if (entry.event, entry.matcher, entry.options) == (event, matcher, options):
                    left.remove(entry)
                    break
            else:
                missing.append((event, matcher, options))
        for event, matcher, options in missing:
            near = [entry for entry in left if entry.event == event]
            near.sort(key=lambda entry: entry.matcher != matcher)
            if near:
                left.remove(near[0])
                self.problem(
                    f"{near[0].where}: {hook_id} has "
                    f"{_described(near[0].matcher, near[0].options)}, "
                    f"the build has {_described(matcher, options)}",
                    fix,
                )
            else:
                self.problem(
                    f"{REGISTRATION[agent][1]}: {hook_id} is not registered for {event} "
                    f"{_described(matcher, options)}",
                    fix,
                )
        for entry in left:
            again = (entry.event, entry.matcher, entry.options) in wanted
            what = (
                "is registered more than once" if again else "is not registered here by the build"
            )
            self.problem(
                f"{entry.where}: {hook_id} {what} {_described(entry.matcher, entry.options)}",
                f"remove this registration from {entry.file}",
            )

    def agent(self, agent: str) -> None:
        found: dict[tuple[str, str], list[_Use]] = {}
        for file in _settings_files(self.repository, agent):
            for entry in self._read(agent, file):
                for key, use in self._uses(agent, entry).items():
                    found.setdefault(key, []).append(use)
        for key, uses in sorted(found.items()):
            if any(use.in_place for use in uses):
                self._in_place_file(key)
            if not all(use.in_place for use in uses):
                self._files(key, REGISTRATION[agent][0])
            for use in uses:
                self._start(key, use)
            self._registrations(key, uses)
        if found:
            self.report.registered[agent] = [hook_id for hook_id, _ in sorted(found)]

    def kilo(self) -> None:
        """Kilo has no registration: a plugin that is there runs."""
        folder = self.repository / KILO_PLUGINS
        placed = [
            key
            for key, record in sorted(self.build.records.items())
            if key[1] == "kilo"
            and any((folder / item["installPath"]).is_file() for item in record["files"])
        ]
        for key in placed:
            self._files(key, KILO_PLUGINS)
        if placed:
            self.report.registered["kilo"] = [hook_id for hook_id, _ in placed]

    def require(self, hook_ids: Sequence[str]) -> None:
        registered = set().union(*self.report.registered.values())
        for hook_id in hook_ids:
            if hook_id not in registered:
                agents = [agent for known, agent in self.build.records if known == hook_id]
                self.problem(
                    f"{hook_id} is not registered for any agent", self.snippet(hook_id, agents[0])
                )


def check_registrations(
    repository: Path,
    generated: str,
    build: Build,
    *,
    required: Sequence[str] = (),
    project_option: str = "",
) -> Report:
    """Compare the settings files of ``repository`` with ``build``.

    Only commands that name a file in an agent's hook folder or in ``generated`` (the generated
    folder, from the top of the repository) are looked at. A file there that the build does not
    know is the user's own hook, and only has to exist. ``project_option`` goes into the commands
    of the fixes.
    """
    checker = _Checker(repository, generated, build, project_option)
    for agent in REGISTRATION:
        checker.agent(agent)
    checker.kilo()
    checker.require(required)
    return checker.report
