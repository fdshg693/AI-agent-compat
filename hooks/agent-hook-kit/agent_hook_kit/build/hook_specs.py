"""Load ``scenarios/<id>/hook.yaml`` and check it against the entries."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from agent_hook_kit.build.inliner import InlineError, ScriptMetadata, read_script_metadata

SCENARIOS_DIR = "hooks/scenarios"
AGENTS = ("claude", "codex", "cursor", "antigravity", "copilot", "kilo")
RUNNERS = ("python", "uv-script", "uv-project")
HOOK_KEYS = frozenset({"id", "description", "distributable", "requires_tools", "agents"})
AGENT_KEYS = frozenset({"runner", "registrations", "seed_files", "project_imports"})
SEED_KEYS = frozenset({"source", "path"})
# Tool-specific registration values. Command strings never go here: the
# installer builds them from where it placed the file.
REGISTRATION_KEYS = {
    "claude": frozenset({"event", "matcher", "timeout", "statusMessage", "async"}),
    "codex": frozenset(
        {"event", "matcher", "timeout", "statusMessage", "additionalContextLimit", "async"}
    ),
    "cursor": frozenset({"event", "matcher", "timeout"}),
    "antigravity": frozenset({"event", "matcher", "timeout"}),
    "copilot": frozenset({"event", "matcher", "timeout"}),
    "kilo": frozenset(),
}
COMMAND_KEYS = frozenset({"command", "commandWindows", "args", "type", "hooks"})


@dataclass(frozen=True)
class Entry:
    name: str
    source: str
    output: str
    copies: tuple[tuple[str, str], ...] = ()

    @property
    def key(self) -> tuple[str, str]:
        """``(agent, hook id)`` parsed from ``name`` (``"<agent>:<hook id>"``)."""
        agent, _, hook_id = self.name.partition(":")
        return agent, hook_id


@dataclass(frozen=True)
class SeedFile:
    source: str
    path: str


@dataclass(frozen=True)
class AgentSpec:
    runner: str
    registrations: tuple[dict[str, Any], ...]
    seed_files: tuple[SeedFile, ...]
    project_imports: tuple[str, ...]


@dataclass(frozen=True)
class HookSpec:
    id: str
    description: str
    distributable: bool
    requires_tools: tuple[str, ...]
    agents: dict[str, AgentSpec]
    directory: Path


def _require(condition: bool, where: Path, message: str) -> None:
    if not condition:
        raise InlineError(f"{where}: {message}")


def _check_keys(data: dict[str, Any], allowed: frozenset[str], where: Path, what: str) -> None:
    unknown = sorted(set(data) - allowed)
    _require(not unknown, where, f"unknown {what} key(s): {', '.join(map(str, unknown))}")


def _relative_posix(value: Any, where: Path, what: str) -> str:
    _require(isinstance(value, str) and bool(value), where, f"{what} must be a non-empty string")
    path = PurePosixPath(value)
    _require(
        "\\" not in value
        and not path.is_absolute()
        and ".." not in path.parts
        and ":" not in value,
        where,
        f"{what} must be a relative POSIX path without '..': {value!r}",
    )
    return path.as_posix()


def _string_list(value: Any, where: Path, what: str) -> tuple[str, ...]:
    if value is None:
        return ()
    _require(
        isinstance(value, list) and all(isinstance(v, str) and v for v in value),
        where,
        f"{what} must be a list of strings",
    )
    return tuple(value)


def _parse_registration(agent: str, raw: Any, where: Path) -> dict[str, Any]:
    _require(isinstance(raw, dict), where, f"agents.{agent}.registrations[] must be a mapping")
    command_keys = sorted(set(raw) & COMMAND_KEYS)
    _require(
        not command_keys,
        where,
        f"agents.{agent}.registrations[] must not contain {', '.join(command_keys)}; "
        "the installer builds the command",
    )
    _check_keys(raw, REGISTRATION_KEYS[agent], where, f"agents.{agent}.registrations[]")
    _require(
        isinstance(raw.get("event"), str) and bool(raw["event"]),
        where,
        f"agents.{agent}.registrations[].event is required",
    )
    if "matcher" in raw:
        _require(
            isinstance(raw["matcher"], str) and bool(raw["matcher"]),
            where,
            f"agents.{agent}.registrations[].matcher must be a non-empty string",
        )
    return dict(raw)


def _parse_agent(agent: str, raw: Any, distributable: bool, where: Path) -> AgentSpec:
    raw = {} if raw is None else raw
    _require(isinstance(raw, dict), where, f"agents.{agent} must be a mapping")
    _check_keys(raw, AGENT_KEYS, where, f"agents.{agent}")
    runner = raw.get("runner", "python")
    _require(runner in RUNNERS, where, f"agents.{agent}.runner must be one of {', '.join(RUNNERS)}")
    _require(
        runner != "uv-project" or not distributable,
        where,
        "runner uv-project needs this repository's uv project; set distributable: false",
    )
    project_imports = _string_list(raw.get("project_imports"), where, "project_imports")
    _require(
        not project_imports or runner == "uv-project",
        where,
        f"agents.{agent}.project_imports is only valid with runner uv-project",
    )
    registrations_raw = raw.get("registrations") or []
    _require(
        isinstance(registrations_raw, list), where, f"agents.{agent}.registrations must be a list"
    )
    if agent == "kilo":
        _require(not registrations_raw, where, "kilo has no registrations (placement enables it)")
    else:
        _require(bool(registrations_raw), where, f"agents.{agent}.registrations is required")
    seeds_raw = raw.get("seed_files") or []
    _require(isinstance(seeds_raw, list), where, f"agents.{agent}.seed_files must be a list")
    seeds: list[SeedFile] = []
    for seed in seeds_raw:
        _require(isinstance(seed, dict), where, f"agents.{agent}.seed_files[] must be a mapping")
        _check_keys(seed, SEED_KEYS, where, f"agents.{agent}.seed_files[]")
        seeds.append(
            SeedFile(
                source=_relative_posix(seed.get("source"), where, "seed_files[].source"),
                path=_relative_posix(seed.get("path"), where, "seed_files[].path"),
            )
        )
    _require(len({s.path for s in seeds}) == len(seeds), where, "duplicate seed_files[].path")
    return AgentSpec(
        runner=runner,
        registrations=tuple(_parse_registration(agent, r, where) for r in registrations_raw),
        seed_files=tuple(seeds),
        project_imports=project_imports,
    )


def load_hook_spec(path: Path) -> HookSpec:
    """Parse and validate one ``scenarios/<id>/hook.yaml``."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise InlineError(f"{path}: invalid YAML: {exc}") from exc
    _require(isinstance(data, dict), path, "hook.yaml must be a mapping")
    _check_keys(data, HOOK_KEYS, path, "hook.yaml")
    hook_id = data.get("id")
    _require(
        hook_id == path.parent.name, path, f"id must equal the directory name {path.parent.name!r}"
    )
    description = data.get("description")
    _require(
        isinstance(description, str)
        and bool(description.strip())
        and "\n" not in description.strip(),
        path,
        "description must be a one-line string",
    )
    distributable = data.get("distributable", True)
    _require(isinstance(distributable, bool), path, "distributable must be a boolean")
    agents_raw = data.get("agents")
    _require(
        isinstance(agents_raw, dict) and bool(agents_raw),
        path,
        "agents must be a non-empty mapping",
    )
    unknown = sorted(set(agents_raw) - set(AGENTS))
    _require(not unknown, path, f"unknown agent(s): {', '.join(map(str, unknown))}")
    agents = {
        agent: _parse_agent(agent, agents_raw[agent], distributable, path)
        for agent in AGENTS
        if agent in agents_raw
    }
    return HookSpec(
        id=hook_id,
        description=description.strip(),
        distributable=distributable,
        requires_tools=_string_list(data.get("requires_tools"), path, "requires_tools"),
        agents=agents,
        directory=path.parent,
    )


def load_hook_specs(package_root: Path) -> dict[str, HookSpec]:
    scenarios = package_root / SCENARIOS_DIR
    paths = sorted(scenarios.glob("*/hook.yaml")) if scenarios.is_dir() else []
    return {spec.id: spec for spec in map(load_hook_spec, paths)}


def _repo_tool_keys(package_root: Path) -> set[str] | None:
    # The umbrella repository keeps it in registry/; search upward so the
    # package's depth inside the repository does not matter.
    path = next(
        (
            candidate
            for parent in package_root.parents
            if (candidate := parent / "registry" / "repo-tools.yaml").is_file()
        ),
        None,
    )
    if path is None:
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return set((data.get("tools") or {}).keys())


def _agents_by_hook(entries: tuple[Entry, ...]) -> dict[str, set[str]]:
    """Group the agents named in ENTRIES by hook id."""
    by_hook: dict[str, set[str]] = {}
    for entry in entries:
        agent, hook_id = entry.key
        if agent not in AGENTS or not hook_id:
            raise InlineError(f"ENTRIES name must be '<agent>:<hook id>': {entry.name}")
        by_hook.setdefault(hook_id, set()).add(agent)
    return by_hook


def _check_seed_sources(hook_id: str, spec: HookSpec) -> None:
    """Require every seed file source to exist in the scenario directory."""
    for agent_spec in spec.agents.values():
        for seed in agent_spec.seed_files:
            if not (spec.directory / seed.source).is_file():
                raise InlineError(f"{hook_id}: missing seed source {seed.source}")


def _check_requires_tools(specs: dict[str, HookSpec], package_root: Path) -> None:
    """Require every requires_tools name to be a key in repo-tools.yaml, if present."""
    tool_keys = _repo_tool_keys(package_root)
    if tool_keys is None:
        return
    for spec in specs.values():
        unknown = sorted(set(spec.requires_tools) - tool_keys)
        if unknown:
            raise InlineError(
                f"{spec.id}: requires_tools not in repo-tools.yaml: {', '.join(unknown)}"
            )


def _read_entry_metadata(
    specs: dict[str, HookSpec], entries: tuple[Entry, ...], package_root: Path
) -> dict[tuple[str, str], ScriptMetadata | None]:
    """Read each entry's PEP 723 metadata and check it against the entry's runner."""
    metadata: dict[tuple[str, str], ScriptMetadata | None] = {}
    for entry in entries:
        agent, hook_id = entry.key
        runner = specs[hook_id].agents[agent].runner
        source = package_root / entry.source
        if not source.is_file():
            raise InlineError(f"missing entry source: {source}")
        meta = read_script_metadata(source.read_text(encoding="utf-8"))
        if (meta is not None) != (runner == "uv-script"):
            raise InlineError(
                f"{entry.name}: runner {runner} "
                + ("must not have" if meta else "requires")
                + " a PEP 723 script block in the entry module"
            )
        metadata[entry.key] = meta
    return metadata


def validate_specs(
    specs: dict[str, HookSpec], entries: tuple[Entry, ...], package_root: Path
) -> dict[tuple[str, str], ScriptMetadata | None]:
    """Cross-check hook.yaml against ENTRIES; return each entry's PEP 723 metadata."""
    by_hook = _agents_by_hook(entries)
    missing_yaml = sorted(set(by_hook) - set(specs))
    if missing_yaml:
        raise InlineError(
            f"ENTRIES has no {SCENARIOS_DIR}/<id>/hook.yaml for: {', '.join(missing_yaml)}"
        )
    missing_entries = sorted(set(specs) - set(by_hook))
    if missing_entries:
        raise InlineError(f"hook.yaml without ENTRIES: {', '.join(missing_entries)}")
    for hook_id, spec in specs.items():
        if set(spec.agents) != by_hook[hook_id]:
            raise InlineError(
                f"{hook_id}: hook.yaml agents {sorted(spec.agents)} != "
                f"ENTRIES agents {sorted(by_hook[hook_id])}"
            )
        _check_seed_sources(hook_id, spec)
    _check_requires_tools(specs, package_root)
    return _read_entry_metadata(specs, entries, package_root)
