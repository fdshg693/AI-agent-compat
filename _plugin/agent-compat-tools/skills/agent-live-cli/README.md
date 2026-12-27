# agent-live-cli スキルについて

[`agent-compat/sessions/agent-live/`](../../../../sessions/agent-live/README.md) の `agent-live` CLI を、Claude が会話の中から安全に使えるようにするためのスキル。このファイルは人間のメンテナ向けで、Claude が実行時に読むのは [SKILL.md](SKILL.md)。

## なぜこのスキルがあるか

- 止める・送る相手は、ユーザーが別の画面で使っている作業である。CLI は「選んだ 1 つだけに影響する」ことは守れるが、「その 1 つを選んでよいか」は判断できない。スキルはこの判断を持つ。
- AI からの実行は端末ではないので、`stop` には必ず `--yes` が要る。習慣で付けると確認の意味が無くなるため、付けてよい条件を書いている。
- 終了コード 5（届いたか確かめられない）を失敗とみなして送り直すと、文が二重に届く。
- 「セッション」を扱う道具が `agent-live`・`agent-logs`・`agent-mailbox` の 3 つあり、取り違えやすい。

## 情報源と保守

- CLI の仕様と、ツールごとにできることの表の正本は `agent-live` の README と `--help`。SKILL.md に複製しない。
- 実行中セッションの記録の形式は知識スキル（`skills/plugins/ai-tools-knowledge/skills/<tool>-logs/`、Claude Code は `skills/plugins/cc-knowledge/skills/claude-logs-investigate/`）が正本。
- 終了コード・状態の値・`--yes` の要る条件を変えたら、SKILL.md の該当する節を直し、`meta.version` を上げる。
- インストールは扱わない（[tool-companion-skills](../../../../../maintenance/docs/tool-companion-skills.md)）。
