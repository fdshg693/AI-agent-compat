---
type: Plan Step
---

# 最後のステップ: 報告と削除の確認

> [00-overview.md](00-overview.md) の最後のステップ。手順は [plan-execution.md「完了後の後片付け」](../../../plans/guides/plan-execution.md#完了後の後片付け最後のステップ)。

## 報告事項

- Cursor は、`.claude/settings.json` と `~/.claude/settings.json` の Claude 用フックも既定で実行する（公式文書）。今の生成物にある判定は Copilot 用だけなので、Claude 用と Cursor 用の両方を入れた環境では二重に動きうる。実機では未確認。キットの分は Step 4 で対処した。既存のフックは Step 10・11 でキットに移すと直る。
- 既存の Antigravity 用フック（`nested_agents_md`・`scoped_rules`）が使う `ephemeralMessage` は、公式文書で非推奨になった。`nested_agents_md` は Step 5 で直した。`scoped_rules` は Step 10 で直した。
- Antigravity のアダプタの説明にある「`PreToolUse` の `decision` は必須」は、今の公式文書と違う（任意で、省略は `allow`）。
- 知識スキルに古い記述がある: `writing-hooks`（終了コード 1・2 でも有効な JSON は読まれる）、`codex-hooks`（`Interrupt` などのイベントと、`SessionStart` の `source` の `fork` が無い）。詳細は [progress/01-contracts.md](progress/01-contracts.md) の「出典間の食い違い」。
- Cursor の公式のフック文書は `docs.grok.com` へ転送され、製品名が Grok Build になっている。`cursor-docs` スキルの URL と説明の見直しが要る。
- Codex での `protect_generated`・新しい `nested_agents_md` の動作は未確認（Step 7 で確かめる）。
- `agent-hook-kit` のタグは公開したが、`agent-compat` の `mac` は `main` に未マージ。使い方スキルの README へのリンクは `main` を指すので、マージするまで開けない（Step 7 の前にマージする）。
- `nested_agents_md` は、Codex のサブエージェントに、親が見た `AGENTS.md` を渡さない（前からの動作）。
- `agent_sessions` は、macOS では PID を記録できず、いつも `unknown` になる（前からの不具合）。`core/sessions.py` の `_ps_value` が、見出しの出ない `ps -o comm=` の 2 行目を読むため。異常終了したセッションは、PID ではなく 12 時間の期限で消える。機能を変えない移行なので直していない。→ `agent-live` プランの Step 7 で直した（2026-12-27）。Codex の実機確認で台帳を見るときは、`pid_source` が `agent` になるのが正しい。一覧は `agent-live` に替わった。
- `agent_sessions` は、Codex のサブエージェントのイベントを区別しない（前からの動作）。サブエージェントの `SessionEnd` が親の ID で届くなら、親の登録が消える。実際に届くかは未確認。

## 完了記録
