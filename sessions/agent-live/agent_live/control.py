"""Stopping one session: check it, check it again right before acting, then watch the result.

A list is out of date as soon as it is printed. The session can be closed and its PID given
to another process, so everything is looked up again after the user has answered, and any
difference ends the attempt. Success is what the process and a new listing say, not that a
signal could be sent.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from agent_live import process
from agent_live.model import Session
from agent_live.providers.base import Provider
from agent_live.query import Snapshot, collect

STOP_TIMEOUT_SECONDS = 10.0
_LEFTOVER_SECONDS = 3.0  # what a session started can take a moment longer to end
_POLL_SECONDS = 0.2
_OWN_SESSION = "CLAUDE_CODE_SESSION_ID"  # set for every command that Claude Code runs


class RefusedError(Exception):
    """Nothing has been done."""


class FailedError(Exception):
    """The session was asked to end, or should have been, and is still open."""


@dataclass(frozen=True)
class Target:
    session: Session
    provider: Provider
    process_started: float | None
    subagents: int
    children: dict[int, process.Process]


@dataclass(frozen=True)
class Stopped:
    seconds: float
    leftovers: dict[int, process.Process]  # started by the session, still running


def examine(session: Session, snapshot: Snapshot, providers: Sequence[Provider]) -> Target:
    """Everything that must hold for ``session`` to be stopped, or ``RefusedError``."""
    if not session.stop.available:
        raise RefusedError(session.stop.reason or "it cannot be stopped")
    if session.pid is None:
        raise RefusedError("its process is not known")
    if session.tool == "claude" and session.id == os.environ.get(_OWN_SESSION):
        raise RefusedError("this command runs inside that session")
    provider = next(p for p in providers if p.name == session.tool)
    others = [s for s in snapshot.sessions if s is not session and not s.parent_id]
    if any(s.pid == session.pid for s in others):
        raise RefusedError("its process has other sessions too")

    started = process.probe([session.pid])
    if session.pid not in started:
        raise RefusedError("its process has just ended")
    by_signal = provider.stops_by_signal(session)
    if by_signal and started[session.pid] is None:
        raise RefusedError("the start time of its process cannot be checked")
    processes = process.table()
    if processes is None:
        if by_signal:
            raise RefusedError("the processes of this machine cannot be examined")
        processes = {}
    if session.pid in process.ancestors(os.getpid(), processes):
        raise RefusedError("this command runs inside that session")
    below = process.descendants(session.pid, processes)
    if inside := [s.ref for s in others if s.pid in below]:
        raise RefusedError(f"it started other open sessions, stop them first: {', '.join(inside)}")
    return Target(
        session=session,
        provider=provider,
        process_started=started[session.pid],
        subagents=sum(s.pid == session.pid and bool(s.parent_id) for s in snapshot.sessions),
        children={pid: processes[pid] for pid in below},
    )


def stop(
    target: Target,
    load: Callable[[], list[Provider]],
    *,
    timeout: float = STOP_TIMEOUT_SECONDS,
    leftover_timeout: float = _LEFTOVER_SECONDS,
) -> Stopped:
    """Stop what the user has agreed to, if it is still the same."""
    target = _examine_again(target, load)
    session = target.session
    assert session.pid is not None
    began = time.monotonic()
    try:
        target.provider.stop(session)
    except ProcessLookupError:
        pass  # it ended by itself just now
    except OSError as exc:
        raise FailedError(f"{session.ref} could not be asked to end: {exc}") from exc
    if _wait_for_end({session.pid: target.process_started}, timeout):
        raise FailedError(
            f"{session.ref} was asked to end but is still running after {timeout:g} s "
            f"(pid {session.pid}); nothing stronger is used"
        )
    seconds = time.monotonic() - began
    left = _wait_for_end({p: c.started for p, c in target.children.items()}, leftover_timeout)
    again, _, _ = _look_up(session, load)
    if again:
        raise FailedError(
            f"the process of {session.ref} has ended, but the session is open again "
            f"(pid {again[0].pid or 'unknown'})"
        )
    return Stopped(seconds, {pid: target.children[pid] for pid in sorted(left)})


def _examine_again(target: Target, load: Callable[[], list[Provider]]) -> Target:
    before = target.session
    candidates, snapshot, providers = _look_up(before, load)
    if len(candidates) != 1:
        raise RefusedError("it has been closed or opened elsewhere in the meantime")
    now = candidates[0]
    current = examine(now, snapshot, providers)
    if (now.pid, now.started_at, now.origin) != (before.pid, before.started_at, before.origin):
        raise RefusedError("it is no longer the session that was shown")
    if not _same_start(target.process_started, current.process_started):
        raise RefusedError("its PID belongs to another process now")
    if before.state == "idle" and now.state != "idle":
        raise RefusedError(f"it was idle and is {now.state} now")
    return current


def _look_up(
    session: Session, load: Callable[[], list[Provider]]
) -> tuple[list[Session], Snapshot, list[Provider]]:
    process.forget_holders()
    providers = load()
    snapshot = collect(providers)
    return [s for s in snapshot.sessions if s.ref == session.ref], snapshot, providers


def _same_start(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is b
    return abs(a - b) <= process.START_TOLERANCE_SECONDS


def _wait_for_end(started: dict[int, float | None], timeout: float) -> set[int]:
    """The processes that are still running when the time is up."""
    deadline = time.monotonic() + timeout
    while (left := process.still_running(started)) and time.monotonic() < deadline:
        time.sleep(_POLL_SECONDS)
    return left
