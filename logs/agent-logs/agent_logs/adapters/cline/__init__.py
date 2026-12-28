"""Cline (VS Code extension / Cline CLI): two storage systems, both read.

Spec: skills/plugins/ai-tools-knowledge/skills/cline-logs/SKILL.md

- Data root: ``AGENT_LOGS_CLINE_DIR`` > ``CLINE_DATA_DIR`` (ignored when ``AGENT_LOGS_HOME``
  is set) > ``~/.cline/data``.
- A. SDK sessions (CLI and newer extension): ``<data>/sessions/<sid>/<sid>.json`` (meta) +
  ``<sid>.messages.json`` (conversation). The JSON files are canonical; the index
  ``<data>/db/sessions.db`` only adds parent/subagent links and rows whose directory is
  gone. ``Session.source`` is the recorded ``source`` (cli / vscode / ...), default ``sdk``.
  Extra ``*.messages.json`` in a session dir become ``source="subagent"`` sessions, joined to
  their index row by the ``sessionId`` in the file. The row's ``parent_session_id`` is the
  top session even for a grandchild, so the parent comes from ``parent_agent_id``.
- B. Legacy task format: ``<editor>/User/globalStorage/saoudrizwan.claude-dev/`` under
  ``appdata()`` (``state/taskHistory.json`` + ``tasks/<id>/``) -> ``source="vscode-legacy"``
  (``cursor-legacy`` etc. for forks), and ``<data>/tasks/`` (old CLI / JetBrains) ->
  ``source="cli-legacy"``. Events come from ``ui_messages.json`` (``partial`` entries are
  skipped); ``api_conversation_history.json`` is not read.
- ``origin`` comes from the recorded ``source`` (A) or the editor the task was found in (B).
- De-duplication: a legacy task whose id is an SDK session id, or is referenced by an SDK
  session's ``metadata.legacyTask`` / ``migratedFromLegacyTask``, is skipped (A wins).
- Tokens/cost: A counts ``metrics`` once per assistant message id; the session total is
  the larger of ``metadata.usage`` and that sum (``metadata.usage`` was observed to cover
  only the last run of a resumed session). B puts each ``api_req_started`` /
  ``deleted_api_reqs`` on a ``usage`` event; the session total prefers ``taskHistory``.
- Activities: SDK sessions only (B was not checked). A result does not name the child, so
  ``child_id`` is set only when exactly one child starts with the prompt of exactly one call.
  Hooks leave no usable record: a cancelled run does not say that a hook stopped it, and
  ``logs/hooks.jsonl`` is an audit log that is written without any hook.
- Never opened: ``<data>/secrets.json``, ``<data>/settings/`` (providers.json),
  ``globalState.json``; the data root is never scanned as a whole.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

from agent_logs.adapters.base import Adapter
from agent_logs.adapters.cline.common import load_json
from agent_logs.adapters.cline.legacy import LegacyReader, read_history
from agent_logs.adapters.cline.sdk import (
    SdkReader,
    first_prompt,
    legacy_ids,
    parent_of,
    row_metadata,
)
from agent_logs.model import Activity, Event, Filters, Session, SourceInfo
from agent_logs.paths import home, is_link_like, list_dir, mtime
from agent_logs.readers import read_json


class ClineAdapter(Adapter):
    name = "cline"
    env_var = "AGENT_LOGS_CLINE_DIR"
    activity_kinds = ("skill", "subagent")
    subagent_totals = True
    activity_gaps = dict.fromkeys(
        activity_kinds, "sessions in the older VS Code task format are not supported"
    )

    def __init__(self) -> None:
        super().__init__()
        self._sdk = SdkReader(self.name, self.warn)
        self._legacy = LegacyReader(self.name, self.warn)
        self._rows: dict[str, dict] | None = None

    def root(self) -> Path:
        env = os.environ.get(self.env_var)
        if env:
            return Path(env)
        if os.environ.get("CLINE_DATA_DIR") and not os.environ.get("AGENT_LOGS_HOME"):
            return Path(os.environ["CLINE_DATA_DIR"])
        return home() / ".cline" / "data"

    def places(self) -> list[Path]:
        return [
            self.root() / "sessions",
            self.root() / "db" / "sessions.db",
            *(tasks for _source, tasks, _history in self._legacy.roots(self.root())),
        ]

    # ------------------------------------------------------------ discovery

    def _sdk_dirs(self) -> list[Path]:
        return [p for p in list_dir(self.root() / "sessions") if p.is_dir()]

    def _task_dirs(self, tasks: Path) -> list[Path]:
        return [p for p in list_dir(tasks) if p.is_dir()]

    def detect(self) -> list[SourceInfo]:
        root = self.root()
        dirs = self._sdk_dirs()
        last = max((m for m in (mtime(d) for d in dirs) if m), default=None)
        out = [
            SourceInfo(
                self.name,
                "sdk",
                str(root / "sessions"),
                (root / "sessions").is_dir(),
                len(dirs),
                last,
                note=f"root via {self.env_var} / CLINE_DATA_DIR / ~/.cline/data",
            )
        ]
        db = root / "db" / "sessions.db"
        rows = None
        if db.is_file():
            rows = len(self._sdk.index_rows(db))
        out.append(
            SourceInfo(
                self.name,
                "sdk-index",
                str(db),
                db.is_file(),
                rows,
                mtime(db),
                note="index only; JSON is canonical",
            )
        )
        for source, tasks, _hist in self._legacy.roots(self.root()):
            if source != "vscode-legacy" and not tasks.is_dir():
                continue  # only list the default editor when absent
            tdirs = self._task_dirs(tasks)
            last = max((m for m in (mtime(d) for d in tdirs) if m), default=None)
            out.append(SourceInfo(self.name, source, str(tasks), tasks.is_dir(), len(tdirs), last))
        return out

    # ------------------------------------------------------------ sessions

    def iter_sessions(self, filters: Filters) -> Iterator[Session]:
        rows = self._index()
        # Both sets are filled by the SDK passes and must be complete before the legacy pass.
        seen: set[str] = set()
        legacy_refs: set[str] = set()
        yield from self._sdk_dir_sessions(filters, rows, seen, legacy_refs)
        yield from self._index_only_sessions(rows, seen, legacy_refs)
        yield from self._legacy_sessions(filters, seen, legacy_refs)

    def _index(self) -> dict[str, dict]:
        if self._rows is None:
            db = self.root() / "db" / "sessions.db"
            self._rows = self._sdk.index_rows(db) if db.is_file() else {}
        return self._rows

    def _sdk_dir_sessions(
        self, filters: Filters, rows: dict[str, dict], seen: set[str], legacy_refs: set[str]
    ) -> Iterator[Session]:
        for d in self._sdk_dirs():
            sid = d.name
            meta_path = d / f"{sid}.json"
            msgs_path = d / f"{sid}.messages.json"
            meta = read_json(meta_path) if meta_path.is_file() else None
            if not isinstance(meta, dict):
                meta = None
            # before the ``since`` check: a skipped session still hides its legacy copy
            seen.add(sid)
            extras = _extra_files(d, msgs_path.name)
            seen.update(f"{sid}__{_stem(p)}" for p in extras)
            md = meta.get("metadata") if meta else None
            legacy_refs |= legacy_ids(md if isinstance(md, dict) else {})
            if _older(filters, msgs_path, meta_path):
                continue
            if meta is None and not msgs_path.is_file():
                self.warn(f"{d}: no readable session json", file=d)
                continue
            s = self._sdk.session(sid, meta, rows.get(sid), meta_path, msgs_path)
            if s:
                yield s
            yield from self._extra_sessions(extras, sid, rows, seen)

    def _extra_sessions(
        self, files: list[Path], top: str, rows: dict[str, dict], seen: set[str]
    ) -> Iterator[Session]:
        for p in files:
            sid = child_session_id(p)
            seen.add(sid)
            row = rows.get(sid)
            parent = parent_of(row, rows) or top
            s = self._sdk.session(sid, None, row, p, p, parent=parent, source="subagent")
            if s:
                yield s

    def _index_only_sessions(
        self, rows: dict[str, dict], seen: set[str], legacy_refs: set[str]
    ) -> Iterator[Session]:
        """Index rows whose directory is gone."""
        for sid, row in rows.items():
            if sid in seen:
                continue
            seen.add(sid)
            legacy_refs |= legacy_ids(row_metadata(row))
            mp = Path(row["messages_path"]) if row.get("messages_path") else None
            if mp is not None and (not mp.is_file() or is_link_like(mp)):
                mp = None
            s = self._sdk.session(sid, None, row, None, mp)
            if s:
                s.parent_id = parent_of(row, rows)
                yield s

    def _legacy_sessions(
        self, filters: Filters, seen: set[str], legacy_refs: set[str]
    ) -> Iterator[Session]:
        for source, tasks, hist_path in self._legacy.roots(self.root()):
            if not tasks.is_dir() and not hist_path.is_file():
                continue
            history = read_history(hist_path)
            for td in self._task_dirs(tasks):
                tid = td.name
                if tid in seen or tid in legacy_refs:
                    continue
                seen.add(tid)  # before the ``since`` check: the first location wins
                if _older(filters, td / "ui_messages.json", td):
                    continue
                s = self._legacy.session(tid, source, td, history.get(tid))
                if s:
                    yield s

    def parent_session(self, session: Session) -> Session | None:
        pid = session.parent_id or ""
        rows = self._index()
        row = rows.get(pid)
        meta = read_json(self.root() / "sessions" / pid / f"{pid}.json")
        if row is None and not isinstance(meta, dict):
            return None
        s = self._sdk.session(pid, meta if isinstance(meta, dict) else None, row, None, None)
        if s:
            s.parent_id = parent_of(row, rows)
        return s

    # ------------------------------------------------------------ events

    def iter_events(self, session: Session) -> Iterator[Event]:
        ref = session.ref
        if not isinstance(ref, tuple):
            return
        if ref[0] == "sdk":
            path = ref[1]
            if path is None or not Path(path).is_file():
                return
            data = load_json(Path(path), self.warn)
            if data is not None:
                yield from self._sdk.events(data, session.id)
        elif ref[0] == "legacy":
            path = ref[1]
            if not Path(path).is_file():
                return
            data = load_json(Path(path), self.warn)
            if isinstance(data, list):
                yield from self._legacy.events(data, session.id)

    # ------------------------------------------------------------ activities

    def iter_activities(self, session: Session) -> Iterator[Activity]:
        ref = session.ref
        if not isinstance(ref, tuple) or ref[0] != "sdk" or ref[1] is None:
            return
        path = Path(ref[1])
        data = load_json(path, self.warn) if path.is_file() else None
        if data is None:
            return
        rows = self._index()
        prompts: dict[str, str | None] = {}  # child session id -> its first prompt
        for p in _extra_files(path.parent, path.name):
            sid = child_session_id(p)
            row = rows.get(sid)
            if sid != session.id and (row is None or parent_of(row, rows) == session.id):
                prompts[sid] = first_prompt(read_json(p))
        yield from self._sdk.activities(data, session.id, prompts)


def _stem(path: Path) -> str:
    return path.name[: -len(".messages.json")]


def _extra_files(d: Path, main_name: str) -> list[Path]:
    """``*.messages.json`` of the subagents in a session dir."""
    return [
        p
        for p in list_dir(d)
        if p.name.endswith(".messages.json")
        and p.name != main_name
        and p.name != f"{d.name}.messages.json"
        and p.is_file()
    ]


def child_session_id(path: Path) -> str:
    data = read_json(path)
    sid = data.get("sessionId") if isinstance(data, dict) else None
    # Not the id of the session the directory belongs to.
    return sid if isinstance(sid, str) and sid and sid != path.parent.name else _stem(path)


def _older(filters: Filters, path: Path, fallback: Path) -> bool:
    """True when ``filters.since`` rules the file out by its mtime."""
    if not filters.since:
        return False
    m = mtime(path) or mtime(fallback)
    return bool(m and m < filters.since)
