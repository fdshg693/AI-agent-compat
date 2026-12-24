#!/usr/bin/env python3
"""Build one self-contained hook file per agent and scenario into generated/.

``entries.py`` lists the outputs, ``inliner.py`` renders each file, and
``hook_specs.py`` loads ``hook.yaml`` and checks it against ``ENTRIES``, and
``sourcemap.py`` maps generated lines back to their sources. This module writes
the results: the inlined scripts, their sidecars, seed files under
``generated/<agent>/seed/<hook id>/``, ``generated/catalog.json``, and
``generated/sourcemap.json``.
generated/ is generated; edit core/, scenarios/, and adapters/ instead.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

from agent_tooling.hooks.build.entries import ENTRIES, Entry
from agent_tooling.hooks.build.hook_specs import (
    AgentSpec,
    HookSpec,
    load_hook_specs,
    validate_specs,
)
from agent_tooling.hooks.build.inliner import (
    InlineError,
    Origin,
    ScriptMetadata,
    assert_complete_contract,
    render_complete,
    render_mapped,
)
from agent_tooling.hooks.build.sourcemap import (
    line_segments,
    map_formatted,
    render_sourcemap,
    whole_file_segments,
)

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
HOOKS_ROOT = PACKAGE_ROOT / "hooks"
GENERATED_DIR = "hooks/generated"
CATALOG_OUTPUT = f"{GENERATED_DIR}/catalog.json"
CATALOG_SCHEMA_VERSION = 1
SOURCEMAP_OUTPUT = f"{GENERATED_DIR}/sourcemap.json"


def _allowed_imports(spec: AgentSpec, meta: ScriptMetadata | None) -> frozenset[str]:
    if meta is not None:
        return meta.import_names
    return frozenset(spec.project_imports)


def _generated_rel(output: str) -> str:
    return PurePosixPath(output).relative_to(GENERATED_DIR).as_posix()


def seed_outputs(specs: dict[str, HookSpec]) -> list[tuple[Path, str]]:
    """``(source file, package-relative destination)`` for every seed file."""
    return [
        (spec.directory / seed.source, f"{GENERATED_DIR}/{agent}/seed/{spec.id}/{seed.path}")
        for spec in specs.values()
        for agent, agent_spec in spec.agents.items()
        for seed in agent_spec.seed_files
    ]


def render_catalog(
    specs: dict[str, HookSpec],
    entries: tuple[Entry, ...],
    metadata: dict[tuple[str, str], ScriptMetadata | None],
) -> str:
    """Render generated/catalog.json. Paths are relative to the catalog's directory."""
    by_key = {entry.key: entry for entry in entries}
    hooks = []
    for hook_id in sorted(specs):
        spec = specs[hook_id]
        agents = {}
        for agent, agent_spec in spec.agents.items():
            entry = by_key[(agent, hook_id)]
            outputs = [entry.output, *(dest for _, dest in entry.copies)]
            files = [
                {"path": _generated_rel(out), "installPath": PurePosixPath(out).name}
                for out in outputs
            ]
            if agent == "kilo":
                main = next((f for f in files if f["installPath"].endswith(".ts")), None)
                if main is None:
                    raise InlineError(f"{entry.name}: kilo needs a .ts plugin in copies")
            else:
                main = files[0]
            meta = metadata[entry.key]
            agents[agent] = {
                "runner": agent_spec.runner,
                "main": main["installPath"],
                "files": files,
                "seedFiles": [
                    {
                        "path": f"{agent}/seed/{hook_id}/{seed.path}",
                        "installPath": seed.path,
                    }
                    for seed in agent_spec.seed_files
                ],
                "dependencies": list(meta.dependencies) if meta else [],
                "registrations": list(agent_spec.registrations),
            }
        hooks.append(
            {
                "id": hook_id,
                "description": spec.description,
                "distributable": spec.distributable,
                "requiresTools": list(spec.requires_tools),
                "agents": agents,
            }
        )
    catalog = {
        "schemaVersion": CATALOG_SCHEMA_VERSION,
        "generatedBy": "agent-compat/hooks/agent-tooling/agent_tooling/hooks/build/build.py",
        "hooks": hooks,
    }
    return json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"


def format_with_ruff(*paths: Path) -> None:
    # One ruff process for every file: spawning `uv run ruff` per file dominated build time.
    if not paths:
        return
    targets = [str(path) for path in paths]
    for argv in (
        ["uv", "run", "--frozen", "ruff", "format", *targets],
        ["ruff", "format", *targets],
    ):
        try:
            result = subprocess.run(argv, check=False, capture_output=True)
        except OSError:
            continue
        if result.returncode == 0:
            return


def write_unformatted(text: str, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")


def write_complete(text: str, output: Path) -> None:
    write_unformatted(text, output)
    format_with_ruff(output)


def copy_sidecars(entry: Entry, package_root: Path, *, check: bool = False) -> list[Path]:
    written: list[Path] = []
    for src_rel, dest_rel in entry.copies:
        src = (package_root / src_rel).resolve()
        dest = (package_root / dest_rel).resolve()
        if not src.is_file():
            raise InlineError(f"missing sidecar: {src}")
        text = src.read_text(encoding="utf-8")
        dest_rel_posix = Path(dest_rel).as_posix()
        if check:
            if not dest.is_file():
                raise InlineError(f"missing complete file: {dest}")
            if dest.read_text(encoding="utf-8") != text:
                raise InlineError(f"complete drift: {dest_rel_posix}")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8", newline="\n")
        written.append(dest)
    return written


def _write_or_check_bytes(data: bytes, dest: Path, rel: str, *, check: bool) -> Path:
    if check:
        if not dest.is_file():
            raise InlineError(f"missing generated file: {rel}")
        if dest.read_bytes() != data:
            raise InlineError(f"complete drift: {rel}")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return dest


def _needs_copilot_guard(entry: Entry) -> bool:
    return entry.key[0] == "claude"


def build_entry(entry: Entry, hooks_root: Path | None = None) -> Path:
    root = hooks_root or PACKAGE_ROOT
    source = (root / entry.source).resolve()
    output = (root / entry.output).resolve()
    if not source.is_file():
        raise InlineError(f"missing entry source: {source}")
    text = render_complete(source, root, copilot_guard=_needs_copilot_guard(entry))
    write_complete(text, output)
    copy_sidecars(entry, root, check=False)
    return output


def _generated_manifest(entries: tuple[Entry, ...], seeds: list[tuple[Path, str]]) -> set[str]:
    """Package-relative paths that may exist under generated/ after a build."""
    manifest = {Path(entry.output).as_posix() for entry in entries}
    manifest.update(
        Path(destination).as_posix() for entry in entries for _, destination in entry.copies
    )
    manifest.update(dest for _, dest in seeds)
    manifest.add(CATALOG_OUTPUT)
    manifest.add(SOURCEMAP_OUTPUT)
    return manifest


def _remove_stale_generated(root: Path, manifest: set[str], *, check: bool) -> None:
    """Delete files under generated/ that are not in the manifest; with check, fail instead."""
    generated_root = root / GENERATED_DIR
    actual = (
        {
            path.relative_to(root).as_posix()
            for path in generated_root.rglob("*")
            if path.is_file() and path.name != "README.md" and "__pycache__" not in path.parts
        }
        if generated_root.is_dir()
        else set()
    )
    stale = sorted(actual - manifest)
    if stale:
        if check:
            raise InlineError(f"stale generated file: {stale[0]}")
        for relative in stale:
            (root / relative).unlink()


def _checktmp(output: Path) -> Path:
    return output.with_suffix(output.suffix + ".checktmp")


def _render_entry(
    entry: Entry, root: Path, allowed: frozenset[str], *, check: bool
) -> tuple[Path, str, list[Origin]]:
    """Render one entry and write it unformatted (to the .checktmp file with check)."""
    source = (root / entry.source).resolve()
    output = (root / entry.output).resolve()
    text, origins = render_mapped(source, root, allowed, copilot_guard=_needs_copilot_guard(entry))
    assert_complete_contract(text)
    if check and not output.is_file():
        raise InlineError(f"missing generated file: {output}")
    write_unformatted(text, _checktmp(output) if check else output)
    return output, text, origins


def _sidecar_segments(entry: Entry, root: Path) -> dict[str, list[dict]]:
    """Sourcemap records for the files copied verbatim with an entry."""
    records: dict[str, list[dict]] = {}
    for src_rel, dest_rel in entry.copies:
        segments = whole_file_segments((root / src_rel).read_bytes(), "copy", src_rel)
        if segments is not None:
            records[_generated_rel(dest_rel)] = segments
    return records


def _sync_seeds(
    seeds: list[tuple[Path, str]], root: Path, *, check: bool
) -> tuple[list[Path], dict[str, list[dict]]]:
    """Write or check every seed file; return the paths and their sourcemap records."""
    paths: list[Path] = []
    records: dict[str, list[dict]] = {}
    for source, dest in seeds:
        data = source.read_bytes()
        paths.append(_write_or_check_bytes(data, root / dest, dest, check=check))
        source_rel = source.resolve().relative_to(root.resolve()).as_posix()
        segments = whole_file_segments(data, "seed", source_rel)
        if segments is not None:
            records[_generated_rel(dest)] = segments
    return paths, records


def _format_outputs(outputs: list[Path], root: Path, *, check: bool) -> dict[Path, str]:
    """Format the rendered outputs and return their text; with check, compare instead."""
    formatted: dict[Path, str] = {}
    if check:
        tmps = [_checktmp(output) for output in outputs]
        try:
            format_with_ruff(*tmps)
            for output, tmp in zip(outputs, tmps, strict=True):
                text = tmp.read_text(encoding="utf-8")
                if text != output.read_text(encoding="utf-8"):
                    raise InlineError(f"complete drift: {output.relative_to(root).as_posix()}")
                formatted[output] = text
        finally:
            for tmp in tmps:
                tmp.unlink(missing_ok=True)
    else:
        format_with_ruff(*outputs)
        for output in outputs:
            text = output.read_text(encoding="utf-8")
            assert_complete_contract(text)
            formatted[output] = text
    return formatted


def build_all(
    *,
    check: bool = False,
    hooks_root: Path | None = None,
    entries: tuple[Entry, ...] | None = None,
) -> list[Path]:
    root = hooks_root or PACKAGE_ROOT
    entries = ENTRIES if entries is None else entries
    specs = load_hook_specs(root)
    metadata = validate_specs(specs, entries, root)
    seeds = seed_outputs(specs)
    _remove_stale_generated(root, _generated_manifest(entries, seeds), check=check)
    written: list[Path] = []
    outputs: list[Path] = []
    rendered: dict[Path, tuple[str, list[Origin]]] = {}
    sourcemap: dict[str, list[dict]] = {}
    for entry in entries:
        agent, hook_id = entry.key
        allowed = _allowed_imports(specs[hook_id].agents[agent], metadata[entry.key])
        output, text, origins = _render_entry(entry, root, allowed, check=check)
        outputs.append(output)
        rendered[output] = (text, origins)
        written.append(output)
        written.extend(copy_sidecars(entry, root, check=check))
        sourcemap.update(_sidecar_segments(entry, root))
    seed_paths, seed_segments = _sync_seeds(seeds, root, check=check)
    written.extend(seed_paths)
    sourcemap.update(seed_segments)
    catalog = render_catalog(specs, entries, metadata).encode("utf-8")
    written.append(
        _write_or_check_bytes(catalog, root / CATALOG_OUTPUT, CATALOG_OUTPUT, check=check)
    )
    formatted = _format_outputs(outputs, root, check=check)
    for output in outputs:
        unformatted, origins = rendered[output]
        rel = _generated_rel(output.relative_to(root.resolve()).as_posix())
        sourcemap[rel] = line_segments(map_formatted(unformatted, origins, formatted[output]))
    data = render_sourcemap(sourcemap).encode("utf-8")
    written.append(
        _write_or_check_bytes(data, root / SOURCEMAP_OUTPUT, SOURCEMAP_OUTPUT, check=check)
    )
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if agent_tooling/hooks/generated/ does not match a fresh build",
    )
    args = parser.parse_args(argv)
    try:
        build_all(check=args.check)
    except InlineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
