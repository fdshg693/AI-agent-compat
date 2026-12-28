# logs/

AI コーディングツールがこの PC に残すローカルログを読むツールを置く。フック（[../hooks/](../hooks/README.md)）とは独立したパッケージにする。

- [agent-logs/](agent-logs/README.md) — Claude Code・Cursor・Cline・Kilo Code・Antigravity・Codex・GitHub Copilot のログを横断して一覧・検索・集計し、保管先と送受信する CLI `agent-logs`（ログ自体は書き換えない）

いま開いているセッションを知る・止める・文を送るのは [../sessions/](../sessions/README.md)、別の端末への作業依頼は `tools/` の `agent-mailbox`。

各ツールのログの所在・形式の正本は知識スキル（`skills/plugins/ai-tools-knowledge/skills/<tool>-logs/`、Claude Code は `skills/plugins/cc-knowledge/skills/claude-logs-investigate/`）にある。
