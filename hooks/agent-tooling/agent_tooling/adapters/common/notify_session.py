"""セッションごとの通知を出す・消す（claude・codex・kilo の `notify`）。戻り値はログ・テスト用。"""

from __future__ import annotations

import os

from agent_tooling.notify import (
    format_title,
    mac_helper_app,
    notify_post,
    notify_remove,
    shorten_home,
)


def remove_session_notification(
    session_id: str, helper_name: str, *, timeout: float | None = None
) -> dict:
    """`session_id` の通知を消す。`timeout` は渡されたときだけヘルパーに伝える。"""
    if timeout is None:
        result = notify_remove(session_id, helper_app=mac_helper_app(helper_name))
    else:
        result = notify_remove(session_id, helper_app=mac_helper_app(helper_name), timeout=timeout)
    return {"action": "remove", "result": result}


def post_session_notification(
    built: tuple[str, str, str] | None, session_id: str, cwd: str, helper_name: str
) -> dict:
    """`built`（ラベル・本文・音）の通知を出す。None なら何もしない。`cwd` が空ならカレントを使う。"""
    if built is None:
        return {"action": "none"}
    label, body, sound = built
    cwd = cwd or os.getcwd()
    result = notify_post(
        format_title(label, cwd),
        shorten_home(cwd),
        body,
        sound=sound,
        notification_id=session_id,
        helper_app=mac_helper_app(helper_name),
    )
    return {"action": "post", "result": result}
