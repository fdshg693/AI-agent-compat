"""``agent-hook-kit``: start a hook project, build it, try a hook, show and check its registration."""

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

from .registration import KILO_PLUGINS, REGISTRATION, UNQUOTABLE, check_registrations, document

if typing.TYPE_CHECKING:
    from .build.builder import Build
    from .build.project import Project
    from .hook import Hook

TEMPLATES = Path(__file__).resolve().parent / "templates"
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


def _repository(project: Project) -> Path:
    """The top of the git repository, where agents look for their files."""
    try:
        done = subprocess.run(
            ["git", "-C", str(project.root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError as exc:
        raise _UsageError(f"cannot run git: {exc}") from exc
    if done.returncode != 0:
        raise _UsageError(f"{project.root} is not in a git repository")
    return Path(done.stdout.rstrip("\n")).resolve()


def _generated(project: Project, repository: Path) -> str:
    """The generated folder, from the top of the repository."""
    folder = project.generated_root.resolve()
    if not folder.is_relative_to(repository):
        raise _UsageError(f"{folder} is not in the repository {repository}")
    return folder.relative_to(repository).as_posix()


def _in_place(project: Project, args: argparse.Namespace, record: dict[str, Any]) -> str:
    """The built file itself, from the top of the repository."""
    if args.agent == "kilo":
        raise _UsageError(f"Kilo only loads plugins from {KILO_PLUGINS}/; leave out --in-place")
    if record["seedFiles"]:
        raise _UsageError(
            f"{args.hook} has seed_files, which must be copied next to it; leave out --in-place"
        )
    path = f"{_generated(project, _repository(project))}/{record['files'][0]['path']}"
    if UNQUOTABLE & set(path):
        raise _UsageError(f"a command cannot name this path in every shell: {path}")
    return path


def _snippet(args: argparse.Namespace) -> int:
    from .build import build_one

    project = _load(args)
    result = build_one(project, args.hook, args.agent)
    _warn(result.warnings)
    record = result.records[args.hook, args.agent]
    copied = ", ".join(item["path"] for item in (*record["files"], *record["seedFiles"]))
    if args.in_place:
        path = _in_place(project, args, record)
        first = f"Run agent-hook-kit build, commit {path}"
    elif args.agent == "kilo":
        print(f"Copy {copied} to {KILO_PLUGINS}/. Kilo needs no registration.", file=sys.stderr)
        return 0
    else:
        directory = REGISTRATION[args.agent][0]
        path = f"{directory}/{record['main']}"
        first = f"Copy {copied} to {directory}/"
    registered = document(
        args.agent, args.hook, path, record["registrations"], record["onError"], record["runner"]
    )
    print(json.dumps(registered, ensure_ascii=False, indent=2))
    print(f"{first} and merge this into {REGISTRATION[args.agent][1]}.", file=sys.stderr)
    return 0


# --- check-registrations ---


def _check_registrations(args: argparse.Namespace) -> int:
    from .build import build

    project = _load(args)
    repository = _repository(project)
    result = build(project)
    _warn(result.warnings)
    unknown = sorted(set(args.require) - {hook_id for hook_id, _ in result.records})
    if unknown:
        raise _UsageError(f"--require: no such hook: {', '.join(unknown)}")
    report = check_registrations(
        repository,
        _generated(project, repository),
        result,
        required=args.require,
        project_option="" if args.project == Path() else f' --project "{args.project}"',
    )
    for agent, hook_ids in report.registered.items():
        print(f"{agent}: {', '.join(hook_ids)}")
    if not report.registered:
        print("no hook of this project is registered in this repository")
    by_fix: dict[str, list[str]] = {}
    for problem in report.problems:
        by_fix.setdefault(problem.fix, []).append(problem.message)
    for fix, messages in by_fix.items():
        for message in messages:
            print(f"error: {message}", file=sys.stderr)
        print(f"  fix: {fix}", file=sys.stderr)
    return 1 if report.problems else 0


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
    snippet.add_argument(
        "--in-place",
        action="store_true",
        help="register the file in the generated folder instead of a copy of it",
    )
    snippet.set_defaults(run=_snippet)

    registrations = commands.add_parser(
        "check-registrations",
        parents=[project],
        help="fail if a registration in this repository does not match the build",
    )
    registrations.add_argument(
        "--require",
        action="append",
        default=[],
        metavar="HOOK",
        help="also fail if this hook is not registered for any agent (repeatable)",
    )
    registrations.set_defaults(run=_check_registrations)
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
