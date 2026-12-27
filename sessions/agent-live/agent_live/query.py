"""Collecting, filtering, ordering and looking up sessions across providers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from agent_live.model import STATES, Session
from agent_live.providers.base import Provider
from agent_live.repo import RepoFinder, same_folder


@dataclass(frozen=True)
class Filters:
    states: tuple[str, ...] | None = None
    repo: str | None = None  # a repository root, as RepoFinder returns it
    project: str | None = None
    include_idle: bool = False
    subagents: bool = False

    @property
    def wants_idle(self) -> bool:
        return "idle" in self.states if self.states else self.include_idle


@dataclass
class Snapshot:
    """Every open session, before filtering."""

    sessions: list[Session]
    warnings: list[str]


@dataclass
class Selection:
    sessions: list[Session]
    hidden_idle: int  # matched every filter, left out only for being idle


class AmbiguousError(LookupError):
    def __init__(self, ref: str, candidates: list[Session]) -> None:
        super().__init__(f"{ref!r} matches {len(candidates)} sessions")
        self.candidates = candidates


def collect(providers: Sequence[Provider]) -> Snapshot:
    """Ask every provider; a provider that crashes becomes a warning."""
    finder = RepoFinder()
    sessions: list[Session] = []
    warnings: list[str] = []
    for provider in providers:
        try:
            found = provider.sessions()
        except Exception as exc:  # noqa: BLE001
            provider.warn(f"listing failed ({type(exc).__name__}: {exc})")
            found = []
        for session in found:
            session.repo = finder.find(session.cwd)
            session.stop = provider.stop_action(session)
            session.send = provider.send_action(session)
        sessions.extend(found)
        warnings.extend(provider.warnings)
    sessions.sort(key=_order)
    return Snapshot(sessions, warnings)


def _order(session: Session) -> tuple[int, float, str]:
    latest = session.last_activity_at or session.started_at
    return STATES.index(session.state), -latest.timestamp() if latest else 0.0, session.ref


def select(sessions: Sequence[Session], filters: Filters) -> Selection:
    matched = [s for s in sessions if _matches(s, filters)]
    if filters.include_idle or filters.states:
        return Selection(matched, 0)
    shown = [s for s in matched if s.state != "idle"]
    return Selection(shown, len(matched) - len(shown))


def _matches(session: Session, filters: Filters) -> bool:
    if session.parent_id and not filters.subagents:
        return False
    if filters.states and session.state not in filters.states:
        return False
    if filters.repo and not same_folder(session.repo, filters.repo):
        return False
    return not filters.project or _path_contains(session.cwd, filters.project)


def _path_contains(path: str | None, needle: str) -> bool:
    """Case-insensitive, ``\\`` and ``/`` alike (as ``agent-logs --project``)."""
    if not path:
        return False
    return _comparable(needle) in _comparable(path)


def _comparable(path: str) -> str:
    text = path.replace("\\", "/").lower()
    return text.rstrip("/") or text


def find(sessions: Sequence[Session], ref: str) -> Session | None:
    """Resolve ``<id>``, a unique id prefix, or ``<tool>:<id or prefix>``.

    An exact id wins over a prefix. Several matches raise ``AmbiguousError``: an id can
    also be open twice, and guessing would later stop or message the wrong one.
    """
    tool, colon, rest = ref.partition(":")
    if colon and any(s.tool == tool for s in sessions):
        sessions = [s for s in sessions if s.tool == tool]
        wanted = rest
    else:
        wanted = ref
    if not wanted:
        return None
    hits = [s for s in sessions if s.id == wanted]
    hits = hits or [s for s in sessions if s.id.startswith(wanted)]
    if len(hits) > 1:
        raise AmbiguousError(ref, hits)
    return hits[0] if hits else None


def short_ids(sessions: Sequence[Session], minimum: int = 8) -> dict[str, str]:
    """For each id, the shortest prefix (at least ``minimum``) that ``find`` accepts."""
    ids = sorted({s.id for s in sessions})
    result = {}
    for index, value in enumerate(ids):
        neighbours = ids[max(index - 1, 0) : index] + ids[index + 1 : index + 2]
        length = max([minimum, *(_common_prefix(value, other) + 1 for other in neighbours)])
        result[value] = value[:length]
    return result


def _common_prefix(a: str, b: str) -> int:
    count = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        count += 1
    return count
