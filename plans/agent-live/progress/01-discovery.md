# Step 1 の詳細: 開いているセッションと状態の見分け方

2026-12-27、macOS（arm64）。Claude Code 2.1.354（CLI）・2.1.358（VS Code 拡張）、Codex CLI 0.179.0・常駐サーバー 0.180.0、Copilot CLI 1.0.119、Kilo 7.11.3。**「実測」は使い捨てのセッションで見たもの、「未確認」は見ていないもの。**

## Claude Code

情報源は `~/.claude/sessions/<pid>.json`（非公開の形式）。

| 起動のしかた                          | `kind`        | `entrypoint`            | 実測した `status`                           |
| ------------------------------------- | ------------- | ----------------------- | ------------------------------------------- |
| 端末の TUI                            | `interactive` | `cli`                   | 空（起動直後）→ `busy` → `waiting` → `idle` |
| `claude -p`                           | `interactive` | `sdk-cli`               | `busy` のまま終わる                         |
| Agent SDK（Python）                   | `interactive` | `sdk-py`                | `busy`・`idle`                              |
| VS Code 拡張                          | `interactive` | `claude-vscode`         | `busy`・`idle`・`waiting`（下記）           |
| `claude --bg`（スーパーバイザーの下） | `bg`          | `cli`（`jobId` がある） | `busy` → `idle`                             |

- `waiting` のとき `waitingFor` が付く。許可待ちは `permission prompt`、`AskUserQuestion` は `input needed`。公式文書にはほかに `sandbox request`・`worker request`・`dialog open` がある。
- VS Code の `waiting` は、拡張の実行ファイルを拡張と同じ方式（`stream-json` と `--permission-prompt-tool stdio`）で起動して確かめた。VS Code の画面での確認ではない。
- 信頼の確認画面が出ている間は、登録簿に載らない。
- `kind` は、ファイルでは `bg`、`claude agents --json` では `background`。
- 正常終了でファイルは消える。`SIGKILL` では `busy` のまま残る。
- **`claude agents --json` は、死んだプロセスの `.json` を消す**（9 秒残っていたファイルが、実行した直後に消えた。`.key` は残る）。0.08 秒で返る。`entrypoint` と `statusUpdatedAt` は出ない。
- `procStart`（UTC）と `ps` の `lstart`（現地時刻、`LC_ALL=C`）は、時差を直すと 29 件すべてで秒まで一致した。
- 実行中のサブエージェント: `projects/<cwd>/<sessionId>/subagents/agent-*.json` の `finished` が、実行中は無く、終わると `true` になる（`-p` で実測）。更新時刻は使えない。`sleep 8` の間に 3 秒以上止まった。強制終了では `finished` が付かないまま残るはずなので、親が `busy` のときだけ数える。
- `CLAUDE_CONFIG_DIR` を変えたセッション: 公式文書では全データがその下に移る。空のフォルダで起動すると初期設定の画面で止まり、登録は確かめられなかった。

## Codex

- **`~/.codex/thread-writer-locks/<thread_id>.lock` を `flock` で持っている間だけ、そのスレッドは開いている。** TUI では、応答が終わった後も持ち続けた。サブエージェントも自分のロックを持ち、親と同じ頃に放した。
- ファイルの有無では判断できない。`SIGKILL` でも、`SIGTERM` で止めた TUI でも残った。次に Codex を起動した後には消えていた。
- macOS では `fcntl(F_GETLK)` で、ロックを取らずに保持を調べられる（保持中は `F_WRLCK`・PID は -1、空きは `F_UNLCK`）。
- PID は `lsof +D ~/.codex/thread-writer-locks` で分かる（0.24 秒）。`codex exec` は 1 プロセス 1 スレッドだった（サブエージェントを除く）。
- 状態は rollout の最後の `task_started`・`task_complete`・`turn_aborted` で分かる。`SIGKILL` では `task_started` のまま残るので、ロックと組み合わせる。
- **許可待ちは rollout に出ない。** 確認画面が出ている間、最後の行は `custom_tool_call`・`token_usage_record` で、長いコマンドの実行中と見分けられない。
- 常駐サーバー: `app-server-control/app-server-control.sock` は WebSocket。`initialize` と `thread/loaded/list` だけを送ると 0.001 秒で `data: []` が返った。`codex app-server proxy` に改行区切りの JSON を流しても応答は無い（バイトをそのまま渡すだけなので、WebSocket の手順が要る）。
- 生成した型では、`ThreadStatus` は `notLoaded`・`idle`・`systemError`・`active`、`activeFlags` は `waitingOnApproval`・`waitingOnUserInput`。常駐サーバーのスレッドなら許可待ちが分かる見込み（未確認）。
- 確認時、VS Code 拡張の app-server 2 つが動いていたが、ロックは 0 件だった。拡張で開いたスレッドがロックを持つかは未確認。

## Copilot

- CLI は使用中、`session-state/<id>/` に `inuse.<pid>.lock`（中身は PID）と空の `inuse.<pid>.hold` を置く。待機中も残り、正常終了で消える。`SIGKILL` では両方残り、後で別の Copilot を起動しても残っていた。
- PID は `copilot` 本体のもので、1 プロセス 1 セッションだった。
- 使い回された PID は、プロセスの開始時刻がロックの更新時刻より後なら別物と分かる（考え方だけ。使い回しは再現していない）。
- 状態は `events.jsonl` の並びで分かる。
  - 入力待ち: `permission.requested` があり、対応する `permission.completed` が無い
  - 動作中: `user.message`・`assistant.turn_start`・`tool.execution_start` の後
  - 待機中: 最後が `session.usage_checkpoint`、または起動直後でメッセージが無い。`assistant.turn_end` は 1 つの依頼の途中にも出るので、それだけでは待機中としない
- VS Code の `copilot-runtime` は、使用中のセッションが無く、同じロックを作るかは未確認。

## Kilo

- `message` の `role` が `assistant` で `time.completed` が無い行があれば動作中。全 766 件中、確認前に残っていた未完了は 0 件。
- `SIGKILL` では未完了のまま残る。`SIGTERM` では完了の時刻が付いた。
- 許可待ち（`permission.bash: ask` を設定）と、コマンドの実行中は、どちらも「未完了のメッセージ 1・`running` の tool 1」で見分けられない。画面で確認の文言までは確かめておらず、`touch` が 20 秒終わらなかったことからの判断。
- **待機中は、開いているか閉じたか分からない。** DB にも、終了したセッションとの違いが無い。
- どのプロセスのセッションかは DB に無い。`serve` の作業フォルダと `session.directory` の一致は手がかりにしかならない。ログは、同じ秒に起動したプロセスで 1 つのファイルを共有していた。
- `session.directory` は、実際の作業フォルダではなく環境変数 `PWD` の値になる（`run` で実測）。
- `serve` の API は、`/session/status`・`/global/health` とも認証なしで 401。

## Cursor・Antigravity・Cline（すべて未確認。知識スキルの記述）

| ツール      | フックの台帳で出せる項目                           | ツール自身の手がかり                                                                                   |
| ----------- | -------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Cursor      | ID・`cwd`・PID・開始・最後の動き。状態は `unknown` | transcript の最後の `turn_ended`（ターンの終わり）。開いているかは分からない                           |
| Antigravity | 同上                                               | `presence/<id>.lock`（0 バイト）、step の `RUNNING`（推定）                                            |
| Cline       | 台帳なし                                           | セッションの JSON の `pid`・`ended_at`・`status`。実行中の `status` の値は不明なので、PID の生存で見る |

確認時の台帳は Claude Code 4 件・Kilo 28 件で、Cursor・Antigravity は 0 件。

## 一覧にかかる時間

`ps` 1 回 約 0.02 秒、Claude の登録簿 30 件と Python の起動で 0.03 秒、`state_5.sqlite` の集計 0.015 秒、`lsof` 0.24 秒。`lsof` をロックの顔ぶれが変わったときだけにすれば、2〜3 秒ごとの `--watch` に収まる見込み。

## 実験の跡

使い捨てのセッションの履歴が Claude Code・Codex・Copilot・Kilo に残っている。Kilo の 1 件（`ses_d4a23a73bffe8AJnSlgAGokQzl`）は、`PWD` の扱いを知る前だったので `agent-compat` のセッションとして記録された。Claude Code では、スクラッチの 2 フォルダを信頼済みにした。
