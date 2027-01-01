"""Uses of skills, subagents and hooks: cross-adapter listing, and helpers for adapters.

An ``Activity`` is one use, already assembled from the several records a tool writes for
it, so callers never have to join calls, results and child sessions themselves.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Collection, Iterable, Iterator

from agent_logs.adapters.base import Adapter
from agent_logs.model import ACTIVITY_KINDS, Activity, Filters, Session
from agent_logs.query import iter_sessions


def supporting(adapters: list[Adapter], kinds: Collection[str] | None = None) -> list[Adapter]:
    """Adapters that can report at least one of ``kinds`` (all kinds when ``None``)."""
    wanted = set(kinds or ACTIVITY_KINDS)
    return [a for a in adapters if wanted & set(a.activity_kinds)]


def unsupported_note(adapters: list[Adapter], kinds: Collection[str] | None = None) -> str | None:
    """One line naming what cannot be read, so "not supported" is not taken for "0 uses"."""
    parts = []
    for a in adapters:
        missing = [
            k for k in ACTIVITY_KINDS if (not kinds or k in kinds) and k not in a.activity_kinds
        ]
        if missing:
            parts.append(f"{a.name} ({', '.join(missing)})")
    parts = list(dict.fromkeys(parts))  # one tool can have several adapters
    return f"not supported, so not listed: {'; '.join(parts)}" if parts else None


def gap_notes(adapters: list[Adapter], kinds: Collection[str] | None = None) -> list[str]:
    """What the listed kinds leave out, so a count is not taken for the number of runs."""
    notes = (
        f"{a.name} {kind}: {gap}"
        for a in adapters
        for kind, gap in a.activity_gaps.items()
        if not kinds or kind in kinds
    )
    return list(dict.fromkeys(notes))


def iter_activities(
    adapters: list[Adapter], f: Filters, sessions: Iterable[Session] | None = None
) -> Iterator[Activity]:
    """Activities of the selected sessions, each use once.

    ``--since`` / ``--until`` cut by the activity's own time; one without a time is kept.
    Copies made by a fork share ``Activity.key`` with the original. One of those in the
    selection is kept, so a copy still counts when its original is outside it: the first
    that knows its child (a fork does not copy every child's file), else the first.
    """
    found: list[Activity] = []
    at: dict[tuple, int] = {}  # key -> index in ``found``
    for s in iter_sessions(adapters, f) if sessions is None else sessions:
        adapter = s.adapter
        try:
            for act in adapter.iter_activities(s):
                if act.ts and ((f.since and act.ts < f.since) or (f.until and act.ts > f.until)):
                    continue
                if act.key is not None:
                    key = (act.tool, act.kind, *act.key)
                    i = at.setdefault(key, len(found))
                    if i < len(found):
                        if act.child_id and not found[i].child_id:
                            found[i] = act
                        continue
                found.append(act)
        except Exception as exc:  # noqa: BLE001
            adapter.warn(
                f"{s.id}: reading activities failed ({type(exc).__name__}: {exc})",
                kind="activities",
                session=s.id,
            )
    yield from found


# ------------------------------------------------------------ hook script names

_SCRIPT = re.compile(
    r"[\w.+@-]+\.(?:py|pyw|sh|bash|zsh|js|mjs|cjs|ts|mts|ps1|cmd|bat|rb|pl|exe)", re.I
)
_PROGRAM = re.compile(r"[a-z_][a-z0-9_.+-]*")
_FILE = re.compile(r"[\w.+@-]+")
_ASSIGN = re.compile(r"[A-Za-z_]\w*\+?=")
_SEPARATORS = set(";&|()<>\n")
_INTERPRETER = re.compile(
    r"python[\d.]*|py|node|bun|deno|ruby|perl|(?:ba|z|da|fi)?sh|pwsh|powershell"
)
# Launchers whose remaining words are themselves a command line.
_WRAPPERS = {
    "command": (),
    "env": (),
    "exec": (),
    "nohup": (),
    "sudo": (),
    "time": (),
    "timeout": (),
    "mise": ("exec", "x"),
    "npm": ("exec",),
    "npx": (),
    "pnpm": ("exec", "dlx"),
    "uv": ("run",),
    "uvx": (),
}
_SHELL_WORDS = {"cd", "echo", "exit", "export", "false", "if", "printf", "set", "source"}
_SHELL_WORDS |= {"test", "then", "true", "unset"}
# `python3 -c <loader> <script>`, recorded without the quotes around the loader.
_RUNPY = re.compile(r"\s-c\s.*\brunpy\b.*?\s(?:\S*/)?([\w.+@-]+\.py)[\"']?(?=\s|$)", re.S)


def script_name(command: object) -> str | None:
    """File name of the script a hook command runs, or ``None``.

    Arguments, environment assignments and inline code may hold secrets, so anything
    that is not clearly the script or the program gives ``None``, never the command.
    """
    if not isinstance(command, str):
        return None
    m = _RUNPY.search(command)
    if m:
        return m.group(1)
    return _from_command_line(command, 0)


def _from_command_line(command: str, depth: int) -> str | None:
    if depth > 3:
        return None
    # Windows separators would be read as escapes.
    lexer = shlex.shlex(
        re.sub(r"\\(?=[\w.$])", "/", command), posix=True, punctuation_chars=";&|()<>\n"
    )
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:  # unbalanced quotes
        return None
    names = []
    segment: list[str] = []
    for w in [*words, ";"]:
        if w and set(w) <= _SEPARATORS:
            names.append(_from_words(segment, depth))
            segment = []
        else:
            segment.append(w)
    found = [n for n in names if n]
    return next((n for n in found if _SCRIPT.fullmatch(n)), found[0] if found else None)


def _from_words(words: list[str], depth: int) -> str | None:
    while words and _ASSIGN.match(words[0]):
        words = words[1:]
    if not words:
        return None
    path, rest = words[0], words[1:]
    base = path.rsplit("/", 1)[-1]
    program = base.lower().removesuffix(".exe")
    if program in _WRAPPERS:
        if rest and rest[0] in _WRAPPERS[program]:
            rest = rest[1:]
        elif _WRAPPERS[program]:
            return program  # e.g. `npm test`: the program itself
        if program == "timeout":
            rest = rest[1:] if rest and re.fullmatch(r"[\d.]+[smhd]?", rest[0]) else rest
        if rest and rest[0] == "--":
            rest = rest[1:]
        # An option may take the next word as its value; only a script is certain then.
        return _first_script(rest) if rest and rest[0][0:1] == "-" else _from_words(rest, depth)
    if _INTERPRETER.fullmatch(program):
        return _interpreted(program, rest, depth)
    if program in _SHELL_WORDS:
        return None
    if _SCRIPT.fullmatch(base) or ("/" in path and _FILE.fullmatch(base)):
        return base
    # A status message can stand in for the command; those rarely start in lower case.
    return base if _PROGRAM.fullmatch(base) else None


def _interpreted(program: str, rest: list[str], depth: int) -> str | None:
    for i, w in enumerate(rest):
        if re.fullmatch(r"-[a-z]*c|-command", w, re.I):
            shell = program.endswith("sh") or program == "powershell"
            return _from_command_line(rest[i + 1], depth + 1) if shell and rest[i + 1 :] else None
        if w in ("-e", "--eval", "-p"):
            return None
        if w == "-m":
            name = rest[i + 1] if rest[i + 1 :] else ""
            return name if re.fullmatch(r"[A-Za-z_][\w.]*", name) else None
        if not w.startswith("-"):
            base = w.rsplit("/", 1)[-1]
            if _SCRIPT.fullmatch(base) or (i == 0 and _FILE.fullmatch(base)):
                return base
    return None


def _first_script(words: list[str]) -> str | None:
    for w in words:
        base = w.rsplit("/", 1)[-1]
        if not w.startswith("-") and "=" not in w and _SCRIPT.fullmatch(base):
            return base
    return None


# ------------------------------------------------------------ skills read as files

_READERS = {"bat", "cat", "gc", "get-content", "head", "less", "more", "nl", "sed", "tail", "type"}


def skill_from_path(path: object) -> str | None:
    """``x`` for ``.../x/SKILL.md``; ``None`` for other files and for names that are not
    literal (globs, shell variables)."""
    if not isinstance(path, str):
        return None
    parts = path.replace("\\", "/").rsplit("/", 2)
    if len(parts) < 2 or parts[-1] != "SKILL.md":
        return None
    return parts[-2] if _FILE.fullmatch(parts[-2]) and parts[-2].strip(".") else None


def skills_read_by(command: str) -> list[str]:
    """Skills whose ``SKILL.md`` a shell command prints. Searching, listing, comparing and
    writing the file are not uses."""
    names: list[str] = []
    text = re.sub(r"\\(?=[\w.$])", "/", command.replace("\\\n", " "))
    for line in text.splitlines():
        if "SKILL.md" not in line:
            continue
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()<>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        try:
            words = list(lexer)
        except ValueError:  # part of a multi-line string
            continue
        segment: list[str] = []
        for w in [*words, ";"]:
            if not set(w) <= _SEPARATORS or "<" in w or ">" in w:
                segment.append(w)
                continue
            names += (n for n in _skills_printed(segment) if n not in names)
            segment = []
    return names


def _skills_printed(words: list[str]) -> list[str]:
    while words and _ASSIGN.match(words[0]):
        words = words[1:]
    if not words or words[0].rsplit("/", 1)[-1].lower() not in _READERS:
        return []
    args: list[str] = []
    skip = False
    for w in words[1:]:
        if w and set(w) <= set("<>&"):  # a redirection and its target
            skip = True
        elif skip:
            skip = False
        else:
            args.append(w)
    if words[0].endswith("sed") and any(re.match(r"-\w*i|--in-place", a) for a in args):
        return []
    return [n for a in args if (n := skill_from_path(a))]
