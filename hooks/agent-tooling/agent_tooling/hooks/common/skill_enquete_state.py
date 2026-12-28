"""The state that ``skill_usage_tracker`` writes and ``skill_enquete_stop`` reads.

One file per session, ``state/skill_usage/<session_id>.json`` next to the installed hooks: the
skills used (name -> its folder), and ``stop_attempts``, how often the Stop hook has asked for
the surveys. A missing or broken file counts as "nothing recorded yet".
"""

import json
from pathlib import Path

ENQUETE_STATE_SUBDIR = ("state", "skill_usage")


def state_path(hooks_dir, session_id):
    return Path(hooks_dir).joinpath(*ENQUETE_STATE_SUBDIR, f"{session_id}.json")


def load_state(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"skills": {}, "stop_attempts": 0}
    if not isinstance(data, dict):
        return {"skills": {}, "stop_attempts": 0}
    skills = data.get("skills")
    if not isinstance(skills, dict):
        skills = {}
    stop_attempts = data.get("stop_attempts")
    if not isinstance(stop_attempts, int):
        stop_attempts = 0
    return {"skills": skills, "stop_attempts": stop_attempts}


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
