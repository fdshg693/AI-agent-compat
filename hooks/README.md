# hooks/

複数の AI コーディングツール（Claude Code・Codex・Cursor・Antigravity・GitHub Copilot・Kilo Code）へ同じフックとコンテキスト注入を届ける仕組み。

- [agent-tooling/](agent-tooling/README.md) — フックの正本（scenario ごとの `hook.yaml` と本体 `body.py`）、配布用の生成物とカタログ、CLI `agent-context-check`・`agent-sessions`。書き方は [agent-tooling/AGENTS.md](agent-tooling/AGENTS.md)
- [agent-hook-kit/](agent-hook-kit/README.md) — フックを書くための道具（共通の型、ツールごとの JSON との変換、1 ファイルにまとめるビルド、CLI、テスト補助）。開発中。`agent-tooling` はビルドと、`nested_agents_md`・`protect_generated` の本体に使っている

配布の流れと設計判断は [hook-distribution](../../maintenance/docs/hook-distribution.md)。
