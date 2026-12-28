"""Files guessed from a shell command."""

from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from agent_hook_kit import shell
from agent_hook_kit.shell import _ahk_shell_paths


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name in ("a.txt", "b.txt", "pkg/c.txt", "pkg/with space.txt", "app/[id]/page.txt"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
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
        # Wildcards
        ("cat pkg/*.txt", ["pkg/c.txt", "pkg/with space.txt"]),
        ("grep x *.txt", ["a.txt", "b.txt"]),
        ("cat [ab].txt ?.txt", ["a.txt", "b.txt"]),
        ("cat */c.txt", ["pkg/c.txt"]),
        ("cd p* && cat c.txt", ["pkg/c.txt"]),
        ("cat '*.txt' \"*.txt\" \\*.txt", []),
        ("cat pkg/*.md", []),
        # The shell keeps a pattern that matches nothing.
        ("cat app/[id]/page.txt", ["app/[id]/page.txt"]),
        ("cat 'app/[id]'/*.txt", ["app/[id]/page.txt"]),
        # Backslashes
        (r"cat pkg/with\ space.txt", ["pkg/with space.txt"]),
        (r"type pkg\c.txt", ["pkg/c.txt"]),
        (r"type pkg\*.txt", ["pkg/c.txt", "pkg/with space.txt"]),
        (r'type "pkg\c.txt"', ["pkg/c.txt"]),
        (r'cd "pkg\" && type c.txt', ["pkg/c.txt"]),
        ("cat a.txt \\\n b.txt", ["a.txt", "b.txt"]),
        # Subshells
        ("(cat a.txt)", ["a.txt"]),
        ("(cd pkg && cat c.txt); cat a.txt", ["pkg/c.txt", "a.txt"]),
        ("(cd pkg; (cd ..; cat a.txt); cat c.txt) | cat b.txt", ["a.txt", "pkg/c.txt", "b.txt"]),
        ("cat <(cat a.txt) b.txt", ["a.txt"]),
        ("bash -lc 'cat a.txt'", ["a.txt"]),
        ("/bin/zsh -lc 'cd pkg && cat c.txt' && cat a.txt", ["pkg/c.txt", "a.txt"]),
        (r'sh -c "cat \"pkg/with space.txt\""', ["pkg/with space.txt"]),
        ("bash -euo pipefail -c 'cat a.txt' b.txt", ["a.txt"]),
        ("bash --norc a.txt", []),
        # Redirections
        ("cat<a.txt>b.txt", ["a.txt"]),
        ("cat a.txt 2>&1", ["a.txt"]),
        ("cat a.txt > b.txt", ["a.txt"]),
        ("cat << a.txt", []),
        ("grep '>' a.txt", ["a.txt"]),
        # Not followed
        ("cat $(cat a.txt; cat b.txt)", []),
        ('cat "$(cat a.txt)" b.txt', ["b.txt"]),
        ("for f in a.txt; do cat $f; done", []),
        ("git diff a.txt", []),
        ("cat missing.txt", []),
        ("cat ''", []),
        ("cat a.txt ~\0 pkg\0/*.txt", []),
        ("python a.txt", []),
        ("", []),
        ("cat 'unclosed", []),
    ],
)
def test_guessed_paths(repo: Path, command: str, expected: list[str]) -> None:
    found = _ahk_shell_paths(command, str(repo))
    assert [Path(p.path) for p in found] == [repo / name for name in expected]
    assert all(p.operation == "read" and not p.certain for p in found)


@pytest.mark.parametrize(
    "command",
    [
        *(
            "cat a.txt 'x",
            'cat a.txt "x',
            "cat a.txt $(x",
            "cat a.txt ; (",
            "(cat a.txt",
            "(((cat a.txt",
        ),
        *("cat a.txt ; )", "cat a.txt; ))) (", "cat a.txt \\", "cat a.txt <", "cat a.txt; > <"),
        *("cat a.txt; bash -c", "cat a.txt; bash -c 'cat (\"'", "cat a.txt [", "cat a.txt; cd"),
    ],
)
def test_broken_commands_keep_what_can_be_read(repo: Path, command: str) -> None:
    assert [Path(p.path) for p in _ahk_shell_paths(command, str(repo))] == [repo / "a.txt"]


def test_powershell_never_escapes_with_a_backslash(repo: Path) -> None:
    (repo / "pkga.txt").write_text("x")
    (repo / "pkg/a.txt").write_text("x")
    command = r"Get-Content pkg\a.txt"
    found = _ahk_shell_paths(command, str(repo), powershell=True)
    assert [Path(p.path) for p in found] == [repo / "pkg/a.txt"]
    assert [Path(p.path) for p in _ahk_shell_paths(command, str(repo))] == [repo / "pkga.txt"]


def test_nested_shells_have_a_limit(repo: Path) -> None:
    def nested(times: int) -> str:
        command = "cat a.txt"
        for _ in range(times):
            command = f"bash -c {shlex.quote(command)}"
        return command

    assert _ahk_shell_paths(nested(shell._ahk_MAX_DEPTH), str(repo))
    assert not _ahk_shell_paths(nested(shell._ahk_MAX_DEPTH + 1), str(repo))


def test_wildcards_have_limits(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "many").mkdir()
    for number in range(30):
        (repo / f"many/{number:02}.txt").write_text("x")
    (repo / "many/.hidden.txt").write_text("x")
    monkeypatch.setattr(shell, "_ahk_MAX_MATCHES", 20)
    found = [Path(p.path).name for p in _ahk_shell_paths("cat many/*", str(repo))]
    assert found == [f"{number:02}.txt" for number in range(20)]
    # The limit is for the whole command, and a path that is written out does not count.
    assert len(_ahk_shell_paths("cat many/0* many/1* many/2* a.txt", str(repo))) == 21
    monkeypatch.setattr(shell, "_ahk_MAX_ENTRIES", 5)
    assert len(_ahk_shell_paths("cat many/*; cat many/*", str(repo))) <= 5
