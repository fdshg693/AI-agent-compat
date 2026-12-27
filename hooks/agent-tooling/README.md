# Agent Tooling

Portable Python package for agent context discovery and cross-tool hook
artifacts. It holds what each hook does; the input and output formats of the AI
tools belong to [agent-hook-kit](../agent-hook-kit/README.md).

## Layout

- `agent_tooling/core/` contains tool-independent path normalization, command
  parsing, and other side-effect-free helpers.
- `agent_tooling/sources/` holds the stateless context source collectors used
  by the context check: applicable `AGENTS.md` files and scoped Claude Rules.
- `agent_tooling/checks/` holds the advisory coverage check that reads the
  staged Git index and builds the report rendered by `agent-context-check`.
- `agent_tooling/hooks/` contains the independent hook scenarios (written with
  `agent-hook-kit`), the build entry point, and tracked generated artifacts.
- `tests/` contains unit tests that do not start an agent application.

`nested_agents_md` reads only `AGENTS.md` candidates. `scoped_rules` reads only
`.claude/rules/**/*.md` files. `agent_sessions` reads no files: it registers
run/end/CWD in the per-user session registry. `agent_mailbox` reads the global
settings of the device and asks the agent-mailbox API what arrived. `protect_generated` reads
`.agents/protect-generated.json`. These are independent input contracts.

## Install From A Checkout

From a checkout:

```text
uv tool install --editable agent-compat/hooks/agent-tooling
```

For an installed or packaged copy, install the package with your Python tool
manager and invoke the command directly:

```text
uv tool install agent-tooling
agent-context-check --staged
```

For a locally built wheel, pass its path instead, for example
`uv tool install /path/to/agent_tooling-0.1.0-py3-none-any.whl`.

When using this repository's checkout, prefer `uv run --project agent-compat/hooks/agent-tooling`
so the command resolves against the workspace package without a global install.

The generated hook artifacts are distributable package data. They are
installed and registered by `skill-tools hooks install`, which reads
`agent_tooling/hooks/generated/catalog.json` through the repository-root
`repo-hooks.yaml` (see `maintenance/docs/hook-distribution.md`). Generated files
are not hand-edited.

## Commands

| Command               | Purpose                                                                             | Entry module           |
| --------------------- | ----------------------------------------------------------------------------------- | ---------------------- |
| `agent-context-check` | Advisory list of context sources for staged changes or one explicitly selected file | `agent_tooling/cli.py` |

## Agent Sessions

The `agent_sessions` hook scenario registers AI agent sessions in a per-user
registry. To list them, use [agent-live](../../sessions/agent-live/README.md),
which also reads the records that the tools keep themselves
(`agent-live --prune` removes leftovers of crashed sessions).

The registry is a contract that `agent-live` reads; change both sides together
(`agent_tooling/core/sessions.py` and `agent_live/providers/registry.py`):

- One JSON file per session, `<agent>-<session id>-<16 hex digits>.json`, with
  `schema`, `agent`, `session_id`, `pid`, `pid_source`, `cwd`, `started_at`,
  `last_seen` and `hook_event`. A start creates it and an end deletes it.
- `pid_source` is `agent` (an ancestor of the hook), `host` (a server that runs
  every session) or `unknown` (`pid` is `0`).
- Writers hold an exclusive lock on `<file>.lock`. Lock files are never deleted.

| Variable             | Used by            | Purpose                                                           | Default                                                                                                                                        |
| -------------------- | ------------------ | ----------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `AGENT_SESSIONS_DIR` | hook, `agent-live` | Registry directory                                                | `%TEMP%\agent-sessions` on Windows; `$XDG_RUNTIME_DIR/agent-sessions`, `$XDG_CACHE_HOME/agent-sessions`, or `~/.cache/agent-sessions` on POSIX |
| `AGENT_SESSIONS_TTL` | `agent-live`       | Seconds after which an entry with an unknown PID counts as closed | `43200` (12 hours)                                                                                                                             |

## Development

```text
just --justfile agent-compat/hooks/agent-tooling/justfile generate
just --justfile agent-compat/hooks/agent-tooling/justfile generate-check
just --justfile agent-compat/hooks/agent-tooling/justfile rules-check
just --justfile agent-compat/hooks/agent-tooling/justfile test
```

The existing hook regeneration job is intentionally the only automatic hook
job. Context checks are advisory commands and are not registered in
`lefthook.yml`.

## Context Check

After staging a commit, inspect the context sources that may need review:

```text
uv run --project agent-compat/hooks/agent-tooling agent-context-check --staged
uv run --project agent-compat/hooks/agent-tooling agent-context-check --staged --format json
```

After installing the package, the equivalent command is
`agent-context-check --staged`. Changed paths come only from the Git index;
unstaged and untracked paths are intentionally excluded. Listed context source
files are read from the working tree so their current contents can be reviewed.
The command reports candidates, not required updates: read each listed
`AGENTS.md` or Claude Rule and decide
whether the implementation has diverged from it. The command exits successfully
when candidates exist or do not exist. Git errors and malformed Claude Rule
frontmatter are reported on stderr with a non-zero exit code.

In an external project, use any applicable `AGENTS.md` immediately as project
guidance. If the project has no `.claude/rules/` directory, the Claude Rule
source is simply empty; no placeholder Rule is needed.

Claude Rules with a `paths` frontmatter list are matched using the same
repository-relative POSIX glob semantics as the hooks. A Rule with no `paths`
key is reported once as `always`; an empty or malformed `paths` value is an
error. `AGENTS.override.md` takes precedence over `AGENTS.md` in the same
directory.

### Explain a file path

Use `explain` to inspect context candidates for a file without staging it:

```text
uv run --project agent-compat/hooks/agent-tooling agent-context-check explain src/app.py
uv run --project agent-compat/hooks/agent-tooling agent-context-check explain C:/work/project/src/app.py --format json
```

Relative paths are resolved from the invocation directory and reported relative
to the discovered Git root. Absolute paths are also accepted. The command works
for unstaged files and files that do not exist yet, but rejects directories,
paths outside the repository, and symlinks that resolve outside it. External
symlink targets under `.claude/rules/` are also rejected before their contents
are read. Git is used to discover the repository root; invoking from outside a
Git worktree is an error. The report gives the source path, scope, and matching
reason for each candidate. It is advisory only: it does not reproduce a
specific AI tool's injection order, precedence, or final prompt. The existing
`--staged` mode and its JSON shape are unchanged.
