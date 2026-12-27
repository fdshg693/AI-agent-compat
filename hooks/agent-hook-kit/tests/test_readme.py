"""The tables in the README and in the skill say what the code does."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.kilo import KILO
from agent_hook_kit.shell import _ahk_READ_COMMANDS, _ahk_shell_paths

KIT = Path(__file__).resolve().parents[1]
SKILL = KIT.parents[1] / "_plugin/agent-compat-tools/skills/writing-agent-hooks"
DOCUMENTS = [KIT / "README.md", SKILL / "references/api.md"]
SHELL_FILES = ("a.py", "b.py", "a b.py", "sub/c.py", "sub/d.py")


def table_after(document: Path, mark: str) -> list[list[str]]:
    """The header and the rows of the table below the comment."""
    lines = document.read_text(encoding="utf-8").split(f"<!-- {mark}:", 1)[1].splitlines()[2:]
    rows = [line.strip("|").split("|") for line in lines[: lines.index("")]]
    header, _, *others = [[cell.strip() for cell in row] for row in rows]
    return [header, *others]


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: path.name)
def test_support_table_matches_the_code(document: Path) -> None:
    header, *rows = table_after(document, "support-table")

    agents = [CLAUDE, CODEX, CURSOR, COPILOT, ANTIGRAVITY, KILO]
    assert header[1:] == [agent.name for agent in agents]
    # Every pair some agent supports or refuses, so a new response cannot be left out.
    pairs = {(e, r) for a in agents for e, responses in a.responses.items() for r in responses}
    pairs |= {pair for a in agents for pair in a.unsupported}
    expected = {
        f"`{event.__name__}` → `{response.__name__}`": [
            "○" if response in agent.responses[event] else "×" for agent in agents
        ]
        for event, response in pairs
    }
    assert {row[0]: row[1:] for row in rows} == expected


def test_shell_table_matches_the_code(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    for name in SHELL_FILES:
        (tmp_path / name).write_text("x")
    _, *rows = table_after(SKILL / "references/api.md", "shell-table")
    documented = {example: re.findall(r"`([^`]+)`", paths) for _, example, paths in rows}
    actual = {
        example: [
            Path(found.path).relative_to(tmp_path).as_posix()
            for found in _ahk_shell_paths(example.strip("`"), str(tmp_path))
        ]
        for example in documented
    }
    assert documented == actual
    # Only another name for a command of the table is left out.
    forms = {name.lower() for form, _, _ in rows for name in re.findall(r"`([^`]+)`", form)}
    assert set(_ahk_READ_COMMANDS) - forms == {"batcat"}
