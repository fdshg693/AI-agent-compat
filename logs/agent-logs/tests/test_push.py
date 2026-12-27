"""The archive format, the folder store and ``push``."""

import gzip
import hashlib
import json
import os

import pytest

from agent_logs import bundle
from agent_logs.model import Event, Session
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
    assert (a.digest, a.events, a.size) == (b.digest, 2, a.path.stat().st_size)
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
    assert [p for p in folder.root.rglob("*") if p.is_file()] == []


def test_folder_store_refuses_to_leave_or_to_make_its_root(folder, tmp_path):
    src = tmp_path / "src"
    src.write_bytes(b"x")
    for bad in ("../x", "a//b", "/etc/x", "a/../../x", "a\\b"):
        with pytest.raises(StoreError):
            folder.put(bad, src)
    gone = DirectoryStore({"path": str(tmp_path / "unmounted")})
    with pytest.raises(StoreError, match="does not exist"):
        gone.put("a", src)
    with pytest.raises(StoreError, match="does not exist"):
        list(gone.list(""))
    assert not gone.root.exists()
    with pytest.raises(ValueError):
        DirectoryStore({"path": "relative"})
