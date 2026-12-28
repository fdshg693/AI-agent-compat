# Hook Scenarios

`scenarios/` contains independent hook behaviors, not generated scripts. Each behavior gets exactly one directory under this
folder. The existing `nested_agents_md/` scenario continues to read and inject
`AGENTS.md`; the `scoped_rules/` scenario reads Claude Rules; the
`agent_sessions/` scenario writes/removes session entries in the registry and
injects nothing.

Every scenario also has a `hook.yaml` (distribution and registration
metadata, see `../AGENTS.md`) and a `body.py` written with `agent-hook-kit`, which
is the whole hook for every agent; what differs per agent is in the `SETTINGS` of
the body. Claude-only hooks such as `block_large_read` are written the same way.
Some have a seed template too (e.g. `inject_env_vars.yaml`).

Each `definition.py` declares:

- `SCENARIO_ID`: stable identifier used by the common model.
- `RULES_DIRECTORY`: repository-relative Claude Rule root.
- `FILE_REGEXES`: optional Python `re` expressions applied after Rule glob
  matching.

Among the scenarios, only `scoped_rules` uses the Rule fields above.
`RULES_DIRECTORY` is also the Rule root for `agent-context-check`, which lists
Rules through `scoped_rules/discovery.py::rule_paths`. Rule `paths` values are
Claude Rule glob/file patterns and must not contain scenario-specific regular
expressions. The builder matches each expression with `re.fullmatch` against a
repository-relative POSIX path. Anchors are therefore optional, `re.search` is
not used, an empty tuple disables the extra filter, and multiple expressions are
combined with AND semantics. Invalid expressions fail validation.

The scoped-rules discovery reads only concrete touched paths supplied by an
agent target, so a matching Rule can apply to a not-yet-existing Add File path.
Each Rule is given once per agent, recorded with the kit's `Once` under its path
and body fingerprint, and again after a compaction. Only what fits into the
message is recorded (`agent_tooling/core/new_texts.py`).

The `agent_sessions/` scenario declares `SCENARIO_ID = "agent_sessions"`, the
normalized actions `start`/`end`/`cwd`/`heartbeat`, and the entry fields
(`schema`/`agent`/`session_id`/`pid`/`pid_source`/`cwd`/`started_at`/
`last_seen`/`hook_event`). `registry.apply_event` maps an event to
`agent_tooling/core/sessions.py` and is fail-open. Only `start` creates a file;
`cwd`/`heartbeat` update an existing file; `end` removes it. The `pid_source`
(`agent`/`host`/`unknown`) decides whether liveness is PID-based or falls back
to the `last_seen` grace window.

The `agent_mailbox/` scenario asks the agent-mailbox API once at the start of a
session and describes what arrived: `settings.py` (global settings of the
device), `place.py` (repository, submodules, branch), `check.py` (the request
and what to do when it fails) and `text.py` (the line for the user and the
context for the agent). `check.check_inbox` returns a `Notice` or `None` and
never raises. The first two, the cleaning of texts and the wording of
addressees and times repeat the rules of the CLI in `tools/agent-mailbox`; both
sides test the same inputs.
