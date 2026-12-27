---
type: Plan Step
---

# 最後のステップ: 報告事項と完了記録

手順は [plan-execution.md「完了後の後片付け」](../../../plans/guides/plan-execution.md#完了後の後片付け最後のステップ)。

## 報告事項

- [ ] 今の `Event` の集計は、fork で写された呼び出しも数えている（プラン作成時に確認。このプランでは変えない）。`forkedFrom` の印が無い写し（`--fork-session`）と、Codex の fork・サブエージェントに写された履歴も同じ
- [ ] スキルごとのトークンと、フックを止めた割合は出せない（理由は Step 4 の決定事項）
- [x] `~/.local/bin/uv` が古い 0.7.13 で、`uv.lock` を旧形式に書き換えることがあった。0.13.15 に更新して解決した。`uv self update` は使えないので、`mise.toml` の版を上げたらこちらも手で更新する → 対応済み（2026-12-28）

- [ ] ClinePass と Cline のアカウントは 2027-01-15 に終わる（公式の告知）。`cline-cli-use` スキルと `registry/models.yaml` の `cline` は ClinePass を前提にしているので、見直しが要る
- [ ] Cursor の公式文書が Grok Build のものに変わり、`cursor-agent` を「legacy CLI」と呼んでいる。後継の `grok` は、設定もフックも `.grok/` に置く。ログの置き場は調べていない
- [ ] Step 6 で `agent`（Cursor CLI）と `cline` をこの端末に入れた。要らなければ消せる

## 完了記録
