# sessions/

いま開いている AI コーディングツールのセッションを扱うツールを置く。終わったセッションも含む履歴を読むのは [../logs/](../logs/README.md)。

- [agent-live/](agent-live/README.md) — この端末で開いているセッションを一覧し、選んだ 1 つを止める、または文を送る CLI `agent-live`（開発中）

AI が会話の中から使うときの判断は、使い方スキル [agent-live-cli](../_plugin/agent-compat-tools/skills/agent-live-cli/SKILL.md) にある。実行中セッションの記録の形式の正本は知識スキル（`skills/plugins/ai-tools-knowledge/skills/<tool>-logs/`、Claude Code は `skills/plugins/cc-knowledge/skills/claude-logs-investigate/`）。
