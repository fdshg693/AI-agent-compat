"""Legacy task format (storage system B in the package docstring)."""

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
)
from agent_logs.model import Event, Session
from agent_logs.paths import appdata, normalize_path
from agent_logs.timeutil import parse_ts

_EXT_ID = "saoudrizwan.claude-dev"
# editor folder under appdata() -> legacy source name
_EDITORS = {
    "Code": "vscode-legacy",
    "Code - Insiders": "vscode-insiders-legacy",
    "VSCodium": "vscodium-legacy",
    "Cursor": "cursor-legacy",
    "Windsurf": "windsurf-legacy",
}


class LegacyReader:
    def __init__(self, tool: str, warn: Callable[[str], None]) -> None:
        self.tool = tool
        self.warn = warn

    def roots(self, data_root: Path) -> list[tuple[str, Path, Path]]:
        """``(source, tasks_dir, taskHistory.json)`` for every legacy location."""
        out = []
        for editor, source in _EDITORS.items():
            base = appdata() / editor / "User" / "globalStorage" / _EXT_ID
            out.append((source, base / "tasks", base / "state" / "taskHistory.json"))
        tasks = data_root / "tasks"
        out.append(("cli-legacy", tasks, tasks / "taskHistory.json"))
        return out

    def session(self, tid: str, source: str, td: Path, h: dict | None) -> Session | None:
        h = h or {}
        s = Session(id=tid, tool=self.tool, source=source)
        ui_path = td / "ui_messages.json"
        s.path = str(ui_path)
        s.ref = ("legacy", ui_path, td)
        s.cwd = h.get("cwdOnTaskInitialization")
        s.project = normalize_path(s.cwd)
        s.model = h.get("modelId")
        s.title = title_of(h.get("task"))
        if not s.model:
            tm = (
                load_json(td / "task_metadata.json", self.warn)
                if (td / "task_metadata.json").is_file()
                else None
            )
            usage = tm.get("model_usage") if isinstance(tm, dict) else None
            if isinstance(usage, list) and usage and isinstance(usage[-1], dict):
                s.model = usage[-1].get("model_id")

        msgs = calls = 0
        sums: dict[str, Any] = dict.fromkeys((*TOK_KEYS, "cost"))
        if ui_path.is_file():
            ui = load_json(ui_path, self.warn)
            if ui is None and not h:
                return None
            for ev in self.events(ui if isinstance(ui, list) else [], tid):
                if ev.kind == "message" and ev.role in ("user", "assistant"):
                    msgs += 1
                    if s.title is None and ev.role == "user":
                        s.title = title_of(ev.text)
                elif ev.kind == "tool_call":
                    calls += 1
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
        elif not h:
            return None
        if s.started_at is None:
            s.started_at = parse_ts(h.get("ts")) or parse_ts(tid)

        recorded = {
            "tokens_in": to_int(h.get("tokensIn")),
            "tokens_out": to_int(h.get("tokensOut")),
            "tokens_cache_read": to_int(h.get("cacheReads")),
            "tokens_cache_write": to_int(h.get("cacheWrites")),
            "cost": to_float(h.get("totalCost")),
        }
        chosen = recorded if any(v is not None for v in recorded.values()) else sums
        for k, v in chosen.items():
            setattr(s, k, v)
        return s

    def events(self, ui: list, sid: str) -> Iterator[Event]:
        for rec in ui:
            if not isinstance(rec, dict) or rec.get("partial"):
                continue
            ts = parse_ts(rec.get("ts"))
            mi = rec.get("modelInfo") if isinstance(rec.get("modelInfo"), dict) else {}
            model = mi.get("modelId")
            base = dict(session_id=sid, tool=self.tool, ts=ts, raw=rec)
            text = rec.get("text")
            if rec.get("type") == "say":
                kind = rec.get("say")
                if kind in ("task", "user_feedback"):
                    yield Event(role="user", kind="message", text=text, **base)
                elif kind in ("text", "completion_result"):
                    if text:
                        yield Event(
                            role="assistant", kind="message", text=text, model=model, **base
                        )
                elif kind == "reasoning":
                    yield Event(role="assistant", kind="reasoning", text=text, model=model, **base)
                elif kind == "tool":
                    yield Event(
                        role="assistant",
                        kind="tool_call",
                        tool_name=_tool_of(text),
                        text=text,
                        model=model,
                        **base,
                    )
                elif kind == "command":
                    yield Event(
                        role="assistant",
                        kind="tool_call",
                        tool_name="execute_command",
                        text=text,
                        model=model,
                        **base,
                    )
                elif kind in ("use_mcp_server", "mcp_server_request_started"):
                    yield Event(
                        role="assistant",
                        kind="tool_call",
                        tool_name="use_mcp_server",
                        text=text,
                        model=model,
                        **base,
                    )
                elif kind == "command_output":
                    yield Event(
                        role="tool",
                        kind="tool_result",
                        tool_name="execute_command",
                        text=text,
                        **base,
                    )
                elif kind == "mcp_server_response":
                    yield Event(
                        role="tool",
                        kind="tool_result",
                        tool_name="use_mcp_server",
                        text=text,
                        **base,
                    )
                elif kind in ("api_req_started", "deleted_api_reqs"):
                    info = loads(text)
                    info = info if isinstance(info, dict) else {}
                    yield Event(
                        role=None,
                        kind="usage",
                        text=kind,
                        model=model,
                        tokens_in=to_int(info.get("tokensIn")),
                        tokens_out=to_int(info.get("tokensOut")),
                        tokens_cache_read=to_int(info.get("cacheReads")),
                        tokens_cache_write=to_int(info.get("cacheWrites")),
                        cost=to_float(info.get("cost")),
                        **base,
                    )
                else:
                    yield Event(role="system", kind="system", text=text or kind, **base)
            elif rec.get("type") == "ask":
                kind = rec.get("ask")
                if kind in ("followup", "completion_result", "plan_mode_respond"):
                    if text:
                        yield Event(
                            role="assistant", kind="message", text=text, model=model, **base
                        )
                    else:
                        yield Event(role="system", kind="system", text=kind, **base)
                elif kind == "tool":
                    yield Event(
                        role="assistant",
                        kind="tool_call",
                        tool_name=_tool_of(text),
                        text=text,
                        model=model,
                        **base,
                    )
                elif kind == "command":
                    yield Event(
                        role="assistant",
                        kind="tool_call",
                        tool_name="execute_command",
                        text=text,
                        model=model,
                        **base,
                    )
                elif kind == "use_mcp_server":
                    yield Event(
                        role="assistant",
                        kind="tool_call",
                        tool_name="use_mcp_server",
                        text=text,
                        model=model,
                        **base,
                    )
                else:
                    yield Event(role="system", kind="system", text=text or kind, **base)
            else:
                yield Event(kind="raw", **base)


def _tool_of(text: Any) -> str | None:
    info = loads(text)
    return info.get("tool") if isinstance(info, dict) else None
