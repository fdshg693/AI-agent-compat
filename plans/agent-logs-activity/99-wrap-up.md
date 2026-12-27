---
type: Plan Step
---

# 最後のステップ: 報告事項と完了記録

手順は [plan-execution.md「完了後の後片付け」](../../../plans/guides/plan-execution.md#完了後の後片付け最後のステップ)。

## 報告事項

- [ ] 今の `Event` の集計は、fork で写された呼び出しも数えている（プラン作成時に確認。このプランでは変えない）。`forkedFrom` の印が無い写し（`--fork-session`）と、Codex の fork・サブエージェントに写された履歴も同じ
- [ ] スキルごとのトークンと、フックを止めた割合は出せない（理由は Step 4 の決定事項）
- [ ] PATH の先頭にある `uv` が 0.7.13（`~/.local/bin/uv`）で、アンブレラの `required-version` を読めない。`--frozen` なしの `uv run` が `uv.lock` を作り直す（Step 1 で起き、元に戻した）。`mise exec -- uv` なら起きない。アンブレラのコミットのフックでも古い `uv` が使われ、`uv.lock` を旧形式でステージしたことがある（コミット前に差分を見る）

## 完了記録
