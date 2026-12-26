"""The generated hooks of this package. The builder itself is tested in agent-hook-kit."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from agent_hook_kit.build import build, check, load_project
from agent_hook_kit.build.builder import CATALOG, SOURCEMAP, project_packages
from agent_hook_kit.build.hook_specs import load_hook_specs
from agent_hook_kit.build.inliner import check_contract
from agent_tooling.core.bash import extract_bash_dirs
from agent_tooling.core.discovery import ancestor_chain, find_repo_root
from agent_tooling.hooks.scenarios.nested_agents_md.discovery import collect_nested_agents_md

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "agent_tooling"
HOOKS_ROOT = PACKAGE_ROOT / "hooks"
GENERATED = HOOKS_ROOT / "generated"
REPO_ROOT = PACKAGE_ROOT.parents[3]
GENERATED_NESTED = GENERATED / "codex" / "nested_agents_md.py"
PROJECT = load_project(PROJECT_ROOT / "agent-hook-kit.toml")
SPECS = load_hook_specs(PROJECT)
HOOKS = [(agent, hook_id) for hook_id, spec in SPECS.items() for agent in spec.agents]
# Formerly .claude/hooks/*.py; behavior tests live in tests/claude_hooks/.
CLAUDE_ONLY_HOOKS = (
    "block_large_read",
    "inject_env_vars",
    "long_run_collector",
    "long_run_statement_collector",
    "stop_alert",
    "task_tracker_session",
    "summarize_read",
    "summarize_webfetch",
    "translate_prompt",
    "recommend_skills",
    "skill_usage_tracker",
    "skill_enquete_stop",
)
# Claude-only hooks that also got a Kilo port (adapters/kilo/<id>.py + .ts).
KILO_PORTED_HOOKS = frozenset({"stop_alert"})


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_every_hook_is_listed():
    names = {f"{agent}:{hook_id}" for agent, hook_id in HOOKS}
    assert len(HOOKS) == 38
    assert names == {
        "codex:nested_agents_md",
        "claude:nested_agents_md",
        "cursor:nested_agents_md",
        "antigravity:nested_agents_md",
        "kilo:nested_agents_md",
        "claude:scoped_rules",
        "codex:scoped_rules",
        "cursor:scoped_rules",
        "antigravity:scoped_rules",
        "kilo:scoped_rules",
        "claude:agent_sessions",
        "codex:agent_sessions",
        "claude:notify",
        "codex:notify",
        "antigravity:notify",
        "copilot:notify",
        "kilo:notify",
        "claude:agent_mailbox",
        "codex:agent_mailbox",
        "antigravity:agent_mailbox",
        "kilo:agent_mailbox",
        "cursor:agent_sessions",
        "antigravity:agent_sessions",
        "copilot:agent_sessions",
        "kilo:agent_sessions",
        "kilo:stop_alert",
        *(f"claude:{hook_id}" for hook_id in CLAUDE_ONLY_HOOKS),
    }


def test_generated_is_up_to_date_and_the_build_is_deterministic():
    first = build(PROJECT)
    assert check(PROJECT, first.files) == [], "run the generate recipe"
    assert build(PROJECT).files == first.files
    assert first.warnings == []


def test_entry_point_builds_with_the_kit_next_to_it(tmp_path: Path):
    script = HOOKS_ROOT / "build" / "build.py"
    # -S hides the installed packages, so only the entry point can make the kit importable.
    result = subprocess.run(
        [sys.executable, "-S", str(script), "--help"], capture_output=True, text=True, cwd=tmp_path
    )
    assert result.returncode == 0, result.stderr


def test_generated_matches_builder_contract():
    packages = project_packages(PROJECT)
    for agent, hook_id in HOOKS:
        check_contract((GENERATED / agent / f"{hook_id}.py").read_text(encoding="utf-8"), packages)
        assert (GENERATED / agent / f"{hook_id}.ts").is_file() == (agent == "kilo")


def test_complete_discovery_matches_source(tmp_path: Path):
    complete = _load("generated_codex_discovery", GENERATED_NESTED)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    pkg = repo / "pkg"
    pkg.mkdir()
    (pkg / "file.py").write_text("x\n", encoding="utf-8")
    (pkg / "AGENTS.md").write_text("nested-body", encoding="utf-8")
    cwd = str(repo)
    command = "cat pkg/file.py"

    src_dirs = extract_bash_dirs(command, cwd)
    complete_dirs = complete.extract_bash_dirs(command, cwd)
    assert {os_norm(d) for d in src_dirs} == {os_norm(d) for d in complete_dirs}

    root = find_repo_root(cwd)
    assert complete.find_repo_root(cwd) == root
    src_chain = ancestor_chain(root, str(pkg))
    complete_chain = complete.ancestor_chain(root, str(pkg))
    assert [os_norm(p) for p in src_chain] == [os_norm(p) for p in complete_chain]

    src_found = collect_nested_agents_md(
        root,
        {str(pkg)},
        ancestor_chain(root, root),
        session_id="builder-src",
        cache_name="nested-agents-md-test-src",
    )
    complete_found = complete.collect_nested_agents_md(
        root,
        {str(pkg)},
        complete.ancestor_chain(root, root),
        session_id="builder-complete",
        cache_name="nested-agents-md-test-complete",
    )
    assert src_found == complete_found == [("pkg/AGENTS.md", "nested-body")]


def os_norm(path: str) -> str:
    import os

    return os.path.normcase(os.path.normpath(path))


def test_generated_has_no_hooks_docstring_contract():
    for agent, hook_id in HOOKS:
        text = (GENERATED / agent / f"{hook_id}.py").read_text(encoding="utf-8")
        assert "<hooks>" not in text, f"{agent}/{hook_id}: registrations live in hook.yaml"


def test_catalog_matches_hook_yaml_and_generated_files():
    catalog = json.loads((GENERATED / CATALOG).read_text(encoding="utf-8"))
    assert catalog["schemaVersion"] == 1
    hooks = {hook["id"]: hook for hook in catalog["hooks"]}
    assert set(hooks) == set(SPECS)
    for agent, hook_id in HOOKS:
        record = hooks[hook_id]["agents"][agent]
        for item in record["files"] + record["seedFiles"]:
            assert (GENERATED / item["path"]).is_file(), item["path"]
        assert record["main"] in {f["installPath"] for f in record["files"]}
        if agent == "kilo":
            assert record["main"].endswith(".ts") and record["registrations"] == []
        else:
            assert record["registrations"], (agent, hook_id)
    assert {"event": "CwdChanged"} in hooks["agent_sessions"]["agents"]["claude"]["registrations"]
    for hook_id in CLAUDE_ONLY_HOOKS:
        expected = {"claude", "kilo"} if hook_id in KILO_PORTED_HOOKS else {"claude"}
        assert set(hooks[hook_id]["agents"]) == expected, hook_id
    not_distributable = {h for h in CLAUDE_ONLY_HOOKS if not hooks[h]["distributable"]}
    assert not_distributable == {"recommend_skills", "skill_usage_tracker", "skill_enquete_stop"}
    assert hooks["skill_usage_tracker"]["agents"]["claude"]["dependencies"] == ["pyyaml"]
    assert hooks["summarize_read"]["requiresTools"] == ["aim"]


def test_copilot_guard_only_in_claude_outputs():
    for agent, hook_id in HOOKS:
        text = (GENERATED / agent / f"{hook_id}.py").read_text(encoding="utf-8")
        assert ("_copilot_guard_os" in text) == (agent == "claude"), (agent, hook_id)


def test_copilot_guard_precedes_third_party_imports():
    text = (GENERATED / "claude" / "recommend_skills.py").read_text(encoding="utf-8")
    assert text.index("raise SystemExit(0)") < text.index("import yaml")


def test_sourcemap_maps_every_generated_file_to_its_sources():
    sourcemap = json.loads((GENERATED / SOURCEMAP).read_text(encoding="utf-8"))
    assert sourcemap["schemaVersion"] == 1
    assert (
        sourcemap["build"] == "just --justfile agent-compat/hooks/agent-tooling/justfile generate"
    )
    assert sourcemap["check"].endswith("generate-check")
    catalog = json.loads((GENERATED / CATALOG).read_text(encoding="utf-8"))
    listed = {
        f["path"]
        for hook in catalog["hooks"]
        for record in hook["agents"].values()
        for f in record["files"] + record["seedFiles"]
    }
    assert {record["path"] for record in sourcemap["files"]} == listed
    for record in sourcemap["files"]:
        lines = (GENERATED / record["path"]).read_text(encoding="utf-8").splitlines()
        for segment in record["segments"]:
            source = REPO_ROOT / segment["source"]
            assert source.is_file(), segment["source"]
            if "sourceStart" in segment:
                copied = source.read_text(encoding="utf-8").splitlines()
                assert (
                    lines[segment["start"] - 1 : segment["end"]]
                    == copied[segment["sourceStart"] - 1 : segment["sourceEnd"]]
                ), (record["path"], segment)
    kinds = {
        (record["path"], segment["kind"])
        for record in sourcemap["files"]
        for segment in record["segments"]
    }
    assert ("claude/agent_mailbox.py", "inlined") in kinds
    assert ("claude/agent_mailbox.py", "adapter") in kinds
    assert ("kilo/notify.ts", "copy") in kinds
    assert ("claude/seed/inject_env_vars/config/inject_env_vars.yaml", "seed") in kinds
    assert ("claude/skill_usage_tracker.py", "metadata") in kinds
