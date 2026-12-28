"""Reading the copies: ``--from`` and ``--device``."""

import gzip
import json
from datetime import datetime, timedelta, timezone

import pytest

from agent_logs import archive, bundle, cli
from agent_logs.model import Event, Session
from agent_logs.paths import archive_dir, config_path

T0 = datetime(2026, 3, 1, tzinfo=timezone.utc)
LOCAL = "11111111-1111-1111-1111-111111111111"  # in fixtures/claude


@pytest.fixture
def copy(fixture_home, tmp_path):
    """Put a copy as ``pull`` would; ``device=None`` is the old format."""
    fixture_home("claude")
    config_path().parent.mkdir(parents=True)
    config_path().write_text('device = "mac-1"\n[remotes.main]\nkey = "FAKE-SECRET"\n')

    def call(sid, texts=("hello",), *, device="win-1", tool="claude", hours=0, end=None, **kw):
        end = end or T0 + timedelta(hours=hours)
        session = Session(sid, tool, started_at=T0, ended_at=end, **kw)
        tmp = tmp_path / "made"
        made = bundle.write(
            tmp, session, [Event(sid, tool, ts=T0, text=t) for t in texts], {"name": device}
        )
        if device is None:
            data = gzip.decompress(tmp.read_bytes()).split(b"\n", 1)[1]
            tmp.write_bytes(gzip.compress(data))
        path = archive_dir() / "main" / str(bundle.Key(device, tool, sid, made.digest))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(path)
        return path

    return call


@pytest.fixture
def run(capsys):
    def call(*argv, code=0):
        assert cli.main(list(argv)) == code
        captured = capsys.readouterr()
        assert "FAKE-SECRET" not in captured.out + captured.err
        call.err = captured.err
        return captured.out

    return call


def _sessions(run, *argv):
    out = run("sessions", "--json", "-n", "0", *argv)
    return {r["id"]: r for r in map(json.loads, out.splitlines())}


def test_from_decides_what_is_read(copy, run):
    copy("s1")
    copy("s0", device=None)
    local = _sessions(run)
    assert LOCAL in local and "s1" not in local and local[LOCAL]["device"] == "mac-1"
    copies = _sessions(run, "--from", "archive")
    assert {i: r["device"] for i, r in copies.items()} == {"s1": "win-1", "s0": None}
    assert _sessions(run, "--from", "all").keys() == local.keys() | copies.keys()


def test_device_filter(copy, run):
    copy("s1")
    copy("s0", device=None)
    assert _sessions(run, "--from", "all", "--device", "win-1").keys() == {"s1"}
    assert LOCAL in _sessions(run, "--from", "all", "--device", "mac-1,win-1")
    assert _sessions(run, "--device", "win-1") == {}
    assert "--from all" in run.err
    assert LOCAL in _sessions(run, "--device", "mac-1") and run.err == ""


def test_the_version_that_ended_last_is_used(copy, run):
    copy("s1", hours=1, title="old", tags={"k": "v"})
    copy("s1", hours=2, title="new", device="mac-1")
    copy("s1", hours=3, title="newest", device=None)
    assert _sessions(run, "--from", "archive")["s1"]["title"] == "newest"
    # The filters look at the one that is used, except --device.
    assert _sessions(run, "--from", "archive", "--tag", "k=v") == {}
    assert _sessions(run, "--from", "archive", "--device", "win-1")["s1"]["title"] == "old"


def test_ties(copy, run):
    copy("s1", ["a much longer text"], device=None, title="old format")
    copy("s1", ["a"], title="short")
    copy("s1", ["a", "b" * 500], title="long")
    assert _sessions(run, "--from", "archive")["s1"]["title"] == "long"
    ended = datetime.fromisoformat(_sessions(run)[LOCAL]["ended_at"])
    copy(LOCAL, ["x" * 5000], end=ended, title="copy")
    assert _sessions(run, "--from", "all")[LOCAL]["title"] != "copy"
    copy(LOCAL, end=ended + timedelta(seconds=1), title="later")
    assert _sessions(run, "--from", "all")[LOCAL]["title"] == "later"


def test_show_and_search(copy, run):
    copy("s1", ["日本語の検索"])
    out = run("show", "s1", "--from", "archive")
    assert "win-1  claude:s1" in out and "日本語の検索" in out
    run("show", "s1", code=1)
    run("show", "s1", "--from", "all", "--device", "mac-1", code=1)
    assert json.loads(run("show", "s1", "--from", "all", "--json", "--raw"))["raw"] is None
    assert "no original records" in run.err
    hit = json.loads(run("search", "検索", "--from", "all", "--json"))
    assert (hit["session_id"], hit["device"]) == ("s1", "win-1")
    assert run("search", "検索", "--from", "archive").startswith("win-1  claude:s1")
    run("search", "検索", code=1)


def test_stats_by_device(copy, run):
    copy("s1", message_count=2, tokens_in=5)
    copy("s0", device=None)
    rows = json.loads(run("stats", "--by", "device", "--from", "all", "--json"))["rows"]
    counts = {r["key"]: r["sessions"] for r in rows}
    assert counts["win-1"] == counts["(unknown)"] == 1 and counts["mac-1"] >= 1
    assert "win-1" in run("stats", "--by", "device", "--from", "archive")


@pytest.mark.parametrize("where", ["archive", "all"])
@pytest.mark.parametrize(
    "argv",
    [["activity"]]
    + [["stats", "--by", b] for b in ("skill", "subagent", "hook", "tool-name", "mcp-server")],
)
def test_uses_are_refused_and_not_shown_as_zero(copy, run, argv, where):
    copy("s1")
    assert run(*argv, "--from", where, code=2) == ""
    assert "needs the logs themselves" in run.err


def test_origin_filter_finds_every_recorded_value(copy, run):
    copy("s1", origin="terminal", origin_raw=["cli", "claude-vscode"])
    for origin in ("terminal", "vscode"):
        assert "s1" in _sessions(run, "--from", "archive", "--origin", origin)
    assert _sessions(run, "--from", "archive", "--origin", "print") == {}


def test_a_damaged_copy_is_a_warning(copy, run):
    copy("s1")
    bad = copy("s2", ["x" * 20])
    bad.write_bytes(bad.read_bytes()[:20])
    assert _sessions(run, "--from", "archive").keys() == {"s1"}
    assert "warning" in run.err and "pull again" in run.err
    # Cut off after the session line: found while the events are read.
    late = copy("s3", [str(n) * 50 for n in range(20000)])
    late.write_bytes(late.read_bytes()[:-2000])
    run("search", "nothing like this", "--from", "archive", code=1)
    assert "damaged or cut off" in run.err


def test_no_copies_is_said(copy, run):
    assert _sessions(run, "--from", "archive") == {}
    assert "agent-logs pull" in run.err


def test_a_tool_this_version_does_not_know(copy, run):
    copy("s1", tool="newtool")
    assert _sessions(run, "--from", "archive")["s1"]["tool"] == "newtool"
    assert "hello" in run("show", "newtool:s1", "--from", "archive")


def test_this_device(copy):
    assert archive.this_device() == "mac-1"
    for text in ('device = "Not Usable"', "FAKE-SECRET", ""):
        config_path().write_text(text)
        assert archive.this_device() is None
    config_path().unlink()
    assert archive.this_device() is None


def test_values_of_another_type_are_dropped():
    s = Session.from_dict(
        {
            "id": "s1",
            "tool": "claude",
            "title": 3,
            "message_count": "7",
            "tokens_in": True,
            "cost": 1,
            "tags": {"a": "b", "c": 4},
            "origin_raw": "cli",
            "started_at": "never",
            "later_field": 1,
        }
    )
    assert (s.title, s.message_count, s.tokens_in, s.cost) == (None, None, None, 1)
    assert (s.tags, s.origin_raw, s.started_at) == ({"a": "b"}, None, None)
