"""``agent-logs pull``: copy the sessions of every device from a store to this one.

The copies are at ``<archive_dir>/<remote>/`` under the key they have in the store. An object is
downloaded next to them, checked against the hash in its key, and only then moved in place.

A copy is deleted in one case: the store has other versions of the same session of the same
device, all of those that were asked for are here, and this one is not among them. What is only
gone from the store stays.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from agent_logs import archive, bundle
from agent_logs.paths import archive_dir
from agent_logs.remote import config, state
from agent_logs.remote.common import clean_exit, short, size
from agent_logs.remote.stores import Store, Stored, StoreError

WORKERS = 8
MAX_FAILURES = 5  # in a row: the store is most likely gone
UNKNOWN = "(unknown device)"  # shown for the old format
_WORK = ".partial"  # not a usable tool name, so never read as a copy

_Session = tuple[str | None, str, str]  # device, tool, session id


@dataclass
class Count:
    new: int = 0
    size: int = 0
    unchanged: int = 0
    removed: int = 0


@dataclass
class Job:
    folder: Path  # of the remote
    counts: dict[tuple[str, str], Count] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    damaged: list[str] = field(default_factory=list)
    incomplete: set[_Session] = field(default_factory=set)

    def count(self, key: bundle.Key) -> Count:
        return self.counts.setdefault((key.device or UNKNOWN, key.tool), Count())

    def path(self, key: bundle.Key) -> Path:
        # Every part of a ``Key`` was checked: none can lead out of the folder.
        return self.folder.joinpath(*str(key).split("/"))


def run(args: argparse.Namespace) -> int:
    try:
        with clean_exit():
            return _run(args)
    except (config.ConfigError, state.AlreadyRunning, StoreError) as exc:
        print(f"error: {short(str(exc))}", file=sys.stderr)
    except OSError as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 1


def _run(args: argparse.Namespace) -> int:
    settings = config.load()
    remote = config.pick(settings, args.remote)
    store = config.open_store(settings, remote)
    job = Job(archive_dir() / remote)
    if args.dry_run:
        missing, _listed = _look(args, store, job)
        for key, item in missing:
            _add(job, key, item)
        return _report(job, args)
    with state.lock(remote, "pull"):
        archive.make_dirs(job.folder)
        work = job.folder / _WORK
        shutil.rmtree(work, ignore_errors=True)  # left by a pull that was killed
        work.mkdir(mode=0o700)
        try:
            missing, listed = _look(args, store, job)
            _download(store, job, missing, work)
            _remove_replaced(job, listed)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return _report(job, args)


def _look(
    args, store: Store, job: Job
) -> tuple[list[tuple[bundle.Key, Stored]], dict[_Session, set[str]]]:
    """What to download, and every version the store has of the sessions that were asked for.
    The listing is read to its end before anything is changed."""
    prefixes = [bundle.prefix(d) for d in sorted(args.device)] if args.device else [""]
    listed: dict[_Session, set[str]] = {}
    chosen: list[tuple[bundle.Key, Stored]] = []
    newer = 0
    for item in (o for p in prefixes for o in store.list(p)):
        key = bundle.parse_any_key(item.key)
        if key is None:
            newer += bundle.is_newer(item.key)
            continue
        if args.tool and key.tool not in args.tool:
            continue
        listed.setdefault(_session(key), set()).add(key.digest)
        if not (args.since and item.modified < args.since):
            chosen.append((key, item))
    if newer:
        print(f"note: {newer} object(s) need a newer agent-logs", file=sys.stderr)
    missing = []
    for key, item in chosen:
        if _size_of(job.path(key)) == item.size:
            job.count(key).unchanged += 1
        else:
            missing.append((key, item))
    asked = {_session(key) for key, _item in chosen}
    return missing, {s: digests for s, digests in listed.items() if s in asked}


def _download(
    store: Store, job: Job, missing: Iterable[tuple[bundle.Key, Stored]], work: Path
) -> None:
    in_a_row = 0
    pool = ThreadPoolExecutor(WORKERS)
    try:
        running = {pool.submit(_one, store, job, k, o, work): (k, o) for k, o in missing}
        for done in as_completed(running):
            key, item = running[done]
            try:
                done.result()
            except StoreError as exc:
                job.incomplete.add(_session(key))
                job.failures.append(str(exc))
                in_a_row += 1
                if in_a_row == MAX_FAILURES:
                    job.failures.append("gave up after repeated failures")
                    # Which others are here is not known any more.
                    job.incomplete.update(_session(k) for k, _o in running.values())
                    break
                continue
            except bundle.BadBundle as exc:
                job.incomplete.add(_session(key))
                job.damaged.append(f"{key}: {exc}")
            else:
                _add(job, key, item)
            in_a_row = 0
    finally:
        pool.shutdown(cancel_futures=True)


def _one(store: Store, job: Job, key: bundle.Key, item: Stored, work: Path) -> None:
    fd, name = tempfile.mkstemp(dir=work)  # mode 0600, kept when the store writes to it
    os.close(fd)
    tmp = Path(name)
    try:
        store.get(str(key), tmp)
        bundle.verify(tmp, key)
        dest = job.path(key)
        archive.make_dirs(dest.parent)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def _remove_replaced(job: Job, listed: dict[_Session, set[str]]) -> None:
    for session, digests in listed.items():
        if session in job.incomplete:
            continue
        key = bundle.Key(*session, "0" * 64)
        try:
            names = os.listdir(job.path(key).parent)
        except FileNotFoundError:
            continue
        have = {n.removesuffix(bundle.SUFFIX) for n in names if n.endswith(bundle.SUFFIX)}
        if not have & digests:
            continue
        for digest in have - digests:
            job.path(bundle.Key(*session, digest)).unlink(missing_ok=True)
            job.count(key).removed += 1


def _session(key: bundle.Key) -> _Session:
    return key.device, key.tool, key.session_id


def _size_of(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return None


def _add(job: Job, key: bundle.Key, item: Stored) -> None:
    count = job.count(key)
    count.new += 1
    count.size += item.size


def _report(job: Job, args) -> int:
    for text in job.damaged:
        print(f"warning: not kept: {short(text)}", file=sys.stderr)
    for text, times in Counter(job.failures).items():
        print(f"error: {short(text)}{f' ({times} times)' if times > 1 else ''}", file=sys.stderr)
    verb = "would pull" if args.dry_run else "pulled"
    total = Count()
    for (device, tool), c in sorted(job.counts.items()):
        print(f"{device} {tool}: {_line(verb, c)}")
        total.new += c.new
        total.size += c.size
        total.unchanged += c.unchanged
        total.removed += c.removed
    print(f"total: {_line(verb, total)}")
    return 1 if job.failures else 2 if job.damaged else 0


def _line(verb: str, c: Count) -> str:
    removed = f", removed {c.removed} old version(s)" if c.removed else ""
    return f"{verb} {c.new} ({size(c.size)}), unchanged {c.unchanged}{removed}"
