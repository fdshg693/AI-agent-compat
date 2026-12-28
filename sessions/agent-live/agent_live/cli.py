"""``agent-live``: list the AI coding agent sessions open on this machine, stop one, or send
one a message.

Exit codes: 0 done (an empty list too), 1 no such session, 2 bad arguments or an
ambiguous id, 3 not done (impossible, declined or not confirmed), 4 tried but failed, 5 a
message was accepted but not seen to arrive.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from collections.abc import Sequence

from agent_live import __version__, control, render
from agent_live.model import STATES, Delivery, Session
from agent_live.providers.base import Provider
from agent_live.providers import TOOL_NAMES, load, registry
from agent_live.query import AmbiguousError, Filters, Selection, Snapshot, collect, find, select
from agent_live.repo import RepoFinder

EXIT_OK = 0
EXIT_NOT_FOUND = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3
EXIT_FAILED = 4
EXIT_UNCONFIRMED = 5

_DEFAULT_INTERVAL_SECONDS = 3.0
# Only meaningful for the list. Given together with a subcommand they are refused, not ignored.
_LIST_OPTIONS = {
    "repo": "--repo",
    "project": "--project",
    "tool": "--tool",
    "state": "--state",
    "all": "--all",
    "subagents": "--subagents",
    "watch": "--watch",
    "interval": "--interval",
    "prune": "--prune",
}


def _names(allowed: Sequence[str], what: str):
    def parse(value: str) -> tuple[str, ...]:
        names = tuple(v.strip() for v in value.split(",") if v.strip())
        bad = [n for n in names if n not in allowed]
        if bad or not names:
            raise argparse.ArgumentTypeError(
                f"unknown {what}: {', '.join(bad) or '(empty)'} (choose from {', '.join(allowed)})"
            )
        return names

    return parse


def _interval(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        number = 0.0
    if not 0 < number <= 86400:
        raise argparse.ArgumentTypeError(f"must be more than 0 and at most 86400: {value!r}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-live",
        description="List the AI coding agent sessions that are open on this machine, stop one, or "
        "send one a message. "
        "Idle sessions are only counted unless --all or --state asks for them.",
    )
    parser.add_argument("--version", action="version", version=f"agent-live {__version__}")
    g = parser.add_argument_group("filters (combined with AND)")
    g.add_argument(
        "--repo",
        nargs="?",
        const=".",
        metavar="PATH",
        help="only the git repository containing PATH (default: the current folder); "
        "worktrees count as their main repository",
    )
    g.add_argument("--project", help="case-insensitive substring of the working folder")
    g.add_argument(
        "--tool", type=_names(TOOL_NAMES, "tool"), help=f"comma list: {','.join(TOOL_NAMES)}"
    )
    g.add_argument("--state", type=_names(STATES, "state"), help=f"comma list: {','.join(STATES)}")
    g.add_argument("--all", action="store_true", help="list idle sessions too")
    g.add_argument("--subagents", action="store_true", help="list running subagents too")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "-w", "--watch", action="store_true", help="refresh until interrupted (JSON: one line each)"
    )
    parser.add_argument(
        "--interval",
        type=_interval,
        metavar="SECONDS",
        help=f"seconds between refreshes with --watch (default {_DEFAULT_INTERVAL_SECONDS:g})",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="first delete the records of closed sessions that the agent_sessions hook left "
        "behind (of every tool, whatever the filters)",
    )

    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    p = sub.add_parser("show", help="everything known about one open session")
    p.add_argument("session", help="session id, unique id prefix, or <tool>:<id>")
    # SUPPRESS keeps `agent-live --json show ID` from being reset by the subparser's default
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p = sub.add_parser(
        "stop",
        help="end one session; its conversation is kept",
        description="End the process of one open session. The conversation is kept and can be "
        "continued later, but a response in progress is lost.",
    )
    p.add_argument("session", help="session id, unique id prefix, or <tool>:<id>")
    p.add_argument(
        "-y", "--yes", action="store_true", help="do not ask (needed when there is no terminal)"
    )
    p = sub.add_parser(
        "send",
        help="give one session a message",
        description="Give one session a message. An open session gets it while it keeps running "
        "where the tool allows that; otherwise --restart is needed. A closed session is "
        "continued with it and must be named by <tool>:<full id>.",
    )
    p.add_argument("session", help="session id, unique id prefix, or <tool>:<id>")
    p.add_argument(
        "message",
        nargs="?",
        help="the text; without it or with - it is read from standard input "
        "(put -- before a text that starts with -)",
    )
    p.add_argument("-f", "--file", metavar="PATH", help="read the message from a UTF-8 file")
    p.add_argument(
        "--restart",
        action="store_true",
        help="stop the session and continue it with the message; a response in progress is lost",
    )
    p.add_argument(
        "-y", "--yes", action="store_true", help="do not ask before --restart stops the session"
    )
    p.add_argument(
        "--resume-arg",
        action="append",
        default=[],
        metavar="ARG",
        help="add ARG to the command that continues a session, e.g. "
        "--resume-arg=--permission-mode=acceptEdits (repeatable; default: the tool's own "
        "permissions)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    try:
        if args.command:
            for name, option in _LIST_OPTIONS.items():
                if getattr(args, name) not in (None, False):
                    parser.error(f"{option} cannot be combined with {args.command}")
            if args.command == "show":
                return _show(args)
            if args.json:
                parser.error(f"--json cannot be combined with {args.command}")
            if args.command == "stop":
                return _stop(args)
            return _send(args, _message(parser, args))
        if args.interval is not None and not args.watch:
            parser.error("--interval needs --watch")
        if args.prune and args.watch:
            parser.error("--prune cannot be combined with --watch")
        filters = _filters(parser, args)
        if args.prune:
            print(f"pruned {registry.prune()} hook record(s)", file=sys.stderr)
        return _list(args, filters)
    except KeyboardInterrupt:
        return EXIT_OK if args.watch else 130


def _filters(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Filters:
    repo = None
    if args.repo is not None:
        if not os.path.isdir(args.repo):
            parser.error(f"--repo: no such folder: {args.repo}")
        repo = RepoFinder().find(args.repo)
        if repo is None:
            parser.error(f"--repo: not inside a git repository: {args.repo}")
    return Filters(
        states=args.state,
        repo=repo,
        project=args.project,
        include_idle=args.all,
        subagents=args.subagents,
    )


def _list(args: argparse.Namespace, filters: Filters) -> int:
    def frame() -> tuple[Selection, Snapshot]:
        providers = load(args.tool)
        snapshot = collect(providers)
        if filters.wants_idle:
            snapshot.warnings += filter(None, (p.idle_note() for p in providers))
        return select(snapshot.sessions, filters), snapshot

    if args.watch:
        render.watch(
            frame,
            interval=args.interval or _DEFAULT_INTERVAL_SECONDS,
            as_json=args.json,
            tty=sys.stdout.isatty() and render.enable_ansi(),
        )
        return EXIT_OK
    selection, snapshot = frame()
    _print_warnings(snapshot)
    if args.json:
        text = render.to_json(render.list_dict(selection))
    else:
        text = render.list_text(selection, snapshot)
    render.emit(sys.stdout, text + "\n")
    return EXIT_OK


def _show(args: argparse.Namespace) -> int:
    snapshot = collect(load())
    session = _find(snapshot, args.session)
    if isinstance(session, int):
        return session
    text = render.to_json(session.to_dict()) if args.json else render.show_text(session)
    render.emit(sys.stdout, text + "\n")
    return EXIT_OK


def _stop(args: argparse.Namespace) -> int:
    providers = load()
    snapshot = collect(providers)
    session = _find(snapshot, args.session)
    if isinstance(session, int):
        return session
    try:
        target = control.examine(session, snapshot, providers)
        print(render.stop_text(session, target.subagents), file=sys.stderr)
        if not args.yes and not _confirmed("Stop this session?"):
            return EXIT_REFUSED
        result = control.stop(target, load)
    except control.RefusedError as exc:
        print(f"error: {render.clean(f'{session.ref} was not stopped: {exc}')}", file=sys.stderr)
        return EXIT_REFUSED
    except control.FailedError as exc:
        print(f"error: {render.clean(str(exc))}", file=sys.stderr)
        return EXIT_FAILED
    lines = [f"stopped {session.ref} in {result.seconds:.1f} s, the conversation is kept"]
    lines += target.provider.after_stop(session)
    _print_lines(lines + _leftovers(result))
    return EXIT_OK


def _leftovers(result: control.Stopped) -> list[str]:
    if not result.leftovers:
        return []
    return [
        "still running, started by the session (end them yourself if unwanted):",
        *(f"  pid {pid}  {child.program}" for pid, child in result.leftovers.items()),
    ]


def _print_lines(lines: Sequence[str]) -> None:
    render.emit(sys.stdout, "".join(f"{render.clean(line)}\n" for line in lines))


def _message(parser: argparse.ArgumentParser, args: argparse.Namespace) -> str:
    try:
        if args.file is not None:
            if args.message is not None:
                parser.error("give the message or --file, not both")
            with open(args.file, encoding="utf-8") as file:
                message = file.read()
        elif args.message in (None, "-"):
            if sys.stdin.isatty():
                parser.error("no message: give it as an argument, with --file or on standard input")
            message = sys.stdin.read()
        else:
            message = args.message
    except (OSError, UnicodeDecodeError) as exc:
        parser.error(f"the message cannot be read: {exc}")
    message = message.strip()  # as the tools do, and arrival is checked by comparing
    if problem := control.check_message(message):
        parser.error(problem)
    return message


def _send(args: argparse.Namespace, message: str) -> int:
    providers = load()
    snapshot = collect(providers)
    session = _find(snapshot, args.session, closed_ok=True)
    if isinstance(session, int):
        return session
    ref = session.ref if session else args.session
    try:
        if session and not args.restart:
            if args.resume_arg:
                raise control.RefusedError("--resume-arg needs --restart while the session is open")
            delivery = control.send(session, message, providers)
        elif session:
            restarted = _restart(args, session, message, snapshot, providers)
            if restarted is None:
                return EXIT_REFUSED
            delivery = restarted
        else:
            tool, _, session_id = args.session.partition(":")
            provider = next((p for p in providers if p.name == tool), None)
            saved = provider and control.examine_resume(
                provider, session_id, message, args.resume_arg
            )
            if not saved:
                print(
                    f"error: no open session matches {args.session!r}, and no closed one that can "
                    "be continued (a closed session needs <tool>:<full id>)",
                    file=sys.stderr,
                )
                return EXIT_NOT_FOUND
            delivery = control.resume(saved, tool, message, args.resume_arg, load)
    except control.RefusedError as exc:
        print(f"error: {render.clean(f'nothing was sent to {ref}: {exc}')}", file=sys.stderr)
        return EXIT_REFUSED
    except control.FailedError as exc:
        print(f"error: {render.clean(f'{ref}: {exc}')}", file=sys.stderr)
        if isinstance(exc, control.NotSentError):
            print(
                "the message was not sent. Once the cause is gone, send it with:\n"
                f"  {render.clean_lines(exc.by_hand)}",
                file=sys.stderr,
            )
        return EXIT_FAILED
    _print_lines([f"{ref}: {delivery.summary}", *delivery.notes])
    return EXIT_OK if delivery.confirmed else EXIT_UNCONFIRMED


def _restart(
    args: argparse.Namespace,
    session: Session,
    message: str,
    snapshot: Snapshot,
    providers: Sequence[Provider],
) -> Delivery | None:
    """``None`` when the user declined."""
    target = control.examine_restart(session, snapshot, providers)
    if target.provider.warnings:
        raise control.RefusedError("cannot make sure later that the session is closed")
    saved = control.examine_resume(target.provider, session.id, message, args.resume_arg)
    if saved is None:
        raise control.RefusedError("it has no saved conversation to continue")
    print(render.stop_text(session, target.subagents), file=sys.stderr)
    if not args.yes and not _confirmed("Stop this session and continue it with the message?"):
        return None
    result = control.stop(target, load)
    _print_lines([f"stopped {session.ref} in {result.seconds:.1f} s", *_leftovers(result)])
    return control.resume(saved, session.tool, message, args.resume_arg, load)


def _confirmed(question: str) -> bool:
    if not sys.stdin.isatty():
        print("error: not done: there is no terminal to ask on, use --yes", file=sys.stderr)
        return False
    print(f"{question} [y/N] ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip().lower() in ("y", "yes"):
        return True
    print("not done", file=sys.stderr)
    return False


def _find(snapshot: Snapshot, ref: str, *, closed_ok: bool = False) -> Session | int | None:
    """The session, or the exit code after saying why there is none.

    ``None`` only with ``closed_ok``: no open session matches.
    """
    _print_warnings(snapshot)
    try:
        session = find(snapshot.sessions, ref)
    except AmbiguousError as exc:
        print(f"error: {exc}:", file=sys.stderr)
        for s in exc.candidates:
            print(f"  {s.ref}  {s.state}  pid {s.pid or '-'}", file=sys.stderr)
        return EXIT_USAGE
    if session is None and not closed_ok:
        print(f"error: no open session matches {ref!r}", file=sys.stderr)
        return EXIT_NOT_FOUND
    return session


def _print_warnings(snapshot: Snapshot) -> None:
    for message in snapshot.warnings:
        print(f"warning: {message}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
