"""Choose the texts that are new to the reader and fit into one message."""

from __future__ import annotations

from collections.abc import Callable, Iterable


def render_new_texts(
    texts: Iterable[tuple[str, str]],
    heading: str,
    limit: int,
    note: str,
    claim: Callable[[str], bool],
) -> str | None:
    """Join the new ones of ``texts`` (key and text) under ``heading``. None: nothing is new.

    ``claim(key)`` is True the first time. Only what is returned is claimed: at the first text
    over the limit, ``note`` ends the message, and the texts left out come with the next one.
    A text that is over the limit alone never fits; the note about it is claimed instead, so
    that it is given once and does not hold back the texts after it.
    """
    parts: list[str] = []
    total = 0
    for key, text in texts:
        if total + len(text) > limit:
            if len(text) > limit and not claim(f"too long\0{key}"):
                continue
            parts.append(note)
            break
        if claim(key):
            parts.append(text)
            total += len(text)
    return heading + "\n\n" + "\n".join(parts) if parts else None
