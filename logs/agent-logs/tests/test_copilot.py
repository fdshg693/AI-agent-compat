import json
from datetime import datetime, timezone

from agent_logs import cli
from agent_logs.adapters.copilot import CopilotAdapter, _read_flat_yaml
from agent_logs.model import Filters

C1 = "00000000-0000-4000-8000-0000000000c1"  # CLI, finished
C2 = "00000000-0000-4000-8000-0000000000c2"  # CLI, in use (no shutdown, half-written last line)
V1 = "00000000-0000-4000-8000-0000000000f1"  # VS Code harness
E1 = "00000000-0000-4000-8000-0000000000e1"  # no events.jsonl
SECRETS = (
    "FAKE-COPILOT-CONFIG-SECRET",
    "FAKE-COPILOT-MCP-SECRET",
    "FAKE-SYSTEM-PROMPT-BODY",
    "FAKE-INSTRUCTION-BODY",
    "FAKE-HOOK-INPUT-BODY",
)


def _sessions():
    a = CopilotAdapter()
    return a, {s.id: s for s in a.iter_sessions(Filters())}


def _lines(out: str):
    return [json.loads(x) for x in out.splitlines() if x.strip()]


def _tok(x):
    return (x.tokens_in, x.tokens_out, x.tokens_cache_read, x.tokens_cache_write)


def test_detect(fixture_home):
    home = fixture_home("copilot")
    srcs = {s.source: s for s in CopilotAdapter().detect()}
    assert set(srcs) == {"session-state", "session-store"}
    st = srcs["session-state"]
    assert st.exists and st.path == str(home / ".copilot" / "session-state")
    assert st.count == 3  # E1 has no events.jsonl
    assert not srcs["session-store"].exists


def test_env_override(fixture_home, monkeypatch, tmp_path):
    home = fixture_home("copilot")
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "ignored"))
    assert CopilotAdapter().root() == home / ".copilot"  # AGENT_LOGS_HOME wins over COPILOT_HOME
    monkeypatch.delenv("AGENT_LOGS_HOME")
    assert CopilotAdapter().root() == tmp_path / "ignored"
    monkeypatch.setenv("AGENT_LOGS_COPILOT_DIR", str(tmp_path / "x"))
    a = CopilotAdapter()
    assert a.root() == tmp_path / "x"
    assert list(a.iter_sessions(Filters())) == [] and not a.warnings


def test_sessions(fixture_home):
    fixture_home("copilot")
    a, ss = _sessions()
    assert set(ss) == {C1, C2, V1}  # E1 skipped

    c1 = ss[C1]
    assert c1.source == "cli"
    assert c1.cwd == "C:\\work\\demo" and c1.project == "C:/work/demo"
    assert c1.title == "Fix the demo build: it's broken"  # quoted YAML scalar
    assert c1.model == "gpt-fake-mini"  # shutdown currentModel
    assert c1.started_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert c1.ended_at == datetime(2026, 1, 2, 3, 5, 30, tzinfo=timezone.utc)
    assert c1.message_count == 5 and c1.tool_call_count == 1  # one broken assistant line lost
    # shutdown modelMetrics summed: input excludes cache read/write
    assert _tok(c1) == ((2330 - 1100 - 1200) + 300, 65, 1100, 1200)
    assert c1.cost is None and c1.parent_id is None

    v1 = ss[V1]
    assert v1.source == "vscode" and v1.project == "/home/alice/proj"
    assert v1.title == "list the TODOs"  # no name: first user message
    assert v1.message_count == 3 and v1.tool_call_count == 1
    assert _tok(v1) == (50, 30, 400, 450)

    c2 = ss[C2]
    assert c2.source == "cli"
    assert c2.cwd == "C:\\work\\demo"  # session.start context wins over context_changed
    # no shutdown: sum of usage_record
    assert _tok(c2) == ((500 - 200 - 290) + (600 - 490 - 100), 10, 690, 390)
    assert c2.ended_at == datetime(2026, 1, 4, 8, 0, 13, tzinfo=timezone.utc)

    # only the broken middle line of C1 is warned about, not C2's half-written last line
    assert len(a.warnings) == 1 and C1 in a.warnings[0] and "broken JSON" in a.warnings[0]


def test_events(fixture_home):
    fixture_home("copilot")
    a, ss = _sessions()
    evs = list(a.iter_events(ss[C1]))
    kinds = [(e.kind, e.role) for e in evs if e.kind != "raw"]
    assert kinds == [
        ("message", "user"),
        ("reasoning", "assistant"),
        ("message", "assistant"),
        ("tool_call", "assistant"),
        ("tool_result", "tool"),
        ("usage", None),
        ("message", "assistant"),
        ("usage", None),
        ("turn_end", "system"),
        ("system", "system"),  # model change
        ("message", "user"),
        ("message", "assistant"),
        ("usage", None),
        ("turn_end", "system"),
        ("system", "system"),  # shutdown
    ]
    call = next(e for e in evs if e.kind == "tool_call")
    assert call.tool_name == "powershell" and call.call_id == "call-1"
    assert "Get-Content build.ps1" in call.text
    res = next(e for e in evs if e.kind == "tool_result")
    assert res.tool_name == "powershell" and res.text == "dotnet build demo.sln"
    user = evs[0]
    assert user.text.startswith("Why does the demo build fail?")  # content, not transformedContent
    usage = [e for e in evs if e.kind == "usage"]
    # per-response usage adds up to the shutdown totals
    assert sum(e.tokens_in for e in usage) == ss[C1].tokens_in
    assert sum(e.tokens_out for e in usage) == ss[C1].tokens_out
    assert [e.model for e in usage] == ["claude-fake-haiku", "claude-fake-haiku", "gpt-fake-mini"]
    assert all(e.tokens_out is None for e in evs if e.kind == "message")
    assert [e for e in evs if e.kind == "raw"] != []  # assistant.turn_start

    ext = list(a.iter_events(ss[V1]))
    call = next(e for e in ext if e.kind == "tool_call")
    res = next(e for e in ext if e.kind == "tool_result")
    assert call.tool_name == res.tool_name == "grep_search" and res.call_id == "call-9"

    err = next(e for e in a.iter_events(ss[C2]) if e.kind == "tool_result")
    assert err.text == "error: exit code 1"


def test_flat_yaml(tmp_path):
    p = tmp_path / "w.yaml"
    p.write_text(
        'id: abc\nname: "say \\"hi\\""\nnested:\n  child: x\n- item\nempty:\nbranch: main # c\n',
        encoding="utf-8",
    )
    assert _read_flat_yaml(p) == {"id": "abc", "name": 'say "hi"', "branch": "main"}
    assert _read_flat_yaml(tmp_path / "missing.yaml") == {}


def test_secrets_never_emitted(fixture_home, capsys):
    fixture_home("copilot")
    for argv in (
        ["export", "--tool", "copilot"],
        ["sessions", "--tool", "copilot", "--json"],
        ["show", C1, "--tool", "copilot", "--json", "--raw", "--full"],
        ["search", "FAKE", "--tool", "copilot", "--json"],
    ):
        # export exits 2 because C1 has a broken line (warned); the others stay 0
        assert cli.main(argv) == (2 if argv[0] == "export" else 0)
        out = capsys.readouterr().out
        for secret in SECRETS:
            assert secret not in out, (argv, secret)


def test_cli(fixture_home, capsys):
    fixture_home("copilot")
    assert cli.main(["sessions", "--tool", "copilot", "--json", "--project", "home/alice"]) == 0
    assert [r["id"] for r in _lines(capsys.readouterr().out)] == [V1]

    assert cli.main(["search", "solution file", "--tool", "copilot", "--json"]) == 0
    hits = _lines(capsys.readouterr().out)
    assert [h["kind"] for h in hits] == ["message"]

    assert cli.main(["stats", "--tool", "copilot", "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["total"]["sessions"] == 3
    assert st["total"]["tokens_in"] == 330 + 50 + 20

    assert cli.main(["sources", "--tool", "copilot", "--json"]) == 0
    assert len(_lines(capsys.readouterr().out)) == 2


def test_activities(activities):
    keys = ("name", "trigger", "status")
    assert activities("copilot", "--kind", "skill", keys=keys) == [
        ("review", "model", "ok"),
        ("style", "model", "ok"),  # inside a subagent; the paired tool call is not counted
    ]
    keys = ("call_id", "name", "status", "duration_ms", "tokens_total", "child_id")
    assert activities("copilot", "--kind", "subagent", keys=keys) == [
        ("call_t1", "explore", "ok", 1500, 4200, None),
        ("call_t2", "task", None, None, None, None),
    ]
    keys = ("trigger", "status", "duration_ms", "call_id", "name")
    assert activities("copilot", "--kind", "hook", keys=keys) == [
        ("agentStop", None, None, None, None),  # no hook.end
        ("postToolUse:bash", "ok", 8, "call_1", None),
        ("preToolUse", "ok", 5, None, None),  # one run for two different tools
        ("preToolUse:bash", "error", 7, "call_3", None),  # a crash stops the tool too
        ("preToolUse:view", "blocked", 6, "call_2", None),  # success: true, yet denied
        ("sessionStart", "ok", 20, None, None),
        ("subagentStop", "blocked", 9, None, None),
    ]
