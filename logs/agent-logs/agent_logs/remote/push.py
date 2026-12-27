"""``agent-logs push``: put this device's sessions into a store, one object each.

A stored session is only ever replaced by one that holds at least as much:

- Read with a warning that nobody accepted: not uploaded when the store has a version.
- Fewer events than a version this device put before: not uploaded.
- As many events but less text: uploaded, and the stored version is kept next to it. The same
  when the size of the stored version is not known (the state was lost), or when lines of the
  tags file could not be used, so that a tag may be missing.

Only versions of the same device, tool and session are deleted, and only after the new one is
listed by the store. The time of the last success is kept per tool. It moves when everything
was read and uploaded, or the warnings that remain were accepted; the next run starts
``OVERLAP`` before it. It is about the folders that existed then: when another one appears,
everything is read.
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import sys
import tempfile
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agent_logs import bundle, tags
from agent_logs.adapters import TOOL_NAMES, load_many, with_extra_roots
from agent_logs.adapters.base import Adapter, ReadWarning
from agent_logs.model import Filters, Session
from agent_logs.query import iter_events, iter_sessions
from agent_logs.remote import config, device, state
from agent_logs.remote.init import confirm_device, device_in_use
from agent_logs.remote.stores import Store, StoreError

OVERLAP = timedelta(hours=24)
SAVE_EVERY = 30  # seconds
MAX_FAILURES = 3  # in a row, then the tool is given up: the store is most likely gone
MAX_TEXT = 300
_OLDEST = datetime(1970, 1, 1, tzinfo=timezone.utc)


@dataclass
class Result:
    uploaded: int = 0
    size: int = 0  # bytes, of the uploaded ones
    unchanged: int = 0
    held_back: int = 0  # not uploaded, to keep a stored version
    removed: int = 0
    warnings: list[ReadWarning] = field(default_factory=list)  # not accepted
    accepted: list[ReadWarning] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


def run(args: argparse.Namespace) -> int:
    try:
        with _clean_exit():
            return _run(args)
    except (config.ConfigError, state.StateError, state.AlreadyRunning, StoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 1


@contextmanager
def _clean_exit() -> Iterator[None]:
    """Let a scheduler or a closed terminal stop the push without leaving conversations in
    temporary files."""

    def stop(number, _frame):
        raise SystemExit(128 + number)

    names = [n for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n)]
    before = {n: signal.signal(getattr(signal, n), stop) for n in names}
    try:
        yield
    finally:
        for name, handler in before.items():
            signal.signal(getattr(signal, name), handler)


def _run(args: argparse.Namespace) -> int:
    settings = config.load()
    remote = config.pick(settings, args.remote)
    store = config.open_store(settings, remote)
    if args.dry_run:
        known = state.load(remote, settings.device, store.target())
        if known is None and device_in_use(store, settings.device):
            print(
                f"note: the store already has sessions of a device called {settings.device!r}, "
                "and this device has no record of a push there",
                file=sys.stderr,
            )
        known = known or state.new(settings.device, store.target())
        with tempfile.TemporaryDirectory(prefix="agent-logs-push-") as tmp:
            return _push(args, settings.device, store, known, Path(tmp), save=lambda: None)
    with state.lock(remote):
        known = state.load(remote, settings.device, store.target())
        if known is None:
            _first_run(store, settings.device)
            known = state.new(settings.device, store.target())
            state.save(remote, known)
        work = state.work_dir(remote)
        shutil.rmtree(work, ignore_errors=True)  # left by a push that was killed
        work.mkdir(mode=0o700)
        try:
            return _push(
                args, settings.device, store, known, work, save=lambda: state.save(remote, known)
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _first_run(store: Store, name: str) -> None:
    if not sys.stdin.isatty():
        if device_in_use(store, name):
            raise config.ConfigError(
                f"the store already has sessions of a device called {name!r}, and this device "
                "has no record of a push there. If the settings were copied from another "
                "device, change the name; if not, run `agent-logs push` once in a terminal"
            )
    elif not confirm_device(store, name):
        raise config.ConfigError("nothing was uploaded: run `agent-logs init` to change the name")


def _push(args, device_name: str, store: Store, known: dict[str, Any], work: Path, save) -> int:
    started = datetime.now(timezone.utc)  # before anything is read
    found = tags.load()
    if found.unreadable:
        # The sessions would replace their stored versions without the tags.
        print(f"error: {found.problem}", file=sys.stderr)
        return 1
    if found.problem:
        print(f"note: {found.problem}", file=sys.stderr)
    facts = device.describe(device_name)
    code = 0
    for tool in dict.fromkeys(args.tool or TOOL_NAMES):
        tool_state = known["tools"].setdefault(tool, {})
        job = _Tool(args, tool, tool_state, facts, store, found, work, save)
        result = job.result
        try:
            job.run(started)
        except (StoreError, state.StateError) as exc:
            result.failures.append(str(exc))
        finally:
            save()
        # Only a full run may say that everything up to ``started`` is uploaded.
        full = not (args.dry_run or args.since or args.project)
        if full and not result.failures and not result.warnings:
            tool_state["succeeded_at"] = state.stamp(started)
            tool_state["places"] = job.places
            save()
        _report(tool, result, args)
        code = 1 if result.failures or code == 1 else 2 if result.warnings else code
    return code


class _Tool:
    def __init__(self, args, tool, tool_state, facts, store, found, tmp, save) -> None:
        self.args, self.tool, self.state = args, tool, tool_state
        self.facts, self.store, self.found = facts, store, found
        self.tmp: Path = tmp
        self.save = save
        self.result = Result()
        self.versions: dict[str, dict[str, list[int]]] = tool_state.setdefault("sessions", {})
        self.accepted: dict[tuple[str, str], str] = {
            (a["kind"], a["file"]): a["signature"] for a in tool_state.get("accepted", [])
        }
        self.places: list[str] = []
        self.adapters: list[Adapter] = []
        self.own: list[ReadWarning] = []  # found by push itself
        self.saved_at = time.monotonic()

    def run(self, now: datetime) -> None:
        self.adapters, errors = load_many([self.tool])
        self.result.failures += errors
        self.adapters = with_extra_roots(self.adapters, self.found.roots)
        for a in self.adapters:
            a.tags = self.found.of(a.name)
        try:
            if self.found.broken:
                text = f"{self.found.broken} line(s) of the tags file cannot be used"
                self.own.append(ReadWarning(f"{self.tool}: {text}", "tags"))
            self._look_at_places()
            sessions = self._sessions(self._since(now))
            stored = self._stored()
            in_a_row = 0
            for group in _by_id(sessions):
                try:
                    self._one(group, stored.get(group[0].id, set()))
                    in_a_row = 0
                except StoreError as exc:
                    self.result.failures.append(str(exc))
                    in_a_row += 1
                    if in_a_row == MAX_FAILURES:
                        self.result.failures.append("gave up after repeated failures")
                        break
                if time.monotonic() - self.saved_at > SAVE_EVERY:
                    self.save()
                    self.saved_at = time.monotonic()
        finally:
            self._sort_warnings()

    # ------------------------------------------------------------ which sessions

    def _look_at_places(self) -> None:
        for a in self.adapters:
            for place in a.places():
                try:
                    if place.is_file():
                        open(place, "rb").close()
                    else:
                        os.scandir(place).close()
                except FileNotFoundError:
                    continue
                except OSError:
                    a.warn(f"{place}: cannot be opened", kind="place", file=place)
                    continue
                self.places.append(str(place))

    def _since(self, now: datetime) -> datetime | None:
        if self.args.since:
            return self.args.since
        last = state.succeeded_at(self.state)
        if last is None or not set(self.places) <= set(self.state.get("places", [])):
            return None
        # A clock that was ahead must not hide what was written since.
        return None if last > now else last - OVERLAP

    def _sessions(self, since: datetime | None) -> list[Session]:
        everything = Filters(tools=[self.tool], project=self.args.project)
        if since is None:
            return list(iter_sessions(self.adapters, everything))
        recent = Filters(tools=[self.tool], project=self.args.project, since=since, undated=True)
        out = list(iter_sessions(self.adapters, recent))
        # Tagged later: the log did not change, so the session, or a subagent that has its tags,
        # can be older than ``since``. Only then is it worth reading every log.
        starts: dict[str, datetime] = {s.id: s.started_at or _OLDEST for s in out}
        late = {
            sid
            for sid, ts in self.found.tagged_at.get(self.tool, {}).items()
            if ts >= since and starts.get(sid, _OLDEST) < since
        }
        if late:
            have = {(s.id, s.path) for s in out}
            for s in _with_subagents(list(iter_sessions(self.adapters, everything)), late):
                if (s.id, s.path) not in have:
                    out.append(s)
        return out

    def _stored(self) -> dict[str, set[str]]:
        """Session id -> hashes in the store. One listing per tool, not one per session."""
        out: dict[str, set[str]] = {}
        for item in self.store.list(bundle.prefix(self.facts["name"], self.tool)):
            key = bundle.parse_key(item.key)
            if key is not None:
                out.setdefault(key.session_id, set()).add(key.digest)
        return out

    # ------------------------------------------------------------ one session

    def _one(self, group: list[Session], stored: set[str]) -> None:
        sid = group[0].id
        if not bundle.valid_session_id(sid):
            self._warn(f"{sid!r}: the session id cannot be used in a key", "bad-id", sid)
            return
        best: tuple[Session, bundle.Bundle, bool] | None = None
        try:
            for n, session in enumerate(group):
                made, complete = self._read(session, self.tmp / f"{n}{bundle.SUFFIX}")
                if best is None or _amount(made) > _amount(best[1]):
                    best = session, made, complete
            assert best is not None
            self._publish(*best, stored)
        finally:
            for path in self.tmp.iterdir():
                path.unlink()

    def _read(self, session: Session, dest: Path) -> tuple[bundle.Bundle, bool]:
        """The bundle, and whether it was read without a warning that is not accepted."""
        seen = session.adapter.warnings
        before = len(seen)
        made = bundle.write(dest, session, iter_events(session), self.facts)
        about = [
            w
            for w in seen[:before]
            if w.kind == "index"
            or w.session == session.id
            or (w.file is not None and w.file == session.path)
        ]
        return made, all(self._is_accepted(w) for w in about + seen[before:])

    def _publish(
        self, session: Session, made: bundle.Bundle, complete: bool, stored: set[str]
    ) -> None:
        sid = session.id
        counts = self.versions.get(sid, {})
        before = [counts[d] for d in stored if d in counts]
        most = max((events for events, _chars in before), default=0)
        if made.events < most:
            self._warn(
                f"{sid}: {made.events} events now, {most} in the store; the stored version is kept",
                "fewer-events",
                sid,
            )
            self.result.held_back += 1
            return
        if made.digest in stored:
            self.result.unchanged += 1
        elif stored and not complete:
            self.result.held_back += 1
            return
        else:
            if not self.args.dry_run:
                self._put(bundle.Key(self.facts["name"], self.tool, sid, made.digest), made)
            self.result.uploaded += 1
            self.result.size += made.size
        if self.args.dry_run:
            return
        kept = {d: n for d, n in counts.items() if d in stored} | {made.digest: _amount(made)}
        self.versions[sid] = kept
        if not complete or self.found.broken:
            return
        for digest in sorted(stored - {made.digest}):
            # The number of events was compared above.
            if digest in kept and kept[digest][1] <= made.chars:
                self.store.delete(str(bundle.Key(self.facts["name"], self.tool, sid, digest)))
                del kept[digest]
                self.result.removed += 1

    def _put(self, key: bundle.Key, made: bundle.Bundle) -> None:
        self.store.put(str(key), made.path)
        if not any(o.key == str(key) for o in self.store.list(str(key))):
            raise StoreError(f"{key}: not listed after the upload")

    # ------------------------------------------------------------ warnings

    def _warn(self, text: str, kind: str, sid: str) -> None:
        self.own.append(ReadWarning(f"{self.tool}: {text}", kind, session=sid))

    def _is_accepted(self, w: ReadWarning) -> bool:
        if w.kind == "list":  # the tool as a whole: nothing says what is missing
            return False
        return self.args.accept_warnings or self.accepted.get(w.key) == w.signature

    def _sort_warnings(self) -> None:
        found = {w.key: w for a in self.adapters for w in a.warnings}
        found |= {w.key: w for w in self.own}
        for key, w in found.items():
            if not self._is_accepted(w):
                self.result.warnings.append(w)
                continue
            self.result.accepted.append(w)
            self.accepted[key] = w.signature
        if self.args.accept_warnings:
            self.state["accepted"] = [
                {"kind": kind, "file": file, "signature": signature}
                for (kind, file), signature in sorted(self.accepted.items())
            ]


def _amount(made: bundle.Bundle) -> list[int]:
    return [made.events, made.chars]


def _by_id(sessions: Iterable[Session]) -> list[list[Session]]:
    """One group per id: a tool can log one id twice. Two objects would replace each other, so
    only the one that ended last is used; when several did, the one with the most events."""
    groups: dict[str, list[Session]] = {}
    for s in sessions:
        groups.setdefault(s.id, []).append(s)

    def end(s: Session) -> datetime:
        return s.ended_at or s.started_at or _OLDEST

    return [[s for s in g if end(s) == max(map(end, g))] for g in groups.values()]


def _with_subagents(sessions: list[Session], ids: set[str]) -> list[Session]:
    """The sessions in ``ids`` and every subagent below them."""
    children: dict[str, list[str]] = {}
    for s in sessions:
        if s.is_subagent and s.parent_id:
            children.setdefault(s.parent_id, []).append(s.id)
    wanted: set[str] = set()
    todo = list(ids)
    while todo:
        sid = todo.pop()
        if sid not in wanted:
            wanted.add(sid)
            todo += children.get(sid, [])
    return [s for s in sessions if s.id in wanted]


# ---------------------------------------------------------------- output


def _report(tool: str, r: Result, args) -> None:
    if args.accept_warnings:
        for w in r.accepted:
            print(f"accepted: {_short(w.safe)}", file=sys.stderr)
    for w in r.warnings:
        print(f"warning: {_short(w.safe)}", file=sys.stderr)
    for text in r.failures:
        print(f"error: {tool}: {_short(text)}", file=sys.stderr)
    parts = [
        f"{'would upload' if args.dry_run else 'uploaded'} {r.uploaded} ({_size(r.size)})",
        f"unchanged {r.unchanged}",
    ]
    if r.held_back:
        parts.append(f"kept the stored version of {r.held_back}")
    if r.removed:
        parts.append(f"removed {r.removed} old version(s)")
    if r.accepted:
        parts.append(f"{len(r.accepted)} accepted warning(s)")
    print(f"{tool}: {', '.join(parts)}", flush=True)
    if r.warnings:
        print(
            f"note: {tool}: read incompletely, so the next push starts from the same time again. "
            "If nothing can be repaired, --accept-warnings stops these warnings from counting",
            file=sys.stderr,
        )


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= MAX_TEXT else line[: MAX_TEXT - 1] + "…"


def _size(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e5 else f"{n / 1e3:.1f} kB"
