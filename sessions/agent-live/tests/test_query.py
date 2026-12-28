from __future__ import annotations

import pytest

from agent_live.model import Session
from agent_live.providers.base import Provider
from agent_live.query import AmbiguousError, Filters, collect, find, select, short_ids


def _session(id_: str, state: str = "busy", tool: str = "claude", **fields) -> Session:
    return Session(tool=tool, id=id_, state=state, state_basis="test", **fields)


def test_only_idle_is_hidden_by_default():
    sessions = [_session(s, s) for s in ("busy", "waiting", "unknown", "idle")]
    default = select(sessions, Filters())
    assert [s.id for s in default.sessions] == ["busy", "waiting", "unknown"]
    assert default.hidden_idle == 1
    assert len(select(sessions, Filters(include_idle=True)).sessions) == 4
    asked = select(sessions, Filters(states=("idle",)))
    assert ([s.id for s in asked.sessions], asked.hidden_idle) == (["idle"], 0)


def test_subagents_are_left_out_unless_asked_for():
    sessions = [_session("a"), _session("b", parent_id="a"), _session("c", "idle", parent_id="a")]
    default = select(sessions, Filters())
    assert ([s.id for s in default.sessions], default.hidden_idle) == (["a"], 0)
    asked = select(sessions, Filters(subagents=True))
    assert ([s.id for s in asked.sessions], asked.hidden_idle) == (["a", "b"], 1)


def test_filters_combine():
    sessions = [
        _session("a", cwd="/w/App/src", repo="/w/App"),
        _session("b", cwd="/w/App/docs", repo="/w/App"),
        _session("c", cwd="/w/other/src", repo="/w/other"),
        _session("d", "idle", cwd="/w/other", repo="/w/other"),
        _session("e"),
    ]
    picked = select(sessions, Filters(repo="/w/App", project="APP\\src"))
    assert [s.id for s in picked.sessions] == ["a"]
    assert picked.hidden_idle == 0


def test_find():
    sessions = [
        _session("abc-1"),
        _session("abc-2"),
        _session("abc", tool="codex"),
        _session("xyz"),
    ]
    assert find(sessions, "xy").id == "xyz"
    assert find(sessions, "abc").tool == "codex"  # exact beats prefix
    assert find(sessions, "claude:abc-1").id == "abc-1"
    assert find(sessions, "codex:xyz") is None
    assert find(sessions, "nope") is None
    with pytest.raises(AmbiguousError) as exc:
        find(sessions, "claude:abc")
    assert [s.id for s in exc.value.candidates] == ["abc-1", "abc-2"]


@pytest.mark.parametrize("ref", ["", "claude:"])
def test_an_empty_reference_never_matches(ref):
    assert find([_session("only")], ref) is None


def test_the_same_id_open_twice_is_ambiguous():
    with pytest.raises(AmbiguousError):
        find([_session("a", pid=1), _session("a", pid=2)], "a")


def test_short_ids_resolve():
    sessions = [_session("0123456789a"), _session("0123456789b"), _session("ffffffffffff")]
    short = short_ids(sessions)
    assert short["ffffffffffff"] == "ffffffff"
    for s in sessions:
        assert find(sessions, short[s.id]) is s


def test_a_crashing_provider_does_not_hide_the_others():
    class Broken(Provider):
        name = "broken"

        def sessions(self):
            raise RuntimeError("boom")

    class Working(Provider):
        name = "working"

        def sessions(self):
            return [_session("a", "idle"), _session("b", "waiting")]

    snapshot = collect([Broken(), Working()])
    assert [s.id for s in snapshot.sessions] == ["b", "a"]
    assert snapshot.warnings == ["broken: listing failed (RuntimeError: boom)"]
