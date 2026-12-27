---
type: Plan
status: planning-breakdown
steps:
  client: todo # run_aim の起動方法と、古い記述
  no-expand: todo # 本文を渡す 3 本のフック
  wrap-up: todo
---

# フックから aim を呼ぶ所の直し 実装プラン

## やること

`aim` は Python 製から Node 製（pnpm で入れる）に替わった。フックが `aim` を呼ぶ共通の関数 `run_aim` に残る問題を直す。

- **client**: Windows でも起動できるようにする。旧 aim 向けの記述を消す。
- **no-expand**: `summarize_read`・`summarize_webfetch`・`translate_prompt` が渡す本文の中の `@path` を、ファイルとして展開させない。

## 読むべきファイル・実行推奨Grep

**起動と展開の動きを確かめるため（優先度: 高）**

- 読む: `hooks/agent-tooling/agent_tooling/hooks/common/aim_client.py`
- 読む: `hooks/agent-tooling/agent_tooling/hooks/scenarios/recommend_skills/body.py` — `expand_paths=False` を渡している見本
- 読む: `hooks/agent-tooling/tests/claude_hooks/test_claude_only_hooks.py` の `run_aim` のテスト
- Grep: `run_aim\(`（`hooks/agent-tooling/`）

## 触るファイル

- `hooks/agent-tooling/agent_tooling/hooks/common/aim_client.py`
- `hooks/agent-tooling/agent_tooling/hooks/scenarios/` の `summarize_read/body.py`・`summarize_webfetch/body.py`・`translate_prompt/body.py`
- `hooks/agent-tooling/tests/claude_hooks/test_claude_only_hooks.py`

`hooks/generated/` は生成物なので、手で直さず作り直す。

## 決定事項・注意点／落とし穴

| 決定                                                          | 理由                                                                                                                                                           |
| ------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| コマンドは `shutil.which("aim")` で解決してから起動する       | Windows では pnpm が `aim.cmd` を作るので、`subprocess.run(["aim"])` では見つからない見込み。**未確認**なので、着手時に Windows の端末で再現と修正後を確かめる |
| 本文を渡す 3 本は `expand_paths=False` にする                 | ファイルや Web ページやプロンプトの本文に `@path` があると、aim がファイルを読んで送りうる。存在しないパスなら失敗する                                         |
| docstring の「OpenRouter-backed」と `PYTHONIOENCODING` を消す | 新しい aim は複数のプロバイダに対応し、Node なので `PYTHONIOENCODING` は効かない                                                                               |

- `which` が何も返さないときも、今と同じく `OSError` の系統で呼び出し側に伝える。
- 新しい aim は、プロンプトと応答をログ（`tools/llm/aim/logs/`）に残す。`recommend_skills` は、プロンプトの先頭 4,000 字をスキル 30 件ごとに 1 回ずつ送るので、同じ文がその回数だけ溜まる。このプランでは変えないが、フックの説明に書くかを `client` で決める。
- この Mac には、`aim` を呼ぶフックは入っていない（2026-12-28）。

## ルール更新ポイント

- なし。`run_aim` の docstring に書けば足りる。

## 進め方

- **実行主体**: メインエージェント。Windows の確認は、その端末のセッションで行う。

## 報告事項

## 完了記録
