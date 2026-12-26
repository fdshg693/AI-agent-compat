"""Reading the end of an agent's transcript, for agents that do not send the last reply."""

from __future__ import annotations

import json
import os
import typing

# A long conversation makes a file of several MB, and only the last reply is wanted.
_ahk_TAIL_BYTES = 256 * 1024


def _ahk_records_from_end(path: str | None) -> typing.Iterator[dict[str, typing.Any]]:
    """The JSON objects in the last part of a JSONL file, last first. Nothing if unreadable."""
    if not path:
        return
    try:
        with open(os.path.expanduser(path), "rb") as file:
            start = max(0, file.seek(0, os.SEEK_END) - _ahk_TAIL_BYTES)
            file.seek(start)
            lines = file.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return
    # The first line is cut off unless the file was read from its start.
    for line in reversed(lines[1:] if start else lines):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            yield record
