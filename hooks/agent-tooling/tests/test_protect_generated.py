"""protect_generated on every agent."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from agent_hook_kit import Agent
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookResult, HookTester, ToolCall

from agent_tooling.hooks.scenarios.protect_generated import body
from agent_tooling.hooks.scenarios.protect_generated.body import hook

AGENTS = [CLAUDE, CODEX, CURSOR, ANTIGRAVITY, COPILOT, KILO]
every_agent = pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: agent.name)

RULE = {"paths": ["generated/**", "docs/index.md"], "source": "templates/", "command": "make gen"}


@pytest.fixture(autouse=True)
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROTECT_GENERATED_DISABLE", raising=False)


def configure(root: Path, *rules: object) -> Path:
    return configure_text(root, json.dumps({"rules": rules}))


def configure_text(root: Path, text: str) -> Path:
    config = root / ".agents" / "protect-generated.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(text, encoding="utf-8")
    return config


def write(cwd: Path, path: str | Path, agent: Agent = CLAUDE) -> HookResult:
    tester = HookTester(hook, agent, cwd=cwd)
    return tester.before(tester.samples.write(str(path), "x"))


def reason(cwd: Path, path: str | Path) -> str:
    text = write(cwd, path).deny_reason or ""
    assert "hook 'protect_generated' failed" not in text  # a crash is a denial too
    return text


@every_agent
def test_generated_file_is_denied_with_directions(agent: Agent, tmp_path: Path) -> None:
    config = configure(tmp_path, RULE)
    text = write(tmp_path, "generated/new/a.py", agent).deny_reason or ""
    for part in ("templates/", "make gen", str(config), "ask the user", "does not block"):
        assert part in text
    assert write(tmp_path, "src/a.py", agent).no_opinion


@every_agent
def test_edit_of_existing_file_is_denied(agent: Agent, tmp_path: Path) -> None:
    configure(tmp_path, RULE)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/index.md").write_text("a\n")
    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.edit("docs/index.md", "a", "b")).deny_reason


@every_agent
def test_shell_and_read_are_not_covered(agent: Agent, tmp_path: Path) -> None:
    configure(tmp_path, RULE)
    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("echo x > generated/a.py")).no_opinion
    if agent is not CODEX:  # it reads files with the shell
        assert tester.before(tester.samples.read("generated/a.py")).no_opinion


@every_agent
def test_no_config_is_no_opinion(agent: Agent, tmp_path: Path) -> None:
    assert write(tmp_path, "generated/a.py", agent).no_opinion


@every_agent
def test_broken_config_can_be_repaired(agent: Agent, tmp_path: Path) -> None:
    configure_text(tmp_path, "{")
    assert "not valid JSON" in (write(tmp_path, "src/a.py", agent).deny_reason or "")
    assert write(tmp_path, ".agents/protect-generated.json", agent).no_opinion


@every_agent
def test_disabled_by_environment(
    agent: Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(tmp_path, RULE)
    monkeypatch.setenv("PROTECT_GENERATED_DISABLE", "1")
    assert write(tmp_path, "generated/a.py", agent).no_opinion
    monkeypatch.setenv("PROTECT_GENERATED_DISABLE", "0")
    assert write(tmp_path, "generated/a.py", agent).deny_reason


@every_agent
def test_failure_of_the_hook_is_denied(
    agent: Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(path: str) -> str | None:
        raise RuntimeError("boom")

    monkeypatch.setattr(body, "denial", fail)
    assert "boom" in (write(tmp_path, "src/a.py", agent).deny_reason or "")


def test_codex_patch_checks_every_file(tmp_path: Path) -> None:
    configure(tmp_path, RULE)
    patch = (
        "*** Begin Patch\n*** Update File: src/a.py\n*** Move to: generated/b.py\n@@\n-a\n+b\n"
        "*** Delete File: docs/index.md\n*** End Patch\n"
    )
    tester = HookTester(hook, CODEX, cwd=tmp_path)
    text = tester.before(ToolCall("apply_patch", {"command": patch})).deny_reason or ""
    assert "generated/b.py" in text
    assert "docs/index.md" in text
    assert "src/a.py" not in text


@pytest.mark.parametrize(
    ("globs", "path", "denied"),
    [
        (["*.lock"], "a.lock", True),
        (["*.lock"], "sub/a.lock", False),
        (["**/*.lock"], "a.lock", True),
        (["**/*.lock"], "x/y/a.lock", True),
        (["a/**/z.py"], "a/z.py", True),
        (["a/**/z.py"], "a/b/c/z.py", True),
        (["a/**/z.py"], "ab/z.py", False),
        (["generated/**"], "generated", False),
        (["generated/**"], "generated/.hidden/a", True),
        (["generated/**"], "src/generated/a", False),
        (["v?.py"], "v1.py", True),
        (["app/[id]/a+b.ts"], "app/[id]/a+b.ts", True),
        (["app/[id]/*.ts"], "app/i/a.ts", False),
        (["generated/**", "!generated/README.md"], "generated/README.md", False),
        (["!generated/README.md", "generated/**"], "generated/README.md", False),
        (["generated/**", "!generated/README.md"], "generated/a.py", True),
        (["caf\u00e9/*"], "cafe\u0301/a", True),
    ],
)
def test_globs(globs: list[str], path: str, denied: bool, tmp_path: Path) -> None:
    configure(tmp_path, {"paths": globs})
    assert bool(reason(tmp_path, path)) is denied


def test_nested_configs_all_apply(tmp_path: Path) -> None:
    inner = tmp_path / "sub"
    configure(tmp_path, {"paths": ["sub/outer.py"]})
    configure(inner, {"paths": ["inner.py"]})
    assert reason(inner, "outer.py")
    assert reason(inner, "inner.py")
    assert not reason(tmp_path, "inner.py")


def test_config_is_found_from_the_file_not_the_cwd(tmp_path: Path) -> None:
    configure(tmp_path / "project", RULE)
    (tmp_path / "elsewhere").mkdir()
    assert reason(tmp_path / "elsewhere", tmp_path / "project/generated/a.py")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("[]", '"rules" list'),
        ("{}", '"rules" list'),
        ('{"rules": ["a"]}', "rules[0] must be an object"),
        ('{"rules": [{}]}', "rules[0].paths"),
        ('{"rules": [{"paths": "a"}]}', "rules[0].paths"),
        ('{"rules": [{"paths": [1]}]}', "rules[0].paths"),
        ('{"rules": [{"paths": []}]}', "at least one glob"),
        ('{"rules": [{"paths": ["!a"]}]}', "at least one glob"),
        ('{"rules": [{"paths": ["generated/"]}]}', "'generated/'"),
        ('{"rules": [{"paths": ["../a"]}]}', "'../a'"),
        ('{"rules": [{"paths": ["a\\\\b"]}]}', "single '/'"),
        ('{"rules": [{"paths": ["a"], "source": 1}]}', "rules[0].source"),
        ('{"rules": [{"paths": ["a"], "command": null}]}', "rules[0].command"),
        ("[" * 200_000, "not valid JSON"),
    ],
)
def test_broken_config_denies_only_its_own_folder(text: str, problem: str, tmp_path: Path) -> None:
    config = configure_text(tmp_path / "bad", text)
    denied = reason(tmp_path, "bad/src/a.py")
    assert problem in denied
    assert str(config) in denied
    assert not reason(tmp_path, "good/a.py")
    assert not reason(tmp_path, config)


def test_config_that_is_not_utf8_or_not_a_file(tmp_path: Path) -> None:
    configure(tmp_path / "bytes", RULE).write_bytes(b"\xff\xfe\x00")
    (tmp_path / "folder/.agents/protect-generated.json").mkdir(parents=True)
    assert "not valid JSON" in reason(tmp_path, "bytes/a.py")
    assert "cannot read it" in reason(tmp_path, "folder/a.py")


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs file modes")
def test_unreadable_config(tmp_path: Path) -> None:
    config = configure(tmp_path, RULE)
    config.chmod(0)
    assert "cannot read it" in reason(tmp_path, "src/a.py")
    assert not reason(tmp_path, config)


def test_config_may_start_with_a_byte_order_mark(tmp_path: Path) -> None:
    configure_text(tmp_path, "\ufeff" + json.dumps({"rules": [RULE]}))
    assert reason(tmp_path, "generated/a.py")
    assert not reason(tmp_path, "src/a.py")


def test_config_is_editable_even_if_an_outer_rule_covers_it(tmp_path: Path) -> None:
    configure(tmp_path, {"paths": ["**"]})
    assert not reason(tmp_path, ".agents/protect-generated.json")
    assert not reason(tmp_path, "sub/.agents/protect-generated.json")
    assert reason(tmp_path, ".agents/other.json")


def test_links_into_a_protected_folder(tmp_path: Path) -> None:
    project = tmp_path / "project"
    configure(project, RULE)
    (project / "generated").mkdir()
    (project / "generated/a.py").touch()
    (tmp_path / "folder").symlink_to(project / "generated")
    (tmp_path / "file.py").symlink_to(project / "generated/a.py")
    assert reason(tmp_path, "file.py")
    assert reason(tmp_path, "folder/a.py")
    assert reason(tmp_path, "folder/new/b.py")


def test_link_inside_a_protected_folder(tmp_path: Path) -> None:
    configure(tmp_path / "project", RULE)
    (tmp_path / "shared").mkdir()
    (tmp_path / "project/generated").symlink_to(tmp_path / "shared")
    assert reason(tmp_path, "project/generated/a.py")


def test_linked_config(tmp_path: Path) -> None:
    config = tmp_path / "project/.agents/protect-generated.json"
    config.parent.mkdir(parents=True)
    config.symlink_to(tmp_path / "shared.json")
    assert "missing file" in reason(tmp_path, "project/a.py")
    assert not reason(tmp_path, config)
    (tmp_path / "shared.json").write_text(json.dumps({"rules": [RULE]}))
    assert reason(tmp_path, "project/generated/a.py")
    assert not reason(tmp_path, config)


def test_case_follows_the_file_system(tmp_path: Path) -> None:
    configure(tmp_path, RULE)
    ignores_case = (tmp_path / ".AGENTS").exists()
    assert bool(reason(tmp_path, "Generated/A.py")) is ignores_case


@pytest.mark.parametrize("any_case", [True, False])
def test_case_is_only_ignored_when_asked(any_case: bool) -> None:
    rule = body.Rule(("generated/**",), (), None, None)
    assert body.matches(rule, os.path.join("Generated", "A.py"), any_case) is any_case


def test_windows_separators(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "sep", "\\")
    assert body.matches(body.Rule(("generated/**",), (), None, None), "generated\\sub\\a.py", False)
