"""What ``bridge.ts`` finds out about a session. Some of it only when a function declares it."""

from __future__ import annotations

import dataclasses
import typing

from ..events import Event

KiloNeed = typing.Literal["root_session", "last_message"]

_ahk_F = typing.TypeVar("_ahk_F", bound=typing.Callable[..., object])
_ahk_KILO_NEEDS: tuple[KiloNeed, ...] = ("root_session", "last_message")
_ahk_KILO_ATTRIBUTE = "_ahk_kilo_needs"


@dataclasses.dataclass(frozen=True)
class KiloSession:
    id: str
    cwd: str


def kilo_needs(*needs: KiloNeed) -> typing.Callable[[_ahk_F], _ahk_F]:
    """Declare what the function reads that costs a question to Kilo.

    ``"root_session"`` is for ``kilo_root_session(event)`` and ``"last_message"`` for
    ``Stop.last_message``. Reading one that is not declared raises. The order among the
    decorators does not matter, and other agents ignore it.
    """
    if not needs or any(need not in _ahk_KILO_NEEDS for need in needs):
        raise ValueError(f"name one or more of {_ahk_KILO_NEEDS}, not {needs!r}")

    def mark(function: _ahk_F) -> _ahk_F:
        setattr(function, _ahk_KILO_ATTRIBUTE, (*_ahk_kilo_declared(function), *needs))
        return function

    return mark


def _ahk_kilo_declared(function: object) -> tuple[KiloNeed, ...]:
    return typing.cast("tuple[KiloNeed, ...]", getattr(function, _ahk_KILO_ATTRIBUTE, ()))


def _ahk_kilo_needed(raw: typing.Mapping[str, typing.Any], need: KiloNeed) -> typing.Any:
    """None when Kilo did not answer. The bridge leaves out only what nobody declared."""
    if need not in raw:
        raise LookupError(f"add @kilo_needs({need!r}) to the function that reads it")
    return raw[need]


def kilo_root_session(event: Event) -> KiloSession | None:
    """The session at the top of the chain of subagents; the event's own when it is the top.

    None for another agent, or when Kilo could not say. Needs ``@kilo_needs("root_session")``.
    """
    if event.agent != "kilo":
        return None
    found = _ahk_kilo_needed(event.raw, "root_session")
    if not isinstance(found, dict) or not isinstance(found.get("id"), str):
        return None
    return KiloSession(id=found["id"], cwd=str(found.get("cwd") or event.cwd))


def kilo_headless(event: Event) -> bool | None:
    """Whether nobody can be asked, as in ``kilo run``. None: another agent, or not known."""
    value = event.raw.get("headless") if event.agent == "kilo" else None
    return value if isinstance(value, bool) else None
