---
type: Plan Step
---

# 最後のステップ: 報告と削除の確認

> [00-overview.md](00-overview.md) の最後のステップ。手順は [plan-execution.md「完了後の後片付け」](../../../plans/guides/plan-execution.md#完了後の後片付け最後のステップ)。

## 報告事項

- [x] Cursor は Claude Code 用のフックも既定で実行する（公式文書。実機では未確認） → このプランで対応（全フックをキットに移し、二重に動かないようにした）
- [x] Antigravity の `ephemeralMessage` が非推奨になった → このプランで対応（`nested_agents_md`・`scoped_rules`）
- [x] Antigravity の `PreToolUse` の `decision` は任意 → 報告のみ（誤った説明は `adapters/` と一緒に消えた）
- [x] `writing-hooks`・`codex-hooks`・`cursor-docs` スキルの記述が古い → 報告のみ（`skill-tools feedback add` で 3 件残した）
- [x] Codex の実機確認 → 済んだ分は [progress/10-migration-notes.md](progress/10-migration-notes.md#実機での確認)。`protect_generated`、`notify` の完了通知、`agent_mailbox` の表示は、別のプランへ: [Step 8](../agent-hook-kit-feedback/08-migrate-agent-tooling.md)
- [x] `agent-compat` の `mac` が `main` に未マージで、使い方スキルの README へのリンクが開けない → 別のプランへ: [Step 9](../agent-hook-kit-feedback/09-docs-and-release.md)
- [x] アンブレラの push が済んでいない → 別のプランへ: [Step 9](../agent-hook-kit-feedback/09-docs-and-release.md)
- [x] `nested_agents_md` は、Codex のサブエージェントに、親が見た `AGENTS.md` を渡さない → 別のプランへ: [Step 8](../agent-hook-kit-feedback/08-migrate-agent-tooling.md)
- [x] `agent_sessions` が macOS で PID を記録できない → 済み（`agent-live` プランで直し、Codex でも確かめた）
- [x] `agent_sessions` は Codex のサブエージェントを区別しない。サブエージェントの `SessionEnd` が親の ID で届くかは未確認 → 別のプランへ: [Step 1](../agent-hook-kit-feedback/01-research-contracts.md)
- [x] PyPI での公開 → 対応しない（対象外。必要になったら別に決める）

## 完了記録

- **完了範囲**: フック 18 本すべてをキットの型に移し、`adapters/` を消し、`v0.2.0` を公開した。ユーザーが別のリポジトリで試した。
- **検証結果**: テストはキット 512 件、`agent-tooling` 920 件が通った（2026-12-27）。 18 本の `hook.yaml` がすべて `module` を持つ。逆戻りは `test_hook_rules.py` が検査する。Claude Code・Copilot CLI・Codex は実機でも確かめた（未確認の項目は上のとおり）。Cursor・Antigravity・Kilo Code は端末に無く、実機では未確認。
- **計画との差分**: 試用の結果の反映は `agent-hook-kit-feedback` プランに分けた。各ステップの差分は「計画との差分」にある。
