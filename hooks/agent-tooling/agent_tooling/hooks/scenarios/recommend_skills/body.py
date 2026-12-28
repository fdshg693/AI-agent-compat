"""Name the skills that may help with a prompt, picked by a model.

``config/recommend_skills.yaml`` next to the installed hook lists ``roots``, folders of the
repository to search for SKILL.md files. Skills of plugins that are not enabled count too, so
the model gets paths to read, not names for the Skill tool.

The names and descriptions go to the model in batches at the same time, one run of the ``aim``
CLI per batch. A batch that fails (no API key, unknown model, timeout) is only logged, and the
skills found in the others are still named. Batches beyond the concurrency limit wait for a
free slot, so ``TOTAL_TIMEOUT`` bounds the whole hook below the ``timeout`` in hook.yaml.

環境変数（すべて省略可）:
- `AIM_SKILL_RECOMMEND_MODEL`            aim のモデル略記。未設定なら、その PC の `models.json` の
                                         default を使う。一覧に無い略記なら、何も提示しない。
- `AIM_SKILL_RECOMMEND_BATCH_SIZE`       1 回の呼び出しに含めるスキルの数（既定 30）。
- `AIM_SKILL_RECOMMEND_MAX_CONCURRENCY`  同時に呼び出す数（既定 4）。
- `AIM_SKILL_RECOMMEND_TIMEOUT`          1 回を待つ秒数（既定 45）。全体の上限（75 秒）の残りが
                                         これより短ければ、残りの秒数で打ち切る。
- `AIM_SKILL_RECOMMEND_MAX_PROMPT_CHARS` 送るプロンプトの上限。超えた分は末尾を切り捨てる（既定 4000）。
- `AIM_SKILL_RECOMMEND_MAX_SKILLS`       集めるスキルの上限（既定 300）。
- `HOOK_LOG`                             結果を配置先の `logs/recommend_skills/` に書き出すか
                                         （既定 false。配置先の `.env` にも書ける）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import yaml

from agent_hook_kit import AddContext, Hook, PromptSubmit

from agent_tooling.core.fs_links import find_files
from agent_tooling.hooks.common.aim_client import run_aim
from agent_tooling.hooks.common.env import env_int
from agent_tooling.hooks.common.hook_log import debug_log
from agent_tooling.hooks.common.paths import hook_dir, resolve_project_dir
from agent_tooling.hooks.common.skill_frontmatter import read_frontmatter

DEFAULT_BATCH_SIZE = 30
DEFAULT_MAX_CONCURRENCY = 4
DEFAULT_TIMEOUT = 45
# Seconds for the whole hook. The rest of the 90 seconds in hook.yaml is left for `uv run`.
TOTAL_TIMEOUT = 75
DEFAULT_MAX_PROMPT_CHARS = 4000
DEFAULT_MAX_SKILLS = 300

JUDGE_INSTRUCTIONS = (
    "You are a skill-routing assistant embedded in a coding tool (Claude Code). "
    "You will be given a user's prompt submitted to an AI coding assistant, and "
    "a list of available skills (name + one-line description) that the "
    "assistant could read for extra guidance on this specific task. Decide "
    "which of the listed skills, if any, are plausibly relevant to the user's "
    "prompt -- meaning reading that skill's instructions would likely help "
    "handle this request well. Be selective: most prompts match zero or very "
    "few skills. Only pick a skill when its description clearly matches what "
    "the user is asking for.\n\n"
    "Output ONLY lines in exactly this format, one per relevant skill, no "
    "other text, no markdown, no numbering, no preamble:\n"
    "<skill_name> :: <short reason, one line, same language as the user's prompt>\n\n"
    "Use skill names EXACTLY as given in the list below -- never invent a name "
    "that isn't listed. If no skill is relevant, output exactly NONE."
)

hook = Hook("recommend_skills")


@hook.prompt_submit()
def recommend_skills(event: PromptSubmit) -> AddContext | None:
    deadline = time.monotonic() + TOTAL_TIMEOUT
    with debug_log(hook.id) as log:
        if not event.prompt.strip():
            log["reason"] = "empty prompt"
            return None
        roots = load_roots(log)
        if not roots:
            return None
        if shutil.which("aim") is None:
            log["reason"] = "aim command not found on PATH"
            return None
        warnings: list[str] = []
        log["warnings"] = warnings
        max_skills = env_int("AIM_SKILL_RECOMMEND_MAX_SKILLS", DEFAULT_MAX_SKILLS)
        skills = collect_skills(resolve_project_dir(event.cwd), roots, max_skills, warnings)
        log["skills_found"] = len(skills)
        if not skills:
            log.update(reason="no SKILL.md found under configured roots", roots=roots)
            return None

        model = os.environ.get("AIM_SKILL_RECOMMEND_MODEL", "").strip()
        label = f"aim/{model}" if model else "aim"
        batches = make_batches(
            skills, env_int("AIM_SKILL_RECOMMEND_BATCH_SIZE", DEFAULT_BATCH_SIZE)
        )
        log.update(model=model or "default", batch_count=len(batches))
        answers = judge_all(
            shorten(event.prompt),
            batches,
            model,
            env_int("AIM_SKILL_RECOMMEND_TIMEOUT", DEFAULT_TIMEOUT),
            deadline,
            env_int("AIM_SKILL_RECOMMEND_MAX_CONCURRENCY", DEFAULT_MAX_CONCURRENCY),
            warnings,
        )
        if all(answer is None for answer in answers):
            log["reason"] = "aim CLI failure"
            return None
        found = [skill for answer in answers for skill in answer or []]

        log["recommendations"] = [skill["name"] for skill in found]
        if not found:
            log["reason"] = "no relevant skills"
            return None
        log["reason"] = "recommended"
        return AddContext(
            "[recommend-skills] このプロンプトに関連しそうなスキルを、設定済みの探索範囲"
            "（フック配置先の config/recommend_skills.yaml のroots）からAI "
            f"({label}) が選定しました。Skillツールに登録されていない可能性があるため、"
            "まず対象のSKILL.mdをReadして内容を確認し、実際に関連していれば活用してください:\n\n"
            + "\n".join(
                f"- {skill['path']} ({skill['name']}): {skill['reason']}" for skill in found
            )
        )


def load_roots(log: dict[str, object]) -> list[str]:
    config_path = hook_dir() / "config" / f"{hook.id}.yaml"
    if not config_path.is_file():
        log.update(reason="config not found", path=str(config_path))
        return []
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        log.update(reason="failed to read/parse config", error=str(error))
        return []
    configured = data.get("roots") if isinstance(data, dict) else None
    names = configured if isinstance(configured, list) else []
    roots = [name for name in names if isinstance(name, str) and name.strip()]
    if not roots:
        log["reason"] = "no roots configured"
    return roots


def shorten(prompt: str) -> str:
    limit = env_int("AIM_SKILL_RECOMMEND_MAX_PROMPT_CHARS", DEFAULT_MAX_PROMPT_CHARS)
    return prompt if len(prompt) <= limit else prompt[:limit] + "\n\n[prompt truncated]"


def read_skill(skill_md_path):
    frontmatter = read_frontmatter(skill_md_path)
    if frontmatter is None:
        return None
    description = frontmatter.get("description")
    if not isinstance(description, str) or not description.strip():
        return None
    name = frontmatter.get("name")
    if not isinstance(name, str) or not name.strip():
        name = skill_md_path.parent.name
    return {
        "name": name.strip(),
        "description": description.strip(),
        "path": skill_md_path.as_posix(),
    }


def collect_skills(project_dir, roots, max_skills, warnings):
    by_name = {}
    for root in roots:
        root_path = (project_dir / root).resolve()
        if not root_path.is_dir():
            continue
        for skill_md_path in sorted(find_files(root_path, "SKILL.md")):
            entry = read_skill(skill_md_path)
            if entry is None or entry["name"] in by_name:
                continue
            by_name[entry["name"]] = entry
            if len(by_name) >= max_skills:
                warnings.append(
                    f"skill scan capped at {max_skills}; some SKILL.md files "
                    "under the configured roots were not considered"
                )
                return list(by_name.values())
    return list(by_name.values())


def make_batches(skills, batch_size):
    ordered = sorted(skills, key=lambda s: s["name"])
    return [ordered[i : i + batch_size] for i in range(0, len(ordered), batch_size)]


def build_batch_prompt(prompt_text, batch):
    skills_block = "\n".join(f"- {s['name']}: {s['description']}" for s in batch)
    return (
        f"{JUDGE_INSTRUCTIONS}\n\n"
        f"---\nUser's prompt:\n{prompt_text}\n---\n\n"
        f"Available skills:\n{skills_block}\n---"
    )


def parse_recommendations(response_text, batch):
    by_name = {s["name"]: s for s in batch}
    by_name_lower = {s["name"].lower(): s for s in batch}
    seen = set()
    results = []
    for line in response_text.splitlines():
        line = line.strip().lstrip("-*").strip()
        if "::" not in line:
            continue
        raw_name, _, reason = line.partition("::")
        raw_name = raw_name.strip().strip("`").strip()
        skill = by_name.get(raw_name) or by_name_lower.get(raw_name.lower())
        if skill is None or skill["name"] in seen:
            continue
        seen.add(skill["name"])
        results.append({**skill, "reason": reason.strip() or "(no reason given)"})
    return results


def judge_all(prompt_text, batches, model, timeout, deadline, max_concurrency, warnings):
    """The skills picked from each batch, in order; None for a batch that failed.

    ``deadline`` (``time.monotonic()``) bounds all the batches together.
    """

    def judge_one(batch):
        seconds = min(timeout, deadline - time.monotonic())
        if seconds <= 0:
            warnings.append(f"no time left for a batch of {len(batch)} skills")
            return None
        try:
            # The user's prompt can contain `@path`, which aim must not read as a file.
            text = run_aim(
                model, build_batch_prompt(prompt_text, batch), seconds, expand_paths=False
            )
        except subprocess.TimeoutExpired:
            warnings.append(f"batch of {len(batch)} skills timed out after {seconds:.0f}s")
            return None
        except (RuntimeError, OSError) as error:
            warnings.append(f"aim call failed for a batch of {len(batch)} skills: {error}")
            return None
        return parse_recommendations(text, batch)

    with ThreadPoolExecutor(max_workers=max(1, max_concurrency)) as executor:
        return list(executor.map(judge_one, batches))
