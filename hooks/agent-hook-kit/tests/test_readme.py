"""The support tables in the README and in the skill are the one in the code."""

from __future__ import annotations

from pathlib import Path

import pytest
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.kilo import KILO

KIT = Path(__file__).resolve().parents[1]
SKILL = KIT.parents[1] / "_plugin/agent-compat-tools/skills/writing-agent-hooks"
DOCUMENTS = [KIT / "README.md", SKILL / "references/api.md"]
MARK = "<!-- support-table:"


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: path.name)
def test_support_table_matches_the_code(document: Path) -> None:
    lines = document.read_text(encoding="utf-8").split(MARK, 1)[1].splitlines()[2:]
    table = lines[: lines.index("")]
    header, _, *rows = [[cell.strip() for cell in row.strip("|").split("|")] for row in table]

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
