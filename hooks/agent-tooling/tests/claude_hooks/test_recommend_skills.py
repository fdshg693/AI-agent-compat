"""recommend_skills (UserPromptSubmit): skill collection/parsing units judging, and e2e.

``aim`` needs network and an API key, so the tests replace ``run_aim``, or put a
fake ``aim`` on PATH for the generated hook. The generated hook keeps ``import yaml`` (declared in
``project_imports``); the test venv has PyYAML via the dev group.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

import pytest

from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.testing import HookTester
from agent_tooling.hooks.scenarios.recommend_skills import body as hook


def _write_skill(dir_path, name=None, description="does something useful", extra=""):
    dir_path.mkdir(parents=True, exist_ok=True)
    frontmatter = "---\n"
    if name is not None:
        frontmatter += f"name: {name}\n"
    frontmatter += f"description: {description}\n"
    frontmatter += extra
    frontmatter += "---\n\nBody text.\n"
    (dir_path / "SKILL.md").write_text(frontmatter, encoding="utf-8")


# ---------------------------------------------------------------------------
# read_skill
# ---------------------------------------------------------------------------


def test_read_skill_valid_frontmatter(tmp_path):
    skill_dir = tmp_path / "my-skill"
    _write_skill(skill_dir, name="my-skill", description="Use this for X.")
    entry = hook.read_skill(skill_dir / "SKILL.md")
    assert entry["name"] == "my-skill"
    assert entry["description"] == "Use this for X."
    assert entry["path"] == (skill_dir / "SKILL.md").as_posix()


def test_read_skill_missing_description_returns_none(tmp_path):
    skill_dir = tmp_path / "no-desc"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\nname: no-desc\n---\nbody\n", encoding="utf-8")
    assert hook.read_skill(skill_dir / "SKILL.md") is None


def test_read_skill_name_falls_back_to_parent_dir(tmp_path):
    skill_dir = tmp_path / "folder-name"
    _write_skill(skill_dir, name=None, description="Some description.")
    assert hook.read_skill(skill_dir / "SKILL.md")["name"] == "folder-name"


def test_read_skill_invalid_yaml_returns_none(tmp_path):
    skill_dir = tmp_path / "bad-yaml"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\nname: [unterminated\n---\nbody\n", encoding="utf-8")
    assert hook.read_skill(skill_dir / "SKILL.md") is None


def test_read_skill_no_frontmatter_returns_none(tmp_path):
    skill_dir = tmp_path / "plain"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("just a plain markdown file\n", encoding="utf-8")
    assert hook.read_skill(skill_dir / "SKILL.md") is None


# ---------------------------------------------------------------------------
# collect_skills
# ---------------------------------------------------------------------------


def test_collect_skills_dedup_by_name_first_root_wins(tmp_path):
    _write_skill(tmp_path / "roots_a" / "dup", name="dup", description="from A")
    _write_skill(tmp_path / "roots_b" / "dup", name="dup", description="from B")
    warnings = []
    skills = hook.collect_skills(
        tmp_path, ["roots_a", "roots_b"], max_skills=100, warnings=warnings
    )
    assert len(skills) == 1
    assert skills[0]["description"] == "from A"
    assert warnings == []


def test_collect_skills_ignores_missing_root(tmp_path):
    warnings = []
    assert (
        hook.collect_skills(tmp_path, ["does-not-exist"], max_skills=100, warnings=warnings) == []
    )
    assert warnings == []


def test_collect_skills_respects_max_skills_cap(tmp_path):
    for i in range(5):
        _write_skill(tmp_path / "roots" / f"skill-{i}", name=f"skill-{i}", description="d")
    warnings = []
    skills = hook.collect_skills(tmp_path, ["roots"], max_skills=2, warnings=warnings)
    assert len(skills) == 2
    assert any("capped" in w for w in warnings)


def test_collect_skills_recurses_nested_plugin_layout(tmp_path):
    root = tmp_path / "skills/plugins"
    _write_skill(root / "pluginA" / "skills" / "foo", name="foo", description="foo desc")
    _write_skill(root / "pluginB" / "skills" / "bar", name="bar", description="bar desc")
    skills = hook.collect_skills(tmp_path, ["skills/plugins"], max_skills=100, warnings=[])
    assert {s["name"] for s in skills} == {"foo", "bar"}


# ---------------------------------------------------------------------------
# make_batches / parse_recommendations
# ---------------------------------------------------------------------------


def test_make_batches_splits_by_size_and_sorts_by_name():
    skills = [{"name": n, "description": "d"} for n in ["c", "a", "b", "d", "e"]]
    batches = hook.make_batches(skills, batch_size=2)
    assert [[s["name"] for s in b] for b in batches] == [["a", "b"], ["c", "d"], ["e"]]


def test_make_batches_empty_input():
    assert hook.make_batches([], batch_size=30) == []


def _batch(*names):
    return [{"name": n, "description": f"{n} desc", "path": f"/skills/{n}/SKILL.md"} for n in names]


def test_parse_recommendations_exact_match():
    results = hook.parse_recommendations(
        "alpha :: helps with alpha tasks\n", _batch("alpha", "beta")
    )
    assert [(r["name"], r["reason"]) for r in results] == [("alpha", "helps with alpha tasks")]


def test_parse_recommendations_case_insensitive_match():
    results = hook.parse_recommendations("alpha-skill :: matches\n", _batch("Alpha-Skill"))
    assert [r["name"] for r in results] == ["Alpha-Skill"]


def test_parse_recommendations_ignores_hallucinated_name():
    assert hook.parse_recommendations("made-up-skill :: not real\n", _batch("alpha")) == []


def test_parse_recommendations_ignores_lines_without_delimiter():
    assert hook.parse_recommendations("just some prose\n", _batch("alpha")) == []


def test_parse_recommendations_dedupes_repeated_name():
    results = hook.parse_recommendations("alpha :: first\nalpha :: second\n", _batch("alpha"))
    assert [r["reason"] for r in results] == ["first"]


def test_parse_recommendations_strips_bullet_prefix():
    assert len(hook.parse_recommendations("- alpha :: bulleted\n", _batch("alpha"))) == 1


def test_parse_recommendations_no_reason_falls_back_to_placeholder():
    results = hook.parse_recommendations("alpha ::   \n", _batch("alpha"))
    assert results[0]["reason"] == "(no reason given)"


def test_parse_recommendations_empty_response():
    assert hook.parse_recommendations("", _batch("alpha")) == []


# ---------------------------------------------------------------------------
# The hook with ``run_aim`` replaced
# ---------------------------------------------------------------------------


@pytest.fixture
def recommending(tmp_path, monkeypatch, clean_hook_env):
    """Run the hook over skills "alpha" and "beta", one per batch, with ``answer`` as aim.

    Returns ``(result, log)``; ``log`` is what the hook records under ``HOOK_LOG``.
    """
    for name in ("alpha", "beta"):
        _write_skill(tmp_path / "roots" / name, name=name)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "recommend_skills.yaml").write_text("roots: [roots]\n", encoding="utf-8")
    log = {}

    class Log:
        def __enter__(self):
            return log

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(hook, "hook_dir", lambda: tmp_path)
    monkeypatch.setattr(hook, "debug_log", lambda hook_id: Log())
    monkeypatch.setattr(hook.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setenv("AIM_SKILL_RECOMMEND_BATCH_SIZE", "1")

    def run(answer, prompt="do something"):
        monkeypatch.setattr(hook, "run_aim", answer)
        result = HookTester(hook.hook, CLAUDE, cwd=tmp_path).prompt(prompt)
        assert result.error is None
        return result, log

    return run


def _pick_all(model, prompt, timeout, *, expand_paths=True):
    names = [name for name in ("alpha", "beta") if f"- {name}: " in prompt]
    return "\n".join(f"{name} :: fits" for name in names)


def test_recommends_from_every_batch_in_order(recommending, monkeypatch):
    monkeypatch.setenv("AIM_SKILL_RECOMMEND_MODEL", " some-alias ")
    calls = []

    def answer(model, prompt, timeout, *, expand_paths=True):
        calls.append((model, "see @src/foo.py" in prompt, expand_paths))
        return _pick_all(model, prompt, timeout)

    result, log = recommending(answer, "see @src/foo.py")
    assert calls == [("some-alias", True, False)] * 2
    assert "(aim/some-alias)" in result.context
    assert result.context.index("(alpha): fits") < result.context.index("(beta): fits")
    assert log["recommendations"] == ["alpha", "beta"]


def test_context_names_only_aim_when_the_model_is_not_set(recommending):
    result, log = recommending(_pick_all)
    assert "(aim)" in result.context
    assert log["model"] == "default"


def test_none_from_every_batch_adds_nothing(recommending):
    result, log = recommending(lambda *args, **kwargs: "NONE")
    assert result.context is None or result.context == ""
    assert log["reason"] == "no relevant skills"
    assert log["warnings"] == []


@pytest.mark.parametrize(
    ("error", "warning"),
    [
        (RuntimeError("aim exited with code 1: boom"), "boom"),
        (subprocess.TimeoutExpired("aim", 45), "timed out"),
        (FileNotFoundError("aim"), "aim call failed"),
    ],
)
def test_failed_batch_keeps_the_others(recommending, error, warning):
    def answer(model, prompt, timeout, *, expand_paths=True):
        if "- alpha: " in prompt:
            raise error
        return _pick_all(model, prompt, timeout)

    result, log = recommending(answer)
    assert "(beta): fits" in result.context and "(alpha)" not in result.context
    assert len(log["warnings"]) == 1 and warning in log["warnings"][0]


def test_every_batch_failing_is_logged_as_a_failure(recommending):
    def answer(*args, **kwargs):
        raise RuntimeError("aim exited with code 1: unknown model")

    result, log = recommending(answer)
    assert not result.context
    assert log["reason"] == "aim CLI failure"
    assert all("unknown model" in warning for warning in log["warnings"])


def test_missing_command_is_noop(recommending, monkeypatch):
    monkeypatch.setattr(hook.shutil, "which", lambda name: None)
    result, log = recommending(lambda *args, **kwargs: pytest.fail("aim was run"))
    assert not result.context
    assert log["reason"] == "aim command not found on PATH"


# ---------------------------------------------------------------------------
# judge_all
# ---------------------------------------------------------------------------


def test_judge_all_limits_concurrency(monkeypatch):
    lock = threading.Lock()
    running = 0
    peak = 0

    def answer(model, prompt, timeout, *, expand_paths=True):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.02)
        with lock:
            running -= 1
        return "NONE"

    monkeypatch.setattr(hook, "run_aim", answer)
    batches = [_batch(f"s{i}") for i in range(6)]
    assert hook.judge_all("p", batches, "", 45, time.monotonic() + 60, 2, []) == [[]] * 6
    assert peak == 2


def test_judge_all_shares_the_total_time(monkeypatch):
    now = 0.0
    timeouts = []

    def answer(model, prompt, timeout, *, expand_paths=True):
        nonlocal now
        timeouts.append(timeout)
        now += timeout
        raise subprocess.TimeoutExpired("aim", timeout)

    monkeypatch.setattr(hook, "run_aim", answer)
    monkeypatch.setattr(hook.time, "monotonic", lambda: now)
    warnings = []
    batches = [_batch("a"), _batch("b"), _batch("c")]
    answers = hook.judge_all("p", batches, "", 45, hook.TOTAL_TIMEOUT, 1, warnings)
    assert answers == [None] * 3
    assert timeouts == [45, 30]
    assert now == hook.TOTAL_TIMEOUT
    assert "no time left" in warnings[-1]


# ---------------------------------------------------------------------------
# End-to-end
# ---------------------------------------------------------------------------


def _assert_noop(result):
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""


def test_e2e_wrong_event_is_noop(install_hook):
    _assert_noop(install_hook("recommend_skills").run({"hook_event_name": "Stop"}))


def test_e2e_empty_prompt_is_noop(install_hook):
    hook_ = install_hook("recommend_skills")
    _assert_noop(hook_.run({"hook_event_name": "UserPromptSubmit", "prompt": "   "}))


def test_e2e_unparsable_stdin_is_noop(install_hook):
    _assert_noop(install_hook("recommend_skills").run("not json"))


def test_e2e_missing_config_is_noop(install_hook):
    hook_ = install_hook("recommend_skills")
    _assert_noop(hook_.run({"hook_event_name": "UserPromptSubmit", "prompt": "do something"}))


def test_e2e_no_roots_configured_is_noop(install_hook):
    hook_ = install_hook("recommend_skills")
    (hook_.config_dir / "recommend_skills.yaml").write_text("roots: []\n", encoding="utf-8")
    _assert_noop(hook_.run({"hook_event_name": "UserPromptSubmit", "prompt": "do something"}))


def test_e2e_roots_with_no_skill_md_is_noop(install_hook):
    hook_ = install_hook("recommend_skills")
    (hook_.project / "empty-root").mkdir()
    (hook_.config_dir / "recommend_skills.yaml").write_text(
        "roots:\n  - empty-root\n", encoding="utf-8"
    )
    _assert_noop(hook_.run({"hook_event_name": "UserPromptSubmit", "prompt": "do something"}))


@pytest.mark.skipif(os.name == "nt", reason="the fake aim is a script with a shebang")
def test_e2e_runs_aim_with_the_prompt_on_stdin(install_hook, tmp_path):
    hook_ = install_hook("recommend_skills")
    _write_skill(hook_.project / "roots" / "alpha", name="alpha")
    (hook_.config_dir / "recommend_skills.yaml").write_text("roots: [roots]\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    aim = bin_dir / "aim"
    aim.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "assert sys.argv[1:] == ['--no-expand']\n"
        "assert '@src/missing.py' in sys.stdin.read()\n"
        "print('alpha :: fits')\n",
        encoding="utf-8",
    )
    aim.chmod(0o755)
    result = hook_.run(
        {"hook_event_name": "UserPromptSubmit", "prompt": "fix @src/missing.py"},
        env={"PATH": str(bin_dir)},
    )
    assert result.returncode == 0, result.stderr
    assert "(alpha): fits" in result.stdout
