---
type: Plan Step
---

# 最後のステップ: 報告と削除の確認

手順は [plan-execution.md「完了後の後片付け」](../../../plans/guides/plan-execution.md#完了後の後片付け最後のステップ)。

## 報告事項

- [x] 古い定期アップロードは 2026-12-24 の成功を最後に止まっていた。この Mac は `agent-logs push` に切り替えて解消した。ほかの端末は親プランで切り替える（Step 4） → 別のプランへ: アンブレラの `plans/agent-logs-remote-rollout.md`
- [x] `infra` の `just search` には、この Mac の新しいセッションが入らない。代わりに `agent-logs pull` の後の `agent-logs search --from all` で探す（Step 4・5） → 別のプランへ: infra の `plans/agent-log-archive-storage-only.md`
- [x] この Mac の `agent-logs` は `--editable` でないので、ソースを更新したら入れ直す（README の「定期実行」。Step 4） → このプランで対応: 0.1.24 に入れ直した。ほかの端末の分は親プランに書いた
- [x] 旧形式のオブジェクトは、`v2` と重なる分も残る。消すかどうかは、端末が分からないものを含むのでユーザーが決める（プラン作成時） → 別のプランへ: infra の同プラン
- [x] 全端末が同じ接続文字列を使うので、どの端末からも、ほかの端末の分を読み、消せる。端末ごとに権限を分けるかは `infra` 側の話（プラン作成時） → 別のプランへ: infra の同プラン
- [x] 既定の場所の DB（codex・kilo・cline・cursor）は今も `mode=ro` で開くので、そのツールが動いていないときは `-wal`・`-shm` が残りうる。`copy` に揃えるかは、DB の大きさと所要時間を見て決める（Step 2 で専用 home の分だけ直した） → 別のプランへ: [agent-logs-read-safety](../agent-logs-read-safety.md)
- [x] `export` と `search` などの警告は今も例外の文をそのまま出すので、SQLite の例外に会話の本文が写ることがある。`push` だけ直した（Step 3 のレビュー） → 別のプランへ: [agent-logs-read-safety](../agent-logs-read-safety.md)
- [x] タグのファイルごと消えた場合は「タグ無し」と区別できず、24 時間以内のセッションはタグの無い版に置き換わる（Step 3 のレビュー） → 別のプランへ: [agent-logs-read-safety](../agent-logs-read-safety.md)
- [x] この Mac の `~/.local/share/agent-logs/archive/main/` に、全端末の会話の写し（556 MB）がある。要らなければフォルダごと消してよい（Step 5） → 報告のみ
- [x] `pull` は定期実行にしていない。要るなら、`push` と同じ形でジョブを足す（Step 5） → 報告のみ
- [x] 旧形式でしか残っていないセッションが 4,155 件ある。旧形式を消すと失われる（Step 5） → 別のプランへ: infra の同プラン

## 完了記録

- **完了範囲**: 起動元とタグ、専用 home の読み取り、`push`（フォルダと Azure Blob）、`pull` と写しの読み取り。
- **検証結果**: 入れ直した 0.1.24 で、`pull --dry-run` は 10,167 件すべてが取得済み、`push --dry-run` も全ツールを読めた。
- **計画との差分**: 検索の索引は作らない（走査が 60 秒に収まった）。ほかの差分は各ステップの「実行中に判明した変更」のとおり。
