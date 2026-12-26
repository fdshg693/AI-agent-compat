"""Sample payloads per agent, in the shape the agent itself sends."""

from __future__ import annotations

import dataclasses
import typing

from ..agent import Agent


@dataclasses.dataclass(frozen=True)
class ToolCall:
    name: str
    input: dict[str, typing.Any]


class Samples(typing.Protocol):
    """How one agent writes each tool call. Raises ValueError for a tool it does not have."""

    def read(self, path: str) -> ToolCall: ...
    def write(self, path: str, content: str) -> ToolCall: ...
    def edit(self, path: str, old: str, new: str) -> ToolCall: ...
    def shell(self, command: str) -> ToolCall: ...
    def after(self, call: ToolCall, result: object, failed: bool) -> dict[str, typing.Any]: ...


class ClaudeSamples:
    def read(self, path: str) -> ToolCall:
        return ToolCall("Read", {"file_path": path})

    def write(self, path: str, content: str) -> ToolCall:
        return ToolCall("Write", {"file_path": path, "content": content})

    def edit(self, path: str, old: str, new: str) -> ToolCall:
        return ToolCall("Edit", {"file_path": path, "old_string": old, "new_string": new})

    def shell(self, command: str) -> ToolCall:
        return ToolCall("Bash", {"command": command})

    def after(self, call: ToolCall, result: object, failed: bool) -> dict[str, typing.Any]:
        if failed:
            return {
                "hook_event_name": "PostToolUseFailure",
                "error": str(result),
                "is_interrupt": False,
            }
        return {"hook_event_name": "PostToolUse", "tool_response": result}


class CodexSamples:
    def read(self, path: str) -> ToolCall:
        raise ValueError("Codex has no read tool; test with shell('cat ...') instead")

    def write(self, path: str, content: str) -> ToolCall:
        body = "".join(f"+{line}\n" for line in content.splitlines())
        return self._patch(f"*** Add File: {path}\n{body}")

    def edit(self, path: str, old: str, new: str) -> ToolCall:
        removed = "".join(f"-{line}\n" for line in old.splitlines())
        added = "".join(f"+{line}\n" for line in new.splitlines())
        return self._patch(f"*** Update File: {path}\n@@\n{removed}{added}")

    def shell(self, command: str) -> ToolCall:
        return ToolCall("Bash", {"command": command})

    def after(self, call: ToolCall, result: object, failed: bool) -> dict[str, typing.Any]:
        if failed and call.name.startswith("mcp__"):
            result = {"content": [{"type": "text", "text": str(result)}], "isError": True}
        # A failed shell command arrives like a successful one.
        return {"hook_event_name": "PostToolUse", "tool_response": result}

    @staticmethod
    def _patch(body: str) -> ToolCall:
        return ToolCall("apply_patch", {"command": f"*** Begin Patch\n{body}*** End Patch\n"})


_SAMPLES: dict[str, Samples] = {"claude": ClaudeSamples(), "codex": CodexSamples()}


def samples_for(agent: Agent) -> Samples:
    return _SAMPLES[agent.name]
