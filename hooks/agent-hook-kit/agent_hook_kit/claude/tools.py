"""Typed arguments and results of Claude Code's tools. Each function is None for other tools."""

from __future__ import annotations

import dataclasses
import typing

from ..events import AfterTool, BeforeTool, ToolEvent
from ..payload import _ahk_text
from .responses import ClaudeAllowWithInput, ClaudeReplaceResult


def _ahk_claude_arguments(event: ToolEvent, tool: str) -> typing.Mapping[str, typing.Any] | None:
    return event.tool_input if event.agent == "claude" and event.tool_name == tool else None


def _ahk_int(values: typing.Mapping[str, typing.Any], key: str) -> int | None:
    value = values.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclasses.dataclass(frozen=True)
class ClaudeRead:
    path: str
    # The first line, from 1, and the number of lines. None: not given.
    offset: int | None
    limit: int | None


def claude_read(event: ToolEvent) -> ClaudeRead | None:
    values = _ahk_claude_arguments(event, "Read")
    path = _ahk_text(values, "file_path") if values is not None else None
    if values is None or not path:
        return None
    return ClaudeRead(path, _ahk_int(values, "offset"), _ahk_int(values, "limit"))


@dataclasses.dataclass(frozen=True)
class ClaudeReadResult:
    """The text a ``Read`` returned. There is none for images, PDFs and notebooks."""

    path: str
    content: str
    start_line: int
    num_lines: int
    total_lines: int

    def replaced(self, content: str) -> ClaudeReplaceResult:
        file = {
            "filePath": self.path,
            "content": content,
            "startLine": self.start_line,
            "numLines": self.num_lines,
            "totalLines": self.total_lines,
        }
        return ClaudeReplaceResult({"type": "text", "file": file})


def claude_read_result(event: AfterTool) -> ClaudeReadResult | None:
    values = _ahk_claude_arguments(event, "Read")
    result = event.result
    if values is None or not isinstance(result, dict) or result.get("type") != "text":
        return None
    file = result.get("file")
    content = _ahk_text(file, "content") if isinstance(file, dict) else None
    if not isinstance(file, dict) or content is None:
        return None
    start, count = _ahk_int(file, "startLine"), _ahk_int(file, "numLines")
    lines = len(content.splitlines()) if count is None else count
    total = _ahk_int(file, "totalLines")
    return ClaudeReadResult(
        path=_ahk_text(file, "filePath") or _ahk_text(values, "file_path") or "",
        content=content,
        start_line=1 if start is None else start,
        num_lines=lines,
        total_lines=lines if total is None else total,
    )


@dataclasses.dataclass(frozen=True)
class ClaudeWebFetchResult:
    url: str
    prompt: str
    text: str
    code: int | None
    code_text: str
    num_bytes: int | None
    _ahk_raw: typing.Mapping[str, typing.Any] = dataclasses.field(repr=False)

    def replaced(self, text: str) -> ClaudeReplaceResult:
        return ClaudeReplaceResult({**self._ahk_raw, "result": text})


def claude_web_fetch_result(event: AfterTool) -> ClaudeWebFetchResult | None:
    values = _ahk_claude_arguments(event, "WebFetch")
    result = event.result
    text = _ahk_text(result, "result") if isinstance(result, dict) else None
    if values is None or not isinstance(result, dict) or text is None:
        return None
    return ClaudeWebFetchResult(
        url=_ahk_text(result, "url") or _ahk_text(values, "url") or "",
        prompt=_ahk_text(values, "prompt") or "",
        text=text,
        code=_ahk_int(result, "code"),
        code_text=_ahk_text(result, "codeText") or "",
        num_bytes=_ahk_int(result, "bytes"),
        _ahk_raw=result,
    )


def claude_skill(event: ToolEvent) -> str | None:
    """The skill the ``Skill`` tool runs, as given: ``name`` or ``plugin:name``."""
    values = _ahk_claude_arguments(event, "Skill")
    return (_ahk_text(values, "skill") or "").strip() or None if values is not None else None


def claude_allow_with_command(event: BeforeTool, command: str) -> ClaudeAllowWithInput:
    """Run another command line in place of this one. See ``ClaudeAllowWithInput``."""
    if event.agent != "claude" or event.kind != "shell":
        raise ValueError("only a shell command of Claude Code can be replaced")
    return ClaudeAllowWithInput({**event.tool_input, "command": command})
