"""Build one self-contained hook file per agent and hook, plus the catalog and sourcemap.

``build`` renders everything in memory, so an error leaves the last good outputs alone.
``write`` and ``check`` then compare them with the generated folder.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .errors import BuildError
from .hook_specs import HookSpec, adapter_path, load_hook_specs
from .inliner import (
    Entry,
    Packages,
    ScriptMetadata,
    check_contract,
    read_script_metadata,
    render,
)
from .kilo_bridge import render_bridge
from .kit_hooks import (
    entry_source,
    load_agent,
    load_hook,
    registrations,
    start_guard,
    wanted_events,
)
from .project import Project
from .sourcemap import (
    Origin,
    line_segments,
    map_formatted,
    render_sourcemap,
    whole_file_segments,
)

CATALOG = "catalog.json"
CATALOG_SCHEMA_VERSION = 1
SOURCEMAP = "sourcemap.json"
RUFF = (sys.executable, "-m", "ruff")
# Nothing from the machine or the repository may change the result.
RUFF_OPTIONS = ("--isolated", "--no-cache", "--quiet")
LINE_LENGTH = 100
# Put into every Claude Code output. GitHub Copilot CLI also runs the hooks in
# ``.claude/settings.json``; a Claude Code session started from a Copilot shell inherits
# ``COPILOT_CLI`` but sets ``CLAUDECODE``.
COPILOT_GUARD = """
import os as _copilot_guard_os

if _copilot_guard_os.environ.get("COPILOT_CLI") == "1" and not _copilot_guard_os.environ.get(
    "CLAUDECODE"
):
    # Started by GitHub Copilot CLI, not Claude Code: do nothing.
    raise SystemExit(0)
"""
# Put into the Claude Code output of a kit hook. Cursor also runs the hooks in
# ``.claude/settings.json``, but with its own payload; a hook for Cursor has its own output.
CURSOR_GUARD = """
import os as _cursor_guard_os

if _cursor_guard_os.environ.get("CURSOR_VERSION") and not _cursor_guard_os.environ.get(
    "CLAUDECODE"
):
    # Started by Cursor, not Claude Code: do nothing.
    raise SystemExit(0)
"""


@dataclass
class Build:
    """Everything one build produced. Paths are relative to the generated folder."""

    files: dict[str, bytes] = field(default_factory=dict)
    # (hook id, agent) -> its record in the catalog
    records: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Script:
    path: str
    text: str
    origins: list[Origin]
    # False: an adapter for uv may use newer syntax than min_python.
    oldest_python: bool


def project_packages(project: Project) -> Packages:
    return Packages((project.package, project.kit), project.generated_by)


def _adapter_entry(
    project: Project, spec: HookSpec, agent: str
) -> tuple[Entry, ScriptMetadata | None]:
    source = adapter_path(project, spec, agent)
    if not source.is_file():
        raise BuildError(f"{spec.id}: missing entry source: {source}")
    agent_spec = spec.agents[agent]
    metadata = read_script_metadata(source.read_text(encoding="utf-8"))
    if (metadata is not None) != (agent_spec.runner == "uv-script"):
        raise BuildError(
            f"{agent}:{spec.id}: runner {agent_spec.runner} "
            + ("must not have" if metadata else "requires")
            + " a PEP 723 script block in the entry module"
        )
    entry = Entry(
        source,
        allowed=None if metadata else frozenset(agent_spec.project_imports),
        after_imports=COPILOT_GUARD if agent == "claude" else "",
    )
    return entry, metadata


def _kit_entry(
    project: Project, spec: HookSpec, name: str, warnings: list[str]
) -> tuple[Entry, tuple[dict[str, Any], ...], tuple[str, list[Origin]] | None]:
    """The entry, its registrations, and the plugin that calls it (Kilo only)."""
    agent = load_agent(name)
    hook = load_hook(project, spec)
    events = wanted_events(hook, agent, warnings)
    declared = spec.agents[name]
    registered = registrations(hook, declared, agent, events)
    guard = start_guard(hook, agent, [r["event"] for r in registered], project.min_python)
    entry = Entry(
        project.package.root / "__hook_entry__.py",
        text=entry_source(spec, hook, agent, project.min_python),
        # None: what the PEP 723 block in the text names.
        allowed=None if declared.dependencies else frozenset(declared.project_imports),
        # Other agents must not read the denial of an old Python either, so theirs are first.
        before_imports=(COPILOT_GUARD + CURSOR_GUARD if name == "claude" else "") + guard,
    )
    if name != "kilo":
        return entry, registered, None
    # Placing the plugin enables it, so its events are in the plugin and not in the catalog.
    return entry, (), render_bridge(project, hook, events)


def _run_ruff(command: str, *arguments: str) -> str:
    argv = [*RUFF, command, *RUFF_OPTIONS, *arguments]
    try:
        result = subprocess.run(argv, check=False, capture_output=True, text=True, encoding="utf-8")
    except OSError as exc:
        raise BuildError(f"cannot run ruff: {exc}") from exc
    if result.returncode != 0:
        raise BuildError(
            f"ruff {command} failed; is agent-hook-kit[build] installed?\n"
            + (result.stdout + result.stderr).strip()
        )
    return result.stdout


def _format(scripts: list[_Script], project: Project) -> dict[str, str]:
    """Format every script in one ruff process and check it for the oldest Python."""
    if not scripts:
        return {}
    version = "py" + "".join(map(str, project.min_python))
    with tempfile.TemporaryDirectory(prefix="agent-hook-kit-") as directory:
        paths = {script.path: Path(directory, script.path) for script in scripts}
        for script in scripts:
            paths[script.path].parent.mkdir(parents=True, exist_ok=True)
            paths[script.path].write_text(script.text, encoding="utf-8", newline="\n")
        options = ("--target-version", version, "--line-length", str(LINE_LENGTH))
        _run_ruff("format", *options, *map(str, paths.values()))
        plain = [str(paths[script.path]) for script in scripts if script.oldest_python]
        if plain:
            # E9: syntax newer than the target. F821: a name flattening left undefined.
            _run_ruff("check", "--select", "E9,F821", "--target-version", version, *plain)
        return {name: path.read_text(encoding="utf-8") for name, path in paths.items()}


def _catalog(specs: dict[str, HookSpec], build: Build, project: Project) -> str:
    hooks = [
        {
            "id": hook_id,
            "description": specs[hook_id].description,
            "distributable": specs[hook_id].distributable,
            "requiresTools": list(specs[hook_id].requires_tools),
            "agents": {agent: build.records[hook_id, agent] for agent in specs[hook_id].agents},
        }
        for hook_id in sorted(specs)
    ]
    catalog = {
        "schemaVersion": CATALOG_SCHEMA_VERSION,
        "generatedBy": project.generated_by,
        "hooks": hooks,
    }
    return json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"


class _Builder:
    def __init__(self, project: Project) -> None:
        self.project = project
        self.packages = project_packages(project)
        self.build = Build()
        self.scripts: list[_Script] = []
        self.segments: dict[str, list[dict[str, Any]]] = {}

    def _copy(self, source: Path, destination: str, kind: str, data: bytes) -> None:
        self.build.files[destination] = data
        relative = source.resolve().relative_to(self.project.package.root.resolve()).as_posix()
        origin = f"{self.project.package.source}/{relative}"
        segments = whole_file_segments(data, kind, origin)
        if segments is not None:
            self.segments[destination] = segments

    def add(self, spec: HookSpec, agent: str) -> None:
        """Render one hook for one agent, with its sidecar and seed files."""
        agent_spec = spec.agents[agent]
        dependencies = agent_spec.dependencies
        registered = agent_spec.registrations
        bridge = None
        if spec.module is not None:
            entry, registered, bridge = _kit_entry(self.project, spec, agent, self.build.warnings)
        else:
            entry, metadata = _adapter_entry(self.project, spec, agent)
            dependencies = metadata.dependencies if metadata else ()
        text, origins = render(entry, self.packages)
        check_contract(text, self.packages)
        outputs = [f"{agent}/{spec.id}.py"]
        oldest = spec.module is not None or agent_spec.runner == "python"
        self.scripts.append(_Script(outputs[0], text, origins, oldest))
        if bridge is not None:
            outputs.append(f"{agent}/{spec.id}.ts")
            self.build.files[outputs[1]] = bridge[0].encode("utf-8")
            self.segments[outputs[1]] = line_segments(bridge[1])
        elif agent == "kilo":
            sidecar = adapter_path(self.project, spec, agent).with_suffix(".ts")
            if not sidecar.is_file():
                raise BuildError(f"{spec.id}: kilo needs a .ts plugin: {sidecar}")
            outputs.append(f"{agent}/{spec.id}.ts")
            data = sidecar.read_text(encoding="utf-8").encode("utf-8")
            self._copy(sidecar, outputs[1], "copy", data)
        seeds = []
        for seed in agent_spec.seed_files:
            source = spec.directory / seed.source
            destination = f"{agent}/seed/{spec.id}/{seed.path}"
            self._copy(source, destination, "seed", source.read_bytes())
            seeds.append({"path": destination, "installPath": seed.path})
        self.build.records[spec.id, agent] = {
            "runner": agent_spec.runner,
            "main": PurePosixPath(outputs[-1]).name,
            "files": [{"path": out, "installPath": PurePosixPath(out).name} for out in outputs],
            "seedFiles": seeds,
            "dependencies": list(dependencies),
            "registrations": list(registered),
        }

    def finish_scripts(self) -> None:
        formatted = _format(self.scripts, self.project)
        for script in self.scripts:
            text = formatted[script.path]
            check_contract(text, self.packages)
            self.build.files[script.path] = text.encode("utf-8")
            self.segments[script.path] = line_segments(
                map_formatted(script.text, script.origins, text, self.packages.builder)
            )


def build(project: Project) -> Build:
    """Render every hook of the project, the catalog and the sourcemap."""
    specs = load_hook_specs(project)
    if not specs:
        raise BuildError(f"no hook.yaml in {project.package.root / project.hooks}/<hook id>/")
    builder = _Builder(project)
    for spec in specs.values():
        for agent in spec.agents:
            builder.add(spec, agent)
    builder.finish_scripts()
    result = builder.build
    result.files[CATALOG] = _catalog(specs, result, project).encode("utf-8")
    result.files[SOURCEMAP] = render_sourcemap(project, builder.segments).encode("utf-8")
    return result


def build_one(project: Project, hook_id: str, agent: str) -> Build:
    """Render one hook for one agent, without catalog and sourcemap."""
    specs = load_hook_specs(project)
    if hook_id not in specs:
        raise BuildError(f"no hook {hook_id!r}; known: {', '.join(specs) or 'none'}")
    if agent not in specs[hook_id].agents:
        raise BuildError(f"{hook_id} has no {agent} in hook.yaml")
    builder = _Builder(project)
    builder.add(specs[hook_id], agent)
    builder.finish_scripts()
    return builder.build


def _stale_files(project: Project, files: dict[str, bytes]) -> list[str]:
    root = project.generated_root
    return sorted(
        relative
        for path in root.rglob("*")
        if path.is_file()
        and path.name != "README.md"
        and "__pycache__" not in path.parts
        and (relative := path.relative_to(root).as_posix()) not in files
    )


def write(project: Project, files: dict[str, bytes]) -> None:
    """Make the generated folder hold exactly ``files`` (and any README.md)."""
    stale = _stale_files(project, files)
    if stale and not (project.generated_root / CATALOG).is_file():
        raise BuildError(
            f"{project.generated_root} holds files no build wrote ({stale[0]}); "
            "move them, or set another folder as generated"
        )
    for relative in stale:
        (project.generated_root / relative).unlink()
    for relative, data in files.items():
        path = project.generated_root / relative
        if path.is_file() and path.read_bytes() == data:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def check(project: Project, files: dict[str, bytes]) -> list[str]:
    """How the generated folder differs from ``files``; empty when it is up to date."""
    problems = [f"stale: {name}" for name in _stale_files(project, files)]
    for relative, data in sorted(files.items()):
        path = project.generated_root / relative
        if not path.is_file():
            problems.append(f"missing: {relative}")
        # Text files may be checked out with CRLF on Windows.
        elif path.read_bytes().replace(b"\r\n", b"\n") != data.replace(b"\r\n", b"\n"):
            problems.append(f"differs: {relative}")
    return problems
