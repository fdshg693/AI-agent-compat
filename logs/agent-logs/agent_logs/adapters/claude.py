"""Claude Code: ``~/.claude/projects/<enc-cwd>/<sessionId>.jsonl`` (+ subagents).

Spec: skills/plugins/cc-knowledge/skills/claude-logs-investigate/log-format.md

- Root: ``AGENT_LOGS_CLAUDE_DIR`` > ``CLAUDE_CONFIG_DIR`` > ``~/.claude``.
- Main sessions are the direct ``*.jsonl`` children of each project dir (``*.orphaned-*``
  is skipped). Subagents (``<sid>/subagents/**/agent-<id>.jsonl``) become their own
  sessions with ``source="subagent"`` and ``parent_id=<sid>``.
- Project is the first recorded ``cwd`` (the directory name is lossy).
- One API response is split across several ``assistant`` lines sharing ``message.id``;
  usage is counted once per id (the last value seen). Session cost comes from the
  last ``cost-state`` (cumulative); subagent sessions have no cost.
- ``origin`` comes from the ``entrypoint`` of the records. A session resumed elsewhere has
  several.
- ``api-request*`` lines are dropped before parsing; ``session-owner`` and other
  metadata records are never emitted. ``~/.claude/.credentials.json`` is never opened.

Activities (``iter_activities``) are assembled from the records, not from ``Event``s:

- Hooks: ``attachment`` outcomes, ``tool_result`` for what ``PreToolUse`` blocked, and
  ``stop_hook_summary`` for ``Stop`` (its attachments only supply the outcome).
- A background subagent's outcome comes from its first completion notice; later notices
  belong to resumed runs. Denied and killed calls have no status: they did not fail.
- A child that no recorded call points to is reported from its parent session.
- Records copied by a fork (``forkedFrom``) count only when the original file is gone;
  copies without that mark share ``Activity.key`` with the original.

Skill candidates are the ``skill_listing`` attachments (the first is full, later ones hold
additions). Skills with ``disable-model-invocation`` are never listed.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_logs.activity import script_name
from agent_logs.adapters.base import Adapter, set_origin
from agent_logs.model import Activity, Event, Filters, Session, SourceInfo
from agent_logs.paths import home, list_dir, mtime, normalize_path, walk_files
from agent_logs.readers import dumps_compact, iter_jsonl, read_json, text_of
from agent_logs.timeutil import parse_ts

_ORIGINS = {
    "cli": "terminal",
    "claude-vscode": "vscode",
    "sdk-cli": "print",  # claude -p
    "sdk-py": "sdk",
    "sdk-ts": "sdk",
}
_SKIP_LINES = ('"type":"api-request',)
# Known records that are metadata or may hold identifiers/secrets: never emitted.
_IGNORED = {
    "session-owner",
    "attachment",
    "queue-operation",
    "last-prompt",
    "ai-title",
    "custom-title",
    "file-history-snapshot",
    "file-history-delta",
    "tools-used",
    "atis-latch",
    "mode",
    "permission-mode",
    "pr-link",
    "api-request",
    "api-request-shape",
    "api-request-blob",
    "progress",
}
# Lines that can matter to iter_activities (a cheap filter; records are checked again).
_ACTIVITY_LINES = (
    '"tool_use"',
    '"tool_result"',
    '"hook_',
    '"stop_hook_summary"',
    "<command-",
    "<task-notification>",
)
_HOOK_STATUS = {
    "hook_success": "ok",
    "hook_blocking_error": "blocked",
    "hook_non_blocking_error": "error",
    "hook_cancelled": "error",  # timed out
}
_HOOK_DENIAL = re.compile(r"PreToolUse:([^\s:]+) hook error: (?:\[(.*?)\]: )?", re.S)
# Refusals recorded without ``toolDenialKind``.
_REFUSED = re.compile(r"The user doesn't want to |Permission (?:to use|for this) ")
_COMMAND_NAME = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
_NOTICE_STATUS = {"completed": "ok", "failed": "error"}


class ClaudeAdapter(Adapter):
    name = "claude"
    env_var = "AGENT_LOGS_CLAUDE_DIR"
    activity_kinds = ("skill", "subagent", "hook")
    origin_names = _ORIGINS
    lists_skill_candidates = True
    mcp_tool_names = True

    def __init__(self) -> None:
        super().__init__()
        self._main_ids: set[str] | None = None
        self._children_of: dict[Path, dict[str, tuple[Path, dict]]] = {}

    def root(self) -> Path:
        env = os.environ.get(self.env_var)
        if env:
            return Path(env)
        if os.environ.get("CLAUDE_CONFIG_DIR") and not os.environ.get("AGENT_LOGS_HOME"):
            return Path(os.environ["CLAUDE_CONFIG_DIR"])
        return home() / ".claude"

    def places(self) -> list[Path]:
        return [self.root() / "projects"]

    # ------------------------------------------------------------ discovery

    def _main_files(self) -> Iterator[Path]:
        for proj in list_dir(self.root() / "projects"):
            if not proj.is_dir():
                continue
            for f in list_dir(proj):
                if f.is_file() and f.name.endswith(".jsonl") and ".orphaned-" not in f.name:
                    yield f

    def detect(self) -> list[SourceInfo]:
        root = self.root()
        projects = root / "projects"
        files = list(self._main_files())
        last = max((m for m in (mtime(f) for f in files) if m), default=None)
        out = [
            SourceInfo(
                self.name,
                "projects",
                str(projects),
                projects.is_dir(),
                len(files),
                last,
                note=f"root via {self.env_var} / CLAUDE_CONFIG_DIR / ~/.claude",
            )
        ]
        hist = root / "history.jsonl"
        out.append(
            SourceInfo(
                self.name,
                "history",
                str(hist),
                hist.is_file(),
                None,
                mtime(hist),
                note="prompt history only; not read",
            )
        )
        return out

    def iter_sessions(self, filters: Filters) -> Iterator[Session]:
        for f in self._main_files():
            if filters.since:
                m = mtime(f)
                if m and m < filters.since:
                    continue
            s = self._summarize(f, Session(id=f.stem, tool=self.name, source="main"))
            if s:
                yield s
            sub_dir = f.with_suffix("") / "subagents"
            for sf in walk_files(sub_dir, suffixes=(".jsonl",)):
                if not sf.name.startswith("agent-"):
                    continue  # journal.jsonl etc.
                if filters.since:
                    m = mtime(sf)
                    if m and m < filters.since:
                        continue
                meta = read_json(sf.with_name(sf.stem + ".meta.json")) or {}
                sub = Session(
                    id=sf.stem[len("agent-") :],
                    tool=self.name,
                    source="workflow" if "workflows" in sf.parts else "subagent",
                    parent_id=f.stem,
                    title=meta.get("description") if isinstance(meta, dict) else None,
                    model=meta.get("model") if isinstance(meta, dict) else None,
                )
                s2 = self._summarize(sf, sub)
                if s2:
                    yield s2

    def _summarize(self, path: Path, s: Session) -> Session | None:
        s.path = str(path)
        s.ref = path
        msgs = calls = 0
        tok: dict[str, int | None] = dict.fromkeys(
            ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")
        )
        ai_title = custom_title = None
        entrypoints: dict[str, None] = {}
        try:
            for rec, ev in self._walk(path):
                t = rec.get("type")
                if t == "ai-title":
                    ai_title = rec.get("aiTitle") or ai_title
                elif t == "custom-title":
                    custom_title = rec.get("customTitle") or custom_title
                elif (
                    t == "cost-state"
                    and s.source == "main"
                    and isinstance(rec.get("totalCostUSD"), (int, float))
                ):
                    s.cost = float(rec["totalCostUSD"])
                if rec.get("entrypoint"):
                    entrypoints[str(rec["entrypoint"])] = None
                if s.cwd is None and rec.get("cwd") and t in ("user", "attachment", "assistant"):
                    s.cwd = rec["cwd"]
                ts = parse_ts(rec.get("timestamp"))
                if ts:
                    s.started_at = ts if s.started_at is None or ts < s.started_at else s.started_at
                    s.ended_at = ts if s.ended_at is None or ts > s.ended_at else s.ended_at
                if ev is None:
                    continue
                if ev.kind == "message" and ev.role in ("user", "assistant"):
                    msgs += 1
                elif ev.kind == "tool_call":
                    calls += 1
                if ev.model:
                    s.model = ev.model
                for k in tok:
                    v = getattr(ev, k)
                    if v is not None:
                        tok[k] = (tok[k] or 0) + v
        except OSError as exc:
            self.warn(f"{path}: {exc}", file=path)
            return None
        set_origin(s, entrypoints, _ORIGINS)
        s.title = custom_title or ai_title or s.title
        s.project = normalize_path(s.cwd)
        s.message_count, s.tool_call_count = msgs, calls
        for k, v in tok.items():
            setattr(s, k, v)
        return s

    # ------------------------------------------------------------ events

    def iter_events(self, session: Session) -> Iterator[Event]:
        path = session.ref if isinstance(session.ref, Path) else Path(session.path or "")
        for _rec, ev in self._walk(path, session_id=session.id):
            if ev is not None:
                yield ev

    def _walk(
        self, path: Path, session_id: str | None = None
    ) -> Iterator[tuple[dict[str, Any], Event | None]]:
        """Yield ``(record, event-or-None)``. Assistant events of one ``message.id`` are
        buffered so its usage lands once, on the first event of that response."""
        sid = session_id or path.stem.removeprefix("agent-")
        tool_names: dict[str, str] = {}
        counted: set[str] = set()
        buf: list[tuple[dict, Event]] = []
        buf_id: str | None = None
        buf_usage: dict | None = None

        def flush() -> Iterator[tuple[dict, Event | None]]:
            nonlocal buf, buf_id, buf_usage
            if buf and buf_id and buf_id not in counted and isinstance(buf_usage, dict):
                counted.add(buf_id)
                e = buf[0][1]
                e.tokens_in = _int(buf_usage.get("input_tokens"))
                e.tokens_out = _int(buf_usage.get("output_tokens"))
                e.tokens_cache_read = _int(buf_usage.get("cache_read_input_tokens"))
                e.tokens_cache_write = _int(buf_usage.get("cache_creation_input_tokens"))
            yield from buf
            buf, buf_id, buf_usage = [], None, None

        for rec in iter_jsonl(path, skip_if_contains=_SKIP_LINES):
            t = rec.get("type")
            msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
            if t == "assistant":
                mid = msg.get("id") or rec.get("requestId") or rec.get("uuid")
                if mid != buf_id:
                    yield from flush()
                    buf_id = mid
                if isinstance(msg.get("usage"), dict):
                    buf_usage = msg["usage"]
                events = list(self._assistant_events(rec, msg, sid, tool_names))
                if not events:
                    yield rec, None
                buf.extend((rec, e) for e in events)
                continue
            yield from flush()
            if t in _IGNORED:
                yield rec, None
                continue
            events = list(self._other_events(rec, t, msg, sid, tool_names))
            if not events:
                yield rec, None
            for e in events:
                yield rec, e
        yield from flush()

    def _assistant_events(self, rec, msg, sid, tool_names) -> Iterator[Event]:
        ts = parse_ts(rec.get("timestamp"))
        model = msg.get("model")
        if model == "<synthetic>":
            model = None
        content = msg.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
        for b in blocks:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            base = dict(
                session_id=sid, tool=self.name, ts=ts, role="assistant", model=model, raw=rec
            )
            if bt == "text":
                yield Event(kind="message", text=text_of(b.get("text")), **base)
            elif bt in ("thinking", "redacted_thinking"):
                yield Event(kind="reasoning", text=text_of(b.get("thinking")), **base)
            elif bt in ("tool_use", "server_tool_use"):
                if b.get("id") and b.get("name"):
                    tool_names[b["id"]] = b["name"]
                yield Event(
                    kind="tool_call",
                    tool_name=b.get("name"),
                    call_id=b.get("id"),
                    text=dumps_compact(b.get("input")) if b.get("input") is not None else None,
                    **base,
                )

    def _other_events(self, rec, t, msg, sid, tool_names) -> Iterator[Event]:
        ts = parse_ts(rec.get("timestamp"))
        base = dict(session_id=sid, tool=self.name, ts=ts, raw=rec)
        if t == "user":
            content = msg.get("content")
            meta = bool(rec.get("isMeta"))
            if isinstance(content, str):
                yield Event(
                    role="system" if meta else "user",
                    kind="system" if meta else "message",
                    text=content,
                    **base,
                )
                return
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    yield Event(
                        role="system" if meta else "user",
                        kind="system" if meta else "message",
                        text=b.get("text"),
                        **base,
                    )
                elif b.get("type") == "tool_result":
                    cid = b.get("tool_use_id")
                    text = text_of(b.get("content"))
                    yield Event(
                        role="tool",
                        kind="tool_result",
                        call_id=cid,
                        tool_name=tool_names.get(cid),
                        text=text,
                        ok=_worked(rec, b, text),
                        **base,
                    )
        elif t == "system":
            sub = rec.get("subtype")
            if sub == "turn_duration":
                yield Event(role="system", kind="turn_end", text=None, **base)
            elif sub == "compact_boundary":
                yield Event(role="system", kind="summary", text="compact boundary", **base)
            else:
                yield Event(
                    role="system", kind="system", text=text_of(rec.get("content")) or sub, **base
                )
        elif t == "summary":
            yield Event(role="system", kind="summary", text=text_of(rec.get("summary")), **base)
        elif t == "cost-state":
            cost = rec.get("totalCostUSD")
            yield Event(
                role=None,
                kind="usage",
                text="cost-state (cumulative)",
                cost=float(cost) if isinstance(cost, (int, float)) else None,
                **base,
            )
        elif t:
            yield Event(role=None, kind="raw", text=None, **base)

    # ------------------------------------------------------------ activities

    def iter_skill_candidates(self, session: Session) -> Iterator[tuple[str, datetime | None]]:
        path = session.ref if isinstance(session.ref, Path) else Path(session.path or "")
        for rec in iter_jsonl(path, only_if_contains=('"skill_listing"',)):
            a = rec.get("attachment")
            if not isinstance(a, dict) or a.get("type") != "skill_listing":
                continue
            names = a.get("names")
            for name in names if isinstance(names, list) else []:
                if _str(name):
                    yield name, parse_ts(rec.get("timestamp"))

    def iter_activities(self, session: Session) -> Iterator[Activity]:
        path = session.ref if isinstance(session.ref, Path) else Path(session.path or "")
        is_main = session.source == "main"
        children = self._children(_subagents_dir(path, is_main))
        by_call = {m["toolUseId"]: cid for cid, (_p, m) in children.items() if m.get("toolUseId")}
        own_meta = {} if is_main else children.get(session.id, (path, {}))[1]

        call_ids: set[str] = set()
        linked: set[str] = set()
        calls: dict[str, Activity] = {}  # Skill / Agent calls by tool_use id
        noticed: set[str] = set()
        out: list[Activity] = []
        stop_infos: list[tuple[dict, Any, tuple]] = []
        stop_outcomes: dict[str, list[Activity]] = {}

        def new(kind: str, rec: dict, key: tuple, **values) -> Activity:
            return Activity(
                session_id=session.id,
                tool=self.name,
                kind=kind,
                ts=parse_ts(rec.get("timestamp")),
                key=key,
                **values,
            )

        for rec in iter_jsonl(path, skip_if_contains=_SKIP_LINES, only_if_contains=_ACTIVITY_LINES):
            t = rec.get("type")
            msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
            content = msg.get("content")
            blocks = (
                [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            )
            copied = self._is_copy(rec, session.id)
            if t == "assistant":
                for b in blocks:
                    cid = b.get("id")
                    if b.get("type") != "tool_use" or not isinstance(cid, str):
                        continue
                    call_ids.add(cid)
                    # A fork child starts with a copy of the call that launched it.
                    if copied or cid == own_meta.get("toolUseId") or cid in calls:
                        continue
                    if b.get("name") not in ("Skill", "Agent"):
                        continue
                    child = by_call.get(cid)
                    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                    if b["name"] == "Skill":
                        kind, name = "skill", inp.get("skill")
                    else:
                        kind, name = "subagent", inp.get("subagent_type")
                        if not name and child:
                            name = children[child][1].get("agentType")
                    calls[cid] = new(
                        kind,
                        rec,
                        ("call", cid),
                        name=_str(name),
                        trigger="model",
                        call_id=cid,
                        child_id=child,
                    )
            elif t == "user":
                for b in blocks:
                    if b.get("type") == "tool_result":
                        denial = self._tool_result(rec, b, calls, children)
                        if denial and not copied:
                            tool, command = denial
                            cid = b.get("tool_use_id")
                            out.append(
                                new(
                                    "hook",
                                    rec,
                                    (cid, "PreToolUse", command),
                                    name=script_name(command),
                                    trigger=f"PreToolUse:{tool}",
                                    status="blocked",
                                    call_id=cid,
                                )
                            )
                if not copied:
                    found = _command_skill(rec, content, blocks, in_child=not is_main)
                    if found:
                        out.append(
                            new(
                                "skill",
                                rec,
                                ("record", _record_id(rec)),
                                name=found[0],
                                trigger=found[1],
                            )
                        )
            elif t == "queue-operation":
                _apply_notice(rec.get("content"), calls, noticed)
            elif copied:
                continue
            elif t == "attachment":
                a = rec.get("attachment")
                if not isinstance(a, dict) or a.get("type") not in _HOOK_STATUS:
                    continue
                event, use_id = _str(a.get("hookEvent")), a.get("toolUseID")
                error = a.get("blockingError")
                command = a.get("command") or (
                    error.get("command") if isinstance(error, dict) else None
                )
                label = _str(a.get("hookName"))
                act = new(
                    "hook",
                    rec,
                    (use_id, event, command),
                    name=script_name(command),
                    trigger=label if label and event and label.startswith(event) else event,
                    status=_HOOK_STATUS[a["type"]],
                    duration_ms=_int(a.get("durationMs")),
                    call_id=use_id if event and "ToolUse" in event else None,
                )
                if event == "Stop":
                    stop_outcomes.setdefault(use_id, []).append(act)
                else:
                    out.append(act)
            elif t == "system" and rec.get("subtype") == "stop_hook_summary":
                infos = rec.get("hookInfos")
                for i, info in enumerate(infos if isinstance(infos, list) else []):
                    if isinstance(info, dict):
                        stop_infos.append((rec, info, (rec.get("toolUseID"), "Stop", i)))

        yield from calls.values()
        yield from out
        yield from self._stop_hooks(stop_infos, stop_outcomes, new)
        if is_main:
            linked.update(a.child_id for a in calls.values() if a.child_id)
            yield from self._unlinked_children(session, children, call_ids, linked)

    @staticmethod
    def _tool_result(rec, block, calls, children) -> tuple[str, str | None] | None:
        """Complete the matching call; return ``(tool, command)`` when a hook denied it."""
        denied = None
        if block.get("is_error"):
            # Tool output can quote the same text, hence both conditions.
            m = _HOOK_DENIAL.match(text_of(block.get("content")) or "")
            denied = (m.group(1), m.group(2)) if m else None
        act = calls.get(block.get("tool_use_id"))
        if act is None:
            return denied
        result = rec.get("toolUseResult")
        result = result if isinstance(result, dict) else {}
        if denied:
            act.status = "blocked"
        elif block.get("is_error"):
            act.status = (
                "error" if _worked(rec, block, text_of(block.get("content"))) is False else None
            )
        elif act.kind == "skill":
            act.status = "error" if result.get("success") is False else "ok"
        elif result.get("status") == "completed":
            act.status = "ok"
        if act.kind == "subagent":
            act.name = act.name or _str(result.get("agentType"))
            act.duration_ms = _int(result.get("totalDurationMs"))
            act.tokens_total = _int(result.get("totalTokens"))
        if act.child_id is None and result.get("agentId") in children:
            act.child_id = result["agentId"]
        return denied

    @staticmethod
    def _stop_hooks(infos, outcomes, new) -> Iterator[Activity]:
        """One activity per hook in each summary, with the outcome from its attachment."""
        rows = []
        for rec, info, key in infos:
            command = info.get("command")
            act = new(
                "hook",
                rec,
                key,
                name=script_name(command),
                trigger="Stop",
                status="ok",
                duration_ms=_int(info.get("durationMs")),
            )
            left = outcomes.get(key[0], [])
            hit = next((o for o in left if o.key[2] == command), None)
            if hit:
                left.remove(hit)
                act.status = hit.status
            rows.append((act, hit))
        for act, hit in rows:
            left = outcomes.get(act.key[0])
            # The summary can show a hook's status message in place of its command.
            if left and hit is None and act.name is None:
                other = left.pop(0)
                act.name, act.status = other.name, other.status
            yield act
        for left in outcomes.values():
            yield from left

    def _unlinked_children(self, session, children, call_ids, linked) -> Iterator[Activity]:
        """Children no call accounts for: workflow agents, ``context: fork`` skills run as
        a slash command, and children whose call is not in the log."""
        rest = {cid: v for cid, v in children.items() if cid not in linked}
        if any(m.get("toolUseId") and m["toolUseId"] not in call_ids for _p, m in rest.values()):
            for p, meta in children.values():  # calls made by the children themselves
                call_ids |= _tool_use_ids(p) - {meta.get("toolUseId") if meta.get("isFork") else ""}
        for cid, (p, meta) in rest.items():
            if meta.get("toolUseId") in call_ids:
                continue
            whole_turn = bool(meta.get("isWholeTurn"))
            workflow = bool(meta.get("inWorkflowRun")) or "workflows" in p.parts
            ts = skill = None
            for rec in iter_jsonl(p, skip_if_contains=_SKIP_LINES):
                ts = ts or parse_ts(rec.get("timestamp"))
                skill = skill or _str(rec.get("attributionSkill"))
                if ts and (skill or not whole_turn):
                    break
            yield Activity(
                session_id=session.id,
                tool=self.name,
                kind="skill" if whole_turn else "subagent",
                ts=ts,
                name=skill if whole_turn else _str(meta.get("agentType")),
                trigger="user" if whole_turn else "workflow" if workflow else None,
                child_id=cid,
                key=("child", cid),
            )

    def _children(self, directory: Path) -> dict[str, tuple[Path, dict]]:
        """``agent id -> (transcript, meta)`` for every existing child under ``directory``.
        Read from disk, not from the filtered session list, so none is missed."""
        if directory not in self._children_of:
            found = {}
            for p in walk_files(directory, suffixes=(".jsonl",)):
                if p.name.startswith("agent-"):
                    meta = read_json(p.with_name(p.stem + ".meta.json"))
                    found[p.stem[len("agent-") :]] = (p, meta if isinstance(meta, dict) else {})
            self._children_of[directory] = found
        return self._children_of[directory]

    def _is_copy(self, rec: dict, session_id: str) -> bool:
        origin = rec.get("forkedFrom")
        origin_id = origin.get("sessionId") if isinstance(origin, dict) else None
        if not origin_id or origin_id == session_id:
            return False
        if self._main_ids is None:
            self._main_ids = {f.stem for f in self._main_files()}
        return origin_id in self._main_ids


def _subagents_dir(path: Path, is_main: bool) -> Path:
    if is_main:
        return path.with_suffix("") / "subagents"
    # Nested children and workflow agents share the main session's directory.
    return next((p for p in path.parents if p.name == "subagents"), path.parent)


def _tool_use_ids(path: Path) -> set[str]:
    ids = set()
    for rec in iter_jsonl(path, skip_if_contains=_SKIP_LINES, only_if_contains=('"tool_use"',)):
        msg = rec.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and isinstance(b.get("id"), str):
                ids.add(b["id"])
    return ids


def _command_skill(rec, content, blocks, *, in_child: bool) -> tuple[str, str] | None:
    """``(name, trigger)`` for a skill run as a slash command or preloaded by a subagent.
    Built-in commands start with ``<command-name>`` instead and are not skills."""
    if not rec.get("isMeta"):
        if not (isinstance(content, str) and content.startswith("<command-message>")):
            return None
        m = _COMMAND_NAME.search(content)
        return (m.group(1), "user") if m else None
    if not in_child:
        return None
    text = content if isinstance(content, str) else text_of(blocks[:1]) or ""
    if not text.startswith("<command-") or "<skill-format>true</skill-format>" not in text:
        return None
    m = _COMMAND_NAME.search(text)
    return (m.group(1), "preload") if m else None


def _apply_notice(text: Any, calls: dict[str, Activity], noticed: set[str]) -> None:
    """Outcome of a background subagent from its first completion notice."""
    if not isinstance(text, str) or not text.startswith("<task-notification>"):
        return
    # The agent's own answer sits inside <result> and may contain the same tags.
    head, _, _ = text.partition("<result>")
    tail = text.rpartition("</result>")[2]
    call = re.search(r"<tool-use-id>([^<]+)</tool-use-id>", head)
    status = re.search(r"<status>(\w+)</status>", head)
    act = calls.get(call.group(1)) if call else None
    if act is None or act.kind != "subagent" or not status or act.call_id in noticed:
        return
    noticed.add(act.call_id)
    act.status = _NOTICE_STATUS.get(status.group(1))
    for name, tag in (("tokens_total", "subagent_tokens"), ("duration_ms", "duration_ms")):
        m = re.search(rf"<{tag}>(\d+)</{tag}>", tail)
        if m:
            setattr(act, name, int(m.group(1)))


def _worked(rec: dict, block: dict, text: str | None) -> bool | None:
    """Outcome of a ``tool_result``; ``None`` when the call was refused."""
    if not block.get("is_error"):
        return True
    refused = rec.get("toolDenialKind") or _REFUSED.match(text or "")
    return None if refused or _HOOK_DENIAL.match(text or "") else False


def _record_id(rec: dict) -> Any:
    origin = rec.get("forkedFrom")
    return (origin.get("messageUuid") if isinstance(origin, dict) else None) or rec.get("uuid")


def _str(v: Any) -> str | None:
    return v if isinstance(v, str) and v else None


def _int(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
