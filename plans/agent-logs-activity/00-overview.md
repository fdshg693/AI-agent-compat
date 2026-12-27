---
type: Plan
status: implementing-in-progress
steps: # 上から実行順
  01-research-contracts: done
  02-activity-and-claude: done
  06-research-remaining-clis: done
  03-other-tools: in-progress
  04-stats: todo
  05-docs-and-skill: todo
  99-wrap-up: todo
---

# agent-logs でスキル・フック・サブエージェントの利用を分析できるようにする - 概要

パスはアンブレラのルートから書く。`LOGS/` は `agent-compat/logs/agent-logs/` の略。

## 要件

元の依頼: 「`agent-logs` はスキル・フック・サブエージェント呼び出しなどを収集できなそうに見える。単語で調べる、特定のセッションを全部見る、はできるが、肝心の分析に役立たない」。

現状を確かめた結果:

| 対象             | いまの `agent-logs`                                                                                                                                                                                  |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| スキル           | ツール呼び出しとしては出るが、`stats --by tool-name` では `claude:Skill` の 1 行にまとまり、**どのスキルか分からない**。スラッシュコマンドと、`SKILL.md` を読む形の利用は数えない                    |
| サブエージェント | 子は別セッション（`parent_id`）として出るが、**種類が分からず、どの呼び出しがどの子かも結び付かない**。Copilot では、子の開始・終了の記録が `raw`（中身なし）になる                                  |
| フック           | **まったく出ない**。Claude Code の `attachment` と Copilot の `hook.*` を捨てている。Claude Code の `stop_hook_summary` は種別名だけの `system` になる（`show --json --raw` でだけ元の記録が見える） |
| ツールの失敗     | 結果の本文は出るが、成否の列が無い                                                                                                                                                                   |

完成後に、次の問いへコマンド 1 つで答えられるようにする。

1. どのスキルが、何回・いくつのセッションで・どう起動されたか。最後に使われたのはいつか
2. 候補として読み込まれているのに、一度も使われていないスキルはどれか
3. どの種類のサブエージェントが何回起動され、トークンと時間をどれだけ使ったか
4. どのフックが操作を止め、どのフックが失敗し、どれだけ時間がかかっているか
5. どのツール・MCP サーバーの呼び出しがよく失敗するか

対象外: グラフや画面、改善案の自動生成、フックの標準出力や注入した本文の表示、OpenTelemetry の取り込み、`infra/agent-log-archive` 側の表の拡張。

## 実装ステップ

1. [01-research-contracts.md](01-research-contracts.md) — 数え方を左右する記録の意味を確かめ、知識スキルに書く
2. [02-activity-and-claude.md](02-activity-and-claude.md) — 共通の形 `Activity` と `activity` コマンド、Claude Code の対応
3. [06-research-remaining-clis.md](06-research-remaining-clis.md) — Cursor・Cline・Antigravity の CLI を入れて、記録の形を確かめる
4. [03-other-tools.md](03-other-tools.md) — Copilot・Codex・Kilo と、残りのツールの対応
5. [04-stats.md](04-stats.md) — `stats --by skill|subagent|hook|mcp-server`、失敗の列、未使用スキル
6. [05-docs-and-skill.md](05-docs-and-skill.md) — README と使い方スキル
7. [99-wrap-up.md](99-wrap-up.md) — 報告事項と完了記録

Step 2 が終わった時点で、Claude Code の一覧は使える。

## 主要な決定事項

| 決定                                                                                                                | 理由                                                                                                                                                                                                                                       |
| ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `Event` を増やさず、別の型 `Activity`（1 件 = 1 回の利用）を作る                                                    | フックの 1 回の実行が複数の記録に分かれ、サブエージェントは呼び出し・結果・子セッションに分かれる。`Event` のままだと、集計する側が毎回組み立て直すことになる                                                                              |
| `export` の出力は変えない                                                                                           | `infra/agent-log-archive` は `session`・`event` 以外の行があるセッションを、取り込みのエラーにする。既存の本文検索にも影響させない                                                                                                         |
| アダプタに `iter_activities(session)` を足す。既定の実装は、何も返さない                                            | 対応していないツールがあっても壊れない。ツールごとの違いをアダプタに閉じ込める今の作りに合う                                                                                                                                               |
| 記録そのものと推定を `evidence`（`recorded`・`inferred`）で分ける                                                   | Codex にはスキル起動の専用の記録がほぼ無く、`SKILL.md` を読むコマンドから推定するしかない。混ぜると、ツール間の比較を誤る                                                                                                                  |
| 取れない値は `null`。「対応していない」と「0 件」を出力で区別する                                                   | フックの記録が無いツールを「フックは 0 回」と読ませないため。既存の規約（0 と `null` の区別）とも合う                                                                                                                                      |
| フックは、イベント名・対象のツール・スクリプト名・成否・時間だけを出す。本文と入力は `activity`・`stats` に出さない | 標準出力と入力には会話や秘密情報が入る。コマンドラインも、引数を落としてスクリプト名にする。Copilot のフック入力を出さない今の決まりを保つ。会話の側に写ったフックの文（止めた理由など）は、今までどおり `show`・`search`・`export` に出る |
| インデックスは作らず、毎回走査する                                                                                  | 今の全件走査は、この端末で十数秒。`--since` を付ければ数秒で済む                                                                                                                                                                           |

## 変更/新規ファイル一覧

### 新規

- `LOGS/agent_logs/activity.py`（一覧と、アダプタ共通の組み立て）
- `LOGS/tests/test_activity.py`・`test_stats.py`

### 変更

- `LOGS/agent_logs/`: `model.py`・`stats.py`・`cli.py`・`adapters/base.py`・`adapters/{claude,copilot,codex,kilo,cursor,antigravity}.py`・`adapters/cline/`
- `LOGS/tests/`: 各ツールの `test_*.py` と `fixtures/`
- `LOGS/`: `README.md`・`AGENTS.md`
- `agent-compat/_plugin/agent-compat-tools/skills/agent-logs-cli/`（`SKILL.md`・`README.md`）・同プラグインの `README.md`・`skills/CATALOG.md`（生成物）
- `skills/plugins/cc-knowledge/skills/claude-logs-investigate/log-format.md`
- `skills/plugins/ai-tools-knowledge/skills/{codex,copilot,kilo,cursor,cline,antigravity}-logs/`

## ルール更新ポイント

- `LOGS/AGENTS.md`: `activity.py` の役割、`iter_activities` の契約、フックの本文を出さない決まり、対応する `kind` の宣言（Step 2）。アダプタを足す手順に「スキル・サブエージェント・フックの記録」を加える（Step 3）。候補のスキルと成否の契約（Step 4）
- 知識スキル: 記録の形と数え方（Step 1）。形式の説明の正本はここで、アダプタの docstring には判断だけを書く

## 組み替えの記録

- 2026-12-28 Step 1 で Cursor・Cline・Antigravity の記録を確かめられなかったので、CLI を入れて確かめる Step 6 を Step 3 の前に足した。組み替え前: `0dddee0`

## 進め方

- **実行主体**: メインのエージェントが `steps` の順に進める。
- `agent-compat/` と `skills/` はサブモジュール。作業単位のコミットはそれぞれの中で行い、アンブレラのポインタはステップの完了時に更新する。`*-logs` を変えたら、アンブレラのルートで `just agent-compat-sync` を実行する。
- このリポジトリは公開なので、プラン・フィクスチャ・コミットに、実ログの本文・プロジェクト名・スキルごとの件数を書かない。構造だけを書く。
