"""Tables, JSON and the refreshing view."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
import sys
import time
import unicodedata
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TextIO

from agent_live.model import Action, Session
from agent_live.query import Selection, Snapshot, short_ids

_COLUMNS = (
    "STATE",
    "TOOL",
    "ID",
    "NAME",
    "REPO",
    "ORIGIN",
    "STARTED",
    "LAST ACTIVITY",
    "ACTIONS",
)
_NAME_WIDTH = 40
_UNFINISHED = {
    "busy": "it is working: the unfinished response will be lost",
    "waiting": "it waits for an answer: the unfinished response will be lost",
    "unknown": "it may be working: an unfinished response would be lost",
}
_CLEAR_HOME = "\x1b[H\x1b[J"
_CURSOR_HIDE = "\x1b[?25l"
_CURSOR_SHOW = "\x1b[?25h"
_ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
_STD_OUTPUT_HANDLE = -11

# ---------------------------------------------------------------- one view


def list_text(selection: Selection, snapshot: Snapshot) -> str:
    lines = []
    if selection.sessions:
        # Prefixes must be unique among all open sessions, not only the listed ones.
        ids = short_ids(snapshot.sessions)
        rows = [_COLUMNS, *(_row(s, ids[s.id]) for s in selection.sessions)]
        if any(s.parent_id for s in selection.sessions):
            parents = [s.parent_id for s in selection.sessions]
            cells = ["PARENT", *(ids.get(p, p[:8]) if p else "-" for p in parents)]
            rows = [(*row, cell) for row, cell in zip(rows, cells, strict=True)]
        lines += _table(rows)
    else:
        lines.append("(no matching sessions)")
    if selection.hidden_idle:
        lines.append(f"({selection.hidden_idle} idle, use --all to list)")
    return "\n".join(lines)


def list_dict(selection: Selection) -> dict:
    return {
        "sessions": [s.to_dict() for s in selection.sessions],
        "hidden_idle": selection.hidden_idle,
    }


def to_json(value: dict, *, compact: bool = False) -> str:
    if compact:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(value, ensure_ascii=False, indent=2)


def stop_text(session: Session, subagents: int) -> str:
    """What is about to be stopped, for the user to check."""
    fields = [
        ("session", session.ref),
        ("state", session.state),
        ("name", session.name or "-"),
        ("cwd", session.cwd or "-"),
        ("origin", session.origin),
        ("pid", str(session.pid or "-")),
        ("last activity", _time(session.last_activity_at, seconds=True)),
    ]
    if note := _UNFINISHED.get(session.state):
        fields.append(("note", note))
    if subagents:
        fields.append(("note", f"{subagents} running subagent(s) will stop with it"))
    return _fields(fields)


def show_text(session: Session) -> str:
    shared = {True: "yes", False: "no", None: "unknown"}[session.pid_shared]
    fields = (
        ("session", session.ref),
        ("state", f"{session.state} ({session.state_basis})"),
        ("name", session.name or "-"),
        ("cwd", session.cwd or "-"),
        ("repo", session.repo or "-"),
        ("origin", session.origin),
        ("pid", f"{session.pid or '-'} (shared with other sessions: {shared})"),
        ("parent", session.parent_id or "-"),
        ("started", _time(session.started_at, seconds=True)),
        ("last activity", _time(session.last_activity_at, seconds=True)),
        ("stop", _action(session.stop)),
        ("send", _action(session.send)),
    )
    return _fields(fields)


def _fields(fields: Sequence[tuple[str, str]]) -> str:
    return "\n".join(f"{label + ':':<15}{clean(value)}" for label, value in fields)


def _row(session: Session, short_id: str) -> tuple[str, ...]:
    actions = [name for name in ("stop", "send") if getattr(session, name).available]
    return (
        session.state,
        session.tool,
        short_id,
        _fit(clean(session.name or "-"), _NAME_WIDTH),
        os.path.basename(session.repo) if session.repo else "-",
        session.origin,
        _time(session.started_at),
        _time(session.last_activity_at),
        ",".join(actions) or "-",
    )


def _action(action: Action) -> str:
    return "available" if action.available else f"not available ({action.reason})"


def _time(value: datetime | None, *, seconds: bool = False) -> str:
    if value is None:
        return "-"
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S" if seconds else "%m-%d %H:%M")


def _table(rows: Sequence[Sequence[str]]) -> list[str]:
    cells = [[clean(cell) for cell in row] for row in rows]
    widths = [max(_width(row[i]) for row in cells) for i in range(len(cells[0]))]
    return [
        "  ".join(c + " " * (w - _width(c)) for c, w in zip(row, widths, strict=True)).rstrip()
        for row in cells
    ]


def clean(text: str) -> str:
    """Names come from other programs: no line breaks or terminal escapes in our output."""
    return "".join(
        " " if ch in "\t\r\n" else ch
        for ch in text
        if ch in "\t\r\n" or unicodedata.category(ch) not in ("Cc", "Cf", "Zl", "Zp", "Cs")
    )


def clean_lines(text: str) -> str:
    """``clean`` for text that has to keep its line breaks and tabs."""
    return "".join(ch if ch in "\t\n" else clean(ch) for ch in text)


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _width(text: str) -> int:
    return sum(map(_char_width, text))


def _fit(text: str, width: int) -> str:
    """Cut to ``width`` terminal cells, ending in ``…`` when something was dropped."""
    if _width(text) <= width:
        return text
    used = 0
    kept = []
    for ch in text:
        used += _char_width(ch)
        if used > width - 1:
            break
        kept.append(ch)
    return "".join(kept) + "…"


# ---------------------------------------------------------------- output


def emit(stream: TextIO, text: str) -> bool:
    """Write and flush; ``False`` when the reader has closed the pipe."""
    try:
        stream.write(text)
        stream.flush()
        return True
    except OSError as exc:
        # Windows reports a closed pipe as EINVAL
        closed = isinstance(exc, BrokenPipeError) or (
            sys.platform == "win32" and exc.errno == errno.EINVAL
        )
        if not closed:
            raise
        if stream is sys.stdout:
            _discard_stdout()
        return False


def _discard_stdout() -> None:
    """Point stdout at the null device so that interpreter shutdown cannot raise again."""
    with contextlib.suppress(OSError, ValueError):
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, sys.stdout.fileno())
        finally:
            os.close(devnull)


def enable_ansi() -> bool:
    """Turn on escape sequences in a Windows console; ``True`` elsewhere."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(_STD_OUTPUT_HANDLE)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        wanted = mode.value | _ENABLE_VIRTUAL_TERMINAL_PROCESSING
        return bool(kernel32.SetConsoleMode(handle, wanted))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- watch


def watch(
    frame: Callable[[], tuple[Selection, Snapshot]],
    *,
    interval: float,
    as_json: bool,
    stream: TextIO | None = None,
    errors: TextIO | None = None,
    tty: bool | None = None,
    sleep: Callable[[float], None] = time.sleep,
    max_frames: int | None = None,
) -> None:
    """Refresh until interrupted or until the reader goes away.

    A terminal is redrawn in place, with warnings under the table. Anything else gets
    frames one after another (one JSON object per line with ``as_json``) without control
    characters, and each distinct warning once on ``errors``.
    """
    stream = sys.stdout if stream is None else stream
    errors = sys.stderr if errors is None else errors
    redraw = (stream.isatty() if tty is None else tty) and not as_json
    warned: set[str] = set()
    count = 0
    try:
        if redraw and not emit(stream, _CURSOR_HIDE):
            return
        while True:
            selection, snapshot = frame()
            if redraw:
                body = list_text(selection, snapshot)
                body += "".join(f"\nwarning: {clean(w)}" for w in snapshot.warnings)
                text = _CLEAR_HOME + _fit_screen(body)
            else:
                for message in snapshot.warnings:
                    if message not in warned:
                        warned.add(message)
                        print(f"warning: {message}", file=errors)
                if as_json:
                    text = to_json(list_dict(selection), compact=True) + "\n"
                else:
                    text = list_text(selection, snapshot) + "\n\n"
            if not emit(stream, text):
                return
            count += 1
            if max_frames is not None and count >= max_frames:
                return
            sleep(interval)
    finally:
        if redraw:
            emit(stream, _CURSOR_SHOW + "\n")


def _fit_screen(body: str) -> str:
    """Clip to the terminal, because wrapped or scrolled lines break redrawing in place."""
    columns, rows = shutil.get_terminal_size()
    lines = body.split("\n")
    if len(lines) > rows > 1:
        dropped = len(lines) - (rows - 1)
        lines = [*lines[: rows - 1], f"… {dropped} more line(s)"]
    return "\n".join(_fit(line, columns) for line in lines)
