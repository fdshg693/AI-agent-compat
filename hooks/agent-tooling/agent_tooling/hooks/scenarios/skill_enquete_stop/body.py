"""Before the turn ends, have Claude answer a survey about the skills it used.

The skills are those ``skill_usage_tracker`` recorded. A skill is done when
``<skill>/enquete/<session_id>.md`` exists; for the others the agent is told to write it.

``Stop.continued`` cannot end the loop: it is the same for "just told" and "still not done".
The state file counts the attempts instead, and after ``SKILL_ENQUETE_MAX_ATTEMPTS`` the hook
gives up and tells the user. That stays below Claude Code's own limit of 8.

環境変数（省略可）:
- `SKILL_ENQUETE_MAX_ATTEMPTS` 1 つのセッションで何回まで促すか（既定 3）。
- `HOOK_LOG`                   結果を配置先の `logs/skill_enquete_stop/` に書き出すか（既定 false。
                               配置先の `.env` にも書ける）。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from agent_hook_kit import Continue, Hook, Stop, TellUser

from agent_tooling.hooks.common.env import env_int
from agent_tooling.hooks.common.hook_log import debug_log
from agent_tooling.hooks.common.paths import hook_dir
from agent_tooling.hooks.common.skill_enquete_state import load_state, save_state, state_path

DEFAULT_MAX_ATTEMPTS = 3

QUESTIONS = (
    "今回のタスクでこのスキルはどの程度役に立ちましたか？期待していた内容とズレはありましたか？",
    "指示・説明・手順の中で分かりにくかった点、迷った点、無駄だと感じた点はありましたか？",
    "次回このスキルをもっと使いやすくするための改善案があれば教えてください。",
)

hook = Hook("skill_enquete_stop")


@hook.stop()
def ask_for_answers(event: Stop) -> Continue | TellUser | None:
    with debug_log(hook.id) as log:
        log["stop_hook_active"] = event.continued
        if not event.session_id:
            log["reason"] = "no session_id in payload"
            return None
        state_file = state_path(hook_dir(), event.session_id)
        state = load_state(state_file)
        pending = find_pending(state["skills"], event.session_id)
        names = [item["name"] for item in pending]
        log.update(tracked_skills=list(state["skills"]), pending_skills=names)
        if not pending:
            log["reason"] = "no survey is pending"
            return None

        max_attempts = env_int("SKILL_ENQUETE_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS)
        if state["stop_attempts"] >= max_attempts:
            log["reason"] = "max attempts reached"
            return TellUser(
                "[skill-enquete] 未回答のスキルアンケートが残っていますが、"
                f"最大試行回数({max_attempts}回)に達したため今回は諦めます: {', '.join(names)}"
            )
        state["stop_attempts"] += 1
        save_state(state_file, state)
        log.update(reason="blocked: pending skill enquete", attempt=state["stop_attempts"])
        return Continue(build_message(pending, event.session_id))


def find_pending(skills: dict[str, object], session_id: str) -> list[dict[str, str]]:
    pending = []
    for name, info in sorted(skills.items()):
        folder = info.get("dir") if isinstance(info, dict) else None
        if not isinstance(folder, str) or not folder:
            continue
        target = Path(folder) / "enquete" / f"{session_id}.md"
        if not target.is_file():
            pending.append({"name": name, "target": target.as_posix()})
    return pending


def build_template(skill_name: str, session_id: str) -> str:
    timestamp = datetime.now().astimezone().isoformat()
    questions_block = "\n\n".join(
        f"### Q{i}. {q}\n(ここに回答)" for i, q in enumerate(QUESTIONS, start=1)
    )
    return (
        "---\n"
        f"skill: {skill_name}\n"
        f"session_id: {session_id}\n"
        f"date: {timestamp}\n"
        "---\n\n"
        f"{questions_block}\n"
    )


def build_message(pending: list[dict[str, str]], session_id: str) -> str:
    lines = [
        "[skill-enquete] このセッションで使用したスキルのうち、frontmatterに "
        "`auto-enquete: true` が設定されているものについて、使い心地アンケートに"
        "回答してください。",
        "各スキルにつき、下記の保存先パスへ Write ツールで新規Markdownファイルを"
        "作成し、テンプレートの `(ここに回答)` を実際の回答に置き換えて保存して"
        "ください。プレースホルダのまま残さないこと。ユーザーへの確認は不要です。",
        "全て保存し終えたら、通常どおり応答を終了してください。",
        "",
    ]
    for item in pending:
        lines += [
            f"## スキル: {item['name']}",
            f"保存先（このパスへWriteで新規作成）: {item['target']}",
            "",
            "テンプレート:",
            "```markdown",
            build_template(item["name"], session_id),
            "```",
            "",
        ]
    return "\n".join(lines)
