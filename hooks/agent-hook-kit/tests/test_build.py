"""The build as a whole: outputs, catalog, sourcemap, configuration, --check."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit.build import BuildError, build, check, load_project, write
from agent_hook_kit.build import builder
from agent_hook_kit.build.project import Project, find_config
from agent_hook_kit.build.sourcemap import Origin, line_segments, map_formatted
from helpers import kit_project
from helpers import write as write_file

HOOK_YAML = """\
id: demo
description: demo hook
module: kit_hooks.hooks.demo.body
agents:
  claude:
    runner: python
    registrations:
      - event: PreToolUse
        matcher: Read
    seed_files:
      - source: seed/demo.yaml
        path: config/demo.yaml
  kilo: {}
"""


BODY = """\
from __future__ import annotations

from agent_hook_kit import BeforeTool, Hook

*IMPORT*
hook = Hook("demo")


@hook.before_tool(tools=("read",))
def look(event: BeforeTool) -> None:
    return None


"""


def demo(
    root: Path, code: str = 'print("ran")\n', hook_yaml: str = HOOK_YAML, imports: str = ""
) -> Project:
    project = kit_project(root, BODY.replace("*IMPORT*", imports) + code)
    folder = root / "kit_hooks/hooks/demo"
    write_file(folder / "hook.yaml", hook_yaml)
    write_file(folder / "common.py", "import os\n\n\ndef helper(x):\n    return os.sep + x\n")
    write_file(folder / "seed/demo.yaml", "key: value\n")
    return project


def test_outputs_and_catalog(tmp_path: Path) -> None:
    files = build(demo(tmp_path)).files
    assert set(files) == {
        "catalog.json",
        "sourcemap.json",
        "claude/demo.py",
        "claude/seed/demo/config/demo.yaml",
        "kilo/demo.py",
        "kilo/demo.ts",
    }
    catalog = json.loads(files["catalog.json"])
    assert (catalog["schemaVersion"], catalog["generatedBy"]) == (2, "agent-hook-kit.toml")
    (hook,) = catalog["hooks"]
    assert hook["agents"]["claude"] == {
        "runner": "python",
        "main": "demo.py",
        "files": [{"path": "claude/demo.py", "installPath": "demo.py"}],
        "seedFiles": [
            {"path": "claude/seed/demo/config/demo.yaml", "installPath": "config/demo.yaml"}
        ],
        "dependencies": [],
        "registrations": [{"event": "PreToolUse", "matcher": "Read"}],
        "onError": "pass",
    }
    assert hook["agents"]["kilo"]["main"] == "demo.ts"
    assert hook["agents"]["kilo"]["onError"] == "pass"
    assert b"_copilot_guard_os" in files["claude/demo.py"]
    assert b"_copilot_guard_os" not in files["kilo/demo.py"]


def test_write_then_check(tmp_path: Path) -> None:
    project = demo(tmp_path)
    files = build(project).files
    write(project, files)
    generated = project.generated_root
    kept = [generated / "README.md", generated / "claude/__pycache__/demo.pyc"]
    for path in kept:
        write_file(path, "keep\n")
    assert check(project, files) == []
    write_file(generated / "claude/old.py", "old\n")
    write_file(generated / "claude/demo.py", "drift\n")
    (generated / "kilo/demo.ts").unlink()
    assert check(project, files) == [
        "stale: claude/old.py",
        "differs: claude/demo.py",
        "missing: kilo/demo.ts",
    ]
    write(project, files)
    assert check(project, files) == []
    assert all(path.is_file() for path in kept)


def test_write_never_deletes_files_of_a_folder_it_did_not_create(tmp_path: Path) -> None:
    project = demo(tmp_path)
    precious = project.generated_root / "precious.txt"
    write_file(precious, "x")
    with pytest.raises(BuildError, match="files no build wrote"):
        write(project, build(project).files)
    assert precious.is_file()


def test_broken_formatter_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = demo(tmp_path)
    monkeypatch.setattr(builder, "RUFF", (sys.executable, "-c", "raise SystemExit(3)"))
    with pytest.raises(BuildError, match="ruff format failed"):
        build(project)
    monkeypatch.setattr(builder, "RUFF", ("no-such-program",))
    with pytest.raises(BuildError, match="cannot run ruff"):
        build(project)


def test_surrounding_ruff_settings_do_not_matter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = demo(tmp_path, "x = ['a']\n")
    before = build(project).files
    write_file(tmp_path / "ruff.toml", 'line-length = 20\nformat.quote-style = "single"\n')
    monkeypatch.chdir(tmp_path)
    assert build(project).files == before


@pytest.mark.parametrize(
    ("env", "stdout"),
    [({"COPILOT_CLI": "1"}, ""), ({"COPILOT_CLI": "1", "CLAUDECODE": "1"}, "ran\n"), ({}, "ran\n")],
)
def test_copilot_guard(tmp_path: Path, env: dict[str, str], stdout: str) -> None:
    guards = ("COPILOT_CLI", "CLAUDECODE", "GROK_HOOK_EVENT")
    project = demo(tmp_path)
    write(project, build(project).files)
    clean = {k: v for k, v in os.environ.items() if k not in guards}
    result = subprocess.run(
        [sys.executable, str(project.generated_root / "claude/demo.py")],
        capture_output=True,
        text=True,
        env=clean | env,
    )
    assert (result.returncode, result.stdout) == (0, stdout), result.stderr


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("matcher: Read", "matcher: Read\n        command: x", "must not contain command"),
        ("runner: python", "runner: node", "runner must be one of"),
        ("id: demo", "id: other", "directory name"),
        ("  kilo: {}", "  kilo:\n    registrations: [{event: x}]", "kilo has no registrations"),
        ("matcher: Read", "matcher: Read\n        bogus: 1", "unknown agents.claude.registr"),
        (
            "  kilo: {}",
            "  kilo: {registration_defaults: {timeout: 5}}",
            "kilo has no registrations",
        ),
        ("  kilo: {}", "  kilo: {registration_overrides: {x: {}}}", "kilo has no registrations"),
        (
            "runner: python",
            "runner: python\n    registration_defaults: {timeout: 5}",
            "registration_defaults cannot be used with registrations",
        ),
        (
            "  kilo: {}",
            "  codex: {registration_defaults: {event: x}}",
            r"unknown .*key\(s\): event",
        ),
        ("  kilo: {}", "  codex: {registration_defaults: {matcher: x}}", r"key\(s\): matcher"),
        ("  kilo: {}", "  codex: {registration_defaults: [timeout]}", "defaults must be a mapping"),
        ("  kilo: {}", "  codex: {registration_overrides: [x]}", "mapping of event names"),
        ("  kilo: {}", "  codex: {registration_overrides: {PreToolUse: 5}}", "must be a mapping"),
        ("  kilo: {}", "  codex: {registration_overrides: {x: {event: y}}}", r"key\(s\): event"),
        ("  kilo: {}", "  codex: {registration_overrides: {x: {matcher: ''}}}", "non-empty string"),
        (
            "  kilo: {}",
            "  codex: {registration_overrides: {x: {command: y}}}",
            "not contain command",
        ),
        ("path: config/demo.yaml", "path: ../demo.yaml", "without '..'"),
        ("source: seed/demo.yaml", "source: seed/no.yaml", "missing seed source"),
        ("description: demo hook", "description: x\nrequires_tools: [nope]", "repo-tools"),
        ("runner: python", "runner: uv-project", "set distributable: false"),
        ("module: kit_hooks.hooks.demo.body\n", "", "module is required"),
        ("kit_hooks.hooks.demo.body", "../body", "dotted module name"),
        ("runner: python", "dependencies: [pyyaml]", "go together"),
        ("runner: python", "runner: uv-script", "go together"),
    ],
)
def test_hook_yaml_errors(tmp_path: Path, old: str, new: str, message: str) -> None:
    write_file(tmp_path / "registry/repo-tools.yaml", "tools:\n  aim: {}\n")
    assert old in HOOK_YAML
    with pytest.raises(BuildError, match=message):
        build(demo(tmp_path, hook_yaml=HOOK_YAML.replace(old, new, 1)))


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ("", "package is required"),
        ('package = "nothing"', "must be a Python package folder"),
        ('package = "kit_hooks"\nbogus = 1', r"unknown key\(s\): bogus"),
        ('package = "kit_hooks"\nadapters = "adapters"', "adapters was removed in 0.2.0"),
        ('package = "../kit_hooks"', "without '..'"),
        ('package = "kit_hooks"\ngenerated = "."', "generated must not contain hooks"),
        ('package = "kit_hooks"\nmin_python = "3.10"', "3.11 or newer"),
        ('package = "kit_hooks"\nmin_python = "4"', "must look like"),
    ],
)
def test_config_errors(tmp_path: Path, config: str, message: str) -> None:
    demo(tmp_path)
    write_file(tmp_path / "agent-hook-kit.toml", config + "\n")
    with pytest.raises(BuildError, match=message):
        load_project(tmp_path / "agent-hook-kit.toml")


def test_config_is_found_from_a_subfolder(tmp_path: Path) -> None:
    demo(tmp_path)
    assert find_config(tmp_path / "kit_hooks/hooks") == tmp_path.resolve() / "agent-hook-kit.toml"


def test_sourcemap_points_at_the_copied_lines(tmp_path: Path) -> None:
    root = tmp_path / "sub"
    demo(
        root,
        "VALUE = helper(json.dumps(1))\n",
        imports="import json\n\nfrom .common import helper\n",
    )
    config = root / "agent-hook-kit.toml"
    config.write_text(config.read_text() + 'source_prefix = "sub"\nbuild = "make hooks"\n')
    files = build(load_project(config)).files
    sourcemap = json.loads(files["sourcemap.json"])
    assert sourcemap["build"] == "make hooks"
    assert {r["path"] for r in sourcemap["files"]} == set(files) - {
        "catalog.json",
        "sourcemap.json",
    }
    kinds = set()
    for record in sourcemap["files"]:
        lines = files[record["path"]].decode().splitlines()
        expected = 1
        for segment in record["segments"]:
            assert segment["start"] == expected
            expected = segment["end"] + 1
            source = tmp_path / segment["source"]
            assert source.is_file(), segment
            if "sourceStart" in segment:
                kinds.add(segment["kind"])
                copied = source.read_text().splitlines()
                assert (
                    lines[segment["start"] - 1 : segment["end"]]
                    == copied[segment["sourceStart"] - 1 : segment["sourceEnd"]]
                )
        assert expected == len(lines) + 1
    assert kinds == {"inlined", "seed"}


def test_map_formatted_pairs_blank_lines_and_marks_rewrites() -> None:
    a, blank, b = (Origin("inlined", "a.py", n) for n in (1, 2, 3))
    mapped = map_formatted("x = 1\n\ny = [1,2]\n", [a, blank, b], "x = 1\n\n\ny = [1, 2]\n", "me")
    assert mapped == [a, blank, Origin("build", "me"), Origin("formatted", "me")]
    assert line_segments(mapped) == [
        {
            "start": 1,
            "end": 2,
            "kind": "inlined",
            "source": "a.py",
            "sourceStart": 1,
            "sourceEnd": 2,
        },
        {"start": 3, "end": 3, "kind": "build", "source": "me"},
        {"start": 4, "end": 4, "kind": "formatted", "source": "me"},
    ]
