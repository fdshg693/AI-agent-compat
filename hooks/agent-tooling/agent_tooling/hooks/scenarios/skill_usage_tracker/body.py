"""Record which skills with ``auto-enquete: true`` a session used, for ``skill_enquete_stop``.

A skill is used when the Skill tool runs it, or when its SKILL.md is read (``recommend_skills``
names skills by path). The record is ``state/skill_usage/<session_id>.json`` next to the
installed hook. What cannot be resolved is not recorded.

環境変数（省略可。配置先の `.env` にも書ける）:
- `HOOK_LOG` 結果を配置先の `logs/skill_usage_tracker/` に書き出すか（既定 false）。
"""

from __future__ import annotations

from pathlib import Path

import yaml

from agent_hook_kit import AfterTool, Hook
from agent_hook_kit.claude import claude_read, claude_skill

from agent_tooling.hooks.common.hook_log import debug_log
from agent_tooling.hooks.common.paths import hook_dir, resolve_project_dir
from agent_tooling.hooks.common.skill_enquete_state import load_state, save_state, state_path
from agent_tooling.hooks.common.skill_frontmatter import find_skill_dir_by_name, read_frontmatter

hook = Hook("skill_usage_tracker")


@hook.after_tool()
def track(event: AfterTool) -> None:
    with debug_log(hook.id) as log:
        log["tool_name"] = event.tool_name
        if not event.session_id:
            log["reason"] = "no session_id in payload"
            return
        skill_md = used_skill_md(event)
        if skill_md is None:
            log.update(reason="no SKILL.md behind this call", skill=claude_skill(event))
            return
        log["path"] = str(skill_md)
        frontmatter = read_frontmatter(skill_md)
        if frontmatter is None:
            log["reason"] = "no/invalid frontmatter"
            return
        if frontmatter.get("auto-enquete") is not True:
            log["reason"] = "auto-enquete not enabled"
            return

        name = frontmatter.get("name")
        name = name.strip() if isinstance(name, str) else ""
        name = name or skill_md.parent.name
        state_file = state_path(hook_dir(), event.session_id)
        state = load_state(state_file)
        log["reason"] = "already recorded" if name in state["skills"] else "recorded"
        log["skill"] = name
        state["skills"][name] = {"dir": skill_md.parent.resolve().as_posix()}
        save_state(state_file, state)


def used_skill_md(event: AfterTool) -> Path | None:
    read = claude_read(event)
    if read is not None:
        return resolve_skill_md_for_read(read.path)
    skill = claude_skill(event)
    if skill is None:
        return None
    # "plugin:skill" -> the skill's own name.
    name = skill.split(":")[-1].strip()
    folder = find_skill_dir_by_name(name, load_roots(resolve_project_dir(event.cwd)))
    return folder / "SKILL.md" if folder else None


def load_roots(project_dir: Path, config_path: Path | None = None) -> list[Path]:
    """The ``roots`` of ``config/skill_usage_tracker.yaml``, then always ``~/.claude/skills``."""
    if config_path is None:
        config_path = hook_dir() / "config" / f"{hook.id}.yaml"
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        data = None
    configured = data.get("roots") if isinstance(data, dict) else None
    names = configured if isinstance(configured, list) else []
    unique = dict.fromkeys(name for name in names if isinstance(name, str) and name.strip())
    return [*(project_dir / name for name in unique), Path.home() / ".claude" / "skills"]


def resolve_skill_md_for_read(file_path: str) -> Path | None:
    path = Path(file_path)
    if path.name != "SKILL.md":
        return None
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    return resolved if resolved.is_file() else None
