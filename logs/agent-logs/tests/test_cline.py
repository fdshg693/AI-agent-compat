import builtins
import io
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_logs import cli
from agent_logs.adapters.cline import ClineAdapter
from agent_logs.model import Filters
from agent_logs.query import find_session

A = "1780000000000_aaaaa"
B = "1780000100000_bbbbb"
SUB = "1780000200000_ccccc"
GONE = "1780000300000_ddddd"
MIGRATED = "1770000000000"  # same id in SDK sessions and legacy tasks
VIA_META = "1770000500000"  # legacy task referenced by metadata.migratedFromLegacyTask
LEGACY = "1770000900000"
OLD_CLI = "1760000000000"


def _sessions():
    a = ClineAdapter()
    return a, {s.id: s for s in a.iter_sessions(Filters())}


def _lines(out: str):
    return [json.loads(x) for x in out.splitlines() if x.strip()]


def _utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_detect(fixture_home):
    fixture_home("cline")
    src = {s.source: s for s in ClineAdapter().detect()}
    assert src["sdk"].exists and src["sdk"].count == 4
    assert src["sdk-index"].exists and src["sdk-index"].count == 4
    assert src["vscode-legacy"].exists and src["vscode-legacy"].count == 3
    assert src["cli-legacy"].count == 1
    assert "cursor-legacy" not in src  # absent forks are not listed


def test_sessions_both_systems_and_dedup(fixture_home):
    fixture_home("cline")
    a, ss = _sessions()
    assert set(ss) == {A, B, SUB, GONE, MIGRATED, LEGACY, OLD_CLI}
    assert VIA_META not in ss
    assert ss[MIGRATED].source == "vscode"  # SDK copy wins
    assert ss[MIGRATED].title == "Migrated task (sdk copy)"

    s = ss[A]
    assert s.source == "cli" and s.project == "C:/Users/alice/proj"
    assert s.cwd == "C:\\Users\\alice\\proj\\sub"
    assert s.title == "Fix the build" and s.model == "example-model"
    assert s.started_at == _utc(2026, 5, 28, 20, 26, 40)
    assert s.ended_at == _utc(2026, 5, 28, 20, 30, 0)
    assert (s.message_count, s.tool_call_count) == (4, 1)
    # SDK inputTokens (30) includes cacheReadTokens (20); tokens_in excludes cache reads
    assert (s.tokens_in, s.tokens_out, s.tokens_cache_read, s.tokens_cache_write) == (10, 15, 20, 0)
    assert s.cost == 0.003

    b = ss[B]
    assert b.source == "vscode" and b.title == "Add tests" and b.ended_at is not None
    # metadata.usage smaller than the per-message metrics -> the metrics sum wins
    assert (b.tokens_in, b.tokens_out, b.tokens_cache_write) == (100, 50, 10)
    assert b.cost == 0.05
    assert (b.message_count, b.tool_call_count) == (1, 1)

    sub = ss[SUB]
    assert sub.source == "subagent" and sub.parent_id == A
    assert (sub.tokens_in, sub.tokens_out) == (7, 3)

    gone = ss[GONE]  # only in sessions.db
    assert gone.title == "Gone session" and gone.message_count is None
    assert (gone.tokens_in, gone.cost) == (5, 0.0005)

    leg = ss[LEGACY]
    assert leg.source == "vscode-legacy" and leg.project == "C:/Users/alice/legacy"
    assert leg.title == "Refactor utils" and leg.model == "legacy-model"
    assert leg.started_at == _utc(2026, 2, 2, 2, 55, 0)
    assert leg.ended_at == datetime.fromtimestamp(1770000999, timezone.utc)
    assert (leg.message_count, leg.tool_call_count) == (3, 1)
    # taskHistory totals; recorded zero cost stays 0.0 (not None)
    assert (leg.tokens_in, leg.tokens_out, leg.tokens_cache_read, leg.tokens_cache_write) == (
        300,
        40,
        100,
        0,
    )
    assert leg.cost == 0.0

    old = ss[OLD_CLI]  # no taskHistory -> sums of api_req_started
    assert old.source == "cli-legacy" and old.title == "Old cli task"
    assert (old.tokens_in, old.tokens_out, old.tokens_cache_read, old.tokens_cache_write) == (
        40,
        4,
        2,
        1,
    )
    assert old.cost == 0.004 and old.tool_call_count == 1
    assert not a.warnings


def test_since_prefilter_keeps_working(fixture_home):
    fixture_home("cline")
    ss = list(ClineAdapter().iter_sessions(Filters(since=_utc(2000, 1, 1))))
    assert len(ss) == 7


def test_sdk_events(fixture_home):
    fixture_home("cline")
    a, ss = _sessions()
    events = list(a.iter_events(ss[A]))
    assert [(e.kind, e.role) for e in events] == [
        ("message", "user"),
        ("reasoning", "assistant"),
        ("message", "assistant"),
        ("tool_call", "assistant"),
        ("tool_result", "tool"),
        ("message", "assistant"),
        ("message", "user"),
    ]
    call, result = events[3], events[4]
    assert call.tool_name == "read_files" and call.call_id == "t1" and "src/app.ts" in call.text
    assert result.tool_name == "read_files" and result.call_id == "t1"
    # tokens once per assistant message, on its first event
    assert events[1].tokens_in == 10 and events[2].tokens_in is None and events[3].tokens_in is None
    assert sum(e.tokens_out or 0 for e in events) == 15
    assert events[-1].ts is None  # message without ts
    assert events[1].model == "example-model"

    bev = list(a.iter_events(ss[B]))
    assert bev[2].kind == "tool_result" and bev[2].tool_name == "run_commands"
    assert bev[2].text == "1 passed"
    assert list(a.iter_events(ss[GONE])) == []


def test_legacy_events(fixture_home):
    fixture_home("cline")
    a, ss = _sessions()
    events = list(a.iter_events(ss[LEGACY]))
    assert [e.kind for e in events] == [
        "message",
        "usage",
        "message",
        "tool_call",
        "usage",
        "message",
        "system",
    ]
    assert events[0].role == "user" and events[2].role == "assistant"
    assert events[3].tool_name == "readFile"
    assert sum(e.tokens_in or 0 for e in events) == 300
    assert all(not (e.raw or {}).get("partial") for e in events)
    old = list(a.iter_events(ss[OLD_CLI]))
    assert [(e.kind, e.tool_name) for e in old if e.tool_name] == [
        ("tool_call", "execute_command"),
        ("tool_result", "execute_command"),
    ]


def test_secret_files_never_opened(fixture_home, monkeypatch):
    fixture_home("cline")
    opened: list[str] = []
    real_open, real_io_open = builtins.open, io.open
    real_read_text, real_read_bytes = Path.read_text, Path.read_bytes

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    def spy_io(file, *args, **kwargs):
        opened.append(str(file))
        return real_io_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy_io)
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, *a, **k: (opened.append(str(self)), real_read_text(self, *a, **k))[1],
    )
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda self, *a, **k: (opened.append(str(self)), real_read_bytes(self, *a, **k))[1],
    )

    a = ClineAdapter()
    a.detect()
    dumped = []
    for s in a.iter_sessions(Filters()):
        dumped.append(json.dumps(s.to_dict()))
        dumped.extend(
            json.dumps(e.to_dict(include_raw=True), default=str) for e in a.iter_events(s)
        )
    assert opened  # the spy saw the session files
    assert not [
        p for p in opened if p.endswith(("secrets.json", "providers.json", "globalState.json"))
    ]
    assert all("SHOULD-NEVER-BE-READ" not in d for d in dumped)


def test_find_session(fixture_home):
    fixture_home("cline")
    a = ClineAdapter()
    assert find_session([a], "17800001")[1].id == B


def test_cli_end_to_end(fixture_home, capsys):
    fixture_home("cline")
    assert cli.main(["sessions", "--tool", "cline", "--json", "--project", "alice/legacy"]) == 0
    assert {r["id"] for r in _lines(capsys.readouterr().out)} == {MIGRATED, LEGACY}

    assert cli.main(["stats", "--tool", "cline", "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["total"]["sessions"] == 7

    assert cli.main(["search", "readFile", "--tool", "cline", "--json"]) == 0
    assert _lines(capsys.readouterr().out)

    assert cli.main(["sources", "--tool", "cline", "--json"]) == 0
    assert any(r["source"] == "sdk" for r in _lines(capsys.readouterr().out))


# ------------------------------------------------------------ built on top of the fixture


def _sdk_root(home: Path) -> Path:
    return home / ".cline" / "data" / "sessions"


def _legacy_base(home: Path) -> Path:
    ext = Path("Code", "User", "globalStorage", "saoudrizwan.claude-dev")
    return home.parent / "appdata" / ext


def _write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def _set_mtime(when: datetime, *paths: Path) -> None:
    for p in paths:
        os.utime(p, (when.timestamp(), when.timestamp()))


def _totals(s):
    return (s.tokens_in, s.tokens_out, s.tokens_cache_read, s.tokens_cache_write, s.cost)


def test_since_skips_sdk_session_but_keeps_its_legacy_refs(fixture_home):
    home = fixture_home("cline")
    old, new = _utc(2026, 1, 1), _utc(2026, 6, 1)
    for d in _sdk_root(home).iterdir():
        _set_mtime(old, *d.iterdir())
    tasks = _legacy_base(home) / "tasks"
    for d in tasks.iterdir():
        _set_mtime(new, *d.iterdir())

    ids = {s.id for s in ClineAdapter().iter_sessions(Filters(since=_utc(2026, 3, 1)))}
    assert A not in ids and SUB not in ids  # the SDK sessions are skipped by mtime
    assert LEGACY in ids  # an unrelated legacy task of the same age is listed
    assert MIGRATED not in ids and VIA_META not in ids  # the migrated ones do not come back


def test_since_skips_extra_messages_with_their_parent(fixture_home):
    home = fixture_home("cline")
    d = _sdk_root(home) / A
    extra = _write(d / "helper.messages.json", {"messages": [{"role": "user", "content": "hi"}]})
    s = {s.id: s for s in ClineAdapter().iter_sessions(Filters())}["helper"]
    assert (s.source, s.parent_id, s.message_count) == ("subagent", A, 1)

    _set_mtime(_utc(2026, 1, 1), *(p for p in d.iterdir() if p != extra))
    ids = {s.id for s in ClineAdapter().iter_sessions(Filters(since=_utc(2026, 3, 1)))}
    assert A not in ids and "helper" not in ids


def test_broken_sdk_messages(fixture_home):
    home = fixture_home("cline")
    root = _sdk_root(home)
    usage = {"inputTokens": 5, "outputTokens": 6, "totalCost": 0.1}
    with_meta = _write(root / "s_meta" / "s_meta.messages.json", "{broken")
    _write(root / "s_meta" / "s_meta.json", {"prompt": "Broken", "metadata": {"usage": usage}})
    row_only = _write(root / "s_row" / "s_row.messages.json", "{broken")
    neither = _write(root / "s_none" / "s_none.messages.json", "{broken")
    conn = sqlite3.connect(root.parent / "db" / "sessions.db")
    conn.execute("INSERT INTO sessions (session_id, prompt) VALUES ('s_row', 'Row')")
    conn.commit()
    conn.close()

    a, ss = _sessions()
    s = ss["s_meta"]
    assert s.title == "Broken"
    assert (s.message_count, s.tool_call_count) == (None, None)
    assert _totals(s) == (None,) * 5  # the recorded usage is not used either
    assert "s_row" not in ss and "s_none" not in ss
    assert sorted(a.warnings) == sorted(
        f"cline: {p}: unreadable JSON" for p in (with_meta, row_only, neither)
    )


def test_broken_legacy_messages(fixture_home):
    home = fixture_home("cline")
    base = _legacy_base(home)
    hist_path = base / "state" / "taskHistory.json"
    hist = json.loads(hist_path.read_text(encoding="utf-8"))
    hist.append(
        {
            "id": "1770001000000",
            "ts": 1770001000000,
            "task": "Broken",
            "tokensIn": 9,
            "tokensOut": 2,
        }
    )
    _write(hist_path, hist)
    listed = _write(base / "tasks" / "1770001000000" / "ui_messages.json", "[broken")
    unlisted = _write(base / "tasks" / "1770002000000" / "ui_messages.json", "[broken")

    a, ss = _sessions()
    s = ss["1770001000000"]
    assert s.title == "Broken" and s.started_at is not None
    assert (s.message_count, s.tool_call_count) == (0, 0)
    assert _totals(s) == (9, 2, None, None, None)
    assert "1770002000000" not in ss
    assert sorted(a.warnings) == sorted(f"cline: {p}: unreadable JSON" for p in (listed, unlisted))
    assert list(a.iter_events(s)) == []


def _legacy_shapes(home: Path, records: list[dict]):
    tid = "1770003000000"
    _write(_legacy_base(home) / "tasks" / tid / "ui_messages.json", records)
    a, ss = _sessions()
    return [(e.kind, e.role, e.tool_name, e.text) for e in a.iter_events(ss[tid])]


def test_legacy_ask_events(fixture_home):
    tool = json.dumps({"tool": "editedExistingFile"})
    asks = [("tool", tool), ("command", "ls"), ("use_mcp_server", "{}"), ("followup", "Which?")]
    records = [{"type": "ask", "ask": k, "text": t} for k, t in asks]
    records += [{"type": "ask", "ask": k} for k in ("followup", "completion_result")]
    records += [{"type": "ask", "ask": "plan_mode_respond", "text": ""}]
    assert _legacy_shapes(fixture_home("cline"), records) == [
        ("tool_call", "assistant", "editedExistingFile", tool),
        ("tool_call", "assistant", "execute_command", "ls"),
        ("tool_call", "assistant", "use_mcp_server", "{}"),
        ("message", "assistant", None, "Which?"),
        ("system", "system", None, "followup"),
        ("system", "system", None, "completion_result"),
        ("system", "system", None, "plan_mode_respond"),
    ]


def test_legacy_say_and_ask_differences(fixture_home):
    records = [
        {"type": "say", "say": "text", "text": ""},
        {"type": "say", "say": "completion_result"},
        {"type": "say", "say": "mcp_server_request_started", "text": "req"},
        {"type": "ask", "ask": "mcp_server_request_started", "text": "req"},
    ]
    assert _legacy_shapes(fixture_home("cline"), records) == [
        ("tool_call", "assistant", "use_mcp_server", "req"),
        ("system", "system", None, "req"),
    ]


TOP = "1772359200000_aaaaa"


def _child(letter: str) -> str:
    return f"{TOP}__agent_{letter * 8}-0000-4000-8000-000000000001"


def test_subagents_are_listed_once_under_their_direct_parent(fixture_home):
    fixture_home("cline-activity")
    parents = [(s.id, s.parent_id) for s in ClineAdapter().iter_sessions(Filters())]
    assert sorted(parents) == [
        (TOP, None),
        (_child("b"), TOP),
        (_child("c"), TOP),
        (_child("d"), TOP),
        (_child("e"), _child("b")),
    ]
    # Children skipped with an old session do not come back from the index.
    recent = Filters(since=datetime.now(timezone.utc) + timedelta(days=1))
    assert list(ClineAdapter().iter_sessions(recent)) == []


def test_activities(activities):
    keys = ("name", "trigger", "status")
    assert activities("cline", "--kind", "skill", keys=keys) == [
        ("missing", "model", "error"),
        ("review", "model", "ok"),
    ]
    keys = ("session_id", "call_id", "name", "status", "child_id", "tokens_total")
    assert activities("cline", "--kind", "subagent", keys=keys) == [
        (TOP, "call_3", None, "ok", _child("b"), 120),
        (TOP, "call_4", "code_reader", "ok", None, 120),  # two children with this prompt
        (TOP, "call_5", "code_reader", "error", None, 120),
        (TOP, "call_6", None, None, None, None),  # refused, not failed
        (TOP, "call_7", None, "error", None, None),
        (_child("b"), "call_1", None, "ok", _child("e"), 120),
    ]
