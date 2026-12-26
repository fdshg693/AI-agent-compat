# Changelog

agent-hook-kit の利用者から見た変更の記録。新しい版を上に書く。見出しは `## <版> - <YYYY-MM-DD>` で、版は `pyproject.toml` の `version` と同じ値にする。

## 0.1.0 - 2026-12-26

### Added

- 共通のイベント 6 つと応答（`AddContext`・`Deny`・`Ask`・`Continue`）、イベントごとのデコレータ、実行部 `run_hook`。
- Claude Code・Codex・Cursor・GitHub Copilot・Antigravity・Kilo Code の変換、型付きの生ペイロード、`hook.native`。
- テスト補助 `agent_hook_kit.testing.HookTester`。フックの失敗は、結果の `error` で分かる。
- フックを 1 ファイルにまとめ、`skill-tools` が読むカタログを作るビルド。設定は `agent-hook-kit.toml`。
- コマンド `agent-hook-kit`（`init`・`build`・`run`・`snippet`）。ビルドには extra の `build` が要る。
