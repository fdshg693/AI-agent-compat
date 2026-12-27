# Changelog

agent-hook-kit の利用者から見た変更の記録。新しい版を上に書く。見出しは `## <版> - <YYYY-MM-DD>` で、版は `pyproject.toml` の `version` と同じ値にする。

## 0.4.1 - 2026-12-28

上げたら `build` し、できた Claude Code 用のファイルを入れ直す。

### Changed

- **Claude Code 用のフックは、端末版の `grok`（Grok Build）から起動されると何もせずに終わる。`grok` ではこのキットで作ったフックは 1 つも動かず、`on_error="deny"` のフックによる保護も効かない。** `grok` は `.claude/settings.json` のフックも実行するため。`grok` 2.0.25 の文書に基づき、実機では未確認。

## 0.4.0 - 2026-12-27

0.3.0 はタグを打っていない。0.2.0 から上げるときは、下の 0.3.0 の変更（Python の下限が 3.11）も含まれる。

上げたら `build` し、`check-registrations` が示すとおりに登録し直す。登録が変わるので、Codex では `/hooks` での信頼もやり直しになる。

### Added

- 共通のイベント `SubagentStart`・`SubagentStop`・`Compacted`（圧縮が終わった）と、デコレータ `subagent_start`・`subagent_stop`・`compacted`。`HookTester` と `run` でも送れる。
- `agent_hook_kit.state` の `Once`。同じことを、セッションかエージェントごとに 1 回だけ行うための記録。
- `event.files`（`paths` からフォルダを除いたもの）と、`paths` の要素の `is_folder`。
- `before_tool`・`after_tool` の `searches=False`。検索ツールでは関数を呼ばない。
- `hook.yaml` の `registration_defaults`・`registration_overrides`。関数から導いた登録に `timeout` などを足す。
- コマンド `check-registrations`。リポジトリの中の登録を今のビルドと比べ、ずれとファイルの無い登録を、直すコマンドと一緒に出す。
- `snippet --in-place`。コピー先でなく `generated/` を直接指す登録を出す。
- `snippet` が `runner: uv-script`・`uv-project` に対応した。
- `hook.yaml` の `registrations` に書き忘れて一度も呼ばれない関数を、ビルドが警告する。

### Changed

- **互換性を壊す変更。** `catalog.json` の `schemaVersion` が 2 になり、`onError` が入った。`skill-tools` で入れるには 0.36.0 以降が要る。
- `on_error="pass"` のフックを `snippet` で登録すると、フックのファイルが無くてもツールを止めない。前の登録には効かないので、登録し直す。`on_error="deny"` では今までどおり止まる。
- Claude Code 用の登録が、GitHub Copilot CLI でツールを拒否しなくなった。
- シェルのコマンドから拾うパスが増えた。`nl`・`wc`・`awk`・`bat`、ワイルドカード、空白のエスケープ、`( )` の中、`bash -c` など。

## 0.3.0 - 2026-12-27

### Changed

- **互換性を壊す変更。** できたフックが動く Python の下限を 3.11 にした。`min_python` の既定は `3.11` で、`3.10` 以前を指定するとエラーになる。`agent-hook-kit.toml` に `min_python = "3.9"` があれば、`3.11` に変えるか行を消して、ビルドし直す。`python3` が 3.11 より古い端末では、フックは何もせずに終わる（`on_error="deny"` なら拒否する）。
- フックの本体で、`match` や、実行時に評価される `X | Y` を使える。

## 0.2.0 - 2026-12-27

### Removed

- **互換性を壊す変更。** ツールごとの入口を自分で書く方法（`module` の無い `hook.yaml` と、設定の `adapters`）。`module` は必須になり、`adapters` が設定に残っているとエラーになる。移すには、本体を `Hook` で 1 つ書いて `hook.yaml` の `module` に書き、`adapters` の行と、ツールごとの `.py`・`.ts` を消す。

### Added

- どのデコレータにも `agents=(...)` を付けて、関数を呼ぶツールを絞れる。ほかのツールでは登録も検査もしない。
- 1 つの関数が、応答をタプルでまとめて返せる。
- イベント `Question`（質問して待っている）と `PermissionRequest`（許可を待っている）。
- 応答 `TellUser`。ユーザーにだけ見せる文で、Claude Code と Codex で使える。
- 1 つのツールにしか無いイベントを型で受ける `hook.on(<型>)`。Claude Code・Codex・Antigravity・Kilo Code の型がある。Kilo Code の `KiloSessionDeleted` は、セッションの削除だけを受ける。
- Claude Code 固有の応答 `ClaudeAllowWithInput`・`ClaudeReplaceResult`・`ClaudeFeedback` と、`Read`・`WebFetch`・`Skill` の引数と結果を型で読む関数。
- シェルのコマンドが始まるフォルダ `command_cwd`。
- 共通の項目 `parent_session_id`・`folders`・`transcript_path`。
- `Stop.last_message` を、Copilot・Antigravity・Kilo Code でも読める。Kilo Code では `@kilo_needs("last_message")` が要り、付けずに読むと例外になる（0.1.0 では `None`）。
- ツールの名前の型 `AgentName`。`Event.agent` と `hook.native` の引数に付き、綴りの誤りが型エラーになる。
- `module` のフックで、`hook.yaml` に宣言した外部ライブラリを使える（`runner: uv-script` と `dependencies`、または `runner: uv-project` と `project_imports`）。
- できたファイルを、引数付きのコマンドとしても起動できる `hook.command("--name")`。テストは `HookTester.command`。
- Kilo Code の、一番上の親のセッション（`kilo_root_session`）、人に聞けない実行か（`kilo_headless`）、本体の PID（`KiloSessionChanged.pid`）。

### Changed

- Kilo Code で、何も返さない発言の関数を待たない。何も返さない関数は、15 秒を過ぎても止めない。
- Kilo Code の `session.created`・`updated`・`deleted` の `cwd` と親を、イベントの中身から決める。削除されたセッションでも分かる。
- 引数からパスなどを読めなくても、`after_tool` の関数を呼ぶ。0.1.0 では呼ばれず、呼び出しを数えるフックが取りこぼした。
- フックで `from datetime import datetime` と書ける。0.1.0 では、キットの import と名前が重なってビルドエラーになった。
- 使わないツールの変換を、できたフックに入れない。

## 0.1.0 - 2026-12-26

### Added

- 共通のイベント 6 つと応答（`AddContext`・`Deny`・`Ask`・`Continue`）、イベントごとのデコレータ、実行部 `run_hook`。
- Claude Code・Codex・Cursor・GitHub Copilot・Antigravity・Kilo Code の変換、型付きの生ペイロード、`hook.native`。
- テスト補助 `agent_hook_kit.testing.HookTester`。フックの失敗は、結果の `error` で分かる。
- フックを 1 ファイルにまとめ、`skill-tools` が読むカタログを作るビルド。設定は `agent-hook-kit.toml`。
- コマンド `agent-hook-kit`（`init`・`build`・`run`・`snippet`）。ビルドには extra の `build` が要る。
