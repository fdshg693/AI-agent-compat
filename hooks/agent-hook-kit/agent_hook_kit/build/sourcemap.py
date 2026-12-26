"""Map the lines of generated files back to the sources they came from.

``generated/sourcemap.json`` records, for every generated file, which source
file and lines each line range came from, plus the commands that rebuild and
check generated/ (``skill-tools hooks upstream`` reads it).
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from agent_hook_kit.build.inliner import BUILT, FORMATTED, Origin

SOURCEMAP_SCHEMA_VERSION = 1
# Paths and commands in sourcemap.json are relative to the source root: the
# repository whose registry/repo-hooks.yaml points at the catalog.
SOURCE_ROOT_PREFIX = "agent-compat/hooks/agent-tooling/agent_tooling"
JUSTFILE = "agent-compat/hooks/agent-tooling/justfile"
BUILD_COMMAND = f"just --justfile {JUSTFILE} generate"
CHECK_COMMAND = f"just --justfile {JUSTFILE} generate-check"


def map_formatted(unformatted: str, origins: list[Origin], formatted: str) -> list[Origin]:
    """Carry ``origins`` of the builder's lines over to the formatted file.

    The formatter only adds or drops blank lines in practice. Blank lines are
    paired up in order; added ones are the builder's, and any line it rewrote
    is marked :data:`FORMATTED` (no source line).
    """
    before = unformatted.splitlines()
    after = formatted.splitlines()
    mapped = [FORMATTED] * len(after)
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            mapped[j1:j2] = origins[i1:i2]
            continue
        old_blank = [i for i in range(i1, i2) if not before[i].strip()]
        new_blank = [j for j in range(j1, j2) if not after[j].strip()]
        for j in new_blank:
            mapped[j] = BUILT
        for j, i in zip(new_blank, old_blank):
            mapped[j] = origins[i]
    return mapped


def _source_path(package_rel: str) -> str:
    return f"{SOURCE_ROOT_PREFIX}/{package_rel}"


def line_segments(origins: list[Origin]) -> list[dict[str, Any]]:
    """Merge per-line origins into ``start``..``end`` ranges (1-based, inclusive).

    A range copies ``sourceStart``..``sourceEnd`` of ``source`` line for line;
    ranges without them were written by the builder or rewritten by the
    formatter. Lines the builder dropped from a source (imports, the module
    docstring, ``__main__`` guards) show up as gaps between source ranges.
    """
    segments: list[dict[str, Any]] = []
    for number, origin in enumerate(origins, 1):
        source = _source_path(origin.source)
        last = segments[-1] if segments else None
        if (
            last is not None
            and last["kind"] == origin.kind
            and last["source"] == source
            and (
                last.get("sourceEnd") == origin.line - 1
                if origin.line is not None
                else "sourceEnd" not in last
            )
        ):
            last["end"] = number
            if origin.line is not None:
                last["sourceEnd"] = origin.line
            continue
        segment = {"start": number, "end": number, "kind": origin.kind, "source": source}
        if origin.line is not None:
            segment["sourceStart"] = segment["sourceEnd"] = origin.line
        segments.append(segment)
    return segments


def whole_file_segments(data: bytes, kind: str, package_rel: str) -> list[dict[str, Any]] | None:
    """One range for a file copied as is; None for a file that is not UTF-8 text."""
    try:
        count = len(data.decode("utf-8").splitlines())
    except UnicodeDecodeError:
        return None
    return line_segments([Origin(kind, package_rel, n) for n in range(1, count + 1)])


def render_sourcemap(files: dict[str, list[dict[str, Any]]]) -> str:
    """Render generated/sourcemap.json. ``files`` keys are relative to its directory."""
    sourcemap = {
        "schemaVersion": SOURCEMAP_SCHEMA_VERSION,
        "generatedBy": "agent-compat/hooks/agent-tooling/agent_tooling/hooks/build/build.py",
        "build": BUILD_COMMAND,
        "check": CHECK_COMMAND,
        "files": [{"path": path, "segments": files[path]} for path in sorted(files)],
    }
    return json.dumps(sourcemap, ensure_ascii=False, indent=2) + "\n"
