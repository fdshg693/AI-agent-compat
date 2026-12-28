"""Cross-adapter iteration, filtering and search."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone

from agent_logs.adapters.base import Adapter
from agent_logs.model import Event, Filters, Session
from agent_logs.paths import project_matches

_OLDEST = datetime(1970, 1, 1, tzinfo=timezone.utc)


def session_in_range(s: Session, f: Filters) -> bool:
    start = s.started_at or s.ended_at
    end = s.ended_at or s.started_at
    if f.since and (end < f.since if end else not f.undated):
        return False
    return not (f.until and (start is None or start > f.until))


def filter_sessions(sessions: Iterable[Session], f: Filters) -> Iterator[Session]:
    for s in sessions:
        if f.tools and s.tool not in f.tools:
            continue
        if f.devices and s.device not in f.devices:
            continue
        if not session_in_range(s, f):
            continue
        if not project_matches(s.project or s.cwd, f.project):
            continue
        if f.origins and f.origins.isdisjoint(s.origins):
            continue
        if f.tags and not all(k in s.tags if v is None else s.tags.get(k) == v for k, v in f.tags):
            continue
        yield s


def with_inherited(adapter: Adapter, sessions: Iterable[Session]) -> Iterator[Session]:
    """Set the adapter, add the tags, and give subagents the tags and the missing origin of their parent. A
    session that only names a parent (a fork) gets neither. Runs before any filter, so a parent is
    found even when it is filtered out."""
    known: dict[str, Session | None] = {}

    def fill(s: Session) -> Session:
        s.adapter, s.device = adapter, adapter.device
        known[s.id] = s  # before looking up: a broken log could link in a circle
        s.tags = dict(adapter.tags.get(s.id, {}))
        if s.is_subagent and s.parent_id and (s.origin is None or adapter.tags):
            parent = parent_of(s)
            inherited = parent.tags if parent else adapter.tags.get(s.parent_id, {})
            s.tags = {**inherited, **s.tags}
            if parent is not None and s.origin is None:
                s.origin, s.origin_raw, s.origins = parent.origin, parent.origin_raw, parent.origins
        return s

    def parent_of(s: Session) -> Session | None:
        if s.parent_id not in known:
            try:
                parent = adapter.parent_session(s)
            except Exception as exc:  # noqa: BLE001
                adapter.warn(
                    f"{s.id}: reading its parent failed ({type(exc).__name__}: {exc})",
                    kind="parent",
                    session=s.id,
                )
                parent = None
            known[s.parent_id] = parent
            if parent is not None:
                fill(parent)
        return known[s.parent_id]

    for s in sessions:
        yield fill(s)


def iter_sessions(adapters: list[Adapter], f: Filters) -> Iterator[Session]:
    """Sessions of every adapter; an adapter crash becomes a warning."""
    yield from filter_sessions(_listed(adapters, f), f)


def _listed(adapters: list[Adapter], f: Filters) -> Iterator[Session]:
    """Before the exact filters. A session found in two places is read from the first one, or
    with copies among them, from the one that ended last."""
    if any(a.is_copy for a in adapters):
        yield from _newest(adapters, f)
        return
    owner: dict[tuple[str, str], Adapter] = {}
    for a in adapters:
        try:
            for s in with_inherited(a, a.iter_sessions(f)):
                if owner.setdefault((s.tool, s.id), a) is a:
                    yield s
        except Exception as exc:  # noqa: BLE001
            a.warn(f"listing failed ({type(exc).__name__}: {exc})", kind="list")


def _newest(adapters: list[Adapter], f: Filters) -> Iterator[Session]:
    best: dict[tuple[str, str], tuple[tuple, Session]] = {}
    for a in adapters:
        try:
            found = a.iter_sessions(f)
            # A stored session already has what it inherited.
            for s in found if a.is_copy else with_inherited(a, found):
                if a.is_copy:
                    s.adapter = a
                # Not one of the exact filters: asked for a device, show what that one has,
                # even when the session went on elsewhere.
                if f.devices and s.device not in f.devices:
                    continue
                rank = (s.ended_at or s.started_at or _OLDEST, *a.preference(s))
                key = s.tool, s.id
                if key not in best or rank > best[key][0]:
                    best[key] = rank, s
        except Exception as exc:  # noqa: BLE001
            a.warn(f"listing failed ({type(exc).__name__}: {exc})", kind="list")
    for _rank, s in best.values():
        yield s


def iter_events(s: Session, f: Filters | None = None, *, outcomes: bool = False) -> Iterator[Event]:
    """``outcomes`` also fills ``Event.ok`` where that takes extra reading."""
    adapter: Adapter = s.adapter
    try:
        for e in adapter.iter_tool_events(s) if outcomes else adapter.iter_events(s):
            if f is not None:
                if f.role and e.role != f.role:
                    continue
                if f.since and e.ts and e.ts < f.since:
                    continue
                if f.until and e.ts and e.ts > f.until:
                    continue
            yield e
    except Exception as exc:  # noqa: BLE001
        adapter.warn(
            f"{s.id}: reading events failed ({type(exc).__name__}: {exc})",
            kind="events",
            session=s.id,
        )


def find_session(
    adapters: list[Adapter], ref: str, devices: set[str] | None = None
) -> Session | None:
    """Resolve ``<id>``, an id prefix, or ``<tool>:<id>``. Exact match wins over prefix."""
    tool = None
    if ":" in ref:
        head, tail = ref.split(":", 1)
        if head in {a.name for a in adapters}:
            tool, ref = head, tail
    prefix_hits: list[Session] = []
    f = Filters(devices=devices)
    for s in filter_sessions(_listed([a for a in adapters if not tool or a.name == tool], f), f):
        if s.id == ref:
            return s
        if s.id.startswith(ref):
            prefix_hits.append(s)
    if len(prefix_hits) == 1:
        return prefix_hits[0]
    if len(prefix_hits) > 1:
        ids = ", ".join(f"{s.tool}:{s.id}" for s in prefix_hits[:5])
        raise LookupError(f"ambiguous session prefix {ref!r}: {ids}")
    return None


@dataclass
class Hit:
    session: Session
    event: Event
    snippet: str


class Matcher:
    def __init__(self, pattern: str, *, regex: bool, case_sensitive: bool) -> None:
        flags = 0 if case_sensitive else re.IGNORECASE
        self.rx = re.compile(pattern if regex else re.escape(pattern), flags)

    def find(self, text: str | None) -> re.Match | None:
        return self.rx.search(text) if text else None


def snippet(text: str, m: re.Match, width: int) -> str:
    """``width`` characters of context around the match, one line."""
    half = max(width // 2, 10)
    start = max(m.start() - half, 0)
    end = min(m.end() + half, len(text))
    body = text[start:end].replace("\r", " ").replace("\n", " ⏎ ")
    return ("…" if start > 0 else "") + body + ("…" if end < len(text) else "")


def search(
    adapters: list[Adapter],
    f: Filters,
    matcher: Matcher,
    *,
    kinds: set[str] | None = None,
    width: int = 120,
) -> Iterator[Hit]:
    for s in iter_sessions(adapters, f):
        for e in iter_events(s, f):
            if kinds and e.kind not in kinds:
                continue
            for field_text in (e.text, e.tool_name):
                m = matcher.find(field_text)
                if m:
                    yield Hit(s, e, snippet(field_text, m, width))
                    break
