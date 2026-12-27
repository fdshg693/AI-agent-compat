"""OpenAI Codex: ``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`` (+ ``archived_sessions/``).

Spec: skills/plugins/ai-tools-knowledge/skills/codex-logs/SKILL.md

- Root: ``AGENT_LOGS_CODEX_DIR`` > ``CODEX_HOME`` (ignored when ``AGENT_LOGS_HOME`` is set)
  > ``~/.codex``. ``state_5.sqlite`` lives under ``CODEX_SQLITE_HOME`` when that is set
  (same rule), else the root. An extra root (``tags.jsonl``) uses only its own files.
  ``config.toml``'s ``sqlite_home`` is not read.
- Rollouts are the body. ``state_5.sqlite`` (``threads``) and ``session_index.jsonl`` only
  fill title / cwd / model. Title: session_index ``thread_name`` > ``threads.name`` >
  ``threads.title`` > first user message.
- Session id is ``session_meta.payload.id`` (fallback: the UUID in the file name). A revert
  rollout (``...-<thread>_<rollout>.jsonl``) gets ``<thread>_<rollout>`` so ids stay unique.
- ``.jsonl.zst`` (rollouts older than 7 days) is read with ``compression.zstd`` on Python
  3.14+; below that it is skipped, counted in ``detect()`` and warned about once.
- Legacy mode records each utterance twice; the ``response_item`` side is used and
  ``event_msg.user_message`` / ``agent_message`` / ``agent_reasoning*`` are dropped.
  Other ``event_msg`` duplicates of tool results (``*_end``, ``item_completed``) become raw.
- Tokens: when the rollout has ``token_usage_record`` lines those carry per-response usage
  and the session total is the last ``thread_token_usage``; otherwise ``event_msg.token_count``
  is cumulative: the session total is the last ``total_token_usage`` and each usage event
  carries the delta to the previous total (repeated / null rows emit nothing).
  ``tokens_in`` = ``input_tokens - cached_input_tokens`` (OpenAI counts cached input inside
  ``input_tokens``), ``tokens_cache_read`` = ``cached_input_tokens``. No cost is recorded.
- ``origin`` comes from ``session_meta.originator``. ``session_meta.source`` is not used: it
  says ``vscode`` for the desktop app and some terminal sessions too.
- ``session_meta`` / ``turn_context`` are metadata and never emitted (``base_instructions``).
  ``auth.json`` is never opened.
- Skills: a ``<skill>`` user message is a recorded use. Otherwise the only trace is a command
  that prints ``SKILL.md`` (``evidence="inferred"``), counted once per skill and session, as
  long files are read in pieces.
- Subagents: ``spawn_agent`` calls, joined to the child by ``SubAgentActivity`` or, in older
  versions, the ``agent_id`` in the output. ``task_name`` is not a type, so ``name`` is
  often ``None``. A child without a call is reported from the child's side; only
  ``thread_spawn`` makes a child, since ``Session.parent_id`` also holds fork origins.
- A rollout with ``forked_from_id`` starts with a copy of its origin: calls whose id is in
  the origin's file are skipped, and so are ``<skill>`` messages (which have no id) written
  in the same second as the file. When the origin's file is gone the copy counts.
- Hook runs are not recorded, so hooks are not supported.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from agent_logs.activity import skills_read_by
from agent_logs.adapters.base import EXTRA_NOTE, Adapter, set_origin, tally_records
from agent_logs.model import Activity, Event, Filters, Session, SourceInfo
from agent_logs.paths import home, list_dir, mtime, normalize_path, walk_files
from agent_logs.readers import dumps_compact, iter_jsonl, open_sqlite, table_names
from agent_logs.timeutil import parse_ts

try:  # Python 3.14+
    from compression import zstd as _zstd  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - depends on the interpreter
    _zstd = None

_ORIGINS = {
    "codex_vscode": "vscode",
    "codex_cli_rs": "terminal",
    "codex-tui": "terminal",
    "codex_exec": "print",
    "Codex Desktop": "desktop",
}
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_NAME = re.compile(rf"^rollout-.*?(?P<thread>{_UUID})(?:_(?P<rollout>{_UUID}))?\.jsonl(?:\.zst)?$")
# legacy-mode duplicates of response_item content
_DUPLICATE_EVENTS = {
    "user_message",
    "agent_message",
    "agent_reasoning",
    "agent_reasoning_raw_content",
    "agent_reasoning_section_break",
}
# user messages injected by Codex itself (AGENTS.md, environment, ...); inferred tags
_INJECTED_PREFIXES = (
    "<environment_context",
    "<user_instructions",
    "<permissions instructions",
    "<user_shell_command",
    "# AGENTS.md instructions",
)
_ACTIVITY_LINES = (
    '"session_meta"',
    '"spawn_agent"',
    '"function_call_output"',
    '"SubAgentActivity"',
    "<skill>",
    "SKILL.md",
)
_EXIT_CODE = re.compile(r"^Process exited with code (-?\d+)", re.M)
_CALL_ID = re.compile(r'"call_id":\s*"([^"]+)"')
_SKILL_NAME = re.compile(r"<name>\s*([^<]+?)\s*</name>")
_JS_STRING = re.compile(r""""(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`""", re.S)
_TOKEN_KEYS = ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")


class CodexAdapter(Adapter):
    name = "codex"
    env_var = "AGENT_LOGS_CODEX_DIR"
    activity_kinds = ("skill", "subagent")
    mcp_tool_names = True
    reads_extra_roots = True

    def __init__(self) -> None:
        super().__init__()
        self._paths: dict[str, list[Path]] | None = None  # thread id -> rollouts
        self._spawned: dict[str, dict[str, dict]] = {}  # parent id -> child id -> first record
        self._ids_of: dict[Path, set[str]] = {}
        self._zst_warned = False

    def root(self) -> Path:
        if self.extra_root is not None:
            return self.extra_root
        env = os.environ.get(self.env_var)
        if env:
            return Path(env)
        if os.environ.get("CODEX_HOME") and not os.environ.get("AGENT_LOGS_HOME"):
            return Path(os.environ["CODEX_HOME"])
        return home() / ".codex"

    def state_db(self) -> Path:
        if (
            self.extra_root is None
            and os.environ.get("CODEX_SQLITE_HOME")
            and not os.environ.get("AGENT_LOGS_HOME")
            and not os.environ.get(self.env_var)
        ):
            return Path(os.environ["CODEX_SQLITE_HOME"]) / "state_5.sqlite"
        return self.root() / "state_5.sqlite"

    def places(self) -> list[Path]:
        return [self.root() / d for d in ("sessions", "archived_sessions")]

    # ------------------------------------------------------------ discovery

    def _rollouts(self) -> Iterator[tuple[Path, str]]:
        """``(path, source)`` for every rollout; ``.zst`` only when no plain twin exists."""
        root = self.root()
        groups = (
            ("sessions", list(walk_files(root / "sessions"))),
            ("archived", [p for p in list_dir(root / "archived_sessions") if p.is_file()]),
        )
        for source, files in groups:
            names = {p.name for p in files}
            for p in sorted(files):
                if not _NAME.match(p.name):
                    continue  # .tmp / .pending / staged files, other junk
                if p.name.endswith(".zst") and p.name[: -len(".zst")] in names:
                    continue
                yield p, source

    def detect(self) -> list[SourceInfo]:
        root = self.root()
        all_files = list(self._rollouts())
        out = []
        for source, sub in (("sessions", "sessions"), ("archived", "archived_sessions")):
            files = [p for p, s in all_files if s == source]
            zst = sum(1 for p in files if p.name.endswith(".zst"))
            last = max((m for m in (mtime(f) for f in files) if m), default=None)
            note = "root via AGENT_LOGS_CODEX_DIR / CODEX_HOME / ~/.codex"
            if self.extra_root:
                note = EXTRA_NOTE
            if zst and _zstd is None:
                note += f"; {zst} .jsonl.zst skipped (needs Python 3.14+)"
            elif zst:
                note += f"; {zst} .jsonl.zst"
            path = root / sub
            out.append(
                SourceInfo(
                    self.name,
                    source,
                    str(path),
                    path.is_dir(),
                    len(files) - (zst if _zstd is None else 0),
                    last,
                    note=note,
                )
            )
        db = self.state_db()
        out.append(
            SourceInfo(
                self.name,
                "state",
                str(db),
                db.is_file(),
                None,
                mtime(db),
                note="threads index; metadata only",
            )
        )
        idx = root / "session_index.jsonl"
        out.append(
            SourceInfo(
                self.name,
                "session_index",
                str(idx),
                idx.is_file(),
                None,
                mtime(idx),
                note="thread names; metadata only",
            )
        )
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

    def _load_threads(self) -> dict[str, dict[str, Any]]:
        db = self.state_db()
        if not db.is_file():
            return {}
        try:
            # In a home nobody is using, even a read-only open leaves -wal / -shm files behind.
            with open_sqlite(db, mode="copy" if self.extra_root else "ro") as conn:
                if "threads" not in table_names(conn):
                    return {}
                cols = {r[1] for r in conn.execute("PRAGMA table_info(threads)")}
                want = [c for c in ("id", "name", "title", "cwd", "model") if c in cols]
                if "id" not in want:
                    return {}
                rows = conn.execute(f"SELECT {', '.join(want)} FROM threads").fetchall()
                return {str(r["id"]): dict(r) for r in rows}
        except (sqlite3.Error, OSError) as exc:
            self.warn(f"{db}: {exc}", kind="index", file=db)
            return {}

    def _load_index(self) -> dict[str, str]:
        idx = self.root() / "session_index.jsonl"
        names: dict[str, str] = {}
        if not idx.is_file():
            return names
        try:
            for rec in iter_jsonl(idx):
                if rec.get("id") and rec.get("thread_name"):
                    names[str(rec["id"])] = str(rec["thread_name"])  # last line wins
        except OSError as exc:
            self.warn(f"{idx}: {exc}", kind="index", file=idx)
        return names

    def iter_sessions(self, filters: Filters) -> Iterator[Session]:
        threads = self._load_threads()
        index = self._load_index()
        skipped = 0
        seen: set[str] = set()
        for path, source in self._rollouts():
            if path.name.endswith(".zst") and _zstd is None:
                skipped += 1
                continue
            if filters.since:
                m = mtime(path)
                if m and m < filters.since:
                    continue
            s = self._summarize(path, source, threads, index)
            if s is None or s.id in seen:
                continue
            seen.add(s.id)
            yield s
        if skipped and not self._zst_warned:
            self._zst_warned = True
            self.warn(
                f"{skipped} compressed rollout(s) (.jsonl.zst) skipped: "
                "reading zstd needs Python 3.14+",
                kind="needs-python-3.14",
            )

    def _summarize(self, path: Path, source: str, threads: dict, index: dict) -> Session | None:
        m = _NAME.match(path.name)
        s = Session(
            id=m.group("thread") if m else path.stem,
            tool=self.name,
            source=source,
            path=str(path),
            ref=path,
        )
        st = _State()
        try:
            tally = tally_records(s, self._walk(path, st, session_id=s.id))
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the listing
            self.warn(f"{path}: {type(exc).__name__}: {exc}", file=path)
            return None
        meta = st.meta
        if meta.get("id"):
            s.id = str(meta["id"])
        if m and m.group("rollout"):
            s.id = f"{s.id}_{m.group('rollout')}"
        thread_id = s.id.split("_", 1)[0]
        row = threads.get(thread_id, {})
        s.cwd = meta.get("cwd") or st.first_turn_cwd or row.get("cwd")
        s.project = normalize_path(s.cwd)
        s.model = st.model or row.get("model")
        meta_ts = parse_ts(meta.get("timestamp"))
        if meta_ts:
            s.started_at = meta_ts
        _link(s, meta)
        title = index.get(thread_id) or row.get("name") or row.get("title")
        if not title and tally.first_user:
            title = (
                tally.first_user.strip().splitlines()[0][:80] if tally.first_user.strip() else None
            )
        s.title = title
        s.message_count, s.tool_call_count = tally.messages, tally.tool_calls
        for k, v in st.totals().items():
            setattr(s, k, v)
        return s

    def parent_session(self, session: Session) -> Session | None:
        for path, source in self._rollouts():
            m = _NAME.match(path.name)
            if m.group("thread") != session.parent_id or m.group("rollout"):
                continue
            first = next(self._records(path), {})
            if first.get("type") == "session_meta" and isinstance(first.get("payload"), dict):
                s = Session(id=session.parent_id, tool=self.name, source=source)
                _link(s, first["payload"])
                return s
        return None

    # ------------------------------------------------------------ events

    def iter_events(self, session: Session) -> Iterator[Event]:
        path = session.ref if isinstance(session.ref, Path) else Path(session.path or "")
        if path.name.endswith(".zst") and _zstd is None:
            self.warn(f"{path}: reading .jsonl.zst needs Python 3.14+", file=path)
            return
        for _rec, ev in self._walk(path, _State(), session_id=session.id):
            if ev is not None:
                yield ev

    def _records(self, path: Path, only: tuple[str, ...] = ()) -> Iterator[dict[str, Any]]:
        if path.name.endswith(".zst"):
            yield from _iter_zst(path)
            return
        try:
            yield from iter_jsonl(path, only_if_contains=only)
        except FileNotFoundError:
            # the compression worker may have replaced it while we were scanning
            zst = path.with_name(path.name + ".zst")
            if _zstd is None or not zst.is_file():
                raise
            yield from _iter_zst(zst)

    def _has_usage_records(self, path: Path) -> bool:
        if path.name.endswith(".zst"):
            return any(r.get("type") == "token_usage_record" for r in _iter_zst(path))
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"token_usage_record"' not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(rec, dict) and rec.get("type") == "token_usage_record":
                        return True
        except FileNotFoundError:
            return False
        return False

    def _walk(
        self, path: Path, st: _State, session_id: str
    ) -> Iterator[tuple[dict[str, Any], Event | None]]:
        st.record_mode = self._has_usage_records(path)
        tool_names: dict[str, str] = {}
        for rec in self._records(path):
            payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            t = rec.get("type")
            ts = parse_ts(rec.get("timestamp"))
            base = dict(session_id=session_id, tool=self.name, ts=ts, raw=rec)
            if t == "session_meta":
                if not st.meta:
                    st.meta = payload
                yield rec, None
            elif t == "turn_context":
                if payload.get("model"):
                    st.model = str(payload["model"])
                if st.first_turn_cwd is None and payload.get("cwd"):
                    st.first_turn_cwd = payload["cwd"]
                yield rec, None
            elif t == "response_item":
                ev = self._response_item(payload, base, st, tool_names)
                yield rec, ev
            elif t == "event_msg":
                yield rec, self._event_msg(payload, base, st)
            elif t == "token_usage_record":
                usage = _usage(payload.get("usage"))
                thread_total = _usage(payload.get("thread_token_usage"))
                if thread_total is not None:
                    st.record_total = thread_total
                elif usage is not None:
                    acc = st.record_sum or dict.fromkeys(_TOKEN_KEYS)
                    st.record_sum = {k: _add(acc[k], usage[k]) for k in _TOKEN_KEYS}
                yield (
                    rec,
                    Event(
                        role=None,
                        kind="usage",
                        text="token_usage_record",
                        model=st.model,
                        **(usage or {}),
                        **base,
                    ),
                )
            elif t == "compacted":
                text = payload.get("message")
                yield (
                    rec,
                    Event(
                        role="system",
                        kind="summary",
                        text=str(text) if text else "compacted",
                        **base,
                    ),
                )
            elif t:
                yield rec, Event(role=None, kind="raw", text=None, **base)
            else:
                yield rec, None

    def _response_item(self, p: dict, base: dict, st: _State, tool_names: dict) -> Event:
        pt = p.get("type")
        if pt == "message":
            role = p.get("role")
            text = _content_text(p.get("content"))
            if role in ("developer", "system"):
                return Event(role="system", kind="system", text=text, **base)
            if role == "user":
                if text and text.lstrip().startswith(_INJECTED_PREFIXES):
                    return Event(role="system", kind="system", text=text, **base)
                return Event(role="user", kind="message", text=text, **base)
            if role == "assistant":
                return Event(role="assistant", kind="message", text=text, model=st.model, **base)
            return Event(role=None, kind="raw", text=text, **base)
        if pt == "reasoning":
            text = "\n".join(
                str(b.get("text"))
                for b in p.get("summary") or []
                if isinstance(b, dict) and b.get("text")
            ) or _content_text(p.get("content"))
            return Event(
                role="assistant", kind="reasoning", text=text or None, model=st.model, **base
            )
        if pt in (
            "function_call",
            "custom_tool_call",
            "local_shell_call",
            "tool_search_call",
            "web_search_call",
        ):
            name = p.get("name") or {
                "local_shell_call": "local_shell",
                "tool_search_call": "tool_search",
                "web_search_call": "web_search",
            }.get(pt)
            cid = p.get("call_id") or p.get("id")
            if cid and name:
                tool_names[cid] = name
            if pt == "function_call":
                text = _json_text(p.get("arguments"))
            elif pt == "custom_tool_call":
                text = _json_text(p.get("input"))
            else:
                arg = p.get("action") if p.get("action") is not None else p.get("arguments")
                text = dumps_compact(arg) if arg is not None else None
            return Event(
                role="assistant",
                kind="tool_call",
                tool_name=name,
                call_id=cid,
                text=text,
                model=st.model,
                **base,
            )
        if pt in ("function_call_output", "custom_tool_call_output", "tool_search_output"):
            cid = p.get("call_id")
            return Event(
                role="tool",
                kind="tool_result",
                call_id=cid,
                tool_name=tool_names.get(cid),
                text=(text := _output_text(p.get("output"))),
                ok=_worked(tool_names.get(cid), text or ""),
                **base,
            )
        return Event(role=None, kind="raw", text=None, **base)

    def _event_msg(self, p: dict, base: dict, st: _State) -> Event | None:
        et = p.get("type")
        if et in _DUPLICATE_EVENTS:
            return None
        if et == "token_count":
            info = p.get("info")
            if not isinstance(info, dict):
                return None
            total = _usage(info.get("total_token_usage"))
            if total is None or total == st.count_total:
                return None  # repeated cumulative value
            prev = st.count_total
            st.count_total = total
            if st.record_mode:
                tokens = {}  # token_usage_record lines already carry these
            else:
                tokens = {k: _delta(total[k], prev[k] if prev else None) for k in _TOKEN_KEYS}
            return Event(
                role=None,
                kind="usage",
                text="token_count (cumulative)",
                model=st.model,
                **tokens,
                **base,
            )
        if et in ("task_complete", "turn_complete"):
            # last_agent_message repeats the final assistant message: not copied
            return Event(role="system", kind="turn_end", text=None, **base)
        if et == "turn_aborted":
            return Event(
                role="system",
                kind="system",
                text=f"turn aborted: {p.get('reason')}" if p.get("reason") else "turn aborted",
                **base,
            )
        return Event(role=None, kind="raw", text=None, **base)

    # ------------------------------------------------------------ activities

    def iter_activities(self, session: Session) -> Iterator[Activity]:
        path = session.ref if isinstance(session.ref, Path) else Path(session.path or "")
        thread_id = session.id.split("_", 1)[0]
        self._index_rollouts()
        copied_ids: set[str] = set()
        written: str | None = None  # second in which a fork's copy was written
        meta: dict[str, Any] | None = None
        spawns: dict[str, Activity] = {}
        started: dict[str, tuple[str, dict]] = {}  # call id -> (child id, record)
        ended: dict[str, str] = {}  # child id -> first outcome
        explicit: list[Activity] = []
        read: dict[str, Activity] = {}

        def new(kind: str, rec: dict, **values) -> Activity:
            return Activity(
                session_id=session.id,
                tool=self.name,
                kind=kind,
                ts=parse_ts(rec.get("timestamp")),
                **values,
            )

        for rec in self._records(path, _ACTIVITY_LINES):
            p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            pt = p.get("type")
            cid = p.get("call_id")
            if rec.get("type") == "session_meta":
                if meta is None:
                    meta = p
                    origins = self._origin_paths(meta, path)
                    if origins:
                        written = str(rec.get("timestamp"))[:19]
                        copied_ids = set().union(*(self._call_ids(o) for o in origins))
            elif pt == "item_completed":
                item = p.get("item") if isinstance(p.get("item"), dict) else {}
                child = item.get("agent_thread_id")
                if item.get("type") != "SubAgentActivity" or not child:
                    continue
                if item.get("kind") == "started" and item.get("id") not in copied_ids:
                    started[item.get("id")] = (child, rec)
                elif item.get("kind") in ("completed", "interrupted"):
                    ended.setdefault(child, item["kind"])
            elif rec.get("type") != "response_item" or cid in copied_ids:
                continue
            elif pt == "message" and p.get("role") == "user":
                text = (_content_text(p.get("content")) or "").lstrip()
                if text.startswith("<skill>") and str(rec.get("timestamp"))[:19] != written:
                    m = _SKILL_NAME.search(text)
                    name = m.group(1) if m else None
                    explicit.append(new("skill", rec, name=name, trigger="user", status="ok"))
            elif pt == "function_call" and p.get("name") == "spawn_agent" and cid:
                args = _loads(p.get("arguments"))
                kind = args.get("agent_type") if isinstance(args, dict) else None
                spawns[cid] = new("subagent", rec, name=kind or None, trigger="model", call_id=cid)
            elif pt == "function_call_output" and cid in spawns:
                text = _output_text(p.get("output")) or ""
                out = _loads(text)
                if isinstance(out, dict):
                    spawns[cid].child_id = out.get("agent_id") or None
                elif text.startswith("You are the newly spawned agent."):
                    del spawns[cid]  # this session's own launch, seen from inside
                else:
                    spawns[cid].status = "error"
            elif pt in ("function_call", "custom_tool_call", "local_shell_call"):
                for command in _commands(p):
                    for name in skills_read_by(command):
                        if name not in read:
                            read[name] = new(
                                "skill",
                                rec,
                                name=name,
                                trigger="file-read",
                                call_id=cid,
                                evidence="inferred",
                                key=("read", cid, name) if cid else None,
                            )

        yield from explicit
        named = {a.name for a in explicit}
        yield from (a for name, a in read.items() if name not in named)

        children = self._spawned.get(thread_id, {})
        for cid, (child, _rec) in started.items():
            if cid in spawns:
                spawns[cid].child_id = child
        linked = {a.child_id for a in spawns.values()}
        found = list(spawns.values())
        # Launched without a visible call, e.g. from inside `exec`.
        launches = {child: rec for child, rec in started.values()}
        for child, rec in {**children, **launches}.items():
            if child not in linked:
                found.append(new("subagent", rec, trigger="model", child_id=child))
        for act in found:
            child = act.child_id
            if child:
                act.name = act.name or _spawn_of(children.get(child)).get("agent_role") or None
                act.status = "ok" if ended.get(child) == "completed" else None
            act.key = ("child", child) if child else ("call", act.call_id)
            yield act

    def _index_rollouts(self) -> None:
        """Find every rollout and the parent of every subagent. Read from disk, not from the
        filtered session list, so no origin or child is missed."""
        if self._paths is not None:
            return
        self._paths = {}
        for path, _source in self._rollouts():
            if path.name.endswith(".zst") and _zstd is None:
                continue
            self._paths.setdefault(_NAME.match(path.name).group("thread"), []).append(path)
            try:
                first = next(self._records(path), {})
            except OSError as exc:
                self.warn(f"{path}: {exc}", file=path)
                continue
            parent = _spawn_of(first).get("parent_thread_id")
            if parent:
                child = first["payload"].get("id")
                self._spawned.setdefault(parent, {}).setdefault(child, first)

    def _origin_paths(self, meta: dict[str, Any], own: Path) -> list[Path]:
        origin = meta.get("forked_from_id")
        return [p for p in (self._paths or {}).get(origin, []) if p != own] if origin else []

    def _call_ids(self, path: Path) -> set[str]:
        if path not in self._ids_of:
            ids: set[str] = set()
            try:
                if path.name.endswith(".zst"):
                    for rec in _iter_zst(path):
                        payload = rec.get("payload")
                        if isinstance(payload, dict) and isinstance(payload.get("call_id"), str):
                            ids.add(payload["call_id"])
                else:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        for line in fh:
                            ids.update(_CALL_ID.findall(line))
            except OSError as exc:
                self.warn(f"{path}: {exc}", file=path)
            self._ids_of[path] = ids
        return self._ids_of[path]


class _State:
    """Per-rollout state shared between ``_walk`` and ``_summarize``."""

    def __init__(self) -> None:
        self.meta: dict[str, Any] = {}
        self.model: str | None = None
        self.first_turn_cwd: str | None = None
        self.record_mode = False
        self.count_total: dict[str, int | None] | None = None
        self.record_total: dict[str, int | None] | None = None
        self.record_sum: dict[str, int | None] | None = None

    def totals(self) -> dict[str, int | None]:
        if self.record_mode:
            chosen = self.record_total or self.record_sum or self.count_total
        else:
            chosen = self.count_total
        return dict(chosen) if chosen else dict.fromkeys(_TOKEN_KEYS)


# ------------------------------------------------------------ helpers


def _iter_zst(path: Path) -> Iterator[dict[str, Any]]:
    if _zstd is None:
        return
    with _zstd.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj


def _parent_of(meta: dict[str, Any]) -> str | None:
    if meta.get("parent_thread_id"):
        return str(meta["parent_thread_id"])
    src = meta.get("source")
    if isinstance(src, dict):
        spawn = (src.get("subagent") or {}) if isinstance(src.get("subagent"), dict) else {}
        spawn = spawn.get("thread_spawn") if isinstance(spawn.get("thread_spawn"), dict) else {}
        if spawn.get("parent_thread_id"):
            return str(spawn["parent_thread_id"])
    if meta.get("forked_from_id"):
        return str(meta["forked_from_id"])
    return None


def _link(s: Session, meta: dict[str, Any]) -> None:
    """Parent and origin from ``session_meta``."""
    s.parent_id = _parent_of(meta)
    src = meta.get("source")
    spawned = meta.get("parent_thread_id") or _spawn_of({"payload": meta}).get("parent_thread_id")
    s.child = bool(spawned) and isinstance(src, dict) and "subagent" in src
    set_origin(s, [meta.get("originator")], _ORIGINS)


def _spawn_of(first: dict[str, Any] | None) -> dict[str, Any]:
    """``source.subagent.thread_spawn`` of a rollout's first record."""
    value: Any = (first or {}).get("payload")
    for key in ("source", "subagent", "thread_spawn"):
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, dict) else {}


def _commands(p: dict[str, Any]) -> Iterator[str]:
    """Shell command lines in a tool call that mention ``SKILL.md``."""
    if p.get("type") == "custom_tool_call":
        # `exec` runs JavaScript: every string in it may be a command line.
        source = p.get("input") if p.get("name") == "exec" else None
        for m in _JS_STRING.finditer(source if isinstance(source, str) else ""):
            literal = m.group(0)
            if "SKILL.md" in literal and "*** Begin Patch" not in literal:
                yield _js_unescape(literal)
        return
    args = p.get("action") if p.get("type") == "local_shell_call" else _loads(p.get("arguments"))
    if not isinstance(args, dict):
        return
    command = args.get("cmd") or args.get("command")
    if isinstance(command, list) and command and all(isinstance(w, str) for w in command):
        shell = len(command) == 3 and re.fullmatch(r"-\w*c|-command", command[1], re.I)
        command = command[2] if shell else shlex.join(command)
    if isinstance(command, str):
        yield command


def _js_unescape(literal: str) -> str:
    plain = {"n": "\n", "t": "\t", "r": "\r"}
    return re.sub(r"\\(.)", lambda m: plain.get(m.group(1), m.group(1)), literal[1:-1], flags=re.S)


def _loads(value: Any) -> Any:
    try:
        return json.loads(value) if isinstance(value, str) else value
    except json.JSONDecodeError:
        return None


def _int(v: Any) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _usage(u: Any) -> dict[str, int | None] | None:
    """Codex TokenUsage -> normalized token fields (``None`` when not a dict)."""
    if not isinstance(u, dict):
        return None
    inp = _int(u.get("input_tokens"))
    cached = _int(u.get("cached_input_tokens"))
    if inp is not None and cached is not None:
        inp = max(inp - cached, 0)
    return {
        "tokens_in": inp,
        "tokens_out": _int(u.get("output_tokens")),
        "tokens_cache_read": cached,
        "tokens_cache_write": _int(u.get("cache_write_input_tokens")),
    }


def _delta(cur: int | None, prev: int | None) -> int | None:
    if cur is None:
        return None
    return cur - prev if prev is not None and cur >= prev else cur


def _add(a: int | None, b: int | None) -> int | None:
    if a is None and b is None:
        return None
    return (a or 0) + (b or 0)


def _content_text(content: Any) -> str | None:
    if isinstance(content, str):
        return content or None
    if not isinstance(content, list):
        return None
    parts = [
        str(b["text"])
        for b in content
        if isinstance(b, dict) and isinstance(b.get("text"), str) and b["text"]
    ]
    return "\n".join(parts) or None


def _output_text(output: Any) -> str | None:
    if isinstance(output, dict):  # older {content, success} shape
        output = output.get("content", output)
    if isinstance(output, list):
        return _content_text(output)
    if output is None:
        return None
    return output if isinstance(output, str) else dumps_compact(output)


def _worked(tool: str | None, text: str) -> bool | None:
    """Only the output text tells. For ``exec`` it is the script, not the commands in it."""
    if tool == "exec":
        return {"Script completed": True, "Script failed": False}.get(
            text.partition("\n")[0].strip()
        )
    if tool == "exec_command":
        # The command's own output follows and could hold the same line.
        m = _EXIT_CODE.search(f"\n{text}".partition("\nOutput:")[0])
        return m.group(1) == "0" if m else None
    return None


def _json_text(value: Any) -> str | None:
    """``arguments`` is a JSON string: re-serialize compactly when it parses."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return dumps_compact(json.loads(value))
        except json.JSONDecodeError:
            return value
    return dumps_compact(value)
