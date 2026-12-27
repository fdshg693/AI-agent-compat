"""Legacy task format (storage system B in the package docstring)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from agent_logs.adapters.base import derive_origin
from agent_logs.adapters.cline.common import (
    EventTally,
    load_json,
    loads,
    set_totals,
    tally_events,
    title_of,
    to_float,
    to_int,
)
from agent_logs.model import Event, Session
from agent_logs.paths import appdata, normalize_path
from agent_logs.readers import read_json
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
# The other editors are forks of VS Code; ``cli-legacy`` can also be JetBrains.
_ORIGINS = dict.fromkeys(_EDITORS.values(), "ide") | {
    "vscode-legacy": "vscode",
    "vscode-insiders-legacy": "vscode",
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
        derive_origin(s, _ORIGINS.get(source))
        ui_path = td / "ui_messages.json"
        s.path = str(ui_path)
        s.ref = ("legacy", ui_path, td)
        s.cwd = h.get("cwdOnTaskInitialization")
        s.project = normalize_path(s.cwd)
        s.model = h.get("modelId") or self._metadata_model(td / "task_metadata.json")
        s.title = title_of(h.get("task"))

        tally = EventTally()
        if ui_path.is_file():
            ui = load_json(ui_path, self.warn)
            if ui is None and not h:
                return None
            tally = tally_events(s, self.events(ui if isinstance(ui, list) else [], tid))
            if s.title is None:
                s.title = tally.title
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
        has_recorded = any(v is not None for v in recorded.values())
        set_totals(s, recorded if has_recorded else tally.sums)
        return s

    def _metadata_model(self, path: Path) -> str | None:
        tm = load_json(path, self.warn) if path.is_file() else None
        usage = tm.get("model_usage") if isinstance(tm, dict) else None
        if isinstance(usage, list) and usage and isinstance(usage[-1], dict):
            return usage[-1].get("model_id")
        return None

    def events(self, ui: list, sid: str) -> Iterator[Event]:
        for rec in ui:
            if not isinstance(rec, dict) or rec.get("partial"):
                continue
            mi = rec.get("modelInfo") if isinstance(rec.get("modelInfo"), dict) else {}
            model = mi.get("modelId")
            base = dict(session_id=sid, tool=self.tool, ts=parse_ts(rec.get("ts")), raw=rec)
            text = rec.get("text")
            if rec.get("type") == "say":
                ev = _say_event(rec.get("say"), text, model, base)
            elif rec.get("type") == "ask":
                ev = _ask_event(rec.get("ask"), text, model, base)
            else:
                ev = Event(kind="raw", **base)
            if ev:
                yield ev


def read_history(path: Path) -> dict[str, dict]:
    """``taskHistory.json`` entries by task id."""
    hist = read_json(path) if path.is_file() else None
    return {
        str(h["id"]): h
        for h in (hist if isinstance(hist, list) else [])
        if isinstance(h, dict) and h.get("id") is not None
    }


# ``say`` and ``ask`` share names but not meanings (empty text, mcp_server_request_started),
# so each keeps its own branches.


def _say_event(kind: Any, text: Any, model: Any, base: dict[str, Any]) -> Event | None:
    if kind in ("task", "user_feedback"):
        return Event(role="user", kind="message", text=text, **base)
    if kind in ("text", "completion_result"):
        return _assistant("message", text, model, base) if text else None
    if kind == "reasoning":
        return _assistant("reasoning", text, model, base)
    if kind == "tool":
        return _assistant("tool_call", text, model, base, _tool_of(text))
    if kind == "command":
        return _assistant("tool_call", text, model, base, "execute_command")
    if kind in ("use_mcp_server", "mcp_server_request_started"):
        return _assistant("tool_call", text, model, base, "use_mcp_server")
    if kind == "command_output":
        return _tool_result("execute_command", text, base)
    if kind == "mcp_server_response":
        return _tool_result("use_mcp_server", text, base)
    if kind in ("api_req_started", "deleted_api_reqs"):
        return _usage(kind, text, model, base)
    return Event(role="system", kind="system", text=text or kind, **base)


def _ask_event(kind: Any, text: Any, model: Any, base: dict[str, Any]) -> Event:
    if kind in ("followup", "completion_result", "plan_mode_respond") and text:
        return _assistant("message", text, model, base)
    if kind == "tool":
        return _assistant("tool_call", text, model, base, _tool_of(text))
    if kind == "command":
        return _assistant("tool_call", text, model, base, "execute_command")
    if kind == "use_mcp_server":
        return _assistant("tool_call", text, model, base, "use_mcp_server")
    return Event(role="system", kind="system", text=text or kind, **base)


def _assistant(
    kind: str, text: Any, model: Any, base: dict[str, Any], tool_name: str | None = None
) -> Event:
    return Event(role="assistant", kind=kind, tool_name=tool_name, text=text, model=model, **base)


def _tool_result(tool_name: str, text: Any, base: dict[str, Any]) -> Event:
    return Event(role="tool", kind="tool_result", tool_name=tool_name, text=text, **base)


def _usage(kind: str, text: Any, model: Any, base: dict[str, Any]) -> Event:
    info = loads(text)
    info = info if isinstance(info, dict) else {}
    return Event(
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


def _tool_of(text: Any) -> str | None:
    info = loads(text)
    return info.get("tool") if isinstance(info, dict) else None
