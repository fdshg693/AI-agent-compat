"""The types are the product: right code passes and wrong code is caught."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ERROR_RE = re.compile(r"^(?P<file>.+?):(?P<line>\d+): error: .*\[(?P<code>[a-z-]+)\]$")


def mypy(path: Path, tmp_path: Path) -> str:
    command = [sys.executable, "-m", "mypy", "--strict", "--python-version", "3.11"]
    command += ["--config-file", "", "--cache-dir", str(tmp_path / "cache"), str(path)]
    result = subprocess.run(command, capture_output=True, text=True, cwd=HERE.parent)
    assert not result.stderr, result.stderr
    return result.stdout


def test_package(tmp_path: Path) -> None:
    assert mypy(HERE.parent / "agent_hook_kit", tmp_path).startswith("Success")


@pytest.mark.parametrize("name", ["right.py", "real_hooks.py"])
def test_right_code_passes(name: str, tmp_path: Path) -> None:
    assert mypy(HERE / "typing" / name, tmp_path).startswith("Success")


def test_wrong_code_is_caught(tmp_path: Path) -> None:
    path = HERE / "typing" / "wrong.py"
    expected = {
        (number, line.rsplit("# E: ", 1)[1].strip())
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "# E: " in line and not line.startswith('"""')
    }
    output = mypy(path, tmp_path)
    found = {
        (int(match["line"]), match["code"])
        for match in map(ERROR_RE.match, output.splitlines())
        if match
    }
    assert found == expected, output
