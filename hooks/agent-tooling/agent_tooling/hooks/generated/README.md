# Generated Hook Outputs

This directory contains tracked, distributable hook artifacts produced by
`agent_tooling/hooks/build/build.py`, which runs the builder of `agent-hook-kit`
with the settings in `agent-hook-kit.toml`. Each agent may have a `nested_agents_md`
artifact for AGENTS injection, a `scoped_rules` artifact for Claude Rules, and
an `agent_sessions` artifact that registers the session in the per-user
registry, and an `agent_mailbox` artifact that tells which work requests arrived. `claude/` additionally holds the Claude-only hooks (formerly kept in
`.claude/hooks/*.py`), one self-contained file per hook id. Every file in
`claude/` carries guards before its imports: when started by GitHub Copilot CLI
(`COPILOT_CLI=1`) or Cursor (`CURSOR_VERSION` set) and `CLAUDECODE` is unset or
empty, or by Grok Build (`GROK_HOOK_EVENT` set, whatever `CLAUDECODE` is), it exits 0
without output. So under `grok` no hook runs, `protect_generated` included. Do not edit files here by hand. Change the hook's
source and rebuild instead.

The build manifest is the complete output set. A build removes stale files
under `generated/` that are not listed in that manifest, so an artifact is
valid only when it can be reproduced from source and target inputs.

The generated Python files must be self-contained with respect to the package:
stdlib imports may remain, but relative, `agent_tooling.*` and `agent_hook_kit.*`
imports must be inlined.
Third-party imports may remain only when `hook.yaml` declares them: `dependencies`
(the build writes them as a PEP 723 block right after the shebang; run with
`uv run --script`) or `project_imports` for a `runner: uv-project` hook. The build
writes Kilo's TypeScript plugin from `kilo/bridge.ts` of `agent-hook-kit`, with the
hook's events and tools filled in.

## `catalog.json`

`catalog.json` aggregates every `scenarios/<id>/hook.yaml` together with the
build's file list. Installers such as `skill-tools hooks` read it (located via
the repository's `repo-hooks.yaml`) instead of walking this tree.

- `schemaVersion`: 2. Version 1 had no `onError`.
- `hooks[]`: `id`, `description`, `distributable`, `requiresTools`, `agents`.
- `agents.<agent>`: `runner` (`python` / `uv-script` / `uv-project`), `main`
  (the `installPath` that is registered or, for Kilo, the TS plugin),
  `files[]` and `seedFiles[]` (`path` relative to this directory,
  `installPath` relative to the install directory), `dependencies` (PEP 723),
  `registrations[]` (event, matcher and tool-specific options, never a
  command string: the installer builds it from where it placed `main`), and
  `onError` (`pass` / `deny`: whether the hook blocks when it fails. With `pass`
  the installer registers a command that does not block when the file is missing).

Seed files are configuration templates copied to
`<agent>/seed/<hook id>/`. An installer places them only when the destination
does not exist yet.

## `sourcemap.json`

`sourcemap.json` says where every line of the generated files came from, so a
fix made to an installed hook can be carried back to the sources it was built
from (`skill-tools hooks upstream`). It is a separate file because the catalog
is validated strictly: a new catalog key would make older installers reject
every hook.

- `schemaVersion`: raise it whenever the shape below changes.
- `build` / `check`: commands that rebuild generated/ and check it, run from
  the source root (the repository whose `registry/repo-hooks.yaml` points at
  `catalog.json`).
- `files[]`: one record per catalog `files[]` / `seedFiles[]` path (same
  `path`, relative to this directory). Files that are not UTF-8 text are left
  out.
- `files[].segments[]`: consecutive line ranges `start`..`end` (1-based,
  inclusive) that cover the file without gaps or overlap. `source` is relative
  to the source root. A range with `sourceStart`..`sourceEnd` copies those
  source lines one for one; `kind` is `inlined` (a module pulled in by import)
  or `seed`. Lines of
  `agent-hook-kit`, the Kilo bridge included, are `inlined` too and point into its folder. Ranges
  without them were written by the builder and point at `build.py`: `imports`
  (stdlib and third-party imports merged from every module; an edit there has
  no single place to go back to), `build` (shebang, markers, the guards, the entry,
  blank lines the formatter added) and `formatted` (a line the formatter
  rewrote). Source lines the builder drops, such as imports and inlined
  modules' docstrings, appear as gaps between one source's ranges.

`generate-check` compares it like every other generated file.
