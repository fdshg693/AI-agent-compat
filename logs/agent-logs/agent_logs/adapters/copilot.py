"""GitHub Copilot: ``~/.copilot/session-state/<id>/{events.jsonl,workspace.yaml}``.

Spec: skills/plugins/ai-tools-knowledge/skills/copilot-logs/SKILL.md

- Root: ``AGENT_LOGS_COPILOT_DIR`` > ``COPILOT_HOME`` (ignored when ``AGENT_LOGS_HOME`` is
  set) > ``~/.copilot``. One session per ``session-state/<id>/`` for both Copilot CLI and
  the VS Code Copilot harness. VS Code's older ``workspaceStorage/*/chatSessions`` is not
  read yet.
- A directory without ``events.jsonl`` (a session that was only opened) is skipped.
- ``Session.source`` is the host from ``workspace.yaml`` ``client_name``: ``github/cli`` ->
  ``cli``, ``sdk`` with ``vscode.metadata.json`` -> ``vscode``, anything else as recorded.
- ``origin`` comes from ``client_name`` and, for a session continued in another host,
  ``last_client_name``. ``sdk`` means VS Code only next to ``vscode.metadata.json``.
- ``workspace.yaml`` is read as flat top-level ``key: value`` lines (no YAML dependency);
  it only fills cwd / title / times that ``events.jsonl`` lacks.
- Tokens: the session total is the last ``session.shutdown.data.modelMetrics`` (summed over
  models); without a shutdown (in use / crashed) it is the sum of ``session.usage_record``.
  Usage events come from ``session.usage_record`` only, so events never double count.
  ``tokens_in`` = ``inputTokens - cacheReadTokens - cacheWriteTokens`` (Copilot counts both
  inside ``inputTokens``). ``assistant.message.outputTokens`` is not used. No cost is read
  (the recorded ``cost`` is not USD).
- Never emitted (prompt / instruction bodies): ``system.message``, ``instruction.update``,
  ``hook.*``. ``session.start`` / ``session.context_changed`` are metadata only.
- Activities: ``skill.invoked[_ref]`` (not the paired ``skill`` tool call), ``subagent.*`` (the
  child stays in the same file, so there is no ``child_id``) and ``hook.start`` + ``hook.end``.
  No record names the hook script, so ``name`` is ``None``. ``success: true`` does not mean
  "allowed": a denial is read from ``output``. A crashed hook also stops the tool, but counts
  as ``error``. Of the hook input only the tool names and call ids are looked at.
- A broken last line is dropped silently (the session may be in use); a broken line in the
  middle is warned about.
- Never opened: ``config.json`` (account, trusted folders), ``mcp-config.json``, ``ide/``,
  ``session-store.db`` (derived index), ``session.db``, ``logs/``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from agent_logs.adapters.base import EXTRA_NOTE, Adapter, set_origin, tally_records
from agent_logs.model import Activity, Event, Filters, Session, SourceInfo
from agent_logs.paths import home, list_dir, mtime, normalize_path
from agent_logs.readers import dumps_compact, iter_jsonl
from agent_logs.timeutil import parse_ts

_TOKEN_KEYS = ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")
# event types whose data carries prompt / instruction bodies: never emitted, even as raw
_HIDDEN = {"system.message", "instruction.update", "hook.start", "hook.end"}
# metadata-only event types
_META = {"session.start", "session.context_changed", "session.resume"}
_HOSTS = {"github/cli": "cli"}
_ORIGINS = {"github/cli": "terminal", "vscode-agent-host": "vscode"}
_ACTIVITY_LINES = ('"skill.invoked', '"subagent.', '"hook.')
_SKILL_TRIGGERS = {"agent-invoked": "model", "user-invoked": "user"}
_HOOK_DENIAL = "Denied by preToolUse hook"


class CopilotAdapter(Adapter):
    name = "copilot"
    env_var = "AGENT_LOGS_COPILOT_DIR"
    activity_kinds = ("skill", "subagent", "hook")
    origin_names = _ORIGINS
    subagent_totals = True
    reads_extra_roots = True

    def root(self) -> Path:
        if self.extra_root is not None:
            return self.extra_root
        env = os.environ.get(self.env_var)
        if env:
            return Path(env)
        if os.environ.get("COPILOT_HOME") and not os.environ.get("AGENT_LOGS_HOME"):
            return Path(os.environ["COPILOT_HOME"])
        return home() / ".copilot"

    def places(self) -> list[Path]:
        return [self.root() / "session-state"]

    # ------------------------------------------------------------ discovery

    def _session_dirs(self) -> list[Path]:
        return sorted(p for p in list_dir(self.root() / "session-state") if p.is_dir())

    def detect(self) -> list[SourceInfo]:
        state = self.root() / "session-state"
        files = [d / "events.jsonl" for d in self._session_dirs()]
        files = [f for f in files if f.is_file()]
        last = max((m for m in (mtime(f) for f in files) if m), default=None)
        out = [
            SourceInfo(
                self.name,
                "session-state",
                str(state),
                state.is_dir(),
                len(files),
                last,
                note=EXTRA_NOTE
                if self.extra_root
                else "CLI + VS Code harness; root via AGENT_LOGS_COPILOT_DIR / COPILOT_HOME / ~/.copilot",
            )
        ]
        db = self.root() / "session-store.db"
        out.append(
            SourceInfo(
                self.name,
                "session-store",
                str(db),
                db.is_file(),
                None,
                mtime(db),
                note="derived search index; not read",
            )
        )
        return out

    def iter_sessions(self, filters: Filters) -> Iterator[Session]:
        for d in self._session_dirs():
            events = d / "events.jsonl"
            if not events.is_file():
                continue
            if filters.since:
                m = mtime(events)
                if m and m < filters.since:
                    continue
            s = self._summarize(d, events)
            if s is not None:
                yield s

    def _summarize(self, d: Path, events: Path) -> Session | None:
        ws = _read_flat_yaml(d / "workspace.yaml")
        client = ws.get("client_name")
        origins = _ORIGINS
        if "sdk" in (client, ws.get("last_client_name")) and (d / "vscode.metadata.json").is_file():
            origins = {**_ORIGINS, "sdk": "vscode"}
        if client == "sdk" and "sdk" in origins:
            source = "vscode"
        else:
            source = _HOSTS.get(client or "", client)
        s = Session(
            id=ws.get("id") or d.name,
            tool=self.name,
            source=source,
            path=str(events),
            ref=events,
        )
        set_origin(s, [client, ws.get("last_client_name")], origins)
        st = _State()
        try:
            tally = tally_records(s, self._walk(events, st, session_id=s.id))
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the listing
            self.warn(f"{events}: {type(exc).__name__}: {exc}", file=events)
            return None
        if st.session_id:
            s.id = st.session_id
        start = parse_ts(st.start_time) or parse_ts(ws.get("created_at"))
        if start:
            s.started_at = start
        if s.ended_at is None:
            s.ended_at = parse_ts(ws.get("updated_at"))
        s.cwd = st.cwd or ws.get("cwd") or ws.get("git_root")
        s.project = normalize_path(s.cwd)
        s.model = st.model
        title = ws.get("name")
        if not title and tally.first_user and tally.first_user.strip():
            title = tally.first_user.strip().splitlines()[0][:80]
        s.title = title
        s.message_count, s.tool_call_count = tally.messages, tally.tool_calls
        for k, v in st.totals().items():
            setattr(s, k, v)
        return s

    # ------------------------------------------------------------ events

    def iter_events(self, session: Session) -> Iterator[Event]:
        path = session.ref if isinstance(session.ref, Path) else Path(session.path or "")
        try:
            for _rec, ev in self._walk(path, _State(), session_id=session.id):
                if ev is not None:
                    yield ev
        except OSError as exc:
            self.warn(f"{path}: {exc}", file=path)

    def _records(self, path: Path) -> Iterator[dict[str, Any]]:
        with open(path, encoding="utf-8", errors="replace") as fh:
            pending: tuple[int, str] | None = None  # broken line, warned unless it is the last
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                if pending is not None:
                    self.warn(
                        f"{path}:{pending[0]}: broken JSON line skipped",
                        kind="broken-line",
                        file=path,
                    )
                    pending = None
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    pending = (n, line)
                    continue
                if isinstance(obj, dict):
                    yield obj

    def _walk(
        self, path: Path, st: _State, session_id: str
    ) -> Iterator[tuple[dict[str, Any], Event | None]]:
        tool_names: dict[str, str] = {}
        external: dict[str, tuple[str | None, str | None]] = {}  # requestId -> (callId, name)
        for rec in self._records(path):
            t = rec.get("type")
            data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
            base = dict(session_id=session_id, tool=self.name, ts=parse_ts(rec.get("timestamp")))
            if t in _HIDDEN:
                yield rec, None
            elif t in _META:
                st.meta(t, data)
                yield rec, None
            elif t == "user.message":
                yield (
                    rec,
                    Event(
                        role="user", kind="message", text=_str(data.get("content")), raw=rec, **base
                    ),
                )
            elif t == "assistant.message":
                if data.get("model"):
                    st.model = str(data["model"])
                model = _str(data.get("model")) or st.model
                reasoning = _str(data.get("reasoningText"))
                if reasoning:
                    yield (
                        rec,
                        Event(
                            role="assistant", kind="reasoning", text=reasoning, model=model, **base
                        ),
                    )
                text = _str(data.get("content"))
                if text or not reasoning:
                    yield (
                        rec,
                        Event(
                            role="assistant",
                            kind="message",
                            text=text,
                            model=model,
                            raw=rec,
                            **base,
                        ),
                    )
            elif t in ("tool.execution_start", "external_tool.requested"):
                cid = _str(data.get("toolCallId"))
                name = _str(data.get("toolName"))
                if cid and name:
                    tool_names[cid] = name
                if t == "external_tool.requested" and data.get("requestId"):
                    external[str(data["requestId"])] = (cid, name)
                args = data.get("arguments")
                yield (
                    rec,
                    Event(
                        role="assistant",
                        kind="tool_call",
                        tool_name=name,
                        call_id=cid,
                        text=dumps_compact(args) if args is not None else None,
                        model=_str(data.get("model")) or st.model,
                        raw=rec,
                        **base,
                    ),
                )
            elif t == "tool.execution_complete":
                cid = _str(data.get("toolCallId"))
                yield (
                    rec,
                    Event(
                        role="tool",
                        kind="tool_result",
                        call_id=cid,
                        tool_name=tool_names.get(cid or ""),
                        text=_result_text(data),
                        ok=_worked(data),
                        raw=rec,
                        **base,
                    ),
                )
            elif t == "external_tool.completed":
                cid, name = external.get(str(data.get("requestId")), (None, None))
                yield (
                    rec,
                    Event(
                        role="tool",
                        kind="tool_result",
                        call_id=cid,
                        tool_name=name,
                        text=None,
                        raw=rec,
                        **base,
                    ),
                )
            elif t == "assistant.turn_end":
                yield rec, Event(role="system", kind="turn_end", text=None, raw=rec, **base)
            elif t == "session.model_change":
                new = _str(data.get("newModel"))
                if new:
                    st.model = new
                yield (
                    rec,
                    Event(
                        role="system",
                        kind="system",
                        text=f"model change: {data.get('previousModel')} -> {new}",
                        raw=rec,
                        **base,
                    ),
                )
            elif t == "session.usage_record":
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                tokens = _usage(usage)
                st.add_record(tokens)
                yield (
                    rec,
                    Event(
                        role=None,
                        kind="usage",
                        text="usage_record",
                        model=_str(usage.get("model")) or st.model,
                        raw=rec,
                        **(tokens or {}),
                        **base,
                    ),
                )
            elif t == "session.shutdown":
                st.shutdown(data)
                kind = data.get("shutdownType")
                yield (
                    rec,
                    Event(
                        role="system",
                        kind="system",
                        text=f"session shutdown ({kind})" if kind else "session shutdown",
                        raw=rec,
                        **base,
                    ),
                )
            elif t:
                # unknown / bookkeeping types; the record body is only kept for --raw
                yield rec, Event(role=None, kind="raw", text=None, raw=rec, **base)
            else:
                yield rec, None

    # ------------------------------------------------------------ activities

    def iter_activities(self, session: Session) -> Iterator[Activity]:
        path = session.ref if isinstance(session.ref, Path) else Path(session.path or "")
        subagents: dict[Any, Activity] = {}
        hooks: dict[Any, tuple[Activity, dict[str, str | None]]] = {}
        out: list[Activity] = []

        def new(kind: str, rec: dict, key: Any, **values) -> Activity:
            act = Activity(
                session_id=session.id,
                tool=self.name,
                kind=kind,
                ts=parse_ts(rec.get("timestamp")),
                key=(key,) if key else None,
                **values,
            )
            out.append(act)
            return act

        for rec in iter_jsonl(path, only_if_contains=_ACTIVITY_LINES):
            t = rec.get("type")
            data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
            if t in ("skill.invoked", "skill.invoked_ref"):
                trigger = _SKILL_TRIGGERS.get(data.get("trigger"))
                name = _str(data.get("name"))
                new("skill", rec, rec.get("id"), name=name, trigger=trigger, status="ok")
            elif t == "subagent.started":
                cid = _str(data.get("toolCallId"))
                name = _str(data.get("agentName"))
                subagents[cid] = new("subagent", rec, cid, name=name, trigger="model", call_id=cid)
            elif t in ("subagent.completed", "subagent.failed"):
                act = subagents.get(_str(data.get("toolCallId")))
                if act:
                    act.status = "ok" if t == "subagent.completed" else "error"
                    act.duration_ms = _int(data.get("durationMs"))
                    act.tokens_total = _int(data.get("totalTokens"))
            elif t == "hook.start":
                hid = _str(data.get("hookInvocationId"))
                event = _str(data.get("hookType"))
                calls = _hook_calls(data.get("input"))
                act = new("hook", rec, hid, trigger=_hook_trigger(event, calls))
                act.call_id = next(iter(calls)) if len(calls) == 1 else None
                if hid:
                    hooks[hid] = (act, calls)
            elif t == "hook.end":
                act, calls = hooks.pop(_str(data.get("hookInvocationId")), (None, {}))
                if act is None:
                    continue
                end = parse_ts(rec.get("timestamp"))
                if act.ts and end and end >= act.ts:
                    act.duration_ms = round((end - act.ts).total_seconds() * 1000)
                output = data.get("output") if isinstance(data.get("output"), dict) else {}
                denied = [
                    k
                    for k, v in output.items()
                    if isinstance(v, str) and v.startswith(_HOOK_DENIAL)
                ]
                if data.get("success") is False:
                    act.status = "error"
                elif denied or output.get("decision") == "block":
                    act.status = "blocked"
                elif data.get("success") is True:
                    act.status = "ok"
                if len(denied) == 1 and denied[0] in calls:
                    # One run covers every call of the turn; point at the one it stopped.
                    act.call_id = denied[0]
                    act.trigger = _hook_trigger(
                        _str(data.get("hookType")), {denied[0]: calls[denied[0]]}
                    )
        yield from out


class _State:
    """Per-file state shared between ``_walk`` and ``_summarize``."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.start_time: Any = None
        self.cwd: str | None = None
        self.model: str | None = None
        self.record_sum: dict[str, int | None] | None = None
        self.shutdown_total: dict[str, int | None] | None = None

    def meta(self, t: str, data: dict[str, Any]) -> None:
        if t == "session.start":
            if self.session_id is None and data.get("sessionId"):
                self.session_id = str(data["sessionId"])
            if self.start_time is None:
                self.start_time = data.get("startTime")
            ctx = data.get("context") if isinstance(data.get("context"), dict) else {}
            if self.cwd is None and ctx.get("cwd"):
                self.cwd = str(ctx["cwd"])
            if data.get("selectedModel"):
                self.model = str(data["selectedModel"])
        elif t == "session.context_changed" and data.get("cwd") and self.cwd is None:
            self.cwd = str(data["cwd"])

    def add_record(self, tokens: dict[str, int | None] | None) -> None:
        if tokens is None:
            return
        acc = self.record_sum or dict.fromkeys(_TOKEN_KEYS)
        self.record_sum = {k: _add(acc[k], tokens[k]) for k in _TOKEN_KEYS}

    def shutdown(self, data: dict[str, Any]) -> None:
        if data.get("currentModel"):
            self.model = str(data["currentModel"])
        metrics = data.get("modelMetrics")
        if not isinstance(metrics, dict):
            return
        total: dict[str, int | None] = dict.fromkeys(_TOKEN_KEYS)
        for m in metrics.values():
            usage = _usage(m.get("usage")) if isinstance(m, dict) else None
            if usage:
                total = {k: _add(total[k], usage[k]) for k in _TOKEN_KEYS}
        self.shutdown_total = total  # last shutdown wins (resume semantics unverified)

    def totals(self) -> dict[str, int | None]:
        chosen = self.shutdown_total or self.record_sum
        return dict(chosen) if chosen else dict.fromkeys(_TOKEN_KEYS)


# ------------------------------------------------------------ helpers


def _read_flat_yaml(path: Path) -> dict[str, str]:
    """Top-level ``key: value`` scalars of a simple YAML file (nested lines ignored)."""
    out: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip() or line[0].isspace() or line.startswith(("#", "-")):
                    continue
                key, sep, value = line.rstrip("\r\n").partition(":")
                if not sep or not key.strip():
                    continue
                v = _yaml_scalar(value.strip())
                if v is not None:
                    out[key.strip()] = v
    except OSError:
        pass
    return out


def _yaml_scalar(v: str) -> str | None:
    if not v or v in ("~", "null", "|", ">", "|-", ">-"):
        return None
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if len(v) >= 2 and v[0] == v[-1] == '"':
        try:
            return str(json.loads(v))
        except json.JSONDecodeError:
            return v[1:-1]
    if " #" in v:
        v = v.split(" #", 1)[0].rstrip()
    return v or None


def _hook_calls(value: Any) -> dict[str | None, str | None]:
    """``call id -> tool name`` of the calls a hook ran for; nothing else is kept."""
    if not isinstance(value, dict):
        return {}
    calls = value.get("toolCalls")
    if isinstance(calls, list):
        return {_str(c.get("id")): _str(c.get("name")) for c in calls if isinstance(c, dict)}
    name = _str(value.get("toolName"))
    return {_str(value.get("toolCallId")): name} if name else {}


def _hook_trigger(event: str | None, calls: dict[str | None, str | None]) -> str | None:
    names = set(calls.values())
    tool = names.pop() if len(names) == 1 else None
    return f"{event}:{tool}" if event and tool else event


def _str(v: Any) -> str | None:
    return v if isinstance(v, str) and v else None


def _int(v: Any) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _usage(u: Any) -> dict[str, int | None] | None:
    """Copilot usage dict -> normalized token fields (``None`` when not a dict)."""
    if not isinstance(u, dict):
        return None
    inp = _int(u.get("inputTokens"))
    cr = _int(u.get("cacheReadTokens"))
    cw = _int(u.get("cacheWriteTokens"))
    if inp is not None:
        inp = max(inp - (cr or 0) - (cw or 0), 0)
    return {
        "tokens_in": inp,
        "tokens_out": _int(u.get("outputTokens")),
        "tokens_cache_read": cr,
        "tokens_cache_write": cw,
    }


def _add(a: int | None, b: int | None) -> int | None:
    if a is None and b is None:
        return None
    return (a or 0) + (b or 0)


def _worked(data: dict[str, Any]) -> bool | None:
    """``None`` also for calls denied by a hook or a person."""
    error = data.get("error")
    if data.get("success") is False:
        return None if isinstance(error, dict) and error.get("code") == "denied" else False
    return True if data.get("success") is True else None


def _result_text(data: dict[str, Any]) -> str | None:
    result = data.get("result")
    if isinstance(result, dict):
        text = _str(result.get("content")) or _str(result.get("detailedContent"))
        if text:
            return text
    elif isinstance(result, str) and result:
        return result
    err = data.get("error")
    if isinstance(err, dict) and err.get("message"):
        return f"error: {err['message']}"
    return None
