---
type: AI Tool
title: Antigravity と Claude Code の書き方の違い
description: Lists only the points where Google Antigravity (the IDE and the `agy` CLI) differs from Claude Code when writing skills, plugins, marketplaces, rules, memory files, hooks and subagents, with links to the minimal format samples in agent-compat/formats/antigravity and to the ai-tools-knowledge skills that are the source of truth, marking what the official docs leave undocumented. Use when porting or comparing a Claude Code skill, plugin, rule or subagent for Antigravity, or when checking which Claude Code mechanisms have no documented Antigravity equivalent.
tags: [antigravity, claude-code]
generated: { by: claude-opus-5-5, at: 2026-11-10T11:06:35Z }
status: draft
---

# Antigravity と Claude Code の書き方の違い

Claude Code を基準に、Google Antigravity（IDE と `agy` CLI）で書き方が変わる点だけを並べる。仕組みの詳細と出典は各知識スキル、実物の形は [formats/antigravity](../../formats/antigravity/README.md) を見る。

## スキル

- 置き場所: ワークスペースは `.agents/skills/<name>/`（旧 `.agent/skills` も可）。グローバルは `~/.gemini/config/skills/<name>/`。公式 IDE ページは `~/.gemini/antigravity/skills/` と書いており食い違う（拾われなければ両方を見る）。
- frontmatter は `name`（任意、既定はフォルダ名）と `description`（必須）の2つだけが文書化されている。
- 呼び出し: 名前と description だけを見て Agent が自動で読む。確実に使わせたいときはプロンプトで名前を出す。`/skill-name` で呼べるかは未確認。
- `allowed-tools`・`disable-model-invocation`・引数・`` !`command` `` の動的注入・`context: fork` は文書化されていない。頼らない。明示呼び出しの手順書に近いのは `/workflow-name` で呼ぶ Workflows（ファイルの置き場所は未確認）。
- 任意フォルダの名前例は `scripts/`・`examples/`・`resources/`。
- サンプル: [skill/antigravity-sample-skill/SKILL.md](../../formats/antigravity/skill/antigravity-sample-skill/SKILL.md)。出典: [antigravity-skills](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-skills/SKILL.md)。

## プラグインとマーケットプレイス

- マニフェストはドットフォルダではなく、プラグインルート直下の `plugin.json`（必須の目印。`{ "name": "..." }`、name の既定はディレクトリ名）。
- 同梱できるのは `skills/`・`rules/`（`<rule-name>.md`）・`agents/`・`mcp_config.json`・`hooks.json`。
- 自動で見る場所はワークスペースの `.agents/plugins/`（または `_agents/plugins/`）と `~/.gemini/config/plugins/`。
- `agy plugin` で `install <target>`（`plugin@marketplace` 形式可）・`import`（gemini か claude から取り込み）・`validate`・`link <mp> <target>`（マーケットプレイスへのリンク生成）・`enable`／`disable` ができる。
- マーケットプレイス定義ファイルの書式は未確認。
- サンプル: [plugin/plugin.json](../../formats/antigravity/plugin/plugin.json)。出典: [antigravity-skills](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-skills/SKILL.md)、[agy-cli-docs](../../../skills/plugins/ai-tools-knowledge/skills/agy-cli-docs/SKILL.md)（`output/help_result.yaml`）。

## ルール

- `.claude/rules/*.md`（`paths`）に当たるのは `.agents/rules/*.md`（旧 `.agent/rules/` も可）。グローバルは `~/.gemini/config/rules/*.md`。`.agents/rules/` の入れ子フォルダは `.agents/rules.json` の `include_only` で名指ししない限り読まれない。
- frontmatter（YAML）と有効な `trigger` が必須。値は `always_on`・`glob`・`model_decision`・`manual` の4種で、無い・不正な値（camelCase など）だと黙って捨てられる。
- `model_decision` では `description` が必須。`glob` ではパターンを `globs:` に書く（単数形の `glob:` も受け付ける。`tools/coding-agent/agents-rules` は `glob:` を出す）。`*` で始まるパターンはクォートする。
- `manual` は `@` メンションしたときだけ効く。CLI はルールのメンションに非対応。
- 本文からの参照は2種類。`@[label](path)` は中身をインライン展開し、`@filename` は中身を展開せずパスだけを渡す。
- 上限は1ファイル 24,000 bytes（展開後）と、グローバル + `always_on` のルール全体で 20,000 tokens。超えると大きいファイルから `description` だけのポインタに格下げされる。
- サンプル: [rule/src.example.md](../../formats/antigravity/rule/src.example.md)（`tools/coding-agent/agents-rules` の出力と同じ形）。出典: [antigravity-memory](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-memory/SKILL.md)。

## メモリファイル

- `AGENTS.md` と `GEMINI.md`（frontmatter 不要、常時有効）を、ワークスペースフォルダから親フォルダをたどってリポジトリのルートまでの各階層で読む。両方あると両方読まれる（累積。優先順の記載は無い）。
- ワークスペースより下のサブフォルダの `AGENTS.md`／`GEMINI.md` は読まない。Claude Code のネスト `CLAUDE.md`（下位のファイルを触ると読む）とは違う。
- グローバルは `~/.gemini/AGENTS.md`・`~/.gemini/GEMINI.md`・`~/.gemini/config/AGENTS.md`・`~/.gemini/config/GEMINI.md` と `~/.gemini/config/rules/*.md`。
- 毎ターンの前に読み直すので、編集は次のメッセージから効く。
- `CLAUDE.md` を読むという記載は無い。
- 会話から自動でメモリを作る機能は無い。`/learn` を明示的に実行すると、直近のやり取りから rule か skill の提案を作る（確認前にファイルは書き換えない）。
- 出典: [antigravity-memory](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-memory/SKILL.md)。

## フック

- プラグインが `hooks.json` を同梱できることだけ確認できる。置き場所・イベント名・入出力の書式は未確認（公式 `docs/hooks`・`docs/ide/hooks` を antigravity-docs で取得して確かめる）。
- 出典: [antigravity-skills](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-skills/SKILL.md)、[antigravity-docs](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-docs/SKILL.md)。

## サブエージェント

- 置き場所は `.agents/agents/<name>.md` か `.agents/agents/<name>/agent.md`（グローバルは `~/.gemini/config/agents/`、プラグインは `agents/`）。`.claude/agents/` を読むかは未確認。
- frontmatter は `name`・`description`（どちらも必須）・`tools`・`mainAgent`・`subagent`・`model`（`inherit`／`flash`／`pro`）・`commandExecutionPolicy`（`off`／`auto`／`eager`／`sandbox`）・`mcpServers`・`skills`／`plugins`。
- `tools` に存在しないツール名を書くとハングすることがある。
- 起動は `invoke_subagent` ツール。作業場所を `inherit`／`branch`（git worktree）／`share` から選べる。組み込みは `research`・`browser`・`self`。ネストは10階層まで。
- サンプル: [agent/code-auditor.md](../../formats/antigravity/agent/code-auditor.md)。出典: [antigravity-subagents](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-subagents/SKILL.md)。
