"""Best-effort guess of the files a shell command reads (POSIX and PowerShell commands)."""

from __future__ import annotations

import dataclasses
import fnmatch
import itertools
import os
import re

from .events import TouchedPath

# Limits for one command, so that a wildcard in a huge folder cannot slow the hook down.
_ahk_MAX_MATCHES = 100
_ahk_MAX_ENTRIES = 20_000
# How deep ``bash -c`` may be nested.
_ahk_MAX_DEPTH = 4
# Unquoted wildcards, as private-use characters: quoted ones are ordinary characters.
_ahk_WILDCARDS = {"*": "\ue000", "?": "\ue001", "[": "\ue002"}
_ahk_MARK_RE = re.compile("[\ue000-\ue002]")
_ahk_FROM_MARKS = str.maketrans({mark: char for char, mark in _ahk_WILDCARDS.items()})
_ahk_TO_PATTERN = str.maketrans(
    {"*": "[*]", "?": "[?]", "[": "[[]"} | {mark: char for char, mark in _ahk_WILDCARDS.items()}
)
_ahk_SHELLS = ("bash", "sh", "zsh", "dash")
_ahk_SHELL_VALUE_FLAGS = ("--rcfile", "--init-file")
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


@dataclasses.dataclass(frozen=True)
class _ahk_Word:
    """One argument without its quotes. Unquoted wildcards are marks, see ``_ahk_WILDCARDS``."""

    marked: str
    # The same with every backslash as a folder separator, which is how Windows shells read it.
    windows: str

    @property
    def text(self) -> str:
        return self.marked.translate(_ahk_FROM_MARKS)


def _ahk_skip_substitution(command: str, index: int) -> int:
    """The end of the ``$(...)`` whose ``(`` is at ``index``, or -1."""
    depth = 0
    quote = ""
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            index += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char in "()":
            depth += 1 if char == "(" else -1
            if depth == 0:
                return index + 1
        index += 1
    return -1


def _ahk_lex(command: str, escapes: bool) -> tuple[list[_ahk_Word | str], bool]:
    """Words and operators (``;``, ``(``, ``)``, ``<``, ``>``, ``<<``), and whether every
    quote is closed. A word whose quote is not closed is left out.

    ``escapes``: a backslash escapes the next character. Otherwise it separates folders.
    """
    tokens: list[_ahk_Word | str] = []
    marked: list[str] = []
    windows: list[str] = []
    in_word = False
    quote = ""
    depth = 0
    index = 0

    def end_word() -> None:
        nonlocal in_word
        if in_word:
            tokens.append(_ahk_Word("".join(marked), "".join(windows).strip()))
        marked.clear()
        windows.clear()
        in_word = False

    while index < len(command):
        char = command[index]
        following = command[index + 1 : index + 2]
        index += 1
        if char == "\\" and quote != "'" and escapes and following:
            if quote and following not in '"\\$`\n':
                marked.append(char)
                windows.append("/")
                continue
            index += 1
            if following != "\n":
                in_word = True
                marked.append(following)
                windows += [
                    "/",
                    _ahk_WILDCARDS.get(following, following) if not quote else following,
                ]
        elif char == "$" and following == "(" and quote != "'":
            end = _ahk_skip_substitution(command, index)
            if end < 0:
                return tokens, False
            in_word = True
            marked.append(command[index - 1 : end])
            windows.append(command[index - 1 : end])
            index = end
        elif quote:
            if char == quote:
                quote = ""
            else:
                marked.append(char if escapes or char != "\\" else "/")
                windows.append("/" if char == "\\" else char)
        elif char in "'\"":
            quote = char
            in_word = True
        elif char in ";&|\n":
            end_word()
            tokens.append(";")
        elif char.isspace():
            end_word()
        elif (char == "(" and not in_word) or (char == ")" and depth):
            end_word()
            depth += 1 if char == "(" else -1
            tokens.append(char)
        elif char in "<>":
            # ``2>``: the number is not an argument.
            in_word = in_word and not "".join(marked).isdigit()
            end_word()
            if following == char:
                index += 1
                if char == "<":
                    # The text that follows ``<<`` and ``<<<`` is not a file.
                    index += command[index : index + 1] in ("<", "-")
                    char = "<<"
            elif following == "&" or (char == ">" and following == "|"):
                index += 1
            tokens.append(char)
        else:
            in_word = True
            mark = _ahk_WILDCARDS.get(char, char)
            marked.append(mark if escapes or char != "\\" else "/")
            windows.append("/" if char == "\\" else mark)
    if quote:
        return tokens, False
    end_word()
    return tokens, True


def _ahk_resolve(path: str, cwd: str) -> str:
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))


def _ahk_read_arguments(name: str, words: list[_ahk_Word]) -> list[_ahk_Word]:
    value_flags, pattern_flags = _ahk_READ_COMMANDS[name]
    powershell = "-" in name or name == "gc"
    skip_first = pattern_flags is not None
    positionals: list[_ahk_Word] = []
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        if word.text.startswith("-") and len(word.text) > 1:
            flag = word.text.lower() if powershell else word.text
            if pattern_flags is not None and flag in pattern_flags:
                skip_first = False
            if flag in value_flags:
                index += 1
        else:
            positionals.append(word)
    return [w for w in positionals[1 if skip_first else 0 :] if w.text != "-"]


def _ahk_inner_script(words: list[_ahk_Word]) -> str | None:
    """The script in the arguments of ``bash -c``, or None when they have none."""
    is_script = False
    index = 0
    while index < len(words):
        text = words[index].text
        index += 1
        if text[:1] not in ("-", "+") or len(text) == 1:
            return text if is_script else None
        if text.startswith("--"):
            index += text in _ahk_SHELL_VALUE_FLAGS
        else:
            is_script = is_script or (text[0] == "-" and "c" in text)
            # ``-o pipefail``
            index += text[-1] in "oO"
    return None


class _ahk_Reader:
    """Collects the paths of one command."""

    def __init__(self, powershell: bool) -> None:
        self.escapes = not powershell
        self.found: dict[str, None] = {}
        self.matches = _ahk_MAX_MATCHES
        self.entries = _ahk_MAX_ENTRIES

    def read(self, command: str, cwd: str, depth: int = 0) -> None:
        tokens, closed = _ahk_lex(command, self.escapes)
        if not closed and self.escapes:
            # ``type "sub\\"``: here the backslash is no escape.
            others, closed = _ahk_lex(command, False)
            tokens = others if closed else tokens
        outside: list[str] = []
        words: list[_ahk_Word] = []
        inputs: list[_ahk_Word] = []
        redirect = ""
        for token in (*tokens, ";"):
            if isinstance(token, _ahk_Word):
                if not redirect:
                    words.append(token)
                elif redirect == "<":
                    inputs.append(token)
                redirect = ""
            elif token in ("<", ">", "<<"):
                redirect = token
            else:
                if words:
                    cwd = self._run(words, inputs, cwd, depth)
                words, inputs, redirect = [], [], ""
                if token == "(":
                    outside.append(cwd)
                elif token == ")":
                    cwd = outside.pop()

    def _run(self, words: list[_ahk_Word], inputs: list[_ahk_Word], cwd: str, depth: int) -> str:
        """Take one simple command; return the folder the next one starts in."""
        name = os.path.basename(words[0].windows).lower()
        name = re.sub(r"\.(exe|ps1)$", "", name)
        arguments = words[1:]
        if name in _ahk_CD_COMMANDS:
            target = next((w for w in arguments if not w.text.startswith("-")), None)
            if target:
                folders = self._paths(target, cwd)
                return folders[0] if folders else _ahk_resolve(target.text, cwd)
        elif name in _ahk_SHELLS:
            script = _ahk_inner_script(arguments)
            if script is not None and depth < _ahk_MAX_DEPTH:
                self.read(script, cwd, depth + 1)
        elif name in _ahk_READ_COMMANDS:
            for word in (*_ahk_read_arguments(name, arguments), *inputs):
                self.found.update(dict.fromkeys(self._paths(word, cwd)))
        return cwd

    def _paths(self, word: _ahk_Word, cwd: str) -> list[str]:
        """What exists: as POSIX shells read the word, or else as Windows shells do."""
        readings = [word.marked]
        # A leading backslash is an escape (``\\*.py``) far more often than the drive's root.
        if word.windows[:1] != "/":
            readings.append(word.windows)
        for text in filter(None, dict.fromkeys(readings)):
            path = _ahk_resolve(text, cwd)
            found = self._expand(path) if _ahk_MARK_RE.search(path) else []
            # A pattern without a match stands for itself, as in ``cat app/[id]/page.tsx``.
            path = path.translate(_ahk_FROM_MARKS)
            if found or os.path.exists(path):
                return found or [path]
        return []

    def _expand(self, path: str) -> list[str]:
        """What the wildcards match, within the limits. ``**`` is the same as ``*``."""
        parts = path.split(os.sep)
        first = next(i for i, part in enumerate(parts) if _ahk_MARK_RE.search(part))
        found = [os.sep.join(parts[:first]) + os.sep]
        for part in parts[first:]:
            if not _ahk_MARK_RE.search(part):
                found = [p for f in found if os.path.exists(p := os.path.join(f, part))]
                continue
            matches = re.compile(fnmatch.translate(part.translate(_ahk_TO_PATTERN))).match
            hidden = part.startswith(".")
            folders, found = found, []
            for folder in folders:
                try:
                    with os.scandir(folder) as entries:
                        names = [e.name for e in itertools.islice(entries, self.entries)]
                except OSError:
                    continue
                self.entries -= len(names)
                found += [
                    os.path.join(folder, name)
                    for name in sorted(names)
                    if matches(name) and (hidden or not name.startswith("."))
                ]
        found = found[: self.matches]
        self.matches -= len(found)
        return found


def _ahk_shell_paths(
    command: str, cwd: str, *, powershell: bool = False
) -> tuple[TouchedPath, ...]:
    """Existing files and directories the command seems to read, all marked uncertain.

    Follows ``cd`` inside a chain (``cd pkg && cat a.py``), and looks into ``( )`` and
    ``bash -c``. Paths that do not exist are dropped, which filters out most misread patterns.
    Unless the tool is known to be PowerShell, a backslash is read as an escape first, and as
    a separator when that gives no existing path: Codex does not say which shell it runs.
    """
    if "\0" in command:
        # No shell can run it, and the functions of ``os`` raise on it.
        return ()
    reader = _ahk_Reader(powershell)
    reader.read(command, cwd)
    return tuple(TouchedPath(path, "read", certain=False) for path in reader.found)
