"""SDK sessions (storage system A in the package docstring)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from agent_logs.adapters.cline.common import (
    TOK_KEYS,
    load_json,
    loads,
    title_of,
    to_float,
    to_int,
    uncached,
    volume,
)
from agent_logs.model import Event, Session
from agent_logs.paths import normalize_path
from agent_logs.readers import dumps_compact, open_sqlite, table_names, text_of
from agent_logs.timeutil import parse_ts


class SdkReader:
    def __init__(self, tool: str, warn: Callable[[str], None]) -> None:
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
            self.warn(f"{db}: {exc}")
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
        md = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else None
        if md is None:
            md = loads(row.get("metadata_json"))
            md = md if isinstance(md, dict) else {}

        def pick(key: str) -> Any:
            v = meta.get(key)
            return v if v not in (None, "") else row.get(key)

        s = Session(id=sid, tool=self.tool)
        s.source = source or pick("source") or "sdk"
        if s.source == "subagent" or row.get("is_subagent") in (1, True, "1"):
            s.source = "subagent"
        s.parent_id = parent or row.get("parent_session_id") or None
        s.cwd = pick("cwd")
        s.project = normalize_path(pick("workspace_root") or s.cwd)
        s.started_at = parse_ts(pick("started_at"))
        s.ended_at = parse_ts(pick("ended_at"))
        s.model = pick("model")
        title = md.get("title") or pick("prompt")
        s.title = title_of(title)
        s.path = str(msgs_path or meta_path or "")
        s.ref = ("sdk", msgs_path)

        # walk messages for counts, per-message tokens, time range
        msgs = calls = 0
        sums: dict[str, Any] = dict.fromkeys((*TOK_KEYS, "cost"))
        if msgs_path is not None and msgs_path.is_file():
            data = load_json(msgs_path, self.warn)
            if data is None:
                return s if meta else None
            for ev in self.events(data, sid):
                if ev.kind == "message" and ev.role in ("user", "assistant"):
                    msgs += 1
                elif ev.kind == "tool_call":
                    calls += 1
                if ev.model and not s.model:
                    s.model = ev.model
                for k in sums:
                    v = getattr(ev, k)
                    if v is not None:
                        sums[k] = (sums[k] or 0) + v
                if ev.ts:
                    if s.started_at is None or ev.ts < s.started_at:
                        s.started_at = ev.ts
                    if s.ended_at is None or ev.ts > s.ended_at:
                        s.ended_at = ev.ts
            s.message_count, s.tool_call_count = msgs, calls

        usage = md.get("usage") if isinstance(md.get("usage"), dict) else None
        recorded: dict[str, Any] = {}
        if usage:
            recorded = {
                "tokens_in": uncached(usage.get("inputTokens"), usage.get("cacheReadTokens")),
                "tokens_out": to_int(usage.get("outputTokens")),
                "tokens_cache_read": to_int(usage.get("cacheReadTokens")),
                "tokens_cache_write": to_int(usage.get("cacheWriteTokens")),
                "cost": to_float(usage.get("totalCost")),
            }
            if recorded["cost"] is None:
                recorded["cost"] = to_float(md.get("totalCost"))
        chosen = sums
        if recorded and volume(recorded) >= volume(sums):
            chosen = recorded
        for k, v in chosen.items():
            setattr(s, k, v)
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
            ts = parse_ts(msg.get("ts"))
            content = msg.get("content")
            blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
            base = dict(session_id=sid, tool=self.tool, ts=ts, raw=msg)
            if role == "assistant":
                mi = msg.get("modelInfo") if isinstance(msg.get("modelInfo"), dict) else {}
                model = mi.get("id")
                events: list[Event] = []
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    bt = b.get("type")
                    eb = dict(role="assistant", model=model, **base)
                    if bt == "text":
                        if b.get("text"):
                            events.append(Event(kind="message", text=text_of(b.get("text")), **eb))
                    elif bt in ("thinking", "redacted_thinking"):
                        events.append(
                            Event(kind="reasoning", text=text_of(b.get("thinking")), **eb)
                        )
                    elif bt == "tool_use":
                        if b.get("id") and b.get("name"):
                            tool_names[b["id"]] = b["name"]
                        events.append(
                            Event(
                                kind="tool_call",
                                tool_name=b.get("name"),
                                call_id=b.get("id"),
                                text=dumps_compact(b.get("input"))
                                if b.get("input") is not None
                                else None,
                                **eb,
                            )
                        )
                    else:
                        events.append(Event(kind="raw", **eb))
                metrics = msg.get("metrics") if isinstance(msg.get("metrics"), dict) else None
                mid = str(msg.get("id") or f"#{i}")
                if metrics and mid not in counted:
                    counted.add(mid)
                    if not events:
                        events.append(Event(kind="usage", role="assistant", model=model, **base))
                    e = events[0]
                    e.tokens_in = uncached(
                        metrics.get("inputTokens"), metrics.get("cacheReadTokens")
                    )
                    e.tokens_out = to_int(metrics.get("outputTokens"))
                    e.tokens_cache_read = to_int(metrics.get("cacheReadTokens"))
                    e.tokens_cache_write = to_int(metrics.get("cacheWriteTokens"))
                    e.cost = to_float(metrics.get("cost"))
                yield from events
            elif role == "user":
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    bt = b.get("type")
                    if bt == "text":
                        if b.get("text"):
                            yield Event(
                                role="user", kind="message", text=text_of(b.get("text")), **base
                            )
                    elif bt == "tool_result":
                        cid = b.get("tool_use_id")
                        yield Event(
                            role="tool",
                            kind="tool_result",
                            call_id=cid,
                            tool_name=b.get("name") or tool_names.get(cid),
                            text=text_of(b.get("content")),
                            **base,
                        )
                    else:
                        yield Event(role="user", kind="raw", **base)
            elif role == "system":
                yield Event(role="system", kind="system", text=text_of(content), **base)
            else:
                yield Event(kind="raw", **base)


def legacy_ids(md: dict) -> set[str]:
    out: set[str] = set()
    for key in ("legacyTask", "migratedFromLegacyTask", "legacyTaskId"):
        v = md.get(key)
        if isinstance(v, dict):
            v = v.get("id") or v.get("taskId")
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v):
            out.add(str(v))
    return out
