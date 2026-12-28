"""Aggregation over sessions, tool calls, and uses of skills, subagents and hooks."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Any

from agent_logs.activity import iter_activities, supporting
from agent_logs.adapters.base import Adapter
from agent_logs.model import Activity, Filters, Session
from agent_logs.query import filter_sessions, iter_events, iter_sessions

ACTIVITY_KEYS = ("skill", "subagent", "hook")
TOOL_KEYS = ("tool-name", "mcp-server")
GROUP_KEYS = (
    "tool",
    "project",
    "model",
    "day",
    "month",
    "source",
    "origin",
    "device",
    *TOOL_KEYS,
    *ACTIVITY_KEYS,
)
TAG_PREFIX = "tag:"  # by="tag:<key>"
_TOKEN_FIELDS = ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")
_MCP_NAME = re.compile(r"mcp__(.+?)__.+", re.S)


class _Sums:
    def add_num(self, name: str, value: Any) -> None:
        if value is None:
            return
        cur = getattr(self, name)
        setattr(self, name, value if cur is None else cur + value)


@dataclass
class Bucket(_Sums):
    key: str
    sessions: int = 0
    messages: int = 0
    tool_calls: int = 0
    tokens_in: int | None = None
    tokens_out: int | None = None
    tokens_cache_read: int | None = None
    tokens_cache_write: int | None = None
    cost: float | None = None
    outcomes: int | None = None  # calls whose outcome is known; None when not grouped by tool
    failures: int | None = None  # None when no outcome is known
    _seen: set = field(default_factory=set, repr=False)

    def add_outcome(self, ok: bool) -> None:
        self.outcomes = (self.outcomes or 0) + 1
        self.failures = (self.failures or 0) + (not ok)

    def to_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if not k.startswith("_")}
        if d["cost"] is not None:
            d["cost"] = round(d["cost"], 6)
        if d["outcomes"] is None:
            del d["outcomes"], d["failures"]
        return d


def _session_key(s: Session, by: str) -> str:
    if by == "tool":
        return s.tool
    if by == "source":
        return f"{s.tool}/{s.source or '-'}"
    if by == "origin":
        return s.origin or "(unknown)"
    if by == "device":
        return s.device or "(unknown)"
    if by.startswith(TAG_PREFIX):
        return s.tags.get(by[len(TAG_PREFIX) :], "(none)")
    if by == "project":
        return s.project or s.cwd or "(unknown)"
    if by == "model":
        return s.model or "(unknown)"
    ts = s.started_at or s.ended_at
    if ts is None:
        return "(unknown)"
    local = ts.astimezone()
    return local.strftime("%Y-%m-%d" if by == "day" else "%Y-%m")


def _call_key(tool: str, name: str | None, by: str) -> str | None:
    if by == "mcp-server":
        m = _MCP_NAME.fullmatch(name or "")
        return f"{tool}:{m.group(1)}" if m else None
    return f"{tool}:{name or '(unknown)'}"


def aggregate(adapters: list[Adapter], f: Filters, by: str) -> list[Bucket]:
    buckets: dict[str, Bucket] = {}

    if by == "mcp-server":
        adapters = [a for a in adapters if a.mcp_tool_names]
    sessions: Iterable[Session] = iter_sessions(adapters, f)
    if by in TOOL_KEYS:
        for s in sessions:
            waiting: dict[str, Bucket] = {}  # call id -> bucket, until its result
            for e in iter_events(s, f, outcomes=True):
                if e.kind == "tool_result":
                    b = waiting.pop(e.call_id or "", None)
                elif e.kind == "tool_call" and (key := _call_key(s.tool, e.tool_name, by)):
                    b = buckets.setdefault(key, Bucket(key, outcomes=0))
                    b.tool_calls += 1
                    b._seen.add((s.tool, s.id))
                    b.sessions = len(b._seen)
                    if e.call_id:
                        waiting[e.call_id] = b
                else:
                    continue
                if b and e.ok is not None:
                    b.add_outcome(e.ok)
    else:
        for s in sessions:
            key = _session_key(s, by)
            b = buckets.setdefault(key, Bucket(key))
            b.sessions += 1
            b.messages += s.message_count or 0
            b.tool_calls += s.tool_call_count or 0
            for name in _TOKEN_FIELDS:
                b.add_num(name, getattr(s, name))
            b.add_num("cost", s.cost)
    return sorted(buckets.values(), key=lambda b: (-b.sessions, -b.tool_calls, b.key))


def totals(buckets: list[Bucket]) -> Bucket:
    t = Bucket("TOTAL")
    for b in buckets:
        t.sessions += b.sessions
        t._seen |= b._seen
    if t._seen:  # tool-name grouping: a session using several tools counts once
        t.sessions = len(t._seen)
    for b in buckets:
        t.messages += b.messages
        t.tool_calls += b.tool_calls
        for name in (*_TOKEN_FIELDS, "cost", "outcomes", "failures"):
            t.add_num(name, getattr(b, name))
    return t


# ------------------------------------------------------------ skills, subagents, hooks


@dataclass
class ActivityBucket(_Sums):
    """Uses under one name. ``to_dict`` keeps only the fields that fit the kind."""

    key: str
    kind: str
    uses: int = 0
    triggers: Counter = field(default_factory=Counter)
    inferred: int = 0
    blocked: int = 0
    outcomes: int = 0  # uses whose outcome is known
    failures: int | None = None  # None when no outcome is known
    last_used: datetime | None = None
    children: int = 0  # child runs the token columns cover
    tokens_total: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    tokens_cache_read: int | None = None
    tokens_cache_write: int | None = None
    child_tool_calls: int | None = None
    sessions: set = field(default_factory=set)
    durations: list[int] = field(default_factory=list)

    def add(self, act: Activity) -> None:
        self.uses += 1
        self.sessions.add((act.tool, act.session_id))
        self.triggers[act.trigger or "unknown"] += 1
        self.inferred += act.evidence == "inferred"
        self.blocked += act.status == "blocked"
        if act.status:
            self.outcomes += 1
            self.failures = (self.failures or 0) + (act.status == "error")
        if act.ts and (self.last_used is None or act.ts > self.last_used):
            self.last_used = act.ts

    def merge(self, other: ActivityBucket) -> None:
        self.sessions |= other.sessions
        self.triggers += other.triggers
        self.durations += other.durations
        for name in ("uses", "inferred", "blocked", "outcomes", "failures", "children"):
            self.add_num(name, getattr(other, name))
        for name in ("tokens_total", *_TOKEN_FIELDS, "child_tool_calls"):
            self.add_num(name, getattr(other, name))
        self.last_used = max(filter(None, (self.last_used, other.last_used)), default=None)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"key": self.key, "sessions": len(self.sessions), "uses": self.uses}
        if self.kind == "skill":
            d |= {"triggers": dict(self.triggers.most_common()), "inferred": self.inferred}
        if self.kind == "hook":
            d["blocked"] = self.blocked
        d |= {"outcomes": self.outcomes, "failures": self.failures}
        if self.kind == "subagent":
            d["children"] = self.children
            for name in ("tokens_total", *_TOKEN_FIELDS, "child_tool_calls"):
                d[name] = getattr(self, name)
        if self.kind != "skill":
            times = self.durations
            d |= {
                "durations": len(times),
                "duration_ms_total": sum(times) if times else None,
                "duration_ms_median": round(median(times)) if times else None,
                "duration_ms_max": max(times, default=None),
            }
        d["last_used"] = _iso(self.last_used)
        return d


def _activity_key(act: Activity) -> str:
    if act.name:
        return f"{act.tool}:{act.name}"
    # Some hooks are recorded without a script name; the event is all there is.
    event = (act.trigger or "").partition(":")[0] if act.kind == "hook" else ""
    return f"{act.tool}:({event or 'unknown'})"


def aggregate_activities(adapters: list[Adapter], f: Filters, kind: str) -> list[ActivityBucket]:
    adapters = supporting(adapters, {kind})
    if not adapters:
        return []
    known: dict[tuple[str, str], Session] = {}

    def selected() -> Iterator[Session]:
        # A child can have another project, or start after --until: look it up in all.
        found = list(iter_sessions(adapters, Filters(tools=f.tools, since=f.since)))
        for s in found:
            known.setdefault((s.tool, s.id), s)
        return filter_sessions(iter(found), f)

    sessions = selected() if kind == "subagent" else iter_sessions(adapters, f)
    buckets: dict[str, ActivityBucket] = {}
    by_child: dict[tuple[str, str], tuple[ActivityBucket, list[int]]] = {}
    totals_ok = {a.name for a in adapters if a.subagent_totals}
    for act in iter_activities(adapters, f, sessions):
        if act.kind != kind:
            continue
        key = _activity_key(act)
        b = buckets.setdefault(key, ActivityBucket(key, kind))
        b.add(act)
        times = b.durations
        if kind == "subagent" and act.child_id:
            # Calls that resume a child share it: count the child once, under the first.
            times = by_child.setdefault((act.tool, act.child_id), (b, []))[1]
        elif kind == "subagent" and act.tool in totals_ok and act.tokens_total is not None:
            b.children += 1
            b.add_num("tokens_total", act.tokens_total)
        if act.duration_ms is not None:
            times.append(act.duration_ms)
    for child, (b, times) in by_child.items():
        _add_child(b, known.get(child), times)
    return sorted(buckets.values(), key=lambda b: (-b.uses, -len(b.sessions), b.key))


def _add_child(b: ActivityBucket, child: Session | None, times: list[int]) -> None:
    if times:
        b.durations.append(sum(times))
    elif child and child.started_at and child.ended_at:
        b.durations.append(round((child.ended_at - child.started_at).total_seconds() * 1000))
    if child is None:
        return
    b.add_num("child_tool_calls", child.tool_call_count)
    tokens = [v for name in _TOKEN_FIELDS if (v := getattr(child, name)) is not None]
    if tokens:
        b.children += 1
        b.add_num("tokens_total", sum(tokens))
        for name in _TOKEN_FIELDS:
            b.add_num(name, getattr(child, name))


def activity_totals(buckets: list[ActivityBucket], kind: str) -> ActivityBucket:
    t = ActivityBucket("TOTAL", kind)
    for b in buckets:
        t.merge(b)
    return t


# ------------------------------------------------------------ skills never used


@dataclass
class Candidate:
    key: str
    sessions: set = field(default_factory=set)
    last_listed: datetime | None = None

    def add(self, sessions: set, ts: datetime | None) -> None:
        self.sessions |= sessions
        if ts and (self.last_listed is None or ts > self.last_listed):
            self.last_listed = ts

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "sessions": len(self.sessions),
            "last_listed": _iso(self.last_listed),
        }


def unused_skills(adapters: list[Adapter], f: Filters) -> list[Candidate]:
    """Skills offered to the model in the selection without any recorded use in it."""
    adapters = [a for a in adapters if a.lists_skill_candidates]
    if not adapters:
        return []
    sessions = list(iter_sessions(adapters, f))
    found: dict[str, Candidate] = {}
    for s in sessions:
        adapter = s.adapter
        try:
            for name, ts in adapter.iter_skill_candidates(s):
                if ts and ((f.since and ts < f.since) or (f.until and ts > f.until)):
                    continue
                key = f"{s.tool}:{name}"
                found.setdefault(key, Candidate(key)).add({(s.tool, s.id)}, ts)
        except Exception as exc:  # noqa: BLE001
            adapter.warn(
                f"{s.id}: reading skill listings failed ({type(exc).__name__}: {exc})",
                kind="skill-listings",
                session=s.id,
            )
    used = {_activity_key(a) for a in iter_activities(adapters, f, sessions) if a.kind == "skill"}
    rows = [c for key, c in found.items() if key not in used]
    return sorted(rows, key=lambda c: (-len(c.sessions), c.key))


def candidate_totals(rows: list[Candidate]) -> Candidate:
    t = Candidate("TOTAL")
    for c in rows:
        t.add(c.sessions, c.last_listed)
    return t


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat().replace("+00:00", "Z") if dt else None
