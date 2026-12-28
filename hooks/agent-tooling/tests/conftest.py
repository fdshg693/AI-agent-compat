import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(autouse=True)
def _no_other_agent(monkeypatch):
    """Keep Copilot CLI and Grok Build from tripping the guard in generated Claude hooks.

    ``generated/claude/*.py`` exit 0 silently at import when ``COPILOT_CLI=1``
    and ``CLAUDECODE`` is unset, or when ``GROK_HOOK_EVENT`` is set.
    Tests that want the guard set it themselves.
    """
    monkeypatch.delenv("COPILOT_CLI", raising=False)
    monkeypatch.delenv("GROK_HOOK_EVENT", raising=False)
