"""Shared by both Cline storage systems: reading JSON, value conversion, titles, totals."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_logs.model import Event, Session
from agent_logs.paths import is_link_like
from agent_logs.readers import read_json

_SECRET_NAMES = {"secrets.json", "providers.json", "globalState.json"}
_TITLE_LEN = 80
_SUM_KEYS = ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write", "cost")


def load_json(path: Path, warn: Callable[..., None]) -> Any:
    """read_json with one retry (files are rewritten whole while a task runs)."""
    if path.name in _SECRET_NAMES or is_link_like(path):
        return None
    data = read_json(path)
    if data is None:
        data = read_json(path)
    if data is None:
        warn(f"{path}: unreadable JSON", file=path)
    return data


def loads(text: Any) -> Any:
    if not isinstance(text, str) or not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def title_of(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    line = value.strip().splitlines()[0].strip() if value.strip() else ""
    if not line:
        return None
    return line if len(line) <= _TITLE_LEN else line[: _TITLE_LEN - 1] + "…"


def volume(d: dict[str, Any]) -> int:
    return sum(d.get(k) or 0 for k in ("tokens_in", "tokens_out"))


def to_int(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def uncached(total, cache_read) -> int | None:
    """SDK ``inputTokens`` includes ``cacheReadTokens`` (observed in real data); the
    normalized ``tokens_in`` excludes cache reads like the other adapters."""
    t, c = to_int(total), to_int(cache_read)
    if t is not None and c is not None and t >= c:
        return t - c
    return t


def to_float(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


@dataclass
class EventTally:
    messages: int = 0
    tool_calls: int = 0
    model: str | None = None  # first model recorded on an event
    title: str | None = None  # from the first user message that has text
    sums: dict[str, Any] = field(default_factory=lambda: dict.fromkeys(_SUM_KEYS))

    def add(self, ev: Event) -> None:
        if ev.kind == "message" and ev.role in ("user", "assistant"):
            self.messages += 1
            if self.title is None and ev.role == "user":
                self.title = title_of(ev.text)
        elif ev.kind == "tool_call":
            self.tool_calls += 1
        self.model = self.model or ev.model
        for k in _SUM_KEYS:
            v = getattr(ev, k)
            if v is not None:
                self.sums[k] = (self.sums[k] or 0) + v


def tally_events(session: Session, events: Iterable[Event]) -> EventTally:
    """Set the counts and widen the time range of ``session``. The title, model and totals
    are only returned: the two formats decide differently whether to use them."""
    tally = EventTally()
    for ev in events:
        tally.add(ev)
        if ev.ts:
            session.started_at = min(session.started_at or ev.ts, ev.ts)
            session.ended_at = max(session.ended_at or ev.ts, ev.ts)
    session.message_count, session.tool_call_count = tally.messages, tally.tool_calls
    return tally


def set_totals(session: Session, totals: dict[str, Any]) -> None:
    for k, v in totals.items():
        setattr(session, k, v)
