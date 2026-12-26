# Hook Adapters

`adapters/` holds the hooks that do not use
[agent-hook-kit](../../../agent-hook-kit/README.md) yet, all of them for Claude Code only:
`adapters/claude/<hook id>.py` for `block_large_read`, `inject_env_vars`,
`long_run_collector`, `long_run_statement_collector`, `task_tracker_session`,
`summarize_read`, `summarize_webfetch`, `translate_prompt`, `recommend_skills`,
`skill_usage_tracker` and `skill_enquete_stop`, each built to
`hooks/generated/claude/<hook id>.py`. Every other hook has one body for all agents,
`hooks/scenarios/<id>/body.py`, and nothing here. New hooks are written that way too.

The shared helpers live in `adapters/claude/common/` and `hooks/common/` and must be
imported as functions (`from .common.runtime import init_hook_context`), because the builder
flattens every inlined module into one namespace. Paths follow `hooks/common/paths.py`: the
hook's own `config/`, `.env`, `state/` and `logs/` sit next to the installed file
(`hook_dir()`), and project content is resolved with `resolve_project_dir(cwd)`.

`hook.yaml` owns which hook is built for which agent. Edit the sources first; the builder
then produces the matching generated artifacts.
