import json

from agent_logs import cli
from agent_logs.adapters.claude import ClaudeAdapter

MAIN = "11111111-1111-1111-1111-111111111111"


def _lines(out: str) -> list[dict]:
    return [json.loads(x) for x in out.splitlines() if x.strip()]


def _events(rows: list[dict], session_id: str) -> list[dict]:
    return [r for r in rows if r["record"] == "event" and r["session_id"] == session_id]


def test_export_ndjson_shape(fixture_home, capsys):
    fixture_home("claude")
    assert cli.main(["export", "--tool", "claude"]) == 0
    rows = _lines(capsys.readouterr().out)
    assert rows
    assert all(r["record"] in {"session", "event"} for r in rows)
    assert all("raw" not in r and "ref" not in r for r in rows)
    sessions = [r for r in rows if r["record"] == "session"]
    assert {s["id"] for s in sessions} >= {MAIN, "aaaa"}
    main = next(s for s in sessions if s["id"] == MAIN)
    assert main["project"] and main["cwd"] and main["path"]
    # A session line is followed by that session's events, then the next session.
    expect = None
    for r in rows:
        if r["record"] == "session":
            expect = r["id"]
        else:
            assert r["session_id"] == expect
    main_events = _events(rows, MAIN)
    assert any(e["kind"] == "raw" for e in main_events)
    assert any(e["text"] and "List the files" in e["text"] for e in main_events)


def test_export_since_keeps_events_before_the_cutoff(fixture_home, capsys, monkeypatch):
    fixture_home("claude")
    seen = []
    real = cli.iter_events

    def track(adapter, session, f=None):
        seen.append(f)
        yield from real(adapter, session, f)

    monkeypatch.setattr(cli, "iter_events", track)
    assert cli.main(["export", "--tool", "claude"]) == 0
    full = _lines(capsys.readouterr().out)

    assert cli.main(["export", "--tool", "claude", "--since", "2026-01-01T00:00:03Z"]) == 0
    cut = _lines(capsys.readouterr().out)
    assert seen and all(f is None for f in seen)
    # The session ends after the cutoff, so it is selected, including earlier events.
    assert _events(full, MAIN) == _events(cut, MAIN)
    assert any(e["ts"].startswith("2026-01-01T00:00:00") for e in _events(cut, MAIN))
    # A session that ended before the cutoff is not selected.
    assert "aaaa" not in {r["id"] for r in cut if r["record"] == "session"}
    assert MAIN in {r["id"] for r in cut if r["record"] == "session"}


def test_export_streams_without_buffering(fixture_home, capsys, monkeypatch):
    fixture_home("claude")
    order: list[tuple] = []
    real_sessions = cli.iter_sessions
    real_events = cli.iter_events
    real_emit = cli._emit

    def track_sessions(adapters, f):
        for s in real_sessions(adapters, f):
            order.append(("pull-session", s.id))
            yield s

    def track_events(adapter, s, f=None):
        order.append(("pull-events", s.id))
        for e in real_events(adapter, s, f):
            order.append(("pull-event", s.id))
            yield e

    def track_emit(item):
        order.append(("write", item["record"], item.get("id", item.get("session_id"))))
        real_emit(item)

    monkeypatch.setattr(cli, "iter_sessions", track_sessions)
    monkeypatch.setattr(cli, "iter_events", track_events)
    monkeypatch.setattr(cli, "_emit", track_emit)
    assert cli.main(["export", "--tool", "claude"]) == 0
    capsys.readouterr()

    pulls = [i for i, item in enumerate(order) if item[0] == "pull-session"]
    assert len(pulls) >= 2
    for idx in pulls:
        sid = order[idx][1]
        assert order[idx + 1] == ("write", "session", sid)
        assert order[idx + 2] == ("pull-events", sid)

    saw_multi = False
    for i, item in enumerate(order):
        if item[0] != "pull-event":
            continue
        later = [x for x in order[i + 1 :] if x[0] == "pull-event" and x[1] == item[1]]
        if not later:
            continue
        saw_multi = True
        assert order[i + 1] == ("write", "event", item[1])
        break
    assert saw_multi


def test_export_exits_2_when_an_adapter_warns(fixture_home, capsys, monkeypatch):
    fixture_home("claude")
    real = ClaudeAdapter.iter_sessions

    def wrapped(self, filters):
        self.warn("partial read")
        yield from real(self, filters)

    monkeypatch.setattr(ClaudeAdapter, "iter_sessions", wrapped)
    assert cli.main(["export", "--tool", "claude"]) == 2
    captured = capsys.readouterr()
    assert "warning:" in captured.err
    assert _lines(captured.out)


def test_search_stays_0_when_an_adapter_warns(fixture_home, capsys, monkeypatch):
    fixture_home("claude")
    real = ClaudeAdapter.iter_sessions

    def wrapped(self, filters):
        self.warn("partial read")
        yield from real(self, filters)

    monkeypatch.setattr(ClaudeAdapter, "iter_sessions", wrapped)
    assert cli.main(["search", "readme", "--tool", "claude", "--json"]) == 0
    captured = capsys.readouterr()
    assert "warning:" in captured.err
    assert _lines(captured.out)


def test_export_broken_pipe_is_0_even_with_a_warning(fixture_home, capsys, monkeypatch):
    fixture_home("claude")
    real = ClaudeAdapter.iter_sessions

    def wrapped(self, filters):
        self.warn("partial read")
        yield from real(self, filters)

    def boom(_item):
        raise BrokenPipeError

    monkeypatch.setattr(ClaudeAdapter, "iter_sessions", wrapped)
    monkeypatch.setattr(cli, "_emit", boom)
    assert cli.main(["export", "--tool", "claude"]) == 0
    assert "warning:" in capsys.readouterr().err
