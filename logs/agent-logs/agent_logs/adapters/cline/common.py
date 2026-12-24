"""Shared by both Cline storage systems: reading JSON, value conversion, titles, totals."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agent_logs.paths import is_link_like
from agent_logs.readers import read_json

_SECRET_NAMES = {"secrets.json", "providers.json", "globalState.json"}
_TITLE_LEN = 80
TOK_KEYS = ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")


def load_json(path: Path, warn: Callable[[str], None]) -> Any:
    """read_json with one retry (files are rewritten whole while a task runs)."""
    if path.name in _SECRET_NAMES or is_link_like(path):
        return None
    data = read_json(path)
    if data is None:
        data = read_json(path)
    if data is None:
        warn(f"{path}: unreadable JSON")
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
