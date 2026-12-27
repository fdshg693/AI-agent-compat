"""Files guessed from a shell command."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_hook_kit.shell import _ahk_shell_paths


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name in ("a.txt", "b.txt", "pkg/c.txt", "pkg/with space.txt"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("x")
    return tmp_path


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("cat a.txt b.txt", ["a.txt", "b.txt"]),
        ("cat a.txt | grep x", ["a.txt"]),
        ("cd pkg && cat c.txt; cat ../a.txt", ["pkg/c.txt", "a.txt"]),
        ('cat "pkg/with space.txt"', ["pkg/with space.txt"]),
        ("head -n 5 a.txt", ["a.txt"]),
        ("sed -n 1,5p a.txt", ["a.txt"]),
        ("sed -e s/a/b/ a.txt", ["a.txt"]),
        # The pattern has the name of an existing file.
        ("grep -c a.txt b.txt", ["b.txt"]),
        ("grep -e a.txt b.txt", ["b.txt"]),
        ("rg -C 3 a.txt pkg", ["pkg"]),
        ("Get-Content -Path a.txt -Tail 5", ["a.txt"]),
        ("cat < a.txt", ["a.txt"]),
        ("cat a.txt > b.txt 2>/dev/null", ["a.txt"]),
        ("nl -ba a.txt", ["a.txt"]),
        ("nl -ba a.txt | sed -n '1,20p'", ["a.txt"]),
        # The values have the name of an existing file.
        ("nl -b a.txt -w a.txt -s a.txt b.txt", ["b.txt"]),
        ("nl --number-width a.txt b.txt", ["b.txt"]),
        ("wc -l a.txt b.txt", ["a.txt", "b.txt"]),
        ("awk 1 a.txt", ["a.txt"]),
        ("awk -F : '{print $1}' a.txt", ["a.txt"]),
        ("awk -f a.txt b.txt", ["b.txt"]),
        ("bat -r 1:5 --language a.txt b.txt", ["b.txt"]),
        ("cat missing.txt", []),
        ("python a.txt", []),
        ("", []),
        ("cat 'unclosed", []),
    ],
)
def test_guessed_paths(repo: Path, command: str, expected: list[str]) -> None:
    found = _ahk_shell_paths(command, str(repo))
    assert [Path(p.path) for p in found] == [repo / name for name in expected]
    assert all(p.operation == "read" and not p.certain for p in found)
