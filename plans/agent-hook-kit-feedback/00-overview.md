---
type: Plan
status: implementing-in-progress
steps: # 上から実行順
  01-research-contracts: done
  02-missing-file-guard: done
  03-registrations: done
  04-paths: done
  05-events: done
  06-once: done
  07-snippet-and-check: done
  08-migrate-agent-tooling: paused
  09-docs-and-release: in-progress
  99-wrap-up: todo
---

# agent-hook-kit へのフィードバック 10 件の対応 - 概要

パスはアンブレラのルートから書く。`KIT/` は `agent-compat/hooks/agent-hook-kit/`、`TOOLING/` は `agent-compat/hooks/agent-tooling/`、`SKILL/` は `agent-compat/_plugin/agent-compat-tools/skills/writing-agent-hooks/` の略。

## 要件

`writing-agent-hooks` 宛てに届いた 2026-12-27 のフィードバック 10 件を、すべてこのプランで対応する。原文は `tools/skill-tools/fb/skills/writing-agent-hooks/20261227-<時刻>-fb.md`（gitignore 済みで、この端末にだけある）。

| 時刻     | 優先度 | 内容                                                                             | ステップ |
| -------- | ------ | -------------------------------------------------------------------------------- | -------- |
| `041847` | 高     | フックのファイルが無いと終了コード 2 になり、対象のツールが全部止まる            | 1・2     |
| `041851` | 高     | `registrations` に書き忘れたイベントを、ビルドが警告する                         | 3        |
| `041856` | 高     | `snippet` の uv-script 対応、`generated/` を直接指す登録、登録の検査コマンド     | 7・9     |
| `041853` | 中     | 導いた登録に `timeout` などだけを足す。Claude Code の Glob・Grep だけを外す      | 3・4     |
| `040731` | 記載無 | シェルのパス推定で `nl` に対応する                                               | 4        |
| `041859` | 中     | ワイルドカード、空白のエスケープ、サブシェル、`bash -lc`、`awk`・`bat`。対応の表 | 4・9     |
| `041901` | 中     | フォルダとファイルを見分ける                                                     | 4        |
| `041905` | 中     | サブエージェントの開始・終了と、圧縮の完了を型付きのイベントにする               | 1・5     |
| `041903` | 中     | 「1 回だけ」を記録する部品                                                       | 6        |
| `041907` | 中     | `recipes.md` に「触ったファイルに応じて文書を渡す」例                            | 9        |

- 新しい部品は、`agent-tooling` の既存のフックにも使わせる（Step 8）。
- 対象外: 同じ時期に届いた別の対象への 3 件（`codex-hooks` スキル、`skill-tools` の `feedback add`、`plans` テンプレート）。フィードバックが「拾えなくてよい」とした `for` の変数などの推定。

## 実装ステップ

1. [01-research-contracts.md](01-research-contracts.md) — 起動の失敗の扱いと、イベントの契約を実機と文書で確かめる
2. [02-missing-file-guard.md](02-missing-file-guard.md) — ファイルが無くてもツールを止めない登録コマンド（`skill-tools` を含む）
3. [03-registrations.md](03-registrations.md) — 登録の警告と、導いた登録への上書き
4. [04-paths.md](04-paths.md) — シェルのパス推定、`event.files`、検索ツールの除外
5. [05-events.md](05-events.md) — `SubagentStart`・`SubagentStop`・`Compacted`
6. [06-once.md](06-once.md) — `Once`
7. [07-snippet-and-check.md](07-snippet-and-check.md) — `snippet` の拡張と `check-registrations`
8. [08-migrate-agent-tooling.md](08-migrate-agent-tooling.md) — 既存のフックを新しい部品へ移し、入れ直す
9. [09-docs-and-release.md](09-docs-and-release.md) — 例と文書、`v0.4.0` の公開、フィードバックの消し込み
10. [99-wrap-up.md](99-wrap-up.md) — 報告事項と完了記録

## 主要な決定事項

| 決定                                                                                                      | 理由                                                                                                                                                    |
| --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1 つの新しいプランにし、`skill-tools` の変更（Step 2）もここに含める                                      | 変更の中心はキットで、`skill-tools` の分は登録コマンドの組み立てだけ。作業単位をリポジトリごとに分ければ、1 項目が 2 つのリポジトリにまたがることは無い |
| 入れ済みのフックの登録が変わる変更は、Step 8 でまとめて 1 回で入れ直す                                    | Codex は登録が変わると信頼が外れる。ユーザーに `/hooks` で信頼し直してもらうのを 1 回で済ませる                                                         |
| 版は 0.4.0。`pyproject.toml` は 0.3.0 だが、タグは `v0.2.0` までで、0.3.0 はタグを打たずに 0.4.0 へ含める | `CHANGELOG.md` の 0.3.0（Python の下限を 3.11 に変更）は残す。利用者は 0.2.0 から上げるので、上げ方の案内は 0.2.0 からの差分で書く                      |
| ツールごとの違いは `Agent` のデータか `cli.py`・`registrars.py` の登録の表に書く                          | `KIT/AGENTS.md` の決まり。本体や実行部にツール名の分岐を増やさない                                                                                      |

- 前のプラン `agent-hook-kit`（キットの作成と、既存フック 18 本の移行）は完了した。今回のフィードバックは、その最後の試用の結果。残っていた確認と push を Step 1・8・9 に引き継いだ。
- 関係するプラン: `tools/plans/skill-tools-1-0/` の Step 5 が、`catalog.json` の知らないキーの扱いを変える予定。同じ Step は「source 側の形式の番号は 1.x の間は上げない」とも決めているので、`catalog.json` の版 2（Step 2）は `skill-tools` 1.0 より前に出す。1.0 が先に出ていたら、Step 2 の形を決め直す。

## 変更/新規ファイル一覧

### 新規

- `KIT/agent_hook_kit/state.py`・`folders.py`、`KIT/agent_hook_kit/registration.py`（登録コマンドの組み立てと検査。`cli.py` から分ける）
- `KIT/tests/test_state.py`・`test_registration.py`

### 変更

- `KIT/agent_hook_kit/`: `shell.py`・`events.py`・`tools.py`・`hook.py`・`runtime.py`・`agent.py`・`declared.py`・`__init__.py`・`cli.py`・各ツールの `adapter.py`・`payloads.py`・`kilo/bridge.ts`・`build/{hook_specs,kit_hooks,builder}.py`・`testing/`
- `KIT/`: `tests/`・`README.md`・`AGENTS.md`・`CHANGELOG.md`・`pyproject.toml`
- `TOOLING/agent_tooling/`: `scoped_rules`・`nested_agents_md`・`notify` の本体と `hook.yaml`、`hooks/common/cache.py`、`core/scoped.py`、生成物。`TOOLING/tests/`
- `tools/skill-tools/`: `skill_tools/hooks/{catalog,registrars}.py`・`skill_tools/models.py`・`docs/hooks.md`・`tests/`
- `SKILL/`: `SKILL.md`・`references/{api,recipes}.md`
- `maintenance/docs/{hook-distribution,skill-tools-contract}.md`

## ルール更新ポイント

- `KIT/AGENTS.md`: 公開 API の定義に `agent_hook_kit.state` を足す（Step 6）、起動できないときの終了コード（Step 2）、共通に上げたイベント（Step 5）、`state.py` の役割（Step 6）、`registration.py` の役割と「ツールを足す手順」（Step 7）
- `TOOLING/agent_tooling/hooks/AGENTS.md`: 記録には `Once`、ファイルだけを見るなら `event.files`、`hook.yaml` の新しいキー（Step 8）
- `maintenance/docs/skill-tools-contract.md`・`hook-distribution.md`: `catalog.json` の `onError` と版 2（Step 2）

## 進め方

- **実行主体**: メインのエージェントが `steps` の順に進める。
- `agent-compat/` と `tools/` はサブモジュール。作業単位のコミットはそれぞれの中で行い、アンブレラのポインタはステップの完了時に更新する。無関係な変更で止まったら、自分の変更を残して先へ進む。
- キットのコードは各フックの成果物に埋め込まれる。キットを変えた作業単位（Step 2〜6）では、`TOOLING/agent_tooling/hooks/generated/` の再生成も同じコミットに入れる。
- Step 9 の公開まで、使い方スキルの変更は push しない（公開版に無い機能が載るため）。例外は Step 2 の最初の作業単位。
- push・タグ・グローバルのフックの更新は、その都度ユーザーの了承を得る。
