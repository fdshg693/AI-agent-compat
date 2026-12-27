---
type: Plan Step
---

# Step 4: 分析用の集計

## やること

[概要の 5 つの問い](00-overview.md#要件)に、次のコマンドで答えられるようにする。

| 問い | コマンド                                  | 主な列                                                                             |
| ---- | ----------------------------------------- | ---------------------------------------------------------------------------------- |
| 1    | `stats --by skill`                        | セッション数・回数・起動のしかた・推定の数・失敗・最終利用                         |
| 2    | `stats --by skill --unused`               | 候補に出たセッション数・最後に出た日（利用が 0 回のものだけ）                      |
| 3    | `stats --by subagent`                     | セッション数・回数・失敗・子のトークン・子のツール呼び出し数・時間（合計と中央値） |
| 4    | `stats --by hook`                         | セッション数・記録された回数・止めた数・失敗・時間（中央値と最大）                 |
| 5    | `stats --by tool-name`・`--by mcp-server` | 今の列に加えて、失敗の数と、成否が分かる呼び出しの数                               |

## 読むべきファイル

- 最優先: `LOGS/agent_logs/stats.py`（`Bucket`・`aggregate`・`totals`）、`cli.py` の `cmd_stats`
- 成否の記録: Claude Code は `tool_result` の `is_error`、Copilot は `tool.execution_complete` の `success`、Kilo は `state.status`（`bash` の失敗は `metadata.exit` が 0 以外）。Antigravity は `status: ERROR` か `exit_code` が 0 以外。Cline は `is_error` か、結果の `content[]` の `success: false`（1 つでもあれば失敗。コマンドの失敗に `is_error` は付かない）。Cursor は `store.db` の `highLevelToolCallResult.output` のキー（`failure`・`error` なら失敗。IDE は `None`）。Codex は出力の文字列（`exec_command` の `Process exited with code`、`exec` の `Script failed`）で、`exec` は中のコマンドの失敗を含まない。分からないものは `None`
- `stats` の JSON を読んでいる所が無いかの確認: `rg -n "agent-logs.*stats"` をアンブレラで実行する

## 触るファイル

- 新規: `LOGS/tests/test_stats.py`
- 変更: `LOGS/agent_logs/stats.py`・`cli.py`・`model.py`・`adapters/`（成否の取り出しと、候補のスキル。`base.py` を含む）、`LOGS/AGENTS.md`、`LOGS/tests/test_export.py`

## 決定事項・注意点／落とし穴

- **ツールごとに行を分ける。** 行の鍵は `claude:<名前>` のように、今の `tool-name` と同じ形にする。記録のされ方が違うため。名前が `null` なら `(unknown)` とし、フックだけは `copilot:(preToolUse)` のようにイベント名で分ける。Copilot では、問い 4 の「どのフックか」にはイベントまでしか答えられない。
- 選んだ集計に対応していないツールは、`activity` と同じく標準エラーに 1 行で示す。
- 今ある `stats` の列と JSON のキーは変えず、足すだけにする。
- 成否は `Event` に `None` 可の項目として持たせ、`to_dict` では出さない。`export` の行を変えないため。`show --json` にも出さない。
- **MCP** はツール名 `mcp__<server>__<tool>` から取り出す。別の `kind` は作らない。この形でないツールは「対応していない」と示す。
- **未使用スキル**は、候補の一覧が記録に残る Claude Code だけで出す。期間内に候補へ出たものだけが対象で、入れてあるファイルは調べない。候補は、アダプタの新しいメソッド（候補の名前と時刻を返す。既定は「対応していない」）から取る。`Skill` を通らない利用は見えないので、見出しは「利用の記録が無い」とする。候補の名前と記録の名前は同じ形なので、`plugin:name` と `name` は別のスキルとして扱い、まとめない（同じセッションに両方が並ぶことがあり、同じものとは限らない）。`disable-model-invocation` のスキルは候補に出ないので、対象にならないことを説明に書く。
- **サブエージェントのトークン**は子セッションの合計を使い、**子ごとに 1 回だけ足す**（同じ子を再開した呼び出しで重複させない。ツール呼び出し数と時間も同じ。テストに入れる）。子セッションの無い Copilot は、合計の列に `tokens_total` を入れ、内訳は `null` にする。`--since` の範囲外に子の一部があっても、子の全体を数える。子が見つからない分は `null` のままにし、何件分の合計かを出す。孫の分は子に足さず、それぞれの行に入れる。
- **スキルごとのトークンは出さない。** `attributionSkill` はスキルの後の同じターン全体に付き、スキル自体の費用ではない。列にすると、長い作業の始めに使うスキルほど高く見える。
- フックの「止めた割合」は出さない。Claude Code では、静かに成功した実行が（`Stop` 以外）記録されないため。時間も、記録された実行だけの値だと説明に書く。
- 人が拒否した呼び出し（Claude Code の `toolDenialKind`、Copilot の `error.code: denied`、Antigravity の `permission check failed for` で始まる `error`、Cline の `requires approval in a TTY session`、Cursor の `output.rejected`）も失敗の記録になる。ツールの失敗に含めず、成否は `None` にする。

## 実行中に判明した変更

- Step 1 の結果で、スキルごとのトークンと止めた割合を出さないこと、拒否を失敗に含めないことを決めた。
- Step 6 の結果で、Antigravity・Cline・Cursor の成否と拒否の見分け方を加えた。
- Kilo の `bash` は失敗しても `completed` なので、`metadata.exit` も見る。Claude Code には `toolDenialKind` の無い拒否があるので、本文の先頭でも見分ける。
- Cursor の成否は `store.db` を読まないと分からない。`export` の警告と終了コードを変えないよう、`stats` だけが使う `iter_tool_events` に分けた。
- サブエージェントの時間は、呼び出しに記録された値（再開した分は足す）を使い、無ければ子セッションの長さにした。Claude Code で両方ある 457 件では、比の中央値が 1.0。再開された子では、長さに待ち時間が入る。
- 結果の `tokens_total` を代わりに使うのは Copilot と Cline だけにした。Claude Code の値は子の実行全体の合計ではない。
- CPU 時間は、`--by tool-name` が 13 秒から 17 秒、ほかの集計も 14〜18 秒。30 秒に届かないので、絞り込みは足していない。

## ルール更新ポイント

- `LOGS/AGENTS.md` と `adapters/base.py` の docstring: 候補のスキルを返すメソッドと、`to_dict` に出さない成否の項目

## 作業単位

- [x] `--by skill`・`--by subagent`・`--by hook`
- [x] `--unused`
- [x] ツールの成否の列と `--by mcp-server`

## 進め方

- **実行主体**: メインのエージェント。
- 実機で 5 つの問いを 1 回ずつ流し、所要時間を今の `stats --by tool-name` と比べる。全件で 30 秒を超えたら、必要な行だけをパースする絞り込みを足す。
