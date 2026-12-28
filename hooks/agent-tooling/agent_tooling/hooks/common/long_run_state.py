"""The state and the log that ``long_run_collector`` and ``long_run_statement_collector`` share.

Both files are in ``state/long_run/`` next to the installed hooks, one pair per session:

- ``<timestamp>-<session_id>.json``: ``weighted_count`` (calls since the last question to the
  user; a failure counts ``FAILURE_WEIGHT``), ``failure_streak`` (failures in a row) and
  ``transcript_offset`` (the transcript lines already searched for statements).
- ``<timestamp>-<session_id>.jsonl``: one object per line, whose ``type`` is ``read_file``,
  ``command``, ``tool_call``, ``ask_user_question`` or ``statement``.

The timestamp is that of the session's first entry, so that a listing is in time order; a
resumed session keeps its files. Reading never raises: a missing or broken file counts as
"nothing recorded yet".
"""

import json
from datetime import datetime
from pathlib import Path

LONG_RUN_STATE_SUBDIR = ("state", "long_run")
TIMESTAMP_FORMAT = "%Y%m%dT%H%M%S"

SUCCESS_WEIGHT = 1
FAILURE_WEIGHT = 3


def _state_dir(hooks_dir):
    return Path(hooks_dir).joinpath(*LONG_RUN_STATE_SUBDIR)


def _find_existing_stem(state_dir, session_id):
    """Return this session's existing `<timestamp>-<session_id>` stem, if
    any file was already written for it, so a resumed session reuses its
    original timestamp instead of minting a new one. `None` for a session
    seen for the first time. Never raises -- a missing/unreadable state dir
    just means no existing file was found.
    """
    try:
        for path in state_dir.glob(f"*-{session_id}.json"):
            return path.stem
    except OSError:
        pass
    return None


def session_paths(hooks_dir, session_id):
    """``(state file, log file)`` of the session."""
    state_dir = _state_dir(hooks_dir)
    stem = _find_existing_stem(state_dir, session_id)
    if stem is None:
        stem = f"{datetime.now().strftime(TIMESTAMP_FORMAT)}-{session_id}"
    return state_dir.joinpath(f"{stem}.json"), state_dir.joinpath(f"{stem}.jsonl")


def load_state(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    weighted_count = data.get("weighted_count")
    if not isinstance(weighted_count, int):
        weighted_count = 0
    failure_streak = data.get("failure_streak")
    if not isinstance(failure_streak, int):
        failure_streak = 0
    transcript_offset = data.get("transcript_offset")
    if not isinstance(transcript_offset, int):
        transcript_offset = 0
    return {
        "weighted_count": weighted_count,
        "failure_streak": failure_streak,
        "transcript_offset": transcript_offset,
    }


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def append_log(path, record):
    """Best-effort append of one JSON-line record. Never raises."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        record = dict(record)
        record.setdefault("ts", datetime.now().astimezone().isoformat())
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str))
            f.write("\n")
    except Exception:
        pass


def record_and_maybe_nudge(
    hooks_dir, session_id, entry, *, weighted_threshold, failure_streak_threshold
):
    """Log one tool call and update both counters.

    ``entry`` is the line for the log; its ``type`` and ``success`` drive the counters. A
    question to the user sets both to zero. Returns ``(weighted_count, failure_streak, text or
    None)``. A counter that reached its threshold starts over; the caller passes the text on.
    """
    state_file, log_file = session_paths(hooks_dir, session_id)
    append_log(log_file, entry)

    state = load_state(state_file)
    if entry["type"] == "ask_user_question":
        state["weighted_count"] = 0
        state["failure_streak"] = 0
        save_state(state_file, state)
        return 0, 0, None

    if entry["success"]:
        state["weighted_count"] += SUCCESS_WEIGHT
        state["failure_streak"] = 0
    else:
        state["weighted_count"] += FAILURE_WEIGHT
        state["failure_streak"] += 1

    weighted_count = state["weighted_count"]
    failure_streak = state["failure_streak"]

    triggers = []
    if failure_streak >= failure_streak_threshold:
        triggers.append("failure_streak")
        state["failure_streak"] = 0
    if weighted_count >= weighted_threshold:
        triggers.append("weighted_threshold")
        state["weighted_count"] = 0

    save_state(state_file, state)

    if not triggers:
        return weighted_count, failure_streak, None

    message = nudge_message(
        triggers,
        failure_streak_threshold=failure_streak_threshold,
        weighted_threshold=weighted_threshold,
        failure_streak=failure_streak,
    )
    return weighted_count, failure_streak, message


def nudge_message(triggers, failure_streak_threshold, weighted_threshold, failure_streak):
    parts = []
    if "failure_streak" in triggers:
        parts.append(
            f"⚠️ ツール呼び出しの失敗が{failure_streak}回連続しました"
            f"（閾値{failure_streak_threshold}）。同じ失敗コマンドをリトライし続けるループに"
            "陥っていないか確認してください。\n"
            "1. ユーザーに状況を確認・質問すべきではないか（AskUserQuestionツールの使用を検討）\n"
            "2. コマンドの実行・結果取得自体をサブエージェント（Agentツール）に任せるべきではないか"
        )
    if "weighted_threshold" in triggers:
        parts.append(
            "⚠️ 直近のAskUserQuestion（ユーザーへの質問）以降の操作量"
            f"（成功+{SUCCESS_WEIGHT}・失敗+{FAILURE_WEIGHT}で加算）が閾値{weighted_threshold}"
            "に達しました。一度立ち止まり、次を自己点検してください。\n"
            "1. 状況は順調に進んでいるか（当初の目的からズレていないか）\n"
            "2. ユーザーに確認・質問すべき内容はないか（AskUserQuestionツールの使用を検討）\n"
            "3. 対応スコープを必要以上に広げていないか\n"
            "4. 定型作業や調査はサブエージェント（Agentツール）に任せるべきではないか"
        )
    parts.append(
        "上記を踏まえた上で、このまま作業を続けるか、ユーザーに確認するかを判断してください。"
    )
    return "\n\n".join(parts)
