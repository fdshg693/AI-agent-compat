# agent-compat/

このリポジトリを Claude Code 以外の AI コーディングツール（Codex・GitHub Copilot・Cursor・Antigravity・Cline・Kilo Code）でも使えるようにする仕組みと、その資料を置く。スキルの実体は、ここの CLI に付属する使い方スキル（`_plugin/`）を除いて置かない（それ以外のスキルは `skills/plugins/` と `tools/_plugin/` に Claude Code スキルとして 1 か所だけ置く）。

## 中身

- [hooks/](hooks/README.md) — 複数ツール向けのフックとコンテキスト注入（[hooks/agent-tooling/](hooks/agent-tooling/README.md)）。フックの正本はここで、`.claude/hooks/` などはインストール先（[hook-distribution](../maintenance/docs/hook-distribution.md)）
- [hooks/agent-hook-kit/](hooks/agent-hook-kit/README.md) — フックを型付きの Python で 1 回書いて複数のツールで動かすための開発キット（開発中）
- [logs/](logs/README.md) — 各ツールがローカルに残すログを横断して一覧・検索・集計し、保管先と送受信する CLI（[logs/agent-logs/](logs/agent-logs/README.md)。ログ自体は書き換えない）。ログ形式の正本は知識スキル
- [sessions/](sessions/README.md) — この端末でいま開いているセッションを一覧し、止める・文を送る CLI（[sessions/agent-live/](sessions/agent-live/README.md)、開発中）
- [_plugin/agent-compat-tools/](_plugin/agent-compat-tools/README.md) — 上のツールの使い方スキル（`agent-logs-cli`・`agent-live-cli`・`writing-agent-hooks`）をまとめた Claude Code プラグイン。マーケットプレイスに載る。ツール本体は同梱しない
- [formats/](formats/) — ツール固有の書式でしか書けないファイルの最小サンプル（`formats/<tool>/` の `skill`・`plugin`・`rule`・`memory` 等）。各ツールの README が、対応する置き場所と根拠の知識スキルを示す
- [docs/differences/](docs/differences/index.md) — Claude Code を基準にした、ツールごとの書き方の相違点

## 他ツールへスキルを届ける方法

`registry/ai-tools.yaml` で宣言し、`maintenance/scripts/plugin_meta/generate/` の生成器が作る（詳細は [ai-tools-config](../maintenance/docs/ai-tools-config.md)）。

| ツール                        | 方法                                                                                                                                                                              |
| ----------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Codex・GitHub Copilot         | `skills/plugins/ai-tools-knowledge` に各ツールのマニフェストを同梱し、生成したマーケットプレイス（`.agents/plugins/marketplace.json`・`.github/plugin/marketplace.json`）から指す |
| Cursor                        | 同じプラグインに `.cursor-plugin/plugin.json` を同梱する                                                                                                                          |
| Cline・Kilo Code・Antigravity | ワークスペース直下からしか読まないので、`just agent-compat-sync` で gitignore 済みのコピー（`.cline/skills/`・`.kilo/skills/`・`_agents/plugins/antigravity-meta/`）を作る        |

AGENTS.md から各ツールのルールを作るのは [tools/coding-agent/agents-rules](../tools/coding-agent/agents-rules/README.md)（手動実行）。
