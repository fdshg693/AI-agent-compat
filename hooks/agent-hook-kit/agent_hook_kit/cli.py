"""``agent-hook-kit``: start a hook project, build it, try a hook, show its registration."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import subprocess
import sys
import tempfile
import typing
from pathlib import Path
from typing import Any

if typing.TYPE_CHECKING:
    from .build.builder import Build
    from .build.project import Project
    from .hook import Hook

TEMPLATES = Path(__file__).resolve().parent / "templates"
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
RUN_TIMEOUT = 60


class _UsageError(Exception):
    pass


def _load(args: argparse.Namespace) -> Project:
    from .build import find_config, load_project

    return load_project(find_config(args.project))


def _warn(messages: list[str]) -> None:
    for message in messages:
        print(f"warning: {message}", file=sys.stderr)


# --- init ---


def _init(args: argparse.Namespace) -> int:
    root = args.directory.resolve()
    package = args.package
    if not package.isidentifier() or package == "agent_hook_kit":
        raise _UsageError(f"--package must be a Python package name of your own: {package!r}")
    files = {}
    for template in sorted(TEMPLATES.rglob("*.txt")):
        relative = template.relative_to(TEMPLATES).as_posix().removesuffix(".txt")
        text = template.read_text(encoding="utf-8")
        files[root / relative.replace("PACKAGE", package)] = text.replace("PACKAGE", package)
    existing = [path for path in files if path.exists()]
    if existing:
        raise _UsageError("already exists, nothing was written: " + ", ".join(map(str, existing)))
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path.relative_to(root).as_posix())
    print(
        "\nNext:\n"
        "  agent-hook-kit build\n"
        "  agent-hook-kit run protect_generated --agent claude "
        f"--write {package}/generated/catalog.json\n"
        "  python -m pytest tests"
    )
    return 0


# --- build ---


def _build(args: argparse.Namespace) -> int:
    from .build import build, check, write

    project = _load(args)
    result = build(project)
    _warn(result.warnings)
    if not args.check:
        write(project, result.files)
        return 0
    problems = check(project, result.files)
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    if problems:
        print(f"{project.generated_root} is out of date; run the build", file=sys.stderr)
    return 1 if problems else 0


# --- run ---


def _install(build: Build, key: tuple[str, str], directory: Path) -> Path:
    """Place one built hook the way an installer does; return its main file."""
    record = build.records[key]
    for item in (*record["files"], *record["seedFiles"]):
        path = directory / item["installPath"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(build.files[item["path"]])
    return Path(directory, record["main"])


def _hook(project: Project, hook_id: str) -> Hook:
    """The hook itself, or an empty one when there is no such hook (the build reports it)."""
    from .build.hook_specs import load_hook_specs
    from .build.kit_hooks import load_hook
    from .hook import Hook

    spec = load_hook_specs(project).get(hook_id)
    return Hook(hook_id) if spec is None else load_hook(project, spec)


def _payloads(args: argparse.Namespace, hook: Hook) -> list[str]:
    """What the agent sends, in order. More than one when it delivers context in a later step."""
    from .build.kit_hooks import load_agent
    from .testing import HookTester

    if args.payload is not None:
        if args.payload == "-":
            return [sys.stdin.read()]
        return [Path(args.payload).read_text(encoding="utf-8")]
    tester = HookTester(hook, load_agent(args.agent), cwd=args.cwd.resolve())
    samples = tester.samples
    if args.prompt is not None:
        payload = samples.prompt(args.prompt)
    elif args.session_start:
        payload = samples.session_start("startup")
    elif args.stop:
        payload = samples.stop(False)
    elif args.subagent_start is not None:
        payload = samples.subagent_start(args.subagent_start, tester.session_id)
    elif args.subagent_stop is not None:
        payload = samples.subagent_stop(args.subagent_stop, tester.session_id, False)
    elif args.compacted:
        payload = samples.compacted()
    else:
        if args.write is not None:
            call = samples.write(args.write, "sample\n")
        elif args.read is not None:
            call = samples.read(args.read)
        else:
            call = samples.shell(args.shell)
        if not args.after:
            return [json.dumps(step.payload) for step in tester.before_steps(call)]
        payload = samples.after(call, "sample result", False)
    return [json.dumps(tester.full(payload))]


def _run_once(args: argparse.Namespace, script: Path, payload: str) -> tuple[int, str]:
    """Run the hook on one payload and print what happened; return its exit code and stdout."""
    try:
        done = subprocess.run(
            [args.python, str(script)],
            input=payload.encode("utf-8"),
            capture_output=True,
            cwd=args.cwd,
            timeout=RUN_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise _UsageError(f"cannot run the hook: {exc}") from exc
    output = done.stdout.decode("utf-8", errors="replace")
    try:
        shown = json.dumps(json.loads(output), ensure_ascii=False, indent=2)
    except ValueError:
        shown = output
    print(f"payload: {payload.strip()}")
    print(f"exit code: {done.returncode}")
    empty = "(empty: no opinion)" if done.returncode == 0 else "(empty: the hook crashed)"
    print(f"stdout: {shown.strip() or empty}")
    print(f"stderr: {done.stderr.decode('utf-8', errors='replace').strip() or '(empty)'}")
    return done.returncode, output


def _denied(agent: str, output: str) -> bool:
    from .build.kit_hooks import load_agent
    from .testing.samples import samples_for

    try:
        data = json.loads(output)
    except ValueError:
        return False
    return samples_for(load_agent(agent)).interpret(data, False).deny_reason is not None


def _run(args: argparse.Namespace) -> int:
    from .build import build_one

    if args.after and args.write is None and args.read is None and args.shell is None:
        raise _UsageError("--after needs --write, --read or --shell")
    project = _load(args)
    result = build_one(project, args.hook, args.agent)
    try:
        payloads = _payloads(args, _hook(project, args.hook))
    except (OSError, ValueError) as exc:
        raise _UsageError(str(exc)) from exc
    _warn(result.warnings)
    with tempfile.TemporaryDirectory(prefix="agent-hook-kit-") as directory:
        # For Kilo this is the Python side only; Kilo itself has to load the plugin.
        script = _install(result, (args.hook, args.agent), Path(directory)).with_suffix(".py")
        for number, payload in enumerate(payloads):
            if number:
                print()
            code, output = _run_once(args, script, payload)
            if code != 0:
                return 1
            if number + 1 < len(payloads) and _denied(args.agent, output):
                break
    return 0


# --- snippet ---


def _start_guard(exit_code: int) -> str:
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


def _command(agent: str, path: str, on_error: str) -> dict[str, Any]:
    """The command part of a registration, the same as ``skill-tools`` writes."""
    windows = sys.platform == "win32"
    python = "python" if windows else "python3"
    failure = START_FAILURE_EXIT.get(agent) if on_error == "pass" else None
    if agent == "claude":
        placed = f"${{CLAUDE_PROJECT_DIR}}/{path}"
        return {
            "type": "command",
            "command": python,
            "args": [placed] if failure is None else ["-c", _start_guard(failure), placed],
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
                f'{python} -c "{_start_guard(failure)}" {path}'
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


def _document(
    agent: str, hook_id: str, path: str, registrations: list[dict[str, Any]], on_error: str
) -> Any:
    """The registration in the layout of the agent's own file."""
    events: dict[str, list[dict[str, Any]]] = {}
    for registration in registrations:
        options = {k: v for k, v in registration.items() if k not in ("event", "matcher")}
        matcher = {k: v for k, v in registration.items() if k == "matcher"}
        command = _command(agent, path, on_error)
        entry = {**command, **options}
        if agent in ("cursor", "copilot"):
            entry = {**command, **matcher, **options}
        elif matcher or agent != "antigravity":
            entry = {**matcher, "hooks": [entry]}
        events.setdefault(registration["event"], []).append(entry)
    if agent == "antigravity":
        return {hook_id.replace("_", "-"): events}
    return {"version": 1, "hooks": events} if agent in ("cursor", "copilot") else {"hooks": events}


def _snippet(args: argparse.Namespace) -> int:
    from .build import build_one

    result = build_one(_load(args), args.hook, args.agent)
    _warn(result.warnings)
    record = result.records[args.hook, args.agent]
    copied = ", ".join(item["path"] for item in (*record["files"], *record["seedFiles"]))
    if args.agent == "kilo":
        print(f"Copy {copied} to {KILO_PLUGINS}/. Kilo needs no registration.", file=sys.stderr)
        return 0
    if record["runner"] != "python":
        raise _UsageError(f"snippet only covers runner python, not {record['runner']}")
    directory, settings = REGISTRATION[args.agent]
    path = f"{directory}/{record['main']}"
    document = _document(args.agent, args.hook, path, record["registrations"], record["onError"])
    print(json.dumps(document, ensure_ascii=False, indent=2))
    print(f"Copy {copied} to {directory}/ and merge this into {settings}.", file=sys.stderr)
    return 0


# --- arguments ---


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-hook-kit", description=__doc__)
    version = importlib.metadata.version("agent-hook-kit")
    parser.add_argument("--version", action="version", version=f"agent-hook-kit {version}")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="write a starter project; never overwrites a file")
    init.add_argument("directory", nargs="?", type=Path, default=Path())
    init.add_argument("--package", default="agent_hooks", help="default: agent_hooks")
    init.set_defaults(run=_init)

    project = argparse.ArgumentParser(add_help=False)
    project.add_argument(
        "--project",
        type=Path,
        default=Path(),
        metavar="DIR",
        help="where to look for agent-hook-kit.toml, then upward (default: this folder)",
    )
    one = argparse.ArgumentParser(add_help=False, parents=[project])
    one.add_argument("hook", help="hook id")
    one.add_argument("--agent", required=True)

    build = commands.add_parser("build", parents=[project], help="write the generated folder")
    build.add_argument("--check", action="store_true", help="only fail if it is out of date")
    build.set_defaults(run=_build)

    run = commands.add_parser(
        "run", parents=[one], help="build one hook and run it once on a sample payload"
    )
    event = run.add_mutually_exclusive_group(required=True)
    event.add_argument("--write", metavar="PATH", help="before writing a file")
    event.add_argument("--read", metavar="PATH", help="before reading a file")
    event.add_argument("--shell", metavar="COMMAND", help="before a shell command")
    event.add_argument("--prompt", metavar="TEXT")
    event.add_argument("--session-start", action="store_true")
    event.add_argument("--stop", action="store_true")
    event.add_argument("--subagent-start", metavar="TYPE", help="a subagent of this type starts")
    event.add_argument("--subagent-stop", metavar="TYPE", help="a subagent of this type ends")
    event.add_argument("--compacted", action="store_true", help="after a compaction")
    event.add_argument("--payload", metavar="FILE", help="your own JSON ('-': stdin)")
    run.add_argument("--after", action="store_true", help="after the tool instead of before")
    run.add_argument("--cwd", type=Path, default=Path(), help="folder the agent works in")
    run.add_argument("--python", default=sys.executable, help="interpreter to run the hook with")
    run.set_defaults(run=_run)

    snippet = commands.add_parser(
        "snippet", parents=[one], help="print the registration JSON; writes nothing"
    )
    snippet.set_defaults(run=_snippet)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        from .build import BuildError
    except ModuleNotFoundError as exc:
        print(f"error: {exc}; install agent-hook-kit[build]", file=sys.stderr)
        return 1
    try:
        return typing.cast(int, args.run(args))
    except (_UsageError, BuildError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
