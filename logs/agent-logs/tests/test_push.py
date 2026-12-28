"""The archive format, the folder store and ``push``."""

import gzip
import hashlib
import json
import os
import signal
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from agent_logs import bundle, cli, tags
from agent_logs.adapters import TOOL_NAMES
from agent_logs.adapters.base import Adapter
from agent_logs.model import Event, Session
from agent_logs.remote import config, state
from agent_logs.remote import push as remote_push
from agent_logs.remote.stores import StoreError
from agent_logs.remote.stores.directory import DirectoryStore

DEVICE = {"name": "mac-1", "hostname": "h"}


def _read(path):
    return [json.loads(x) for x in gzip.decompress(path.read_bytes()).splitlines()]


# ---------------------------------------------------------------- format


def test_bundle_lines_and_stable_hash(tmp_path):
    s = Session(id="s1", tool="codex", tags={"k": "v"})
    events = [Event("s1", "codex", text="日本語"), Event("s1", "codex", text="\ud83d half")]
    a = bundle.write(tmp_path / "a.gz", s, iter(events), DEVICE)
    b = bundle.write(tmp_path / "b.gz", s, iter(events), DEVICE)
    assert a.path.read_bytes() == b.path.read_bytes()
    assert (a.digest, a.events, a.chars, a.size) == (b.digest, 2, 9, a.path.stat().st_size)
    assert a.digest == hashlib.sha256(gzip.decompress(a.path.read_bytes())).hexdigest()
    rows = _read(a.path)
    assert [r["record"] for r in rows] == ["envelope", "session", "event", "event"]
    assert rows[0]["v"] == 2 and rows[0]["device"] == DEVICE
    assert rows[1]["tags"] == {"k": "v"} and rows[2]["text"] == "日本語"


def test_keys():
    key = bundle.Key("mac-1", "codex", "s_1", "a" * 64)
    assert str(key) == f"v2/mac-1/codex/s_1/{'a' * 64}.jsonl.gz"
    assert bundle.parse_key(str(key)) == key
    for bad in (
        f"codex/s1/{'a' * 64}.jsonl.gz",  # the old format
        f"v2/mac-1/codex/../{'a' * 64}.jsonl.gz",
        f"v2/Mac/codex/s1/{'a' * 64}.jsonl.gz",
        "v2/mac-1/codex/s1/short.jsonl.gz",
    ):
        assert bundle.parse_key(bad) is None
    for bad in ("", "..", ".x", "a/b", "a\\b", "a:b", "id.", "id ", "a\nb", "x" * 201, None):
        assert not bundle.valid_session_id(bad)


# ---------------------------------------------------------------- folder store


@pytest.fixture
def folder(tmp_path):
    store = DirectoryStore({"path": str(tmp_path / "store")})
    store.create()
    return store


def test_folder_store(folder, tmp_path):
    src = tmp_path / "src"
    src.write_bytes(b"one")
    folder.put("v2/a/x/1", src)
    folder.put("v2/ab/x/1", src)
    assert [o.key for o in folder.list("v2/a/")] == ["v2/a/x/1"]
    assert sorted(o.key for o in folder.list("v2/a")) == ["v2/a/x/1", "v2/ab/x/1"]
    assert next(folder.list("v2/a/")).size == 3
    folder.get("v2/a/x/1", tmp_path / "back")
    assert (tmp_path / "back").read_bytes() == b"one"
    folder.delete("v2/a/x/1")
    folder.delete("v2/a/x/1")
    assert list(folder.list("v2/a/")) == [] == list(folder.list("v2/none/"))
    if os.name == "posix":
        kept = folder.root / "v2/ab/x/1"
        assert kept.stat().st_mode & 0o077 == 0 == kept.parent.stat().st_mode & 0o077


def test_folder_store_leaves_nothing_partial(folder, tmp_path):
    with pytest.raises(StoreError):
        folder.put("v2/a/1", tmp_path / "missing")
    assert list(folder.root.rglob("*/*/*")) == []
    left = folder.root / "v2/a/.partial-x"  # by a process that was killed
    left.write_text("x")
    (tmp_path / "src").write_text("y")
    folder.put("v2/a/1", tmp_path / "src")
    assert not left.exists()


def test_folder_store_refuses_to_leave_or_to_make_its_root(folder, tmp_path):
    src = tmp_path / "src"
    src.write_bytes(b"x")
    for bad in ("../x", "a//b", "/etc/x", "a/../../x", "a\\b"):
        with pytest.raises(StoreError):
            folder.put(bad, src)
    gone = DirectoryStore({"path": str(tmp_path / "unmounted")})
    with pytest.raises(StoreError, match="not a store"):
        gone.put("a", src)
    with pytest.raises(StoreError, match="not a store"):
        list(gone.list(""))
    assert not gone.root.exists()
    with pytest.raises(ValueError):
        DirectoryStore({"path": "relative"})


# ---------------------------------------------------------------- push


class FakeAdapter(Adapter):
    """Sessions held in memory. ``logs``: list of (Session, texts); texts may hold an error."""

    name = "claude"

    def __init__(self):
        super().__init__()
        self.logs, self.where = [], []

    def places(self):
        return self.where

    def iter_sessions(self, filters):
        for n, (s, _texts) in enumerate(self.logs):
            if not (filters.since and s.ended_at and s.ended_at < filters.since):
                yield replace(s, ref=n)

    def iter_events(self, session):
        for text in self.logs[session.ref][1]:
            if isinstance(text, Exception):
                raise text
            yield Event(session.id, self.name, text=text)


NOW = datetime.now(timezone.utc)


def _s(sid="s1", *, days=0.0, **kw):
    end = NOW - timedelta(days=days)
    return Session(id=sid, tool="claude", started_at=end, ended_at=end, path=f"/log/{sid}", **kw)


@pytest.fixture
def push(fixture_home, folder, monkeypatch, capsys):
    """``push(*argv, code=0)`` for ``push.adapter`` into ``folder``; returns the output."""
    fixture_home("claude")
    config.save(config.Config("mac-1", {"main": {"type": "dir", "path": str(folder.root)}}))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    monkeypatch.setattr(remote_push, "TOOL_NAMES", ("claude",))

    def fresh(_names):
        a = FakeAdapter()
        a.logs, a.where = call.logs, call.places
        for warning, kw in call.warnings:
            a.warn(warning, **kw)
        return [a], []

    monkeypatch.setattr(remote_push, "load_many", fresh)

    def call(*argv, code=0):
        assert cli.main(["push", *argv]) == code
        captured = capsys.readouterr()
        return captured.out + captured.err

    call.logs, call.warnings, call.places = [], [], []
    return call


def _stored(folder, device="mac-1"):
    """session id -> list of event texts, one entry per stored version."""
    out = {}
    for item in folder.list(f"v2/{device}/"):
        key = bundle.parse_key(item.key)
        rows = _read(folder.root / item.key)
        out.setdefault(key.session_id, []).append([r["text"] for r in rows[2:]])
    return out


def _state():
    return json.loads(state.state_path("main").read_text())["tools"].get("claude", {})


def test_push_uploads_then_skips_then_replaces(push, folder):
    push.logs = [(_s("s1"), ["a"]), (_s("s10"), ["x"])]
    assert "uploaded 2" in push()
    assert "uploaded 0" in push() and "unchanged 2" in push()
    push.logs[0] = (_s("s1"), ["a", "b"])
    assert "removed 1" in push()
    assert _stored(folder) == {"s1": [["a", "b"]], "s10": [["x"]]}
    if os.name == "posix":
        assert state.state_path("main").stat().st_mode & 0o077 == 0


def test_other_devices_are_not_touched(push, folder, tmp_path):
    other = tmp_path / "o"
    other.write_bytes(b"x")
    keys = [f"v2/mac-10/claude/s1/{'a' * 64}.jsonl.gz", f"claude/s1/{'a' * 64}.jsonl.gz"]
    for key in keys:
        folder.put(key, other)
    push.logs = [(_s("s1"), ["a"])]
    push()
    push.logs = [(_s("s1"), ["a", "b"])]
    push()
    assert {o.key for o in folder.list("")} > set(keys)


def test_a_partial_read_does_not_replace(push, folder):
    push.logs = [(_s("s1"), ["a", "b"]), (_s("s2"), ["x"])]
    push()
    first = _state()["succeeded_at"]
    push.logs = [(_s("s1"), ["a", "b", "c", OSError("cut")]), (_s("s2"), ["x", "y"])]
    push.logs.append((_s("s3"), ["n", OSError("cut")]))
    said = push(code=2)
    assert "events: s1: OSError" in said and "kept the stored version of 1" in said
    # The others are uploaded, and a new one too: a part is better than nothing.
    assert _stored(folder) == {"s1": [["a", "b"]], "s2": [["x", "y"]], "s3": [["n"]]}
    assert _state()["succeeded_at"] == first
    push.logs = [(_s("s1"), ["a", "b", "c"]), (_s("s3"), ["n", "m"])]
    push()
    assert _stored(folder)["s1"] == [["a", "b", "c"]] and _stored(folder)["s3"] == [["n", "m"]]


@pytest.mark.parametrize(
    "about", ({"file": "/log/s1"}, {"session": "s1"}, {"kind": "index", "file": "/titles.db"})
)
def test_a_warning_of_the_listing_counts_for_its_session(push, folder, about):
    push.logs = [(_s("s1"), ["a"])]
    push()
    push.logs = [(_s("s1"), ["a", "b"])]
    push.warnings = [("bad", about)]
    push(code=2)
    assert _stored(folder) == {"s1": [["a"]]}
    push.warnings = [("bad", {"file": "/log/unrelated"})]
    push(code=2)
    assert _stored(folder) == {"s1": [["a", "b"]]}


def test_fewer_events_do_not_replace(push, folder):
    push.logs = [(_s("s1"), ["a", "b"])]
    push()
    push.logs = [(_s("s1"), ["a"])]
    assert "1 events now, 2 in the store" in push(code=2)
    push("--accept-warnings")
    push()  # known now, and still not uploaded
    assert _stored(folder) == {"s1": [["a", "b"]]}


def test_versions_of_unknown_length_are_kept(push, folder, monkeypatch):
    push.logs = [(_s("s1"), ["a", "b"])]
    push()
    state.state_path("main").unlink()
    push.logs = [(_s("s1"), ["c"])]
    assert "already has sessions" in push(code=1)  # nobody to ask
    assert _stored(folder) == {"s1": [["a", "b"]]}
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _p: "n")
    push(code=1)
    assert not state.state_path("main").exists()
    monkeypatch.setattr("builtins.input", lambda _p: "y")
    push()
    push.logs = [(_s("s1"), ["c", "d"])]
    push()
    assert sorted(_stored(folder)["s1"]) == [["a", "b"], ["c", "d"]]


def test_accepted_warnings(push, folder):
    push.logs = [(_s("s1"), ["a"])]
    push.warnings = [("broken", {"kind": "broken-line", "file": "/log/s1"})]
    assert "--accept-warnings" in push(code=2)
    assert "succeeded_at" not in _state()
    assert "accepted: claude: broken" in push("--accept-warnings")
    assert [(a["kind"], a["file"]) for a in _state()["accepted"]] == [("broken-line", "/log/s1")]
    push.logs = [(_s("s1"), ["a", "b"])]
    assert "1 accepted" in push()
    assert _stored(folder) == {"s1": [["a", "b"]]} and _state()["succeeded_at"]
    push.warnings.append(("other", {"kind": "read", "file": "/log/s1"}))
    said = push(code=2)
    assert "other" in said and "warning: claude: broken" not in said


def test_the_same_id_twice(push, folder):
    push.logs = [(_s("s1", days=0.1), ["old", "1", "2"]), (_s("s1"), ["new"])]
    push()
    assert _stored(folder) == {"s1": [["new"]]}
    push.logs = [(_s("s2"), ["short"]), (_s("s2"), ["long", "1"]), (_s("s2"), ["x"])]
    push()
    push()
    assert _stored(folder)["s2"] == [["long", "1"]]


def test_since_the_last_success_with_overlap(push, folder):
    push()
    push.logs = [(_s("in", days=0.9), ["a"]), (_s("out", days=1.1), ["a"])]
    push()
    assert set(_stored(folder)) == {"in"}
    before = _state()["succeeded_at"]
    data = json.loads(state.state_path("main").read_text())
    data["tools"]["claude"]["succeeded_at"] = "2020-01-01T00:00:00Z"
    state.state_path("main").write_text(json.dumps(data))
    push("--since", "3d")
    push("--project", "x")
    assert set(_stored(folder)) == {"in", "out"}
    assert _state()["succeeded_at"] == "2020-01-01T00:00:00Z"
    push("--tool", "claude")
    assert _state()["succeeded_at"] >= before
    data["tools"]["claude"]["succeeded_at"] = "2999-01-01T00:00:00Z"  # the clock was wrong
    state.state_path("main").write_text(json.dumps(data))
    push.logs = [(_s("late", days=5), ["a"])]
    push()
    assert "late" in _stored(folder)
    data["tools"]["claude"]["succeeded_at"] = "yesterday"
    state.state_path("main").write_text(json.dumps(data))
    push(code=1)


def test_a_tag_added_later_is_uploaded_with_the_subagents(push, folder):
    child = {"source": "subagent"}
    push.logs = [
        (_s("p", days=9), ["a"]),
        (_s("c", days=9, parent_id="p", **child), ["b"]),
        (_s("g", days=9, parent_id="c", **child), ["b"]),
        (_s("fork", days=9, parent_id="p"), ["b"]),
        (_s("other", days=9), ["b"]),
    ]
    push()
    tags.append("claude", "p", {"k": "v"})
    assert "uploaded 3" in push()
    stored = [_read(folder.root / o.key)[1] for o in folder.list("v2/")]
    assert {s["id"] for s in stored if s["tags"] == {"k": "v"}} == {"p", "c", "g"}
    assert len(stored) == 5


def test_unreadable_tags_stop_the_push(push, folder):
    push.logs = [(_s("s1"), ["a"])]
    tags.tags_path().mkdir(parents=True)
    push(code=1)
    assert _stored(folder) == {}


def test_dry_run_changes_nothing(push, folder):
    push.logs = [(_s("s1"), ["FAKE-SECRET"])]
    said = push("--dry-run")
    assert "would upload 1" in said and "FAKE-SECRET" not in said
    assert _stored(folder) == {} and not state.state_path("main").parent.exists()
    push("--dry-run", "--accept-warnings", code=1)


def test_unusable_id(push, folder):
    push.logs = [(_s("a/b"), ["a"]), (_s("ok"), ["a"])]
    assert "cannot be used" in push(code=2)
    assert set(_stored(folder)) == {"ok"}


def test_store_failures(push, folder, monkeypatch):
    push.logs = [(_s("s1"), ["a"]), (_s("s2"), ["a"])]
    push()
    before = _state()["succeeded_at"]
    push.logs = [(_s("s1"), ["a", "b"]), (_s("s2"), ["a", "b"])]
    real = DirectoryStore.put

    def put(self, key, path):
        if "/s1/" in key:
            raise StoreError("s1: no")
        real(self, key, path)

    monkeypatch.setattr(DirectoryStore, "put", put)
    assert "s1: no" in push(code=1)
    assert _stored(folder) == {"s1": [["a"]], "s2": [["a", "b"]]}
    assert _state()["succeeded_at"] == before
    # Accepted but not listed: the old version stays.
    monkeypatch.setattr(DirectoryStore, "put", lambda *_: None)
    assert "not listed" in push(code=1)
    assert _stored(folder)["s1"] == [["a"]]
    push.logs = [(_s(f"n{i}"), ["a"]) for i in range(9)]
    assert push(code=1).count("not listed") == remote_push.MAX_FAILURES


def test_a_second_push_does_not_start(push, folder):
    push.logs = [(_s("s1"), ["a"])]
    with state.lock("main"):
        assert "is running" in push(code=1)
    assert _stored(folder) == {}


def test_no_temporary_files_remain(push, tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "t"))
    (tmp_path / "t").mkdir()
    work = state.work_dir("main")
    work.mkdir(parents=True)
    (work / "left-by-a-killed-push").write_text("x")
    push.logs = [(_s("s1"), ["a"]), (_s("s2"), [OSError("x")])]
    push(code=2)
    push("--dry-run", code=2)
    assert list((tmp_path / "t").iterdir()) == [] and not work.exists()


def test_a_signal_cleans_up(push, folder, monkeypatch):
    before = signal.getsignal(signal.SIGTERM)
    push.logs = [(_s("s1"), ["a"])]
    monkeypatch.setattr(DirectoryStore, "put", lambda *_: signal.raise_signal(signal.SIGTERM))
    with pytest.raises(SystemExit) as stopped:
        push()
    assert stopped.value.code == 128 + signal.SIGTERM
    assert not state.work_dir("main").exists()
    assert signal.getsignal(signal.SIGTERM) is before


def test_an_unmounted_disk_is_not_a_store(push, folder):
    push.logs = [(_s("s1"), ["a"])]
    push()
    before = _state()["succeeded_at"]
    folder.root.rename(folder.root.with_name("disk"))
    folder.root.mkdir()  # the mount point stays
    assert "connected" in push(code=1)
    assert list(folder.root.iterdir()) == [] and _state()["succeeded_at"] == before


def test_a_new_place_is_read_from_the_beginning(push, folder, tmp_path):
    usual, other = tmp_path / "usual", tmp_path / "other"
    other.mkdir()
    push.places = [other, usual]
    push()
    push.logs = [(_s("old", days=30), ["a"])]
    push()
    assert _stored(folder) == {}
    usual.mkdir()
    push()
    assert set(_stored(folder)) == {"old"}
    usual.rmdir()
    push()
    usual.mkdir()  # it was away for a while
    push.logs.append((_s("old2", days=30), ["a"]))
    push()
    assert set(_stored(folder)) == {"old", "old2"}


@pytest.mark.skipif(os.name != "posix" or not os.geteuid(), reason="needs file permissions")
def test_a_place_that_cannot_be_opened(push, tmp_path):
    closed = tmp_path / "closed"
    closed.mkdir(mode=0)
    push.places = [closed]
    assert "PermissionError" in push(code=2)
    assert "succeeded_at" not in _state()


def test_acceptance_ends_when_the_file_changes(push, tmp_path):
    db = tmp_path / "x.db"
    db.write_text("broken")
    push.warnings = [("cannot be read", {"file": db})]
    push("--accept-warnings")
    push()
    db.write_text("repaired, then broken again")
    push(code=2)


def test_a_failed_listing_cannot_be_accepted(push):
    push.warnings = [("listing failed", {"kind": "list"})]
    push("--accept-warnings", code=2)
    push(code=2)


def test_the_text_of_an_error_is_not_shown(push):
    push.logs = [(_s("s1"), [ValueError("invalid: 'FAKE-SECRET'")])]
    assert "FAKE-SECRET" not in push(code=2) + push("--accept-warnings")
    assert "FAKE-SECRET" not in state.state_path("main").read_text()


def test_as_many_events_with_less_text_keep_both(push, folder):
    push.logs = [(_s("s1"), ["long text"])]
    push()
    push.logs = [(_s("s1"), ["long"])]
    push()
    assert sorted(_stored(folder)["s1"]) == [["long"], ["long text"]]
    push.logs = [(_s("s1"), ["long text", "more"])]
    push()
    assert _stored(folder)["s1"] == [["long text", "more"]]


def test_a_session_without_times(push, folder):
    push()
    push.logs = [(replace(_s("s1"), started_at=None, ended_at=None), ["a"])]
    push()
    assert set(_stored(folder)) == {"s1"}


def test_a_broken_tag_line_does_not_remove_tags(push, folder):
    push.logs = [(_s("s1"), ["a"])]
    tags.append("claude", "s1", {"k": "v"})
    push()
    tags.tags_path().write_text("{broken\n")
    assert "cannot be used" in push(code=2)
    stored = [_read(folder.root / o.key)[1]["tags"] for o in folder.list("v2/")]
    assert sorted(stored, key=len) == [{}, {"k": "v"}]
    push("--accept-warnings")
    push()


@pytest.mark.parametrize("tool", TOOL_NAMES)
def test_real_adapters(fixture_home, folder, capsys, monkeypatch, tool):
    fixture_home(tool)
    config.save(config.Config("mac-1", {"main": {"type": "dir", "path": str(folder.root)}}))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    export_code = cli.main(["export", "--tool", tool])
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert cli.main(["push", "--tool", tool]) == export_code
    assert "FAKE" not in capsys.readouterr().out
    stored = [_read(folder.root / o.key) for o in folder.list("v2/")]
    assert {s[1]["id"] for s in stored} == {r["id"] for r in rows if r["record"] == "session"}
    assert sum(len(s) - 2 for s in stored) == sum(r["record"] == "event" for r in rows)
