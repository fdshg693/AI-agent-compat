from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest

from agent_logs.cli import main

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_version_matches_the_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]

    with pytest.raises(SystemExit) as exc:
        main(["--version"])

    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert captured.out == f"agent-logs {version}\n"
    assert captured.err == ""


def test_version_without_the_manifest(tmp_path: Path) -> None:
    """An ordinary install has no pyproject.toml next to the package."""
    shutil.copytree(PYPROJECT.parent / "agent_logs", tmp_path / "agent_logs")
    code = "import agent_logs; print(agent_logs.__file__, agent_logs.__version__)"
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    file, found = done.stdout.rsplit(maxsplit=1)
    assert Path(file).resolve().is_relative_to(tmp_path.resolve())
    assert found == version("agent-logs")
