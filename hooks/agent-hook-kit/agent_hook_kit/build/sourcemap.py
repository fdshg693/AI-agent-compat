"""Map the lines of generated files back to the sources they came from.

``sourcemap.json`` records, for every generated file, which source file and lines each line
range came from, plus the commands that rebuild and check the outputs. ``skill-tools hooks
upstream`` reads it, so a change of shape needs a new ``SOURCEMAP_SCHEMA_VERSION``.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass
from typing import Any

from .project import Project

SOURCEMAP_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Origin:
    """Where one generated line came from.

    ``source`` is a path from the source root. ``line`` is the source line it copies, or None
    when there is no line to go back to: the builder wrote it (markers, merged imports,
    guards, blank lines the formatter added), the formatter rewrote it, or its source is an
    installed kit outside the repository.
    """

    kind: str
    source: str
    line: int | None = None


def map_formatted(
    unformatted: str, origins: list[Origin], formatted: str, builder: str
) -> list[Origin]:
    """Carry ``origins`` of the builder's lines over to the formatted file.

    The formatter only adds or drops blank lines in practice. Blank lines are paired up in
    order; added ones are the builder's, and any line it rewrote is marked "formatted".
    """
    before = unformatted.splitlines()
    after = formatted.splitlines()
    mapped = [Origin("formatted", builder)] * len(after)
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            mapped[j1:j2] = origins[i1:i2]
            continue
        old_blank = [i for i in range(i1, i2) if not before[i].strip()]
        new_blank = [j for j in range(j1, j2) if not after[j].strip()]
        for j in new_blank:
            mapped[j] = Origin("build", builder)
        for j, i in zip(new_blank, old_blank):
            mapped[j] = origins[i]
    return mapped


def line_segments(origins: list[Origin]) -> list[dict[str, Any]]:
    """Merge per-line origins into ``start``..``end`` ranges (1-based, inclusive).

    A range copies ``sourceStart``..``sourceEnd`` of ``source`` line for line; ranges without
    them have no source line. Lines the builder dropped from a source (imports, the module
    docstring, ``__main__`` guards) show up as gaps between source ranges.
    """
    segments: list[dict[str, Any]] = []
    for number, origin in enumerate(origins, 1):
        last = segments[-1] if segments else None
        if (
            last is not None
            and last["kind"] == origin.kind
            and last["source"] == origin.source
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
        segment: dict[str, Any] = {
            "start": number,
            "end": number,
            "kind": origin.kind,
            "source": origin.source,
        }
        if origin.line is not None:
            segment["sourceStart"] = segment["sourceEnd"] = origin.line
        segments.append(segment)
    return segments


def whole_file_segments(data: bytes, kind: str, source: str) -> list[dict[str, Any]] | None:
    """One range for a file copied as is; None for a file that is not UTF-8 text."""
    try:
        count = len(data.decode("utf-8").splitlines())
    except UnicodeDecodeError:
        return None
    return line_segments([Origin(kind, source, n) for n in range(1, count + 1)])


def render_sourcemap(project: Project, files: dict[str, list[dict[str, Any]]]) -> str:
    """Render sourcemap.json. ``files`` keys are relative to its directory."""
    sourcemap = {
        "schemaVersion": SOURCEMAP_SCHEMA_VERSION,
        "generatedBy": project.generated_by,
        "build": project.build_command,
        "check": project.check_command,
        "files": [{"path": path, "segments": files[path]} for path in sorted(files)],
    }
    return json.dumps(sourcemap, ensure_ascii=False, indent=2) + "\n"
