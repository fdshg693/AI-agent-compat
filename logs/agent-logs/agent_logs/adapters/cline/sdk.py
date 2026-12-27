"""SDK sessions (storage system A in the package docstring)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from agent_logs.adapters.base import set_origin
from agent_logs.adapters.cline.common import (
    EventTally,
    load_json,
    loads,
    set_totals,
    tally_events,
    title_of,
    to_float,
    to_int,
    uncached,
    volume,
)
from agent_logs.model import Activity, Event, Session
from agent_logs.paths import normalize_path
from agent_logs.readers import dumps_compact, open_sqlite, table_names, text_of
from agent_logs.timeutil import parse_ts


# ``subagent`` and ``unknown`` do not say where a session was started.
_ORIGINS = {"cli": "terminal", "vscode": "vscode", "unknown": None}
_REFUSED = "requires approval in a TTY session"


class SdkReader:
    def __init__(self, tool: str, warn: Callable[..., None]) -> None:
        self.tool = tool
        self.warn = warn

    def index_rows(self, db: Path) -> dict[str, dict[str, Any]]:
        try:
            with open_sqlite(db, mode="ro") as conn:
                if "sessions" not in table_names(conn):
                    return {}
                cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
                want = [
                    c
                    for c in (
                        "session_id",
                        "source",
                        "started_at",
                        "ended_at",
                        "model",
                        "cwd",
                        "workspace_root",
                        "prompt",
                        "metadata_json",
                        "messages_path",
                        "parent_session_id",
                        "parent_agent_id",
                        "agent_id",
                        "is_subagent",
                        "updated_at",
                    )
                    if c in cols
                ]
                if "session_id" not in want:
                    return {}
                rows = conn.execute(f"SELECT {', '.join(want)} FROM sessions").fetchall()
                return {r["session_id"]: dict(r) for r in rows if r["session_id"]}
        except Exception as exc:  # noqa: BLE001 - sqlite / copy errors
            self.warn(f"{db}: {exc}", kind="index", file=db)
            return {}

    def session(
        self,
        sid: str,
        meta: dict | None,
        row: dict | None,
        meta_path: Path | None,
        msgs_path: Path | None,
        *,
        parent: str | None = None,
        source: str | None = None,
    ) -> Session | None:
        row = row or {}
        meta = meta or {}
        md = meta.get("metadata")
        if not isinstance(md, dict):
            md = row_metadata(row)

        def pick(key: str) -> Any:
            v = meta.get(key)
            return v if v not in (None, "") else row.get(key)

        s = Session(id=sid, tool=self.tool)
        s.source = source or pick("source") or "sdk"
        if s.source == "subagent" or row.get("is_subagent") in (1, True, "1"):
            s.source = "subagent"
        s.parent_id = parent or row.get("parent_session_id") or None
        set_origin(s, [v for v in [pick("source")] if v != "subagent"], _ORIGINS)
        s.cwd = pick("cwd")
        s.project = normalize_path(pick("workspace_root") or s.cwd)
        s.started_at = parse_ts(pick("started_at"))
        s.ended_at = parse_ts(pick("ended_at"))
        s.model = pick("model")
        s.title = title_of(md.get("title") or pick("prompt"))
        s.path = str(msgs_path or meta_path or "")
        s.ref = ("sdk", msgs_path)

        tally = EventTally()
        if msgs_path is not None and msgs_path.is_file():
            data = load_json(msgs_path, self.warn)
            if data is None:
                return s if meta else None
            tally = tally_events(s, self.events(data, sid))
            s.model = s.model or tally.model

        recorded = _recorded_totals(md)
        use_recorded = recorded and volume(recorded) >= volume(tally.sums)
        set_totals(s, recorded if use_recorded else tally.sums)
        if s.cost is None and parent is None:
            s.cost = to_float(md.get("totalCost"))
        return s

    def events(self, data: Any, sid: str) -> Iterator[Event]:
        messages = data.get("messages") if isinstance(data, dict) else data
        if not isinstance(messages, list):
            return
        tool_names: dict[str, str] = {}
        counted: set[str] = set()
        for i, msg in enumerate(messages):
            if not isinstance(msg, dict):
                continue
            role = msg.get("role")
            content = msg.get("content")
            blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
            blocks = [b for b in blocks if isinstance(b, dict)]
            base = dict(session_id=sid, tool=self.tool, ts=parse_ts(msg.get("ts")), raw=msg)
            if role == "assistant":
                mid = str(msg.get("id") or f"#{i}")
                yield from _assistant_events(msg, blocks, base, tool_names, mid, counted)
            elif role == "user":
                yield from _user_events(blocks, base, tool_names)
            elif role == "system":
                yield Event(role="system", kind="system", text=text_of(content), **base)
            else:
                yield Event(kind="raw", **base)

    def activities(self, data: Any, sid: str, prompts: dict[str, str | None]) -> Iterator[Activity]:
        """``prompts``: child session id -> first prompt, to find the child of each call."""
        calls: dict[str | None, Activity] = {}
        asked: dict[str | None, str | None] = {}
        for ev in self.events(data, sid):
            name = ev.tool_name or ""
            if ev.kind == "tool_call":
                inp = loads(ev.text)
                inp = inp if isinstance(inp, dict) else {}
                if name == "skills":
                    kind, label = "skill", inp.get("skill")
                elif name == "spawn_agent":
                    kind, label = "subagent", None
                elif name.startswith("subagent_"):
                    kind, label = "subagent", name[len("subagent_") :]
                else:
                    continue
                calls[ev.call_id] = Activity(
                    session_id=sid,
                    tool=self.tool,
                    kind=kind,
                    ts=ev.ts,
                    name=label or None,
                    trigger="model",
                    call_id=ev.call_id,
                )
                if kind == "subagent":
                    asked[ev.call_id] = _stripped(inp.get("task") or inp.get("prompt"))
            elif ev.kind == "tool_result" and ev.call_id in calls:
                _finish(calls[ev.call_id], ev.text or "", _is_error(ev))
        children: dict[str | None, list[str]] = {}
        for child, prompt in prompts.items():
            children.setdefault(prompt, []).append(child)
        times_asked = Counter(asked.values())
        for cid, prompt in asked.items():
            found = children.get(prompt, []) if prompt else []
            if len(found) == 1 and times_asked[prompt] == 1:
                calls[cid].child_id = found[0]
        yield from calls.values()


def _finish(act: Activity, text: str, is_error: bool) -> None:
    if is_error:
        # Without a terminal to ask, the call is refused rather than failed.
        act.status = None if _REFUSED in text else "error"
    elif act.kind == "skill":
        act.status = "error" if _missing_skill(text) else "ok"
    else:
        result = loads(text)
        result = result if isinstance(result, dict) else {}
        reason = result.get("finishReason")
        if reason:
            act.status = {"error": "error", "aborted": None}.get(reason, "ok")
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        used = [to_int(usage.get(k)) for k in ("inputTokens", "outputTokens")]
        if None not in used:
            act.tokens_total = sum(used)


def _missing_skill(text: str) -> bool:
    return text.startswith('Skill "') and '" not found.' in text


def _worked(block: dict, tool: str | None, text: str) -> bool | None:
    """One call can hold several commands or files; any failed one makes it a failure."""
    if block.get("is_error"):
        return None if _REFUSED in text else False
    content = block.get("content")
    if isinstance(content, str) and content.lstrip().startswith("["):
        content = loads(content)
    items = content if isinstance(content, list) else []
    if any(isinstance(i, dict) and i.get("success") is False for i in items):
        return False
    return not (tool == "skills" and _missing_skill(text))


def _is_error(ev: Event) -> bool:
    content = ev.raw.get("content") if isinstance(ev.raw, dict) else None
    return any(
        isinstance(b, dict) and b.get("tool_use_id") == ev.call_id and bool(b.get("is_error"))
        for b in (content if isinstance(content, list) else [])
    )


def _stripped(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def first_prompt(data: Any) -> str | None:
    messages = data.get("messages") if isinstance(data, dict) else None
    for msg in messages if isinstance(messages, list) else []:
        if isinstance(msg, dict) and msg.get("role") == "user":
            return _stripped(text_of(msg.get("content")))
    return None


def parent_of(row: dict | None, rows: dict[str, dict]) -> str | None:
    """Session id of the direct parent of an index row."""
    if not row:
        return None
    top = row.get("parent_session_id") or None
    agent = row.get("parent_agent_id")
    if top and agent:
        for sid, r in rows.items():
            if r.get("agent_id") == agent and top in (sid, r.get("parent_session_id")):
                return sid
    return top


def _assistant_events(
    msg: dict,
    blocks: list[dict],
    base: dict[str, Any],
    tool_names: dict[str, str],
    mid: str,
    counted: set[str],
) -> list[Event]:
    """Events of one assistant message; its tokens go on the first one, once per ``mid``."""
    mi = msg.get("modelInfo") if isinstance(msg.get("modelInfo"), dict) else {}
    base = dict(role="assistant", model=mi.get("id"), **base)
    events = [ev for b in blocks if (ev := _assistant_event(b, base, tool_names))]
    metrics = msg.get("metrics")
    if isinstance(metrics, dict) and metrics and mid not in counted:
        counted.add(mid)
        if not events:
            events.append(Event(kind="usage", **base))
        _set_metrics(events[0], metrics)
    return events


def _assistant_event(b: dict, base: dict[str, Any], tool_names: dict[str, str]) -> Event | None:
    bt = b.get("type")
    if bt == "text":
        return Event(kind="message", text=text_of(b["text"]), **base) if b.get("text") else None
    if bt in ("thinking", "redacted_thinking"):
        return Event(kind="reasoning", text=text_of(b.get("thinking")), **base)
    if bt == "tool_use":
        call_id, name, args = b.get("id"), b.get("name"), b.get("input")
        if call_id and name:
            tool_names[call_id] = name
        text = dumps_compact(args) if args is not None else None
        return Event(kind="tool_call", tool_name=name, call_id=call_id, text=text, **base)
    return Event(kind="raw", **base)


def _set_metrics(ev: Event, metrics: dict) -> None:
    ev.tokens_in = uncached(metrics.get("inputTokens"), metrics.get("cacheReadTokens"))
    ev.tokens_out = to_int(metrics.get("outputTokens"))
    ev.tokens_cache_read = to_int(metrics.get("cacheReadTokens"))
    ev.tokens_cache_write = to_int(metrics.get("cacheWriteTokens"))
    ev.cost = to_float(metrics.get("cost"))


def _user_events(
    blocks: list[dict], base: dict[str, Any], tool_names: dict[str, str]
) -> Iterator[Event]:
    for b in blocks:
        bt = b.get("type")
        if bt == "text":
            if b.get("text"):
                yield Event(role="user", kind="message", text=text_of(b["text"]), **base)
        elif bt == "tool_result":
            cid = b.get("tool_use_id")
            name = b.get("name") or tool_names.get(cid)
            text = text_of(b.get("content"))
            yield Event(
                role="tool",
                kind="tool_result",
                call_id=cid,
                tool_name=name,
                text=text,
                ok=_worked(b, name, text or ""),
                **base,
            )
        else:
            yield Event(role="user", kind="raw", **base)


def _recorded_totals(md: dict) -> dict[str, Any]:
    """Totals from ``metadata.usage``; empty when nothing is recorded."""
    usage = md.get("usage")
    if not isinstance(usage, dict) or not usage:
        return {}
    cost = to_float(usage.get("totalCost"))
    return {
        "tokens_in": uncached(usage.get("inputTokens"), usage.get("cacheReadTokens")),
        "tokens_out": to_int(usage.get("outputTokens")),
        "tokens_cache_read": to_int(usage.get("cacheReadTokens")),
        "tokens_cache_write": to_int(usage.get("cacheWriteTokens")),
        "cost": cost if cost is not None else to_float(md.get("totalCost")),
    }


def row_metadata(row: dict) -> dict:
    """``metadata_json`` of an index row."""
    md = loads(row.get("metadata_json"))
    return md if isinstance(md, dict) else {}


def legacy_ids(md: dict) -> set[str]:
    out: set[str] = set()
    for key in ("legacyTask", "migratedFromLegacyTask", "legacyTaskId"):
        v = md.get(key)
        if isinstance(v, dict):
            v = v.get("id") or v.get("taskId")
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v):
            out.add(str(v))
    return out
