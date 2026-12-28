"""Reading a tool call: one table per agent says which argument holds what."""

from __future__ import annotations

import dataclasses
import os
import typing

from .events import PathOperation, ToolKind, TouchedPath
from .patch import _ahk_patch_paths
from .shell import _ahk_shell_paths


@dataclasses.dataclass(frozen=True)
class _ahk_ToolTable:
    # tool -> (what it does, keys that may hold its path)
    files: typing.Mapping[str, tuple[PathOperation, tuple[str, ...]]]
    shells: tuple[str, ...]
    # Tools of ``shells`` that are known to run PowerShell.
    powershells: tuple[str, ...] = ()
    # Tools of ``files`` whose path is optional and defaults to the working directory.
    searches: tuple[str, ...] = ()
    # Tools whose argument is an ``apply_patch`` body -> its key. None: the key is not
    # documented, so every text argument is searched.
    patches: typing.Mapping[str, str | None] = dataclasses.field(default_factory=dict)
    command_key: str = "command"
    shell_cwd_key: str | None = None

    def names(self) -> dict[ToolKind, tuple[str, ...]]:
        """``Agent.tool_names``."""
        read = tuple(name for name, (what, _) in self.files.items() if what == "read")
        write = tuple(name for name, (what, _) in self.files.items() if what != "read")
        return {"read": read, "write": (*write, *self.patches), "shell": self.shells}


def _ahk_first_text(values: typing.Mapping[str, typing.Any], keys: tuple[str, ...]) -> str | None:
    found = (values.get(key) for key in keys)
    return next((value for value in found if isinstance(value, str) and value), None)


def _ahk_tool_fields(
    table: _ahk_ToolTable, name: object, tool_input: object, tool_use_id: object, cwd: str
) -> tuple[dict[str, typing.Any], tuple[str, ...]]:
    """Constructor arguments for the fields of ``ToolEvent``, and what is missing."""
    problems: list[str] = []
    if not isinstance(name, str) or not name:
        problems.append("the payload has no tool name")
        name = ""
    if not isinstance(tool_input, dict):
        problems.append("the tool's arguments are not an object")
        tool_input = {}
    kind: ToolKind = "other"
    paths: tuple[TouchedPath, ...] = ()
    command: str | None = None
    command_cwd: str | None = None
    if name in table.files:
        operation, keys = table.files[name]
        kind = "read" if operation == "read" else "write"
        path = _ahk_first_text(tool_input, keys)
        if path is None and name in table.searches:
            path = cwd
        if path is None:
            problems.append(f"{name} has no {' or '.join(keys)}")
        else:
            absolute = os.path.normpath(os.path.join(cwd, path))
            paths = (TouchedPath(absolute, operation, certain=True),)
    elif name in table.patches:
        kind = "write"
        key = table.patches[name]
        texts = tool_input.values() if key is None else [tool_input.get(key)]
        patch = "\n".join(text for text in texts if isinstance(text, str))
        paths = _ahk_patch_paths(patch, cwd)
        if not paths:
            problems.append("no file path found in the patch")
    elif name in table.shells:
        kind = "shell"
        value = tool_input.get(table.command_key)
        if isinstance(value, str):
            command = value
            folder = tool_input.get(table.shell_cwd_key) if table.shell_cwd_key else None
            command_cwd = os.path.join(cwd, folder) if isinstance(folder, str) else cwd
            paths = _ahk_shell_paths(command, command_cwd, powershell=name in table.powershells)
        else:
            problems.append(f"{name} has no {table.command_key}")
    fields = {
        "tool_name": name,
        "kind": kind,
        "tool_input": tool_input,
        "tool_use_id": tool_use_id if isinstance(tool_use_id, str) else None,
        "paths": paths,
        "command": command,
        "command_cwd": command_cwd,
    }
    return fields, tuple(problems)
