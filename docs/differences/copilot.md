---
type: AI Tool
title: GitHub Copilot と Claude Code の違い
description: Lists only what differs when writing skills, plugins, marketplaces, custom instructions, AGENTS.md, hooks, local logs and custom agents for GitHub Copilot (Copilot CLI, VS Code agent mode, Copilot cloud agent) instead of Claude Code — skill folders under .github/skills, root plugin.json and .github/plugin/marketplace.json, enabledPlugins in .github/copilot/settings.json, copilot-instructions.md and applyTo-scoped .instructions.md files, .github/hooks/*.json and root hooks.json in plugins, session logs under ~/.copilot/session-state, and *.agent.md agents — with links to the format samples in agent-compat/formats/copilot and the knowledge skills that are the source of truth. Use when porting a Claude Code skill, plugin, rule or subagent to GitHub Copilot, or when checking whether a Claude Code mechanism has a Copilot equivalent.
tags: [copilot, claude-code]
generated: { by: claude-opus-5-5, at: 2026-11-10T11:07:41Z }
status: draft
---

# GitHub Copilot と Claude Code の違い

Claude Code を基準に、GitHub Copilot（Copilot CLI・VS Code・Copilot cloud agent）で書き方が変わる点だけを並べる。ホストごとに対応が違うことがあるので、詳細は各節の知識スキルを読む。書式の実物は [formats/copilot](../../formats/copilot/README.md) にある。

## スキル

- **置き場所**: リポジトリの `.github/skills/<name>/SKILL.md`。`.claude/skills/` と `.agents/skills/` も読まれる。個人用（personal skill）の場所は知識スキルに記載がない（未確認）。
- **frontmatter**: `name`（小文字とハイフン、通常はディレクトリ名と同じ）と `description` が必須。任意で `license` と `allowed-tools`。仕様にない独自項目を足しても Copilot は解釈しない前提で書く。サンプル: [SKILL.md](../../formats/copilot/skill/copilot-sample-skill/SKILL.md)。
- **`allowed-tools`**: 項目名は Claude Code と同じだが、目的は「スクリプト実行を確認なしで許可する」こと。`shell`/`bash` を許可すると確認なしで端末コマンドが走る。使えるツール名は GitHub のドキュメントで確認する。
- **呼び出し**: `description` を見て Copilot が関連性を判断して読み込む。CLI では `/skills list` で読み込みを確認できる。明示起動の記法は知識スキルに記載がない（未確認）。
- **`disable-model-invocation`・`!command`**: 相当する仕組みは知識スキルに記載がない（未確認）。
- **配布**: `gh skill preview`・`install`・`update`・`publish` で単体スキルを配れる。

知識スキル: [copilot-writing-skills](../../../skills/plugins/ai-tools-knowledge/skills/copilot-writing-skills/SKILL.md)。基準: [writing-skill](../../../skills/plugins/cc-knowledge/skills/writing-skill/SKILL.md)。

## プラグインとマーケットプレイス

- **マニフェスト**: プラグインルートの `plugin.json`（Claude Code は `.claude-plugin/plugin.json`）。必須は `name` だけ。`agents`・`skills` の既定は `agents/`・`skills/`。`hooks`・`mcpServers`・`lspServers` はファイルパスかインラインで指定する。`.plugin/plugin.json`・`.github/plugin/plugin.json`・`.claude-plugin/plugin.json` も検出されるが、優先順はホストごとに確認が要る。サンプル: [plugin.json](../../formats/copilot/plugin/plugin.json)。
- **同梱できるもの**: agents・skills・commands・hooks・MCP に加えて LSP サーバー（`lsp.json`）。
- **マーケットプレイス**: `.github/plugin/marketplace.json`。トップレベルに `name`・`owner`・`plugins`。`.claude-plugin/marketplace.json` も検出される。サンプル: [marketplace.json](../../formats/copilot/plugin/marketplace.json)。
- **登録と有効化**: CLI は `copilot plugin marketplace add OWNER/REPO` → `copilot plugin install NAME@MARKETPLACE`。リポジトリ単位では `.github/copilot/settings.json` の `extraKnownMarketplaces` と `enabledPlugins` に書く（CLI と cloud agent の両方が読む）。VS Code は `~/.copilot/installed-plugins/` から CLI のプラグインを拾うことがある。
- **パスの記号**: Copilot 形式で `${CLAUDE_PLUGIN_ROOT}` を前提にしない。知識スキルの LSP 例は `${PLUGIN_ROOT}` を使うが、展開されるかはクライアント次第（未確認）。

知識スキル: [copilot-writing-plugins](../../../skills/plugins/ai-tools-knowledge/skills/copilot-writing-plugins/SKILL.md)。基準: [writing-plugins](../../../skills/plugins/cc-knowledge/skills/writing-plugins/SKILL.md)。

## ルール（instructions）

- Claude Code の `.claude/rules/*.md` に当たるのは `.github/instructions/<name>.instructions.md`。frontmatter の `applyTo` に glob（カンマ区切り可）を書く。サンプル: [typescript.instructions.example.md](../../formats/copilot/rule/typescript.instructions.example.md)。
- VS Code では `applyTo` が無いファイルは自動適用されず、手動で添付するものになる。GitHub.com では path-specific instructions を使えるのは cloud agent と code review。片方だけに効かせる `excludeAgent` がある。
- VS Code 専用の frontmatter と GitHub.com 専用の frontmatter は別物として扱う。
- Copilot CLI は Claude Code の `.claude/rules/*.md` も読む。`paths:` の無いものは本文が常に入り、`paths:` のあるものは glob とパスの一覧だけが載って、本文はモデルが必要に応じて読む（実測。[copilot-hooks](../../../skills/plugins/ai-tools-knowledge/skills/copilot-hooks/SKILL.md) の `references/hooks.md`）。

知識スキル: [writing-copilot-instructions](../../../skills/plugins/ai-tools-knowledge/skills/writing-copilot-instructions/SKILL.md)。基準: [writing-rules](../../../skills/plugins/cc-knowledge/skills/writing-rules/SKILL.md)。

## メモリファイル

- リポジトリ全体の常時ルールは `.github/copilot-instructions.md`（素の Markdown）。サンプル: [copilot-instructions.example.md](../../formats/copilot/memory/copilot-instructions.example.md)。
- `AGENTS.md` も読む。リポジトリ内の任意のディレクトリに置け、作業場所に最も近いものが優先される。CLI は `--no-custom-instructions` で `AGENTS.md` などの読み込みを止められる。
- `CLAUDE.md` を読むかどうかはホストごとに公式ドキュメントで確認する、とだけ書かれている（未確認）。
- 複数の instructions が同時に効くとき、適用順を前提にしない。

知識スキル: [writing-copilot-instructions](../../../skills/plugins/ai-tools-knowledge/skills/writing-copilot-instructions/SKILL.md)、[copilot-cli-docs](../../../skills/plugins/ai-tools-knowledge/skills/copilot-cli-docs/SKILL.md)。

## フック

- **置き場所**: リポジトリは `.github/hooks/*.json`、ユーザーは `~/.copilot/hooks/*.json`（Claude Code は `settings.json` の `hooks`）。ディレクトリ内の `*.json` は全部読まれ、同じイベントのエントリは全部走る。リポジトリの `.claude/settings.json`・`.claude/settings.local.json` の `hooks` も読む（`~/.claude/settings.json` は読まない）。プラグインでは、Copilot 形式はルートの `hooks.json`、Claude 形式は `hooks/hooks.json`。
- **書式**: `{"version": 1, "hooks": {"<event>": [entry]}}`。entry は `type: "command"`・`command`（Windows では PowerShell、それ以外では bash）か `bash`/`powershell`、`cwd`（リポジトリルート基準）・`env`・`timeoutSec`（別名 `timeout`）・`matcher`（entry に直接書く。Claude Code の入れ子も読む）。既定の作業ディレクトリはリポジトリルート。サンプル: [check-shell.json](../../formats/copilot/hooks/check-shell.json)。
- **イベント名**: camelCase（`sessionStart`・`userPromptSubmitted`・`preToolUse`・`postToolUse`・`agentStop`・`notification` など）か PascalCase の別名（`SessionStart`・`Stop` など）。**どちらで書くかでペイロードが変わる**: camelCase 名は `sessionId`・数値ミリ秒の `timestamp`・`toolName`・`toolArgs` で、多くのイベントでイベント名が入らない。PascalCase 名は Claude Code 互換の `hook_event_name`・`session_id`・`tool_name`（Claude のツール名）。
- **終了コード**: `preToolUse` は非 0 終了・クラッシュで呼び出しを拒否する（fail-closed。Claude Code は exit 2 だけがブロック）。そのほかの非 0 は記録して続行。`agentStop` で `{"decision": "block"}` を返すと次のターンを強制する。
- **環境**: Copilot 本体の PID・セッション ID の環境変数は無い（セッション ID は stdin の `sessionId`）。`COPILOT_PROJECT_DIR`（`CLAUDE_PROJECT_DIR` としても）・`COPILOT_HOOK_DIR` が渡る。作業ディレクトリ変更のイベントは無い。
- **信頼**: リポジトリのフックはフォルダーを信頼するまで走らない（`-p` では `--trust-folder`。サブディレクトリからの `--trust-folder` はリポジトリルートを信頼しないのでリポジトリのフックを飛ばす）。cloud agent は `.github/hooks/*.json` だけを読み、`notification`・`permissionRequest` は発火しない。
- **このリポジトリのフック**: `agent_sessions` と `notify` の Copilot 版がある（[agent-tooling](../../hooks/agent-tooling/agent_tooling/hooks/AGENTS.md)）。`nested_agents_md`・`scoped_rules` は Copilot がネストした `AGENTS.md` と `.claude/rules/` を自分で読むので作らない。
- **Claude 用フックを Copilot が読むとき**: 生成した Claude 用フック（`generated/claude/*.py` の全部）は、`COPILOT_CLI=1` で Claude Code の印 `CLAUDECODE` が未設定か空なら、何もせず exit 0 で終わる。Copilot のシェルから起動した Claude Code は `COPILOT_CLI` を引き継ぐが、フックには `CLAUDECODE=1` も渡るので止まらない（実測）。ただし今のアンブレラの登録（`command` + `args`）は Copilot が `args` を捨てるのでスクリプト自体が起動せず、判定まで届かない（`Stop` などのエラーがログに残るのは変わらない）。`skill-tools hooks install` で他のプロジェクトへ配ったフックは、そのプロジェクトで `hooks update` するまで判定が入らない。

知識スキル: [copilot-hooks](../../../skills/plugins/ai-tools-knowledge/skills/copilot-hooks/SKILL.md)（`references/hooks.md`）、[copilot-writing-plugins](../../../skills/plugins/ai-tools-knowledge/skills/copilot-writing-plugins/SKILL.md)（`references/components.md`）。基準: [writing-hooks](../../../skills/plugins/cc-knowledge/skills/writing-hooks/SKILL.md)。

## ローカルログ

- Claude Code の `~/.claude/projects/<project>/<id>.jsonl` に当たるのは `~/.copilot/session-state/<id>/`（`COPILOT_HOME` で移る）の `events.jsonl` と `workspace.yaml`。Copilot CLI と VS Code の Copilot ハーネスが同じ場所に書き、`workspace.yaml` の `client_name`（CLI は `github/cli`、VS Code は `sdk`）でホストが分かる。VS Code の旧チャットは別の場所（`workspaceStorage/*/chatSessions/`）。
- 入力トークンはキャッシュ分を含んで記録される。金額（USD）は記録されず、`totalNanoAiu` と premium request の数だけがある。
- このリポジトリの `agent-logs` は `session-state` を読む（`--tool copilot`。旧チャットは未対応）。

知識スキル: [copilot-logs](../../../skills/plugins/ai-tools-knowledge/skills/copilot-logs/SKILL.md)。基準: [claude-logs-investigate](../../../skills/plugins/cc-knowledge/skills/claude-logs-investigate/SKILL.md)。

## サブエージェント（custom agents）

- Copilot では「custom agent」。プラグイン内では `agents/<name>.agent.md`（拡張子が `.agent.md`）。frontmatter に `name`・`description`・`tools`（例 `["view", "bash"]`）。ツール名は Claude Code と違い、クライアントごとに変わり得る。サンプル: [security-reviewer.agent.example.md](../../formats/copilot/agent/security-reviewer.agent.example.md)。
- CLI では `--agent <agent>` で指定し、`/agent` で確認する。
- プラグイン外（リポジトリ直下など）に置く場所は知識スキルに記載がない（未確認）。

知識スキル: [copilot-writing-plugins](../../../skills/plugins/ai-tools-knowledge/skills/copilot-writing-plugins/SKILL.md)（`references/components.md`）。基準: [writing-subagents](../../../skills/plugins/cc-knowledge/skills/writing-subagents/SKILL.md)。
