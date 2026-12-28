"""Shared AGENTS.md discovery (source modules)."""

from __future__ import annotations

import os
from pathlib import Path

from agent_tooling.core.discovery import ancestor_chain, find_repo_root
from agent_tooling.hooks.common.discovery import collect_nested_agents_md, path_to_touched_dir


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    for rel, content in files.items():
        _write(repo / rel, content)
    return repo


def test_find_repo_root_walks_to_git(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/nested/file.txt": "x"})
    assert find_repo_root(str(repo / "pkg" / "nested")) == str(repo.resolve())


def test_ancestor_chain_inside_and_outside(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.txt": "x"})
    root = str(repo)
    pkg = str(repo / "pkg")
    chain = ancestor_chain(root, pkg)
    assert [os.path.normcase(os.path.normpath(p)) for p in chain] == [
        os.path.normcase(os.path.normpath(root)),
        os.path.normcase(os.path.normpath(pkg)),
    ]
    assert ancestor_chain(root, str(tmp_path / "elsewhere")) == []


def test_path_to_touched_dir(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.py": "x"})
    assert path_to_touched_dir("pkg/file.py", str(repo)) == str(repo / "pkg")
    assert path_to_touched_dir("pkg", str(repo)) == str(repo / "pkg")
    assert path_to_touched_dir("", str(repo)) is None


def test_collect_prefers_override_and_skips_covered(tmp_path: Path):
    repo = make_repo(
        tmp_path,
        {
            "AGENTS.md": "root-agents",
            "pkg/AGENTS.md": "pkg-agents",
            "pkg/AGENTS.override.md": "pkg-override",
            "pkg/file.py": "x",
        },
    )
    root = str(repo)
    found = collect_nested_agents_md(
        root,
        {str(repo / "pkg")},
        ancestor_chain(root, root),
    )
    assert found == [("pkg/AGENTS.override.md", "pkg-override")]


def test_collect_lists_a_directory_once(tmp_path: Path):
    repo = make_repo(
        tmp_path, {"a/AGENTS.md": "a", "a/b/AGENTS.md": "b", "a/c/x.py": "x", "e/AGENTS.md": "\n"}
    )
    touched = [str(repo / name) for name in ("a/b", "a/c", "a/b", "e")]
    assert collect_nested_agents_md(str(repo), touched, [str(repo)]) == [
        ("a/AGENTS.md", "a"),
        ("a/b/AGENTS.md", "b"),
    ]


def test_collect_without_touched_dirs(tmp_path: Path):
    repo = make_repo(tmp_path, {"AGENTS.md": "root"})
    assert collect_nested_agents_md(str(repo), [], []) == []
