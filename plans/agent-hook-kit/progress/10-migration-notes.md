# Step 10・11 記録: フック 16 本の移行（2026-12-26）

Step 11（Claude Code 専用の 11 本）は[最後の節](#step-11-claude-code-専用の-11-本)。

新旧の比較は、移行前の生成物を控え、同じペイロードを新旧へ流して行った（Python 3.9.6）。登録（`catalog.json`）は 5 本とも変わっていない。

## `scoped_rules`

5 ツールで 6 ファイルと共通処理 1 つ → `body.py` 55 行。

670 件（5 ツール × `cwd` 2 通り × パス・コマンド・パッチ。同じ呼び出しを 2 回ずつ）のうち、違いは 33 件。

- `grep -c`・`grep -e`・`grep -a`・`sed -i` で読んだファイルのルールも足す（前は見落としていた）
- `cat a > b` の `b` は拾わない（前は、読んだファイルとして数えていた）
- Kilo の `apply_patch` で、ルールを足す。前は引数の名前（`patchText`）を間違えていて、一度も足していなかった

件数に入れていない、出力の形の違い。

- Antigravity は `systemMessage` で渡す（前は非推奨の `ephemeralMessage`）。見出しと上限は、ツールの呼び出しごとになる
- Antigravity は、`PreToolUse` でルールを「渡した」と記録し、文脈はキットが `PreInvocation` まで貯める。貯めた分は会話が続く限り残るので、渡さずに終わるのは、次のモデル呼び出しが無かったときだけ
- Kilo の Python は、足すものが無ければ何も出さない
- テストのペイロードに、実物が必ず持つイベント名とツール名を足した

`core/paths.py` の `tokenize`・`split_subcommands` は、消した `core/bash.py` しか使っていなかったので一緒に消した。

## `notify`

5 ツールで 6 ファイル（1,128 行）と共通処理 2 つ・Copilot の読み取り → `body.py` 約 300 行と `marks.py` 45 行。

121 通りの続き物の入力で、通知ヘルパー（偽の `.app`）に渡した引数・標準出力・印のファイルが、新旧ですべて一致した。Kilo は、旧 TS と橋渡しが Python に渡す JSON を対にして比べ、TS 側は node のテスト（本物の Python につなぐ）で確かめた。

ヘルパーを呼んで終わるまでの時間（中央値、3.9.6）: Claude Code の `SessionEnd` 54 → 82 ms、Codex の `Interrupt` 51 → 80 ms、Copilot の `postToolUse` 49 → 76 ms、Antigravity の `PreInvocation` 50 → 79 ms。Claude Code の `SessionEnd` の上限 1.5 秒には収まる。

意図した違い。

- Copilot の PascalCase のペイロードには対応しない。登録は camelCase だけで、`skill-tools` も手で書いた登録もこの形しか作らないため
- Antigravity の、イベント名の無いペイロードには対応しない
- Kilo の完了の本文を 500 文字で切るのはやめた。`notify_post` が 120 文字に切るので、出る通知は同じ
- Claude Code のデバッグログ（`HOOK_LOG`）の `event` はキットのイベント名（`Stop` など）になり、`exit_code` と、何もしなかったイベントの記録は無くなった。後者は `AGENT_HOOK_KIT_LOG` で見られる
- Kilo で、子のセッションの idle でも Python が起動する（何もせずに終わる）

## `agent_mailbox`

4 ツールで 5 ファイル（322 行）→ `body.py` 62 行。受信箱への問い合わせ（`check.py` など）は変えていない。

偽のサーバーへ 69 通り（届いた・無い・401・500・壊れた返事、設定なし・壊れた設定、人に聞けない実行、子の会話）を流し、標準出力・送った内容・ログを比べた。3.13 と 3.9.6（`tomllib` が無く、設定を読めないと伝える）で、違いは次の 1 つだけ。

- Antigravity で標準入力が JSON でないとき、`{}` ではなく `{"decision": "allow"}` を返す（どのイベントか分からないときのキットの既定）

ほかに、Kilo では次が変わる。

- 子のセッションと `kilo run` でも Python が起動する（何もせずに終わる）。旧 TS は起動しなかった
- 足した文の書式と、1 つのセッションで 1 回だけ足すことは同じ

テストの入力は、Antigravity に実物が必ず持つ `workspacePaths` を足した。

## `agent_sessions`

6 ツールで 7 ファイル → `body.py` 110 行。Copilot の読み取り（`adapters/copilot/payload.py`）も、使うものが無くなったので消した。

34 通りの続き物の入力で、イベントごとの標準出力と、レジストリの中身（時刻を除く）を比べた。違いは Antigravity の 2 件だけで、どちらも意図した違い。

- `workspacePaths` が空のとき、`cwd` を空文字ではなくペイロードの `cwd` にする
- `run_command` に `Cwd` が無いとき、前の値を残さずペイロードの `cwd` に直す（コマンドが実際に動くフォルダ）

ほかの違い。

- Copilot の PascalCase のペイロードと、Antigravity のイベント名の無いペイロードには対応しない（`notify` と同じ理由。テストの入力と期待をその形に直した）
- Kilo は、イベントの処理を待たせなくなった（旧 TS は `spawnSync` で Kilo 全体を止めていた）。順番は橋渡しの列が守る。フォルダの無い `session.updated` でも Python が起動する

時間（中央値、旧 → 新、3.9.6）: Claude Code の `SessionEnd` は 50 → 71 ms（最大 83 ms）、`SessionStart` は 55 → 76 ms、Codex の `SessionEnd` は 50 → 71 ms。Claude Code の 1.5 秒、Codex の 1 秒に収まる。

## `stop_alert`

2 ツールで 3 ファイルと `adapters/common/popup_args.py` → `body.py` 151 行。`adapters/common/` は消した。

通知の関数を差し替え、環境変数・`.env`・`alert.wav`・抑止・`--sound`・`--popup` の 103 通りで、渡す引数・標準出力・終了コード・ログを比べた。違いは次の 1 つだけ（2 ツールで 2 件）。

- 標準入力が JSON でないときは鳴らさない（手で試すときは `--sound` と `--popup` を使う）

ほかの違い。

- デバッグログから `reason`・`exit_code`・`stdin` が消えた。止めなかった・動かなかったことは `AGENT_HOOK_KIT_LOG` で見られる
- `--popup` の秒数に数でない値を渡すと、エラーではなく既定の 300 秒になる
- Kilo では、音が 15 秒を超えると、次の idle の処理がその分待つ（旧 TS は重ねて鳴らした）
- 秒数を環境変数で渡すと `--popup` の引数は `5.0` になる。前からの動作で、旧テストは整数を関数に直接渡していた

## 実機での確認

使い捨てのリポジトリに `skill-tools hooks install` で入れ、`AGENT_HOOK_KIT_LOG` の記録と結果を見た。

| ツール                      | 結果                                                                                                                                                                                                                                                                                                                                                                                                |
| --------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Claude Code 2.1.354（`-p`） | 5 本とも起動し、エラーなし。`scoped_rules` のルールがモデルに届き、`agent_sessions` は開始で登録・終了で削除した。`agent_mailbox` は `-p` なので何もしない（設計どおり）。質問・許可待ちの通知と、対話での受信箱の表示は未確認                                                                                                                                                                      |
| Copilot CLI 1.0.119（`-p`） | `agent_sessions`・`notify` が起動し、エラーなし。登録と削除を確認した。信頼していないフォルダではフックを読まないので、`COPILOT_ALLOW_ALL=true` をその 1 回だけ付けた                                                                                                                                                                                                                               |
| Codex 0.179.0（`exec`）     | 2026-12-27 に確認し、エラーなし。`scoped_rules` とグローバルの `nested_agents_md` の文がモデルに届き、2 回目の呼び出しでは足さなかった。`agent_sessions` は `pid_source: agent` で登録し、終了で削除した。`notify` は `UserPromptSubmit`・`SessionEnd` で起動したが、`async` の `Stop` の記録は残らなかった（原因は未調査）。`agent_mailbox` は起動だけ確認（受信箱は未設定）。対話での通知は未確認 |
| Cursor・Antigravity・Kilo   | 未確認（この端末に無い）                                                                                                                                                                                                                                                                                                                                                                            |

**Codex の信頼は、成果物の中身を変えても外れない。** 隔離した `CODEX_HOME` で `codex app-server` の `hooks/list` が返す `currentHash` を比べた。`.py` を書き換えても 11 件とも同じで、`hooks.json` の `statusMessage` を変えると、その 1 件だけ変わった。登録を変えない今回の移行では、信頼し直しは要らない。

## キットに戻した変更

| 見つかったこと                                                                                                                         | 直し方                                         |
| -------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| Kilo の `KiloSessionChanged` は、発言の間に何度も届く `session.updated` でも Python を起動する。終わりだけを知りたい `notify` には重い | 削除だけを受ける `KiloSessionDeleted` を足した |
| `from datetime import datetime` と書いたフックが、キットの `log.py` の `import datetime` と重なってビルドエラーになる                  | `log.py` で `datetime` を使わない              |

## Step 11: Claude Code 専用の 11 本

`adapters/claude/` の 11 本と `common/` → 11 個の `body.py` と `hooks/common/` の 5 つ（`aim_client`・`env`・`long_run_state`・`skill_enquete_state`・`skill_frontmatter`）。`adapters/` にコードは残っていない。`catalog.json` は変わっていない。

499 件の入力を新旧の成果物へ流し、応答・書き込んだファイル・`HOOK_LOG` の記録を比べた（標準ライブラリだけの 8 本は 3.9.6、`pyyaml` が要る 3 本は開発用の venv）。`aim` と `aim_cli` は偽物に差し替えた。終了コード 2 の拒否・継続は、JSON の応答と同じものとして比べた。違いは次の 5 組で、どれも旧版がエラー終了していた場面。新版は何もせずに終わる。

- 標準入力が JSON の配列（`summarize_read`・`summarize_webfetch`・`translate_prompt` で確認）
- `recommend_skills` で、`OPENROUTER_API_KEY` が無い。旧版は、記録の引数の名前が重なって落ちていた
- `recommend_skills` で、`aim_cli` の `models.json` が無い

意図した違い。

- 拒否（`block_large_read`）と継続（`skill_enquete_stop`）は、終了コード 2 と標準エラーではなく、JSON で返す
- イベント名の無いペイロードは受けない。テストの入力に、実物が必ず持つ項目を足した
- `block_large_read` で、数でない `offset`・`limit` は、無いものとして扱う（コードを読んだ違い。旧版は例外になる）
- `HOOK_LOG` の記録から `exit_code` と、応答の丸写し（`result`）が消えた。対象でないツールの呼び出しは、関数が呼ばれないので記録も無い（`AGENT_HOOK_KIT_LOG` で見られる）
- `skill_usage_tracker` の PEP 723 の `requires-python` は、3.11 以上から 3.9 以上になった（ビルドが `min_python` から作る）

`inject_env_vars` の環境変数の値が、2 種類の記録・標準エラー・ユーザーへの表示に出ないことは、テストにした。

起動から終わりまでの時間（中央値、旧 → 新、3.9.6）: `inject_env_vars` は 45 → 68 ms、`long_run_collector` は 47 → 67 ms。どちらもツールの呼び出しごとに掛かる。

キットの変更は要らなかった。

### 実機での確認（Claude Code 2.1.354、`-p`）

使い捨てのリポジトリに入れ、3 つのセッションを動かした。`AGENT_HOOK_KIT_LOG` にエラーは無い。

| フック                                                       | 結果                                                                               |
| ------------------------------------------------------------ | ---------------------------------------------------------------------------------- |
| `block_large_read`                                           | `Read` が止まり、理由がモデルに届いた                                              |
| `inject_env_vars`                                            | 注入した変数の値が、コマンドの出力に出た                                           |
| `summarize_read`                                             | モデルに届いた本文が、偽の `aim` の要約に替わった                                  |
| `skill_usage_tracker`・`skill_enquete_stop`                  | Skill の使用を記録し、終了を 3 回止め、4 回目は諦めて終わった                      |
| `long_run_collector`・`long_run_statement_collector`         | 失敗 2 回（上限を 2 に下げた）で差し戻しを返した。発言の記録も同じファイルに入った |
| `task_tracker_session`                                       | `sessions.md` にセッションを記録した                                               |
| `summarize_webfetch`・`translate_prompt`・`recommend_skills` | 未確認（比較とテストだけ）                                                         |
