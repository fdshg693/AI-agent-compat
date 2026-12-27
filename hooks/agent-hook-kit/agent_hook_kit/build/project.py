"""``agent-hook-kit.toml``: where a project keeps its hooks and how it is rebuilt."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from .errors import BuildError

CONFIG_NAME = "agent-hook-kit.toml"
KIT_NAME = "agent_hook_kit"
KIT_ROOT = Path(__file__).resolve().parents[1]
# Folders and files of the kit that never go into a hook.
KIT_AUTHORING = ("build", "testing", "templates", "cli.py", "registration.py", "declared.py")
# The kit's own modules do not run on anything older.
OLDEST_PYTHON = (3, 11)
_PATH_KEYS = ("package", "hooks", "generated", "source_prefix", "generated_by")
_KEYS = frozenset({*_PATH_KEYS, "kit_source", "build", "check", "min_python"})


@dataclass(frozen=True)
class Package:
    """One package whose modules are flattened into hooks."""

    name: str
    root: Path
    # Path from the source root; None when the sources are not in the project's repository
    # (an installed kit), so that nothing can be written back to them.
    source: str | None
    excluded: tuple[str, ...] = ()


@dataclass(frozen=True)
class Project:
    root: Path
    package: Package
    kit: Package
    # Relative to the package.
    hooks: str
    generated: str
    # Recorded in every output as its origin; a path from the source root.
    generated_by: str
    build_command: str
    check_command: str
    min_python: tuple[int, int]

    @property
    def generated_root(self) -> Path:
        return self.package.root / self.generated


def _relative(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise BuildError(f"{where} must be a relative path with forward slashes")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise BuildError(f"{where} must be a relative path without '..': {value!r}")
    return path.as_posix()


def _text(data: dict[str, Any], key: str, default: str) -> str:
    value = data.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise BuildError(f"{CONFIG_NAME}: {key} must be a non-empty string")
    return value


def _min_python(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"3\.(\d+)", value)
    if match is None:
        raise BuildError(f"{CONFIG_NAME}: min_python must look like '3.11', not {value!r}")
    version = (3, int(match.group(1)))
    if version < OLDEST_PYTHON:
        raise BuildError(f"{CONFIG_NAME}: min_python must be 3.11 or newer")
    return version


def find_config(start: Path) -> Path:
    """The config file in ``start`` or the nearest folder above it."""
    for directory in (start.resolve(), *start.resolve().parents):
        if (directory / CONFIG_NAME).is_file():
            return directory / CONFIG_NAME
    raise BuildError(f"no {CONFIG_NAME} in {start} or above; create one with: agent-hook-kit init")


def load_project(config: Path) -> Project:
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise BuildError(f"{config}: {exc}") from exc
    if "adapters" in data:
        raise BuildError(
            f"{config}: adapters was removed in 0.2.0; write each hook once with agent_hook_kit "
            "and name its module in hook.yaml, then delete this key"
        )
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        raise BuildError(f"{config}: unknown key(s): {', '.join(unknown)}")
    if "package" not in data:
        raise BuildError(f"{config}: package is required")
    paths = {
        key: _relative(data.get(key, default), f"{config}: {key}")
        for key, default in {
            "package": None,
            "hooks": "hooks",
            "generated": "generated",
            "source_prefix": ".",
        }.items()
    }
    prefix = PurePosixPath(paths["source_prefix"])
    root = config.resolve().parent
    package_root = root / paths["package"]
    name = package_root.name
    if not package_root.is_dir() or not name.isidentifier() or name == KIT_NAME:
        raise BuildError(f"{config}: package must be a Python package folder: {paths['package']!r}")
    # A build deletes everything in generated/ that it did not write.
    if PurePosixPath(paths["hooks"]).is_relative_to(paths["generated"]):
        raise BuildError(f"{config}: generated must not contain hooks")
    kit_source = data.get("kit_source")
    return Project(
        root=root,
        package=Package(
            name,
            package_root,
            (prefix / paths["package"]).as_posix(),
            excluded=(paths["generated"],),
        ),
        kit=Package(
            KIT_NAME,
            KIT_ROOT,
            None if kit_source is None else _relative(kit_source, f"{config}: kit_source"),
            excluded=KIT_AUTHORING,
        ),
        hooks=paths["hooks"],
        generated=paths["generated"],
        generated_by=_relative(
            data.get("generated_by", (prefix / CONFIG_NAME).as_posix()), f"{config}: generated_by"
        ),
        build_command=_text(data, "build", "agent-hook-kit build"),
        check_command=_text(data, "check", "agent-hook-kit build --check"),
        min_python=_min_python(_text(data, "min_python", "3.11")),
    )
