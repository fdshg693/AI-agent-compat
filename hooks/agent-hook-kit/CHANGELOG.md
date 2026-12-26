# Changelog

agent-hook-kit の利用者から見た変更の記録。新しい版を上に書く。見出しは `## <版> - <YYYY-MM-DD>` で、版は `pyproject.toml` の `version` と同じ値にする。

## Unreleased

### Added

- どのデコレータにも `agents=(...)` を付けて、関数を呼ぶツールを絞れる。ほかのツールでは登録も検査もしない。
- 1 つの関数が、応答をタプルでまとめて返せる。
- イベント `Question`（質問して待っている）と `PermissionRequest`（許可を待っている）。
- 応答 `TellUser`。ユーザーにだけ見せる文で、Claude Code と Codex で使える。
- 共通の項目 `parent_session_id`・`folders`・`transcript_path`。
- `Stop.last_message` を、Copilot と Antigravity でも読める。
- ツールの名前の型 `AgentName`。`Event.agent` と `hook.native` の引数に付き、綴りの誤りが型エラーになる。

### Changed

- 引数からパスなどを読めなくても、`after_tool` の関数を呼ぶ。0.1.0 では呼ばれず、呼び出しを数えるフックが取りこぼした。

## 0.1.0 - 2026-12-26

### Added

- 共通のイベント 6 つと応答（`AddContext`・`Deny`・`Ask`・`Continue`）、イベントごとのデコレータ、実行部 `run_hook`。
- Claude Code・Codex・Cursor・GitHub Copilot・Antigravity・Kilo Code の変換、型付きの生ペイロード、`hook.native`。
- テスト補助 `agent_hook_kit.testing.HookTester`。フックの失敗は、結果の `error` で分かる。
- フックを 1 ファイルにまとめ、`skill-tools` が読むカタログを作るビルド。設定は `agent-hook-kit.toml`。
- コマンド `agent-hook-kit`（`init`・`build`・`run`・`snippet`）。ビルドには extra の `build` が要る。
