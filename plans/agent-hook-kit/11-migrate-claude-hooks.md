---
type: Plan Step
---

# Step 11: Claude Code 専用の 11 本を移す

> [10-migrate-multi-agent-hooks.md](10-migrate-multi-agent-hooks.md) の続き。

## やること

1 ツール専用のフックも同じ書き方にし、`adapters/claude/common/runtime.py` の自作の入出力（標準入力の読み取り、`finish()`、終了コード）を無くす。対象ツールは増やさない。

## 読むべきファイル・実行推奨Grep

**移すものと残すものを分けるため（優先度: 高）**

- 読む: `agent-compat/hooks/agent-tooling/agent_tooling/adapters/claude/` の対象 11 本と `common/`
- 読む: `agent_tooling/hooks/AGENTS.md` の「Claude 専用フック」— パス、`.env`、状態の置き場所の決まり

**今の振る舞いを保つため（優先度: 高）**

- 読む: `tests/claude_hooks/`（成果物に標準入力を流すテストが多い）

## 触るファイル

（`agent-compat/hooks/agent-tooling/` から）

### 新規

- `agent_tooling/hooks/scenarios/<id>/body.py`（11 本）

### 変更

- 11 本の `hook.yaml`、`tests/claude_hooks/`、生成物、`agent-compat/plans/agent-hook-kit/progress/10-migration-notes.md`
- `agent_tooling/hooks/common/` — `adapters/claude/common/` から、残りの処理（`aim_client`・`long_run_state`・`skill_enquete_state`・`skill_frontmatter`、`runtime.py` の `env_int`）を移す

### 削除

- 11 本の `agent_tooling/adapters/claude/<id>.py`、`adapters/claude/common/`

## 決定事項・注意点／落とし穴

| 決定                                                                                                       | 理由                                                                                                   |
| ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `HOOK_LOG` のデバッグログと `.env` は、`hooks/common/` の処理として残す                                    | 利用者が使っている設定。キットの `AGENT_HOOK_KIT_LOG` はペイロードの値を書かないので、代わりにならない |
| 終了コード 2 と標準エラーでの拒否・継続（`block_large_read`・`skill_enquete_stop`）は、JSON の応答に変わる | キットは終了コードを使わない。Claude Code での効果は同じ。実機で確かめ、意図した違いとして記録する     |
| 11 本も「1 ツールだから」と例外にしない                                                                    | 例外を認めると、入出力の自作が残る                                                                     |

- 落とし穴: `inject_env_vars` は、値の入ったコマンドを扱う。ログとテストの出力に、環境変数の値を残さない。
- 落とし穴: `skill_enquete_stop` は、試行回数の上限で諦めてユーザーに表示する。`Continue` の無限ループを防いでいるのはこの処理なので、必ず残す。
- 落とし穴: `long_run_state` などの状態ファイルは、成果物の隣（`hook_dir()`）にある。本体の場所が変わっても、解決先を変えない。`long_run_state` はツールの引数の `dict` を受けて中のキーを読むので、キットの型付きの値を受ける形に変える。
- 落とし穴: この端末で動いているフックもある。入れ済みのものは、テストと比較が済んでから `skill-tools hooks` で更新する。

## ルール更新ポイント

- なし（Step 12 でまとめて行う）

## 作業単位

- [x] `block_large_read`・`inject_env_vars`・`task_tracker_session`
- [x] `summarize_read`・`summarize_webfetch`・`translate_prompt`
- [x] `long_run_collector`・`long_run_statement_collector`
- [x] `skill_usage_tracker`・`skill_enquete_stop`・`recommend_skills`

## 計画との差分

- `HOOK_LOG` の記録は、`hooks/common/hook_log.py` に足した `debug_log()` で書く
- `long_run_state` は、キットの型ではなく、フックが組み立てた記録を受け取る。`hooks/common/` はキットを import できないため
- 消えたファイルを指す文書は、ここで直した。書き方の統一は Step 12 のまま
- アンブレラに入っているフックは更新していない。Step 12 の作業単位（`just hooks-update`）でまとめて行う

記録: [10-migration-notes.md](progress/10-migration-notes.md#step-11-claude-code-専用の-11-本)

## 進め方

- **実行主体**: メインのエージェント。確かめ方は Step 10 と同じ。代表の数本（拒否、引数の書き換え、結果の差し替え、継続）は、Claude Code の実機でも確かめる。
