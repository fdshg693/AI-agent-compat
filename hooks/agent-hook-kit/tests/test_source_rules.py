"""Rules for the modules that are flattened into a built hook (AGENTS.md)."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "agent_hook_kit"
# Not part of a built hook.
AUTHORING_ONLY = {"testing", "build", "cli.py", "registration.py", "declared.py"}
# Public names that authors import from the module itself, because no __init__.py exports them.
IMPORTED_DIRECTLY = {"state.py": {"Once"}}
MODULES = sorted(
    path
    for path in PACKAGE.rglob("*.py")
    if path.relative_to(PACKAGE).parts[0] not in AUTHORING_ONLY
)


def exported() -> set[str]:
    names: set[str] = set()
    for path in MODULES:
        if path.name == "__init__.py":
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                if isinstance(node, ast.ImportFrom):
                    names |= {alias.name for alias in node.names}
    return names


def defined(tree: ast.Module) -> list[str]:
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names += [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return names


def test_top_level_names_cannot_collide_with_the_authors() -> None:
    public = exported()
    assert not public & set().union(*IMPORTED_DIRECTLY.values())
    owner: dict[str, Path] = {}
    for path in MODULES:
        direct = IMPORTED_DIRECTLY.get(path.relative_to(PACKAGE).as_posix(), set())
        for name in set(defined(ast.parse(path.read_text(encoding="utf-8")))):
            assert name in public | direct or name.startswith("_ahk_"), f"{path}: {name}"
            assert owner.setdefault(name, path) == path, f"{name}: {path} and {owner[name]}"


def test_imports_survive_flattening() -> None:
    for path in MODULES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top_level = {id(node) for node in tree.body}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            where = f"{path}:{node.lineno}"
            assert id(node) in top_level, where
            for alias in node.names:
                assert alias.asname in (None, alias.name), where
            if isinstance(node, ast.Import):
                assert all(a.name in sys.stdlib_module_names for a in node.names), where
            else:
                # "from . import module" would leave a name nothing defines.
                assert node.module == "__future__" or (node.level and node.module), where


def test_syntax_is_valid_on_the_oldest_python() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache"]
        + ["--select", "E9,F", "--ignore", "F401", "--target-version", "py311", *map(str, MODULES)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
