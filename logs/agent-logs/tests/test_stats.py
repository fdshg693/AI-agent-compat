import json

import pytest

from agent_logs import cli
from agent_logs.adapters import antigravity, codex, copilot, kilo
from agent_logs.adapters.cline import sdk

DENIED = "Denied by preToolUse hook"


@pytest.fixture
def stats(fixture_home, capsys):
    """``stats("kilo", "skill")`` -> (rows by key without the tool, total, stderr)."""
    homes = {}

    def run(tool: str, by: str, *argv: str):
        if tool not in homes:
            homes[tool] = fixture_home(f"{tool}-activity")
        argv = ("stats", "--tool", tool, "--by", by, *argv)
        assert cli.main([*argv]) == 0  # the table must render the same rows
        table = capsys.readouterr().out
        assert cli.main([*argv, "--json"]) == 0
        captured = capsys.readouterr()
        assert "FAKE-SECRET" not in table + captured.out + captured.err
        assert "warning" not in captured.err.lower()
        data = json.loads(captured.out)
        assert len(table.splitlines()) == len(data["rows"]) + 2
        assert all(r["key"].startswith(f"{tool}:") for r in data["rows"])
        rows = {r["key"].split(":", 1)[1]: r for r in data["rows"]}
        return rows, data["total"], captured.err

    return run


def _get(row, *names):
    return tuple(row[n] for n in names)


def test_by_skill(stats):
    rows, total, _ = stats("claude", "skill")
    review = rows["review"]
    # The copy in a fork is not a second use.
    assert _get(review, "sessions", "uses", "inferred", "outcomes", "failures") == (2, 2, 0, 1, 0)
    assert review["triggers"] == {"model": 2} and review["last_used"] == "2026-03-01T10:02:00Z"
    assert _get(rows["missing"], "outcomes", "failures") == (1, 1)
    # Nothing recorded is not "0 failures".
    assert _get(rows["deploy"], "outcomes", "failures") == (0, None)
    assert "tokens_total" not in review and "duration_ms_total" not in review
    assert total["uses"] == 8 and total["triggers"] == {"model": 5, "user": 2, "preload": 1}
    rows, _, _ = stats("claude", "skill", "--since", "2026-03-01T10:01:10Z")
    assert set(rows) == {"review", "only-in-copy"}


def test_inferred_uses_are_counted_apart(stats):
    rows, total, _ = stats("codex", "skill")
    assert _get(rows["review"], "uses", "inferred") == (2, 2)
    assert _get(total, "uses", "inferred") == (6, 4)


def test_unused_skills(stats):
    rows, total, err = stats("claude", "skill", "--unused")
    # `plugin:review` is not the used `review`; `idle` was also offered to a subagent.
    assert {k: r["sessions"] for k, r in rows.items()} == {"idle": 2, "late": 1, "plugin:review": 1}
    assert rows["idle"]["last_listed"] == "2026-03-01T10:01:50Z"
    assert total["sessions"] == 2 and err == ""
    # Only what was offered, and used, in the period.
    rows, _, _ = stats("claude", "skill", "--unused", "--since", "2026-03-01T10:01:25Z")
    assert set(rows) == {"idle", "late"}
    rows, _, err = stats("codex", "skill", "--unused")
    assert rows == {} and "codex (skill --unused)" in err


def test_unused_needs_by_skill(fixture_home, capsys):
    fixture_home("claude-activity")
    assert cli.main(["stats", "--unused"]) == 2
    assert "--by skill" in capsys.readouterr().err


def test_by_subagent(stats):
    rows, total, _ = stats("claude", "subagent")
    explore = rows["Explore"]
    assert _get(explore, "uses", "outcomes", "failures", "children") == (2, 1, 0, 1)
    # From the child session, not the 1200 on the call; the grandchild has its own row.
    tokens = ("tokens_total", "tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")
    assert _get(explore, *tokens) == (4330, 10, 20, 300, 4000)
    assert explore["child_tool_calls"] == 1
    # 5000 is recorded; the orphan has none, so its session's length is used.
    assert _get(explore, "durations", "duration_ms_max") == (2, 53000)
    # Child files that are gone stay unknown.
    assert _get(rows["Plan"], "uses", "children", "tokens_total", "duration_ms_total") == (
        *(2, 0),
        *(None, None),
    )
    assert _get(total, "uses", "children", "tokens_total") == (7, 1, 4330)


def test_a_resumed_child_counts_once(stats):
    rows, _, _ = stats("kilo", "subagent")
    explore = rows["explore"]
    assert _get(explore, "uses", "children", "tokens_total") == (2, 1, 120)
    # The two calls ran one after the other: one entry, both times.
    assert _get(explore, "durations", "duration_ms_total") == (1, 7000)


def test_child_outside_the_filter_is_counted_whole(stats):
    rows, _, _ = stats("claude", "subagent", "--until", "2026-03-01T10:00:20Z")
    assert _get(rows["Explore"], "uses", "tokens_total") == (1, 4330)
    # The child of toolu_a2 starts in the same second; its later records still count.
    rows, _, _ = stats("claude", "subagent", "--since", "2026-03-01T10:00:20Z")
    assert rows["Explore"]["tokens_total"] == 4330


def test_subagent_totals_without_a_child_session(stats):
    rows, _, _ = stats("copilot", "subagent")
    assert _get(rows["explore"], "children", "tokens_total", "tokens_in") == (1, 4200, None)
    assert _get(rows["task"], "children", "tokens_total") == (0, None)
    rows, _, _ = stats("cline", "subagent")
    assert _get(rows["code_reader"], "children", "tokens_total") == (2, 240)


def test_by_hook(stats):
    rows, total, _ = stats("claude", "hook")
    assert _get(rows["guard.py"], "uses", "blocked", "failures") == (1, 1, 0)
    assert _get(rows["slow.sh"], "failures", "duration_ms_max") == (1, 1000)
    assert rows["(PreToolUse)"]["blocked"] == 1  # denied with JSON: no script name
    assert _get(total, "durations", "duration_ms_median") == (6, 6)
    rows, _, _ = stats("copilot", "hook")
    row = rows["(preToolUse)"]
    assert _get(row, "uses", "blocked", "failures", "duration_ms_median") == (3, 1, 1, 6)
    _, total, err = stats("codex", "hook")
    assert "codex (hook)" in err and total["uses"] == 0
    _, _, err = stats("cursor", "hook")
    assert "not every run" in err


def test_by_tool_name_and_mcp_server(stats):
    rows, total, _ = stats("claude", "tool-name")
    assert _get(rows["mcp__my_db__drop_table"], "tool_calls", "outcomes", "failures") == (1, 1, 1)
    # One worked; the ones a rule and the user refused have no outcome.
    assert _get(rows["mcp__my_db__query"], "tool_calls", "outcomes", "failures") == (3, 1, 0)
    assert _get(rows["SendMessage"], "outcomes", "failures") == (0, None)
    assert total["failures"] == 2
    rows, _, err = stats("claude", "mcp-server")
    assert set(rows) == {"my_db"} and err == ""
    assert _get(rows["my_db"], "sessions", "tool_calls", "outcomes", "failures") == (1, 4, 2, 1)
    rows, _, err = stats("copilot", "mcp-server")
    assert rows == {} and "copilot (mcp-server)" in err


@pytest.mark.parametrize(
    ("tool", "name", "expected"),
    [
        ("cursor", "Shell", (4, 1, 1)),  # two rejected by hooks
        ("cursor", "Task", (1, 0, None)),  # IDE: no store.db
        ("kilo", "skill", (3, 2, 1)),  # one refused by a rule
        ("cline", "spawn_agent", (4, 3, 1)),  # one refused without a terminal
        ("antigravity", "run_command", (3, 1, 0)),  # denied by a hook, and by a rule
        ("copilot", "skill", (1, 1, 0)),
    ],
)
def test_tool_outcomes(stats, tool, name, expected):
    rows, _, _ = stats(tool, "tool-name")
    assert _get(rows[name], "tool_calls", "outcomes", "failures") == expected


@pytest.mark.parametrize(
    ("actual", "expected"),
    [
        (codex._worked("exec_command", "Process exited with code 0\nOutput:\nx"), True),
        (codex._worked("exec_command", "Wall time: 1\nProcess exited with code 2\nOutput:"), False),
        (codex._worked("exec_command", "Output:\nProcess exited with code 2"), None),
        (codex._worked("exec", "Script completed\nWall time 1"), True),
        (codex._worked("exec", "Script failed\nWall time 1"), False),
        (codex._worked("exec", "Script running with cell ID 1"), None),
        (codex._worked("mcp__db__q", "Script failed"), None),
        (copilot._worked({"success": False, "error": {"code": "failure"}}), False),
        (copilot._worked({"success": False, "error": {"code": "denied", "message": DENIED}}), None),
        (copilot._worked({}), None),
        (kilo._worked({"status": "running"}), None),
        (kilo._worked({"status": "completed", "metadata": {"exit": 1}}), False),
        (kilo._worked({"status": "completed", "metadata": {"exit": 0}}), True),
        (kilo._worked({"status": "error", "metadata": {"interrupted": True}}), None),
        (antigravity._worked({"status": "DONE", "exit_code": 1}), False),
        (antigravity._worked({"status": "DONE", "exit_code": 0}), True),
        (antigravity._worked({"status": "RUNNING"}), None),
        (sdk._worked({"content": [{"success": True}, {"success": False}]}, "run", ""), False),
        (sdk._worked({"content": '[{"success": false}]'}, "run", ""), False),
        (sdk._worked({"content": [{"success": True}]}, "run", ""), True),
    ],
)
def test_outcome_rules(actual, expected):
    assert actual is expected


def test_codex_outcomes_are_read_from_the_rollout(fixture_home, capsys):
    home = fixture_home("codex-activity")
    path = next(home.rglob("rollout-*0000000000d1.jsonl"))
    with open(path, "a", encoding="utf-8") as fh:
        for cid, code in (("call_x1", 0), ("call_x2", 1)):
            call = {"type": "function_call", "name": "exec_command", "arguments": "{}"}
            out = {
                "type": "function_call_output",
                "output": f"Process exited with code {code}\nOutput:\n",
            }
            for p in (call, out):
                rec = {"timestamp": "2026-03-01T10:20:05.000Z", "type": "response_item"}
                fh.write(json.dumps({**rec, "payload": {**p, "call_id": cid}}) + "\n")
    argv = ["stats", "--tool", "codex", "--by", "tool-name", "--json"]
    assert cli.main(argv) == 0
    rows = {r["key"]: r for r in json.loads(capsys.readouterr().out)["rows"]}
    assert _get(rows["codex:exec_command"], "outcomes", "failures") == (2, 1)


def test_other_groupings_keep_their_keys(fixture_home, capsys):
    fixture_home("claude-activity")
    assert cli.main(["stats", "--tool", "claude", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"by", "rows", "total"}
    keys = "key sessions messages tool_calls tokens_in tokens_out tokens_cache_read"
    assert list(data["rows"][0]) == [*keys.split(), "tokens_cache_write", "cost"]


@pytest.mark.parametrize("argv", [["export"], ["show", "aaaaaaaa", "--json", "--raw"]])
def test_outcomes_are_not_serialized(fixture_home, capsys, argv):
    fixture_home("claude-activity")
    assert cli.main([*argv, "--tool", "claude"]) == 0
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert any(r.get("kind") == "tool_result" for r in rows)
    assert all("ok" not in r for r in rows)
