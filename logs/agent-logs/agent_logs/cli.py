"""``agent-logs``: search, stats, and export over local AI coding agent logs.

Subcommands: sources / sessions / show / search / activity / stats / export / tag. Human tables by
default; ``--json`` emits NDJSON for list-like output (sources, sessions, show,
search, activity) and one JSON object for ``stats``. ``export`` is always NDJSON and does not
upload. Adapter problems go to stderr as warnings and never abort the other tools.
``--from archive`` and ``--from all`` also read the copies that ``pull`` got (archive.py).
``export`` exits 2 when any warning was reported. ``tag`` writes only to agent-logs' own state
directory. ``REMOTE_COMMANDS`` are the only ones that load ``agent_logs.remote``, which may use a
network.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from collections.abc import Iterable, Sequence
from datetime import datetime, timezone

from agent_logs import __version__, archive, tags
from agent_logs.activity import gap_notes, iter_activities, supporting, unsupported_note
from agent_logs.adapters import TOOL_NAMES, load_many, with_extra_roots
from agent_logs.adapters.base import Adapter
from agent_logs.bundle import valid_device
from agent_logs.model import ACTIVITY_KINDS, ACTIVITY_STATUSES, KINDS, ROLES, Filters
from agent_logs.query import (
    Matcher,
    filter_sessions,
    find_session,
    iter_events,
    iter_sessions,
    search,
)
from agent_logs.readers import clean_exit, snapshots
from agent_logs.stats import (
    ACTIVITY_KEYS,
    GROUP_KEYS,
    TAG_PREFIX,
    TOOL_KEYS,
    ActivityBucket,
    activity_totals,
    aggregate,
    aggregate_activities,
    candidate_totals,
    totals,
    unused_skills,
)
from agent_logs.timeutil import parse_cli_time


def _tools_arg(value: str) -> list[str]:
    names = [v.strip() for v in value.split(",") if v.strip()]
    bad = [n for n in names if n not in TOOL_NAMES]
    if bad:
        raise argparse.ArgumentTypeError(
            f"unknown tool(s): {', '.join(bad)} (choose from {', '.join(TOOL_NAMES)})"
        )
    return names


def _choices_arg(allowed: Sequence[str]):
    def parse(value: str) -> set[str]:
        names = {v.strip() for v in value.split(",") if v.strip()}
        bad = sorted(names - set(allowed))
        if bad or not names:
            raise argparse.ArgumentTypeError(
                f"unknown value(s): {', '.join(bad)} (choose from {', '.join(allowed)})"
            )
        return names

    return parse


def _devices_arg(value: str) -> set[str]:
    names = {v.strip() for v in value.split(",") if v.strip()}
    bad = sorted(n for n in names if not valid_device(n))
    if bad or not names:
        raise argparse.ArgumentTypeError(f"not the name of a device: {', '.join(bad)}")
    return names


def _origins_arg(value: str) -> set[str]:
    names = {v.strip() for v in value.split(",") if v.strip()}
    if not names:
        raise argparse.ArgumentTypeError("expected at least one origin")
    return names


def _tag_arg(value: str) -> tuple[str, str | None]:
    key, eq, wanted = value.partition("=")
    try:
        return tags.check_key(key), tags.check_value(wanted) if eq else None
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _new_tag_arg(value: str) -> tuple[str, str]:
    key, wanted = _tag_arg(value)
    if wanted is None:
        raise argparse.ArgumentTypeError(f"expected key=value, got {value!r}")
    return key, wanted


def _tag_key_arg(value: str) -> str:
    try:
        return tags.check_key(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _by_arg(value: str) -> str:
    if value.startswith(TAG_PREFIX):
        _tag_key_arg(value[len(TAG_PREFIX) :])
    elif value not in GROUP_KEYS:
        raise argparse.ArgumentTypeError(
            f"unknown key: {value} (choose from {', '.join(GROUP_KEYS)}, {TAG_PREFIX}<key>)"
        )
    return value


def _time_arg(value: str) -> datetime:
    try:
        return parse_cli_time(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _common(p: argparse.ArgumentParser, *, role: bool = False) -> None:
    g = p.add_argument_group("filters")
    g.add_argument("--tool", type=_tools_arg, help=f"comma list: {','.join(TOOL_NAMES)}")
    g.add_argument("--since", type=_time_arg, help="ISO date/time or relative (30m, 12h, 7d, 2w)")
    g.add_argument("--until", type=_time_arg, help="ISO date/time or relative")
    g.add_argument("--project", help="case-insensitive substring of the project path")
    _session_filters(g)
    if role:
        g.add_argument("--role", choices=ROLES, help="only events with this role")
    p.add_argument("--json", action="store_true", help="machine-readable output (NDJSON)")


def _from(p) -> None:
    p.add_argument(
        "--from",
        dest="where",
        choices=("local", "archive", "all"),
        default="local",
        help="local: the logs on this device (default); archive: the copies that pull got, of "
        "every device; all: both, each session once",
    )


def _device(p) -> None:
    p.add_argument(
        "--device",
        type=_devices_arg,
        help="comma list of device names, as given to init. Sessions stored before devices "
        "had names match none",
    )


def _session_filters(g) -> None:
    g.add_argument(
        "--origin",
        type=_origins_arg,
        help="comma list: where the session was started (terminal, vscode, ide, desktop, print, "
        "sdk, or a value as recorded). A guess from the log; any match counts for a session "
        "resumed elsewhere",
    )
    g.add_argument(
        "--tag",
        type=_tag_arg,
        action="append",
        metavar="KEY[=VALUE]",
        help="only sessions with this tag; repeat it to require several. Subagents have the "
        "tags of their parent",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-logs",
        description="Search and aggregate local AI coding agent logs. The logs are never changed, "
        "and nothing is sent anywhere except by push and init, to the store you choose.",
    )
    parser.add_argument("--version", action="version", version=f"agent-logs {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("sources", help="where each tool's logs live and what was found")
    p.add_argument("--tool", type=_tools_arg)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("sessions", help="list sessions (newest first)")
    _common(p)
    p.add_argument("-n", "--limit", type=int, default=50, help="max rows (0 = all, default 50)")
    _from(p)
    _device(p)
    p.add_argument("--wide", action="store_true", help="show project and title columns in full")

    p = sub.add_parser("show", help="print one session's normalized events")
    p.add_argument("session", help="session id, unique id prefix, or <tool>:<id>")
    p.add_argument("--tool", type=_tools_arg, help="limit the lookup to these tools")
    p.add_argument("--role", choices=ROLES)
    p.add_argument("--kind", help=f"comma list of event kinds ({','.join(KINDS)})")
    p.add_argument("--raw", action="store_true", help="include the original record (--json)")
    _from(p)
    _device(p)
    p.add_argument("--full", action="store_true", help="do not truncate text")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("search", help="search message text and tool calls")
    p.add_argument("query")
    _common(p, role=True)
    p.add_argument("-e", "--regex", action="store_true", help="treat query as a regex")
    p.add_argument("-s", "--case-sensitive", action="store_true")
    p.add_argument("--kind", help=f"comma list of event kinds ({','.join(KINDS)})")
    p.add_argument("-n", "--limit", type=int, default=100, help="max hits (0 = all)")
    _from(p)
    _device(p)
    p.add_argument("--width", type=int, default=120, help="snippet width in characters")

    p = sub.add_parser(
        "activity",
        help="list uses of skills, subagents and hooks (newest first)",
        description="List uses of skills, subagents and hooks, one row per use (newest first). "
        "Hooks are the runs a tool recorded, not every run: Claude Code writes nothing for a "
        "hook that succeeds silently, except on Stop. Hook output and input are never shown.",
    )
    _common(p)
    p.add_argument(
        "--kind", type=_choices_arg(ACTIVITY_KINDS), help=f"comma list: {','.join(ACTIVITY_KINDS)}"
    )
    _from(p)
    p.add_argument("--name", help="case-insensitive substring of the name")
    p.add_argument(
        "--status",
        type=_choices_arg((*ACTIVITY_STATUSES, "unknown")),
        help=f"comma list: {','.join(ACTIVITY_STATUSES)},unknown (unknown = not recorded)",
    )
    p.add_argument("--session", help="only this session: id, unique id prefix, or <tool>:<id>")
    p.add_argument("-n", "--limit", type=int, default=50, help="max rows (0 = all, default 50)")

    p = sub.add_parser(
        "stats",
        help="aggregate counts / tokens / cost, and uses of tools, skills, subagents and hooks",
        description="Aggregate sessions, or with --by tool-name / mcp-server / skill / subagent "
        "/ hook, uses. Rows are kept apart per tool, because tools record different things. "
        "Failures count only what the log shows as failed (known = uses whose outcome is "
        "recorded); a call refused by a person, a rule or a hook is not a failure. Subagent "
        "tokens, tool calls and time are those of the child's whole run, once per child even "
        "when it was resumed; a grandchild counts in its own row. Hook counts and times cover "
        "recorded runs only: Claude Code writes nothing for a hook that succeeds silently, "
        "except on Stop.",
    )
    _common(p)
    _from(p)
    _device(p)
    p.add_argument(
        "--by",
        type=_by_arg,
        default="tool",
        metavar="KEY",
        help=f"group key (default tool): {', '.join(GROUP_KEYS)}, or {TAG_PREFIX}<key>",
    )
    p.add_argument(
        "--unused",
        action="store_true",
        help="with --by skill: skills offered to the model that have no recorded use. Skills "
        "with disable-model-invocation are never offered, so they are not listed",
    )

    p = sub.add_parser(
        "export",
        help="stream selected sessions and all of their events as NDJSON (no upload)",
    )
    g = p.add_argument_group("filters")
    g.add_argument("--tool", type=_tools_arg, help=f"comma list: {','.join(TOOL_NAMES)}")
    g.add_argument(
        "--since",
        type=_time_arg,
        help="keep sessions that end at or after this time; events inside them are not cut",
    )
    g.add_argument(
        "--until",
        type=_time_arg,
        help="keep sessions that start at or before this time; events inside them are not cut",
    )
    g.add_argument("--project", help="case-insensitive substring of the project path")
    _session_filters(g)

    p = sub.add_parser(
        "tag",
        help="put tags on a session (kept by agent-logs; the tool's log is not changed)",
        description="Put tags on a session. They are kept in agent-logs' own state directory; "
        "the tool's log is not changed. Do not put conversation text or secrets in a tag.",
    )
    p.add_argument("session", help="session id, unique id prefix, or <tool>:<id>")
    p.add_argument("pairs", nargs="*", type=_new_tag_arg, metavar="KEY=VALUE")
    p.add_argument("--remove", action="append", type=_tag_key_arg, metavar="KEY", default=[])
    p.add_argument("--tool", type=_tools_arg, help="limit the lookup to these tools")

    p = sub.add_parser(
        "push",
        help="upload this device's sessions, in full, to the store set by init",
        description="Upload the sessions of this device, with all of their text, to the store set "
        "by init: those that changed since the last success, or got a tag. A stored session is "
        "never replaced by a less complete one. Exits 2 when something was read incompletely "
        "(the rest is uploaded), 1 when something failed.",
    )
    p.add_argument("--remote", metavar="NAME", help="needed only when there are several stores")
    p.add_argument("--tool", type=_tools_arg, help=f"comma list: {','.join(TOOL_NAMES)}")
    p.add_argument(
        "--since",
        type=_time_arg,
        help="sessions that end at or after this time, instead of since the last success",
    )
    p.add_argument("--project", help="case-insensitive substring of the project path")
    p.add_argument(
        "--dry-run", action="store_true", help="only show how many and how large; change nothing"
    )
    p.add_argument(
        "--accept-warnings",
        action="store_true",
        help="remember the warnings of this run as known, so that they no longer hold back the "
        "sessions they are about or the time of the last success. New ones still do. Read them "
        "first, and do not use this in a scheduled run",
    )

    p = sub.add_parser(
        "pull",
        help="copy the sessions of every device from the store to this device",
        description="Copy the sessions of every device, with all of their text, from the store "
        "set by init to this device. Read them with --from archive or --from all. Exits 2 when "
        "an object in the store is damaged (the rest is copied), 1 when something failed.",
    )
    p.add_argument("--remote", metavar="NAME", help="needed only when there are several stores")
    p.add_argument("--tool", type=_tools_arg, help=f"comma list: {','.join(TOOL_NAMES)}")
    _device(p)
    p.add_argument("--since", type=_time_arg, help="only what was uploaded at or after this time")
    p.add_argument(
        "--dry-run", action="store_true", help="only show how many and how large; change nothing"
    )

    sub.add_parser(
        "init",
        help="set the name of this device and the store for its sessions (asks questions)",
        description="Ask for the name of this device and the store that keeps its sessions, "
        "check that the store answers, and save both in agent-logs' own settings file.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    with clean_exit(), snapshots():
        return _run(args)


def _run(args: argparse.Namespace) -> int:
    if args.command in REMOTE_COMMANDS:
        try:
            return REMOTE_COMMANDS[args.command](args)
        except KeyboardInterrupt:
            return 130
    where = getattr(args, "where", "local")
    if where != "local" and (what := _needs_logs(args)):
        print(
            f"error: {what} needs the logs themselves: the copies that pull got do not say which "
            "skills, subagents and hooks were used or which calls failed. Leave out --from",
            file=sys.stderr,
        )
        return 2
    adapters, load_errors = [], []
    if where != "archive":
        adapters, load_errors = load_many(getattr(args, "tool", None))
    filters = Filters(
        tools=getattr(args, "tool", None),
        since=getattr(args, "since", None),
        until=getattr(args, "until", None),
        project=getattr(args, "project", None),
        role=getattr(args, "role", None),
        origins=getattr(args, "origin", None),
        tags=getattr(args, "tag", None),
        devices=getattr(args, "device", None),
    )
    adapters = _load_tags(adapters) if adapters else []
    if hasattr(args, "where"):
        name = archive.this_device()
        for a in adapters:
            a.device = name
    if where != "local":
        copies = archive.adapters(getattr(args, "tool", None))
        if not copies:
            print("note: no copies here: `agent-logs pull` gets them", file=sys.stderr)
        adapters += copies
    elif filters.devices and filters.devices != {name}:
        print(
            "note: only the logs on this device are read; for the others add --from all",
            file=sys.stderr,
        )
    pipe_closed = False
    try:
        code = _COMMANDS[args.command](args, adapters, filters)
    except BrokenPipeError:
        # A consumer that only counts bytes may close the pipe early.
        pipe_closed = True
        code = 0
    except KeyboardInterrupt:
        code = 130
    # Never the text of an error: it can quote a conversation.
    warnings = load_errors + [w.safe for a in adapters for w in a.warnings]
    for msg in warnings:
        print(f"warning: {msg}", file=sys.stderr)
    # search and the other commands stay 0 when an adapter warns. export does not,
    # so a later upload can refuse to advance its cursor on a partial read.
    if args.command == "export" and warnings and not pipe_closed and code == 0:
        return 2
    return code


def _needs_logs(args) -> str | None:
    """What was asked for, when copies cannot answer it."""
    if args.command == "activity":
        return "activity"
    by = getattr(args, "by", None)
    return f"stats --by {by}" if by in (*ACTIVITY_KEYS, *TOOL_KEYS) else None


def _load_tags(adapters: list[Adapter]) -> list[Adapter]:
    """Set the tags, and add the places that only the tags file names."""
    found = tags.load()
    adapters = with_extra_roots(adapters, found.roots)
    for a in adapters:
        a.tags = found.of(a.name)
    if found.problem:
        print(f"note: {found.problem}", file=sys.stderr)
    return adapters


# ---------------------------------------------------------------- commands

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def cmd_sources(args, adapters: list[Adapter], _f: Filters) -> int:
    rows = []
    for a in adapters:
        try:
            rows.extend([a.detect_extra()] if a.extra_root else a.detect())
        except Exception as exc:  # noqa: BLE001
            a.warn(f"detect failed ({type(exc).__name__}: {exc})", kind="detect")
    kinds = {a.name: list(a.activity_kinds) for a in adapters}
    if args.json:
        _ndjson({**r.to_dict(), "activity_kinds": kinds[r.tool]} for r in rows)
        return 0
    _table(
        ("TOOL", "SOURCE", "FOUND", "COUNT", "LAST MODIFIED", "ACTIVITY", "PATH", "NOTE"),
        (
            (
                r.tool,
                r.source,
                "yes" if r.exists else "-",
                "" if r.count is None else r.count,
                _fmt_time(r.last_modified),
                ",".join(kinds[r.tool]) or "-",
                r.path,
                r.note or "",
            )
            for r in rows
        ),
    )
    return 0


def cmd_sessions(args, adapters, f: Filters) -> int:
    sessions = sorted(
        iter_sessions(adapters, f),
        key=lambda s: s.ended_at or s.started_at or _EPOCH,
        reverse=True,
    )
    if args.limit:
        sessions = sessions[: args.limit]
    if args.json:
        _ndjson({**s.to_dict(), "device": s.device} for s in sessions)
        return 0
    several = args.where != "local"
    w = None if args.wide else 40
    _table(
        (
            *(("DEVICE",) if several else ()),
            "TOOL",
            "SOURCE",
            "ORIGIN",
            "SESSION",
            "STARTED",
            "ENDED",
            "MSGS",
            "TOOLS",
            "MODEL",
            "PROJECT",
            "TAGS",
            "TITLE",
        ),
        (
            (
                *((s.device or "",) if several else ()),
                s.tool,
                s.source or "",
                s.origin or "",
                s.id,
                _fmt_time(s.started_at),
                _fmt_time(s.ended_at),
                _num(s.message_count),
                _num(s.tool_call_count),
                s.model or "",
                _trim(s.project or s.cwd or "", w, left=True),
                _trim(_tags(s.tags), w),
                _trim(s.title or "", w),
            )
            for s in sessions
        ),
    )
    return 0


def cmd_show(args, adapters, f: Filters) -> int:
    try:
        s = find_session(adapters, args.session, f.devices)
    except LookupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not s:
        print(f"error: session not found: {args.session}", file=sys.stderr)
        return 1
    if args.raw and s.adapter.is_copy:
        print("note: a copy has no original records, so raw is null", file=sys.stderr)
    kinds = _kinds(args.kind)
    events = [e for e in iter_events(s, Filters(role=args.role)) if not kinds or e.kind in kinds]
    if args.json:
        _ndjson(e.to_dict(include_raw=args.raw) for e in events)
        return 0
    device = f"{s.device or '(unknown device)'}  " if s.adapter.is_copy else ""
    print(f"# {device}{s.tool}:{s.id}  {s.source or ''}  {s.project or s.cwd or ''}")
    if s.title:
        print(f"# {s.title}")
    for e in events:
        label = e.kind if e.kind != "message" else (e.role or "message")
        if e.tool_name:
            label += f" {e.tool_name}"
        text = e.text or ""
        if not args.full:
            text = _trim(text.replace("\r", ""), 600)
        tok = ""
        if e.tokens_in is not None or e.tokens_out is not None:
            tok = f"  [in={_num(e.tokens_in)} out={_num(e.tokens_out)}]"
        print(f"\n[{_fmt_time(e.ts)}] {label}{tok}")
        if text:
            print("  " + text.replace("\n", "\n  "))
    return 0


def cmd_search(args, adapters, f: Filters) -> int:
    try:
        matcher = Matcher(args.query, regex=args.regex, case_sensitive=args.case_sensitive)
    except Exception as exc:  # re.error
        print(f"error: invalid pattern: {exc}", file=sys.stderr)
        return 2
    hits = search(adapters, f, matcher, kinds=_kinds(args.kind), width=args.width)
    n = 0
    rows = []
    for h in hits:
        n += 1
        if args.json:
            d = h.event.to_dict()
            d["text"] = h.snippet
            d["project"] = h.session.project
            d["device"] = h.session.device
            print(json.dumps(d, ensure_ascii=False), flush=False)
        else:
            rows.append(h)
        if args.limit and n >= args.limit:
            break
    if not args.json:
        for h in rows:
            e = h.event
            label = e.kind if e.kind != "message" else (e.role or "message")
            if e.tool_name:
                label += f" {e.tool_name}"
            device = f"{h.session.device or '(unknown device)'}  " if args.where != "local" else ""
            print(f"{device}{e.tool}:{e.session_id}  {_fmt_time(e.ts)}  {label}")
            print(f"  {h.snippet}")
        if args.limit and n >= args.limit:
            print(f"(stopped at --limit {args.limit})", file=sys.stderr)
    return 0 if n else 1


def cmd_activity(args, adapters, f: Filters) -> int:
    sessions = None
    if args.session:
        try:
            found = find_session(adapters, args.session)
        except LookupError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if not found:
            print(f"error: session not found: {args.session}", file=sys.stderr)
            return 1
        adapters = [found.adapter]
        sessions = filter_sessions(iter([found]), f)
    note = unsupported_note(adapters, args.kind)
    if note:
        print(f"note: {note}", file=sys.stderr)
    for note in gap_notes(adapters, args.kind):
        print(f"note: {note}", file=sys.stderr)
    readable = supporting(adapters, args.kind)
    rows = []
    for a in iter_activities(readable, f, sessions) if readable else ():
        if args.kind and a.kind not in args.kind:
            continue
        if args.name and args.name.lower() not in (a.name or "").lower():
            continue
        if args.status and (a.status or "unknown") not in args.status:
            continue
        rows.append(a)
    rows.sort(key=lambda a: a.ts or _EPOCH, reverse=True)
    if args.limit and len(rows) > args.limit:
        print(f"({len(rows)} found, showing --limit {args.limit})", file=sys.stderr)
        rows = rows[: args.limit]
    if args.json:
        _ndjson(a.to_dict() for a in rows)
        return 0
    _table(
        (
            "TIME",
            "TOOL",
            "KIND",
            "NAME",
            "TRIGGER",
            "STATUS",
            "MS",
            "TOKENS",
            "EVIDENCE",
            "SESSION",
            "CHILD",
        ),
        (
            (
                _fmt_time(a.ts),
                a.tool,
                a.kind,
                _trim(a.name or "", 50),
                _trim(a.trigger or "", 40),
                a.status or "",
                _num(a.duration_ms),
                _num(a.tokens_total),
                a.evidence,
                a.session_id,
                a.child_id or "",
            )
            for a in rows
        ),
    )
    return 0


def cmd_stats(args, adapters, f: Filters) -> int:
    if args.unused and args.by != "skill":
        print("error: --unused needs --by skill", file=sys.stderr)
        return 2
    if args.unused:
        return _stats_unused(args, adapters, f)
    if args.by in ACTIVITY_KEYS:
        return _stats_activity(args, adapters, f)
    if args.by == "mcp-server":
        _note_missing([a.name for a in adapters if not a.mcp_tool_names], args.by)
    buckets = aggregate(adapters, f, args.by)
    rows = [*buckets, totals(buckets)]
    if args.json:
        _stats_json({"by": args.by}, rows)
        return 0
    calls = args.by in TOOL_KEYS
    head = (
        args.by.upper(),
        "SESSIONS",
        "MSGS",
        "TOOL CALLS",
        *(("FAILED", "KNOWN") if calls else ()),
        "IN",
        "OUT",
        "CACHE R",
        "CACHE W",
        "COST $",
    )
    _table(
        head,
        (
            (
                _trim(b.key, 60, left=True),
                _num(b.sessions),
                "" if calls else _num(b.messages),
                _num(b.tool_calls),
                *((_num(b.failures), _num(b.outcomes)) if calls else ()),
                _num(b.tokens_in),
                _num(b.tokens_out),
                _num(b.tokens_cache_read),
                _num(b.tokens_cache_write),
                "" if b.cost is None else f"{b.cost:.2f}",
            )
            for b in rows
        ),
    )
    return 0


def _stats_activity(args, adapters, f: Filters) -> int:
    note = unsupported_note(adapters, {args.by})
    for line in [*([note] if note else []), *gap_notes(adapters, {args.by})]:
        print(f"note: {line}", file=sys.stderr)
    buckets = aggregate_activities(adapters, f, args.by)
    rows = [*buckets, activity_totals(buckets, args.by)]
    if args.json:
        _stats_json({"by": args.by}, rows)
        return 0
    columns = _ACTIVITY_COLUMNS[args.by]
    _table(
        (args.by.upper(), "SESSIONS", "USES", *(c[0] for c in columns), "LAST USED"),
        (
            (
                _trim(b.key, 60, left=True),
                _num(len(b.sessions)),
                _num(b.uses),
                *(cell(b, d) for _head, cell in columns),
                _fmt_time(b.last_used),
            )
            for b, d in ((b, b.to_dict()) for b in rows)
        ),
    )
    return 0


def _stats_unused(args, adapters, f: Filters) -> int:
    _note_missing([a.name for a in adapters if not a.lists_skill_candidates], "skill --unused")
    found = unused_skills(adapters, f)
    rows = [*found, candidate_totals(found)]
    if args.json:
        _stats_json({"by": args.by, "unused": True}, rows)
        return 0
    _table(
        ("SKILL WITHOUT A RECORDED USE", "SESSIONS OFFERED", "LAST OFFERED"),
        ((c.key, _num(len(c.sessions)), _fmt_time(c.last_listed)) for c in rows),
    )
    return 0


def _stats_json(head: dict, rows: list) -> None:
    dicts = [r.to_dict() for r in rows]
    print(json.dumps({**head, "rows": dicts[:-1], "total": dicts[-1]}, ensure_ascii=False))


def _note_missing(names: list[str], what: str) -> None:
    if names:
        listed = "; ".join(f"{n} ({what})" for n in dict.fromkeys(names))
        print(f"note: not supported, so not listed: {listed}", file=sys.stderr)


def cmd_export(_args, adapters, f: Filters) -> int:
    """One session line, then that session's events, without buffering the rest.

    ``--since`` / ``--until`` select sessions only. Events are not cut by time,
    so a session that spans the cutoff still starts at its first event.
    """
    for session in iter_sessions(adapters, f):
        _emit({"record": "session", **session.to_dict()})
        for event in iter_events(session):
            _emit({"record": "event", **event.to_dict()})
    return 0


def cmd_tag(args, adapters, _f: Filters) -> int:
    new: dict[str, str | None] = dict(args.pairs)
    both = sorted(new.keys() & set(args.remove))
    if both or not (new or args.remove):
        reason = f"both set and removed: {', '.join(both)}" if both else "nothing to set or remove"
        print(f"error: {reason}", file=sys.stderr)
        return 2
    new |= dict.fromkeys(args.remove)
    try:
        s = find_session(adapters, args.session)
    except LookupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not s:
        print(f"error: session not found: {args.session}", file=sys.stderr)
        return 1
    try:
        tags.append(s.tool, s.id, new)
    except OSError as exc:
        print(f"error: the tags were not saved: {exc}", file=sys.stderr)
        return 1
    print(f"{s.tool}:{s.id}  {_tags(tags.load().of(s.tool).get(s.id, {})) or '(no tags)'}")
    return 0


def _emit(item: dict) -> None:
    sys.stdout.write(json.dumps(item, ensure_ascii=False) + "\n")
    sys.stdout.flush()


_COMMANDS = {
    "sources": cmd_sources,
    "sessions": cmd_sessions,
    "show": cmd_show,
    "search": cmd_search,
    "activity": cmd_activity,
    "stats": cmd_stats,
    "export": cmd_export,
    "tag": cmd_tag,
}


def cmd_init(_args) -> int:
    from agent_logs.remote import init

    return init.run()


def cmd_push(args) -> int:
    from agent_logs.remote import push

    if args.dry_run and args.accept_warnings:
        print("error: --accept-warnings cannot be used with --dry-run", file=sys.stderr)
        return 1
    return push.run(args)


def cmd_pull(args) -> int:
    from agent_logs.remote import pull

    return pull.run(args)


# Import agent_logs.remote inside these functions, and nowhere else outside that package.
REMOTE_COMMANDS = {"init": cmd_init, "pull": cmd_pull, "push": cmd_push}

# ---------------------------------------------------------------- formatting


def _column(name: str):
    return lambda _b, d: _num(d[name])


def _triggers(b: ActivityBucket, _d: dict) -> str:
    return ", ".join(f"{k} {n}" for k, n in b.triggers.most_common())


_FAILED = (("FAILED", _column("failures")), ("KNOWN", _column("outcomes")))
_ACTIVITY_COLUMNS = {
    "skill": (("HOW", _triggers), ("INFERRED", _column("inferred")), *_FAILED),
    "subagent": (
        *_FAILED,
        ("CHILDREN", _column("children")),
        ("TOKENS", _column("tokens_total")),
        ("IN", _column("tokens_in")),
        ("OUT", _column("tokens_out")),
        ("CACHE R", _column("tokens_cache_read")),
        ("CACHE W", _column("tokens_cache_write")),
        ("TOOL CALLS", _column("child_tool_calls")),
        ("MS TOTAL", _column("duration_ms_total")),
        ("MS MEDIAN", _column("duration_ms_median")),
    ),
    "hook": (
        ("BLOCKED", _column("blocked")),
        *_FAILED,
        ("MS MEDIAN", _column("duration_ms_median")),
        ("MS MAX", _column("duration_ms_max")),
    ),
}


def _tags(found: dict[str, str]) -> str:
    return ", ".join(f"{k}={v}" for k, v in sorted(found.items()))


def _kinds(value: str | None) -> set[str] | None:
    return {k.strip() for k in value.split(",") if k.strip()} if value else None


def _ndjson(items: Iterable[dict]) -> None:
    for d in items:
        sys.stdout.write(json.dumps(d, ensure_ascii=False) + "\n")


def _fmt_time(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M") if dt else ""


def _num(v) -> str:
    return "" if v is None else f"{v:,}" if isinstance(v, int) else str(v)


def _trim(s: str, width: int | None, *, left: bool = False) -> str:
    s = s.replace("\n", " ") if width and width < 200 else s
    if width is None or len(s) <= width:
        return s
    return "…" + s[-(width - 1) :] if left else s[: width - 1] + "…"


def _table(head: Sequence[str], rows: Iterable[Sequence]) -> None:
    data = [[str(c) for c in r] for r in rows]
    widths = [len(h) for h in head]
    for r in data:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], len(c))
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*head).rstrip())
    for r in data:
        print(fmt.format(*r).rstrip())


if __name__ == "__main__":
    sys.exit(main())
