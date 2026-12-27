"""Which texts go into one message, and what is left for the next."""

from __future__ import annotations

from agent_tooling.core.new_texts import render_new_texts


class Reader:
    def __init__(self) -> None:
        self.keys: set[str] = set()

    def claim(self, key: str) -> bool:
        new = key not in self.keys
        self.keys.add(key)
        return new

    def next(self, **texts: str) -> str | None:
        return render_new_texts(texts.items(), "H", 10, "(cut)", self.claim)


def test_a_text_is_given_once():
    reader = Reader()
    assert reader.next(a="aaa", b="bbb") == "H\n\naaa\nbbb"
    assert reader.next(a="aaa", b="bbb") is None
    assert reader.next(a="aaa", b="bbb", c="ccc") == "H\n\nccc"


def test_what_did_not_fit_comes_with_the_next_message():
    reader = Reader()
    texts = {"a": "a" * 6, "b": "b" * 6, "c": "c"}
    assert reader.next(**texts) == "H\n\naaaaaa\n(cut)"
    assert reader.next(**texts) == "H\n\nbbbbbb\nc"
    assert reader.next(**texts) is None


def test_a_text_over_the_limit_alone_is_reported_once_and_holds_nothing_back():
    reader = Reader()
    texts = {"a": "a" * 11, "b": "b"}
    assert reader.next(**texts) == "H\n\n(cut)"
    assert reader.next(**texts) == "H\n\nb"
    assert reader.next(**texts) is None


def test_the_limit_itself_still_fits():
    assert Reader().next(a="a" * 10) == "H\n\n" + "a" * 10


def test_no_texts():
    assert Reader().next() is None
