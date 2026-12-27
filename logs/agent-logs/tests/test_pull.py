"""``pull``: from a folder store to the copies on this device."""

import gzip
import hashlib
import json
import os

import pytest

from agent_logs import bundle, cli
from agent_logs.model import Event, Session
from agent_logs.paths import archive_dir
from agent_logs.remote import config, state
from agent_logs.remote.stores import StoreError
from agent_logs.remote.stores.directory import DirectoryStore


@pytest.fixture
def store(tmp_path):
    out = DirectoryStore({"path": str(tmp_path / "store")})
    out.create()
    return out


@pytest.fixture
def put(store, tmp_path):
    """``put("s1", ["text"], device="mac-1")`` -> key; ``device=None`` is the old format."""

    def call(sid, texts, *, device="mac-1", tool="claude"):
        tmp = tmp_path / "made"
        session = Session(sid, tool)
        events = [Event(sid, tool, text=t) for t in texts]
        made = bundle.write(tmp, session, events, {"name": device})
        digest = made.digest
        if device is None:
            data = gzip.decompress(tmp.read_bytes()).split(b"\n", 1)[1]
            tmp.write_bytes(gzip.compress(data, mtime=0))
            digest = hashlib.sha256(data).hexdigest()
        key = str(bundle.Key(device, tool, sid, digest))
        store.put(key, tmp)
        return key

    return call


@pytest.fixture
def pull(fixture_home, store, capsys):
    fixture_home("claude")
    config.save(config.Config("mac-1", {"main": {"type": "dir", "path": str(store.root)}}))

    def call(*argv, code=0):
        assert cli.main(["pull", *argv]) == code
        captured = capsys.readouterr()
        return captured.out + captured.err

    return call


def _copies():
    root = archive_dir() / "main"
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_pull_copies_both_formats_then_nothing(pull, put):
    keys = {put("s1", ["a"]), put("s1", ["b"], device="win-1"), put("s0", ["c"], device=None)}
    said = pull()
    assert "mac-1 claude: pulled 1" in said and "(unknown device) claude: pulled 1" in said
    assert _copies() == keys
    assert "total: pulled 0 (0.0 kB), unchanged 3" in pull()
    if os.name == "posix":
        for path in [archive_dir().parent, *archive_dir().parent.rglob("*")]:
            assert path.stat().st_mode & 0o077 == 0, path


def test_dry_run_changes_nothing(pull, put):
    put("s1", ["a"])
    assert "would pull 1" in pull("--dry-run")
    assert not archive_dir().parent.exists()


def test_filters(pull, put, store):
    old, win = put("s1", ["a"]), put("s2", ["b"], device="win-1")
    codex, unnamed = put("s3", ["c"], tool="codex"), put("s4", ["d"], device=None)
    put("s5", ["e"], device="win-10")
    os.utime(store.root / old, (0, 0))
    pull("--device", "win-1")
    assert _copies() == {win}
    pull("--tool", "codex")
    assert _copies() == {win, codex}
    pull("--since", "1d", "--tool", "claude", "--device", "mac-1")
    assert _copies() == {win, codex}
    pull("--since", "1d")
    assert old not in _copies() and unnamed in _copies()


def test_a_replaced_version_is_removed_but_not_one_that_is_only_gone(pull, put, store):
    first, gone = put("s1", ["a"]), put("s2", ["x"])
    other = put("s1", ["a"], device="win-1")
    pull()
    second = put("s1", ["a", "b"])
    assert "removed" not in pull()
    assert {first, second} <= _copies()  # the store has both
    store.delete(first)
    store.delete(gone)
    assert "removed 1 old version(s)" in pull()
    assert _copies() == {second, gone, other}


def test_since_does_not_remove_a_version_the_store_still_has(pull, put, store):
    first = put("s1", ["a"])
    pull()
    os.utime(store.root / first, (0, 0))
    second = put("s1", ["a", "b"])
    pull("--since", "1d")
    assert _copies() == {first, second}


def test_a_failed_download_keeps_what_is_here(pull, put, store, monkeypatch):
    first, good = put("s1", ["a"]), put("s2", ["x"])
    pull()
    second = put("s1", ["a", "b"])
    third = put("s2", ["x", "y"])
    store.delete(first)
    store.delete(good)
    real = DirectoryStore.get

    def get(self, key, path):
        if key == second:
            path.write_bytes(b"half")
            raise StoreError(f"{key}: Timeout")
        real(self, key, path)

    monkeypatch.setattr(DirectoryStore, "get", get)
    assert "Timeout" in pull(code=1)
    assert _copies() == {first, third}
    monkeypatch.undo()


def test_damaged_objects_are_not_kept(pull, put, store):
    keys = [put(f"s{n}", ["a"]) for n in range(4)]
    good = put("good", ["a"])
    path = [store.root / k for k in keys]
    path[0].write_bytes(path[0].read_bytes()[:-9])  # cut off
    path[1].write_bytes(gzip.compress(b"FAKE-SECRET\n"))
    path[2].write_bytes(path[3].read_bytes())  # another session
    data = gzip.decompress(path[3].read_bytes())
    path[3].write_bytes(gzip.compress(data + b"{}\n"))
    said = pull(code=2)
    assert said.count("not kept") == 4 and "FAKE-SECRET" not in said
    assert _copies() == {good}


def test_a_device_cannot_write_as_another(pull, put, store):
    key = put("s1", ["a"])
    fake = store.root / key.replace("mac-1", "win-1")
    fake.parent.mkdir(parents=True)
    fake.write_bytes((store.root / key).read_bytes())
    assert "another device" in pull(code=2)
    assert _copies() == {key}


def test_keys_cannot_lead_out_of_the_folder(pull, put, monkeypatch):
    good = put("s1", ["a"])
    digest = "a" * 64
    bad = [
        f"v2/../claude/s1/{digest}.jsonl.gz",
        f"v2/mac-1/claude/../{digest}.jsonl.gz",
        f"../s1/{digest}.jsonl.gz",
        f"claude/../{digest}.jsonl.gz",
        f"claude/a\\b/{digest}.jsonl.gz",
        "/etc/passwd",
        f"v3/mac-1/claude/s1/{digest}.jsonl.gz",
    ]
    real = DirectoryStore.list

    def listing(self, prefix):
        found = list(real(self, prefix))
        yield from found
        for key in bad:
            yield type(found[0])(key, 1, found[0].modified)

    monkeypatch.setattr(DirectoryStore, "list", listing)
    assert "1 object(s) need a newer agent-logs" in pull()
    assert _copies() == {good}


def test_a_copy_cut_short_is_fetched_again(pull, put):
    key = put("s1", ["a"])
    pull()
    path = archive_dir() / "main" / key
    whole = path.read_bytes()
    path.write_bytes(whole[:5])
    left = archive_dir() / "main/.partial/x"  # by a pull that was killed
    left.parent.mkdir()
    left.write_text("x")
    assert "pulled 1" in pull()
    assert path.read_bytes() == whole and not left.parent.exists()


def test_gives_up_when_the_store_is_gone(pull, put, monkeypatch):
    for n in range(30):
        put(f"s{n}", ["a"])

    def get(self, key, path):
        raise StoreError("connection refused")

    monkeypatch.setattr(DirectoryStore, "get", get)
    said = pull(code=1)
    assert "gave up" in said and "connection refused (5 times)" in said


def test_one_pull_at_a_time_and_push_may_run(pull, put):
    put("s1", ["a"])
    with state.lock("main"):
        pull()
    with state.lock("main", "pull"):
        assert "is running" in pull(code=1)


def test_old_keys():
    digest = "a" * 64
    key = bundle.Key(None, "codex", "s1", digest)
    assert str(key) == f"codex/s1/{digest}.jsonl.gz" and bundle.parse_any_key(str(key)) == key
    new = bundle.Key("mac-1", "codex", "s1", digest)
    assert bundle.parse_any_key(str(new)) == new
    assert bundle.parse_any_key(f"v3/s1/{digest}.jsonl.gz") is None
    assert bundle.is_newer("v3/x") and not bundle.is_newer("v2/x") and not bundle.is_newer("vx/x")


def test_sessions_and_events_survive_the_round_trip(tmp_path, fixture_home):
    from agent_logs.adapters import TOOL_NAMES, load
    from agent_logs.model import Filters
    from agent_logs.query import iter_events, iter_sessions

    for tool in TOOL_NAMES:
        fixture_home(tool)
        seen = 0
        for s in iter_sessions([load(tool)], Filters()):
            events = [e.to_dict() for e in iter_events(s)]
            made = bundle.write(tmp_path / "b", s, iter_events(s), {"name": "mac-1"})
            key = bundle.Key("mac-1", tool, s.id, made.digest)
            bundle.verify(made.path, key)
            stored = json.loads(json.dumps(s.to_dict()))
            assert Session.from_dict(bundle.read_session(made.path, key)).to_dict() == stored
            back = [Event.from_dict(d).to_dict() for d in bundle.read_events(made.path, key)]
            assert back == json.loads(json.dumps(events))
            assert "device" not in stored  # it would change the hash of every stored session
            seen += 1
        assert seen
