---
type: Plan
status: planning-breakdown
steps:
  align-min-python: todo
  wrap-up: todo
---

# 生成フックの Python の下限と版の検査を合わせる 実装プラン

## やること

アンブレラの `just versions-check` と、CI の同じ検査が、生成フックの `requires-python = ">=3.9"` で失敗している。フックの下限と、版の方針（3.10 以前は使わない）を合わせ、検査を通す。

2026-12-27 に確認した失敗は 1 件だけ:

```text
agent-compat/hooks/agent-tooling/agent_tooling/hooks/generated/claude/skill_usage_tracker.py:3:
python >=3.9 allows a banned version (3.10 and older)
```

## 読むべきファイル・実行推奨Grep

**版がどこから来るかを確かめるため（優先度: 高）**

- 読む: `agent-compat/hooks/agent-tooling/agent-hook-kit.toml` — `min_python = "3.9"`
- 読む: `agent-compat/hooks/agent-hook-kit/agent_hook_kit/build/kit_hooks.py` の `script_block`・`start_guard` — 同じ値から、PEP 723 の `requires-python` と、起動時の版の確認の両方を作る

**方針と例外の書き方を知るため（優先度: 高）**

- 読む: アンブレラの `maintenance/docs/dependency-policy.md` の「例外」と、`registry/versions.yaml` の `exceptions`

## 触るファイル

どの案にするかで変わる（下の「決定事項」）。生成物は手で直さず、`just --justfile agent-compat/hooks/agent-tooling/justfile generate` で作り直す。

## 決定事項・注意点

着手前に、次のどれにするかを決める（未定）。

| 案                                                              | 良い点                                        | 困る点                                                                                                                               |
| --------------------------------------------------------------- | --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| PEP 723 の `requires-python` だけを 3.11 以上にする             | 移行前の `skill_usage_tracker` と同じ値に戻る | キットのビルドに、`min_python` とは別の下限が要る。`python3` で直接起動したときの下限（3.9）とは分かれる                             |
| `min_python` を 3.11 に上げる                                   | 値が 1 つのまま、方針とも合う                 | macOS の `/usr/bin/python3`（3.9.6）で起動したフックが、起動時の確認で何もせずに終わる（`on_error="deny"` のフックは操作を拒否する） |
| `registry/versions.yaml` の `exceptions` に見直し日付きで入れる | コードを変えない                              | 終了した版を許す期間が延びる                                                                                                         |

- 原因: `53aeb19` で `skill_usage_tracker` をキットに移したとき、ビルドが `min_python` から PEP 723 のブロックを作るようになり、`>=3.11` から `>=3.9` に変わった。
- PEP 723 のブロックが付くのは、外部の依存を宣言したフックだけ。検査に当たるのが 1 件だけなのはこのため。
- `agent-hook-kit` のプラン（[00-overview.md](agent-hook-kit/00-overview.md)）が、フックの下限を 3.9 と決めている。変えるなら、その決定も直す。

## ルール更新ポイント

- 下限を変えたら、`agent-compat/hooks/agent-hook-kit/AGENTS.md` の「Python 3.9 で動かす」の説明を直す。

## 進め方

- **実行主体**: メインエージェント。案の選択はユーザーに確認する。
- 着手する前に、アンブレラの `plans/guides/plan-writing.md` のプランレビューを 1 回受けて `ready` にする。
- 検証: `just versions-check` と `generate-check` が通り、`agent-tooling` と `agent-hook-kit` のテストが通る。

## 報告事項

## 完了記録
