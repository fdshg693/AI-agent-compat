"""Repositories are laid out by hand, exactly as git writes them, so git is not needed."""

from __future__ import annotations

import os
from pathlib import Path

from agent_live.repo import RepoFinder


def _git_dir(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    return path


def _worktree(folder: Path, common: Path) -> Path:
    git_dir = _git_dir(common / "worktrees" / folder.name)
    (git_dir / "commondir").write_text("../..\n", encoding="utf-8")
    folder.mkdir(parents=True)
    (folder / ".git").write_text(f"gitdir: {git_dir}\n", encoding="utf-8")
    return folder


def _find(path: Path) -> str | None:
    return RepoFinder().find(str(path))


def test_subfolder_and_deleted_folder(tmp_path):
    top = tmp_path / "app"
    _git_dir(top / ".git")
    (top / "src").mkdir()
    assert _find(top / "src") == os.path.realpath(top)
    assert _find(top / "gone" / "deeper") == os.path.realpath(top)


def test_worktree_counts_as_its_main_repository(tmp_path):
    top = tmp_path / "app"
    _git_dir(top / ".git")
    assert _find(_worktree(tmp_path / "wt", top / ".git")) == os.path.realpath(top)


def test_submodule_and_its_worktree(tmp_path):
    top = tmp_path / "umbrella"
    _git_dir(top / ".git")
    module = _git_dir(top / ".git" / "modules" / "sub")
    (module / "config").write_text("[core]\n\tworktree = ../../../sub\n", encoding="utf-8")
    sub = top / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n", encoding="utf-8")
    assert _find(sub) == os.path.realpath(sub)
    assert _find(_worktree(tmp_path / "wt", module)) == os.path.realpath(sub)


def test_outside_a_repository(tmp_path):
    (tmp_path / "plain" / ".git").mkdir(parents=True)  # not a repository: no HEAD
    assert _find(tmp_path / "plain") is None
    assert RepoFinder().find(None) is None
