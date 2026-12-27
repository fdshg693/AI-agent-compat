"""Load each ``<hook id>/hook.yaml`` and find the files that go with it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from .errors import BuildError
from .project import Project

AGENTS = ("claude", "codex", "cursor", "antigravity", "copilot", "kilo")
RUNNERS = ("python", "uv-script", "uv-project")
HOOK_ID = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*")
HOOK_KEYS = frozenset({"id", "description", "distributable", "requires_tools", "module", "agents"})
AGENT_KEYS = frozenset(
    {
        "runner",
        "registrations",
        "registration_defaults",
        "registration_overrides",
        "seed_files",
        "project_imports",
        "dependencies",
    }
)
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
class SeedFile:
    source: str
    path: str


@dataclass(frozen=True)
class AgentSpec:
    runner: str
    # Used instead of what the handlers say. Never together with the two below.
    registrations: tuple[dict[str, Any], ...]
    # Added to every registration that follows from the handlers.
    registration_defaults: dict[str, Any]
    # Event -> values for its registration; they win over the defaults.
    registration_overrides: dict[str, dict[str, Any]]
    seed_files: tuple[SeedFile, ...]
    project_imports: tuple[str, ...]
    # Packages for uv-script.
    dependencies: tuple[str, ...]


@dataclass(frozen=True)
class HookSpec:
    id: str
    description: str
    distributable: bool
    requires_tools: tuple[str, ...]
    # The module that holds the ``Hook``.
    module: str
    agents: dict[str, AgentSpec]
    directory: Path


def _require(condition: bool, where: Path, message: str) -> None:
    if not condition:
        raise BuildError(f"{where}: {message}")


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


def _registration_values(
    agent: str, raw: Any, where: Path, what: str, without: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """Check one mapping of registration values. ``without``: keys that this place does not take."""
    what = f"agents.{agent}.{what}"
    _require(isinstance(raw, dict), where, f"{what} must be a mapping")
    command_keys = sorted(set(raw) & COMMAND_KEYS)
    _require(
        not command_keys,
        where,
        f"{what} must not contain {', '.join(command_keys)}; the installer builds the command",
    )
    _check_keys(raw, REGISTRATION_KEYS[agent] - without, where, what)
    if "matcher" in raw:
        _require(
            isinstance(raw["matcher"], str) and bool(raw["matcher"]),
            where,
            f"{what}.matcher must be a non-empty string",
        )
    return dict(raw)


def _parse_registration(agent: str, raw: Any, where: Path) -> dict[str, Any]:
    values = _registration_values(agent, raw, where, "registrations[]")
    _require(
        isinstance(values.get("event"), str) and bool(values["event"]),
        where,
        f"agents.{agent}.registrations[].event is required",
    )
    return values


def _parse_registration_changes(
    agent: str, raw: dict[str, Any], where: Path
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """``registration_defaults`` and ``registration_overrides``."""
    defaults = _registration_values(
        agent,
        raw.get("registration_defaults") or {},
        where,
        "registration_defaults",
        # A matcher means something else on each event.
        without=frozenset({"event", "matcher"}),
    )
    overrides_raw = raw.get("registration_overrides") or {}
    _require(
        isinstance(overrides_raw, dict),
        where,
        f"agents.{agent}.registration_overrides must be a mapping of event names",
    )
    overrides = {
        event: _registration_values(
            agent, values, where, f"registration_overrides.{event}", without=frozenset({"event"})
        )
        for event, values in overrides_raw.items()
    }
    return defaults, overrides


def _parse_agent(agent: str, raw: Any, *, distributable: bool, where: Path) -> AgentSpec:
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
    dependencies = _string_list(raw.get("dependencies"), where, "dependencies")
    _require(
        bool(dependencies) == (runner == "uv-script"),
        where,
        f"agents.{agent}: runner uv-script and dependencies go together",
    )
    registrations_raw = raw.get("registrations") or []
    _require(
        isinstance(registrations_raw, list), where, f"agents.{agent}.registrations must be a list"
    )
    changes = [key for key in ("registration_defaults", "registration_overrides") if key in raw]
    if agent == "kilo":
        _require(
            not registrations_raw and not changes,
            where,
            "kilo has no registrations (placement enables it)",
        )
        _require(runner == "python", where, "kilo's plugin starts the hook with plain python")
    _require(
        not (registrations_raw and changes),
        where,
        f"agents.{agent}: {' and '.join(changes)} cannot be used with registrations; "
        "write the values there",
    )
    defaults, overrides = _parse_registration_changes(agent, raw, where)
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
        registration_defaults=defaults,
        registration_overrides=overrides,
        seed_files=tuple(seeds),
        project_imports=project_imports,
        dependencies=dependencies,
    )


def load_hook_spec(path: Path) -> HookSpec:
    """Parse and validate one ``hook.yaml``."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise BuildError(f"{path}: invalid YAML: {exc}") from exc
    _require(isinstance(data, dict), path, "hook.yaml must be a mapping")
    _check_keys(data, HOOK_KEYS, path, "hook.yaml")
    hook_id = data.get("id")
    _require(
        hook_id == path.parent.name, path, f"id must equal the directory name {path.parent.name!r}"
    )
    _require(
        HOOK_ID.fullmatch(path.parent.name) is not None, path, "id must be lowercase snake_case"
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
    module = data.get("module")
    _require(
        module is not None,
        path,
        "module is required: the module that defines hook = Hook(...). "
        "One entry file per agent is not supported since 0.2.0",
    )
    _require(
        isinstance(module, str) and all(part.isidentifier() for part in module.split(".")),
        path,
        "module must be a dotted module name such as my_hooks.hooks.my_hook.body",
    )
    agents_raw = data.get("agents")
    _require(
        isinstance(agents_raw, dict) and bool(agents_raw),
        path,
        "agents must be a non-empty mapping",
    )
    unknown = sorted(set(agents_raw) - set(AGENTS))
    _require(not unknown, path, f"unknown agent(s): {', '.join(map(str, unknown))}")
    agents = {
        agent: _parse_agent(agent, agents_raw[agent], distributable=distributable, where=path)
        for agent in AGENTS
        if agent in agents_raw
    }
    return HookSpec(
        id=hook_id,
        description=description.strip(),
        distributable=distributable,
        requires_tools=_string_list(data.get("requires_tools"), path, "requires_tools"),
        module=module,
        agents=agents,
        directory=path.parent,
    )


def load_hook_specs(project: Project) -> dict[str, HookSpec]:
    """Every hook of the project, by id."""
    root = project.package.root
    paths = sorted((root / project.hooks).glob("*/hook.yaml"))
    specs = {spec.id: spec for spec in map(load_hook_spec, paths)}
    _check_requires_tools(specs, root)
    for spec in specs.values():
        for agent_spec in spec.agents.values():
            for seed in agent_spec.seed_files:
                if not (spec.directory / seed.source).is_file():
                    raise BuildError(f"{spec.id}: missing seed source {seed.source}")
    return specs


def _repo_tool_keys(package_root: Path) -> set[str] | None:
    # The repository keeps it in registry/; search upward so the package's depth inside the
    # repository does not matter.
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


def _check_requires_tools(specs: dict[str, HookSpec], package_root: Path) -> None:
    """Require every requires_tools name to be a key in repo-tools.yaml, if present."""
    tool_keys = _repo_tool_keys(package_root)
    if tool_keys is None:
        return
    for spec in specs.values():
        unknown = sorted(set(spec.requires_tools) - tool_keys)
        if unknown:
            raise BuildError(
                f"{spec.id}: requires_tools not in repo-tools.yaml: {', '.join(unknown)}"
            )
