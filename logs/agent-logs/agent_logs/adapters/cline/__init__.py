"""Cline (VS Code extension / Cline CLI): two storage systems, both read.

Spec: skills/plugins/ai-tools-knowledge/skills/cline-logs/SKILL.md

- Data root: ``AGENT_LOGS_CLINE_DIR`` > ``CLINE_DATA_DIR`` (ignored when ``AGENT_LOGS_HOME``
  is set) > ``~/.cline/data``.
- A. SDK sessions (CLI and newer extension): ``<data>/sessions/<sid>/<sid>.json`` (meta) +
  ``<sid>.messages.json`` (conversation). The JSON files are canonical; the index
  ``<data>/db/sessions.db`` only adds parent/subagent links and rows whose directory is
  gone. ``Session.source`` is the recorded ``source`` (cli / vscode / ...), default ``sdk``.
  Extra ``*.messages.json`` in a session dir become ``source="subagent"`` sessions.
- B. Legacy task format: ``<editor>/User/globalStorage/saoudrizwan.claude-dev/`` under
  ``appdata()`` (``state/taskHistory.json`` + ``tasks/<id>/``) -> ``source="vscode-legacy"``
  (``cursor-legacy`` etc. for forks), and ``<data>/tasks/`` (old CLI / JetBrains) ->
  ``source="cli-legacy"``. Events come from ``ui_messages.json`` (``partial`` entries are
  skipped); ``api_conversation_history.json`` is not read.
- De-duplication: a legacy task whose id is an SDK session id, or is referenced by an SDK
  session's ``metadata.legacyTask`` / ``migratedFromLegacyTask``, is skipped (A wins).
- Tokens/cost: A counts ``metrics`` once per assistant message id; the session total is
  the larger of ``metadata.usage`` and that sum (``metadata.usage`` was observed to cover
  only the last run of a resumed session). B puts each ``api_req_started`` /
  ``deleted_api_reqs`` on a ``usage`` event; the session total prefers ``taskHistory``.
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
from agent_logs.adapters.cline.sdk import SdkReader, legacy_ids, row_metadata
from agent_logs.model import Event, Filters, Session, SourceInfo
from agent_logs.paths import home, is_link_like, list_dir, mtime
from agent_logs.readers import read_json


class ClineAdapter(Adapter):
    name = "cline"
    env_var = "AGENT_LOGS_CLINE_DIR"

    def __init__(self) -> None:
        super().__init__()
        self._sdk = SdkReader(self.name, self.warn)
        self._legacy = LegacyReader(self.name, self.warn)

    def root(self) -> Path:
        env = os.environ.get(self.env_var)
        if env:
            return Path(env)
        if os.environ.get("CLINE_DATA_DIR") and not os.environ.get("AGENT_LOGS_HOME"):
            return Path(os.environ["CLINE_DATA_DIR"])
        return home() / ".cline" / "data"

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
        db = self.root() / "db" / "sessions.db"
        rows = self._sdk.index_rows(db) if db.is_file() else {}
        # Both sets are filled by the SDK passes and must be complete before the legacy pass.
        seen: set[str] = set()
        legacy_refs: set[str] = set()
        yield from self._sdk_dir_sessions(filters, rows, seen, legacy_refs)
        yield from self._index_only_sessions(rows, seen, legacy_refs)
        yield from self._legacy_sessions(filters, seen, legacy_refs)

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
            md = meta.get("metadata") if meta else None
            legacy_refs |= legacy_ids(md if isinstance(md, dict) else {})
            if _older(filters, msgs_path, meta_path):
                continue
            if meta is None and not msgs_path.is_file():
                self.warn(f"{d}: no readable session json")
                continue
            s = self._sdk.session(sid, meta, rows.get(sid), meta_path, msgs_path)
            if s:
                yield s
            yield from self._extra_sessions(d, sid, msgs_path.name)

    def _extra_sessions(self, d: Path, parent: str, main_name: str) -> Iterator[Session]:
        """Other ``*.messages.json`` in a session dir (subagents)."""
        suffix = ".messages.json"
        for p in list_dir(d):
            if not p.name.endswith(suffix) or p.name == main_name or not p.is_file():
                continue
            sid = p.name[: -len(suffix)]
            s = self._sdk.session(sid, None, None, p, p, parent=parent, source="subagent")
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


def _older(filters: Filters, path: Path, fallback: Path) -> bool:
    """True when ``filters.since`` rules the file out by its mtime."""
    if not filters.since:
        return False
    m = mtime(path) or mtime(fallback)
    return bool(m and m < filters.since)
