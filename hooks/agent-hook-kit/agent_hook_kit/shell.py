"""Best-effort guess of the files a shell command reads (POSIX and PowerShell commands)."""

from __future__ import annotations

import os
import re

from .events import TouchedPath

_ahk_TOKEN_RE = re.compile(r"""'[^']*'|"[^"]*"|\S+""")
_ahk_REDIRECT_RE = re.compile(r"^\d*(>>?|<)(.*)$")
_ahk_CD_COMMANDS = ("cd", "chdir", "pushd", "set-location", "sl")
_ahk_CONTENT_FLAGS = ("-totalcount", "-tail", "-readcount", "-delimiter", "-encoding", "-stream")
_ahk_SEARCH_FLAGS = ("-e", "-f", "-m", "-A", "-B", "-C")
_ahk_NL_FLAGS = (
    *("-b", "-d", "-f", "-h", "-i", "-l", "-n", "-s", "-v", "-w"),
    *("--body-numbering", "--section-delimiter", "--footer-numbering", "--header-numbering"),
    *("--line-increment", "--join-blank-lines", "--number-format", "--number-separator"),
    *("--starting-line-number", "--number-width"),
)
_ahk_BAT_FLAGS = (
    *("-l", "--language", "-r", "--line-range", "-H", "--highlight-line", "-m", "--map-syntax"),
    *("--style", "--theme", "--color", "--paging", "--pager", "--decorations", "--wrap"),
    *("--tabs", "--file-name", "--terminal-width", "--diff-context", "--italic-text"),
)
# command -> (flags that take a value, flags that replace the leading pattern argument).
# The second item is None when the first argument is already a path.
_ahk_READ_COMMANDS: dict[str, tuple[tuple[str, ...], tuple[str, ...] | None]] = {
    "cat": ((), None),
    "less": ((), None),
    "more": ((), None),
    "type": ((), None),
    "nl": (_ahk_NL_FLAGS, None),
    "wc": ((), None),
    "bat": (_ahk_BAT_FLAGS, None),
    # The name on Debian and Ubuntu.
    "batcat": (_ahk_BAT_FLAGS, None),
    "head": (("-n", "-c"), None),
    "tail": (("-n", "-c"), None),
    "get-content": (_ahk_CONTENT_FLAGS, None),
    "gc": (_ahk_CONTENT_FLAGS, None),
    "sed": (("-e", "-f"), ("-e", "-f")),
    "awk": (("-F", "-v", "-f"), ("-f",)),
    "grep": (_ahk_SEARCH_FLAGS, ("-e", "-f")),
    "rg": (
        (*_ahk_SEARCH_FLAGS, "-g", "-t", "-T", "--type", "--glob", "--context"),
        ("-e", "-f", "--files"),
    ),
    "findstr": ((), ()),
    "select-string": (("-pattern", "-context", "-encoding"), ("-pattern",)),
}


def _ahk_split_commands(command: str) -> list[str]:
    """Split on unquoted ``;``, ``&``, ``|`` and newlines."""
    parts = [""]
    quote = ""
    for char in command:
        if not quote and char in ";&|\n":
            parts.append("")
            continue
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        parts[-1] += char
    return [part.strip() for part in parts if part.strip()]


def _ahk_unquote(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"":
        return token[1:-1]
    return token


def _ahk_resolve(path: str, cwd: str) -> str:
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))


def _ahk_read_arguments(name: str, tokens: list[str]) -> list[str]:
    value_flags, pattern_flags = _ahk_READ_COMMANDS[name]
    powershell = "-" in name or name == "gc"
    skip_first = pattern_flags is not None
    positionals: list[str] = []
    redirected: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        redirect = _ahk_REDIRECT_RE.match(token)
        if redirect:
            target = redirect.group(2)
            if not target and index < len(tokens):
                target = tokens[index]
                index += 1
            if redirect.group(1) == "<" and target:
                redirected.append(target)
        elif token.startswith("-") and len(token) > 1:
            flag = token.lower() if powershell else token
            if pattern_flags is not None and flag in pattern_flags:
                skip_first = False
            if flag in value_flags:
                index += 1
        else:
            positionals.append(token)
    return [p for p in positionals[1 if skip_first else 0 :] if p != "-"] + redirected


def _ahk_shell_paths(command: str, cwd: str) -> tuple[TouchedPath, ...]:
    """Existing files and directories the command seems to read, all marked uncertain.

    Follows ``cd`` inside a chain (``cd pkg && cat a.py``). Paths that do not exist are
    dropped, which filters out most misread patterns.
    """
    found: dict[str, None] = {}
    for part in _ahk_split_commands(command):
        tokens = [_ahk_unquote(token) for token in _ahk_TOKEN_RE.findall(part)]
        name = re.sub(r"\.(exe|ps1)$", "", os.path.basename(tokens[0]).lower())
        if name in _ahk_CD_COMMANDS:
            target = next((t for t in tokens[1:] if not t.startswith("-")), None)
            if target:
                cwd = _ahk_resolve(target, cwd)
        elif name in _ahk_READ_COMMANDS:
            for argument in _ahk_read_arguments(name, tokens[1:]):
                path = _ahk_resolve(argument, cwd)
                if os.path.exists(path):
                    found[path] = None
    return tuple(TouchedPath(path, "read", certain=False) for path in found)
