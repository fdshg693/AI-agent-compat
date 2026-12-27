---
type: Plan Step
---

# 最後のステップ: 報告と削除の確認

> [00-overview.md](00-overview.md) の最後のステップ。手順は [plan-execution.md「完了後の後片付け」](../../../plans/guides/plan-execution.md#完了後の後片付け最後のステップ)。

## 報告事項

- [ ] Windows・Linux での動作と、Cursor・Antigravity・Cline の実機での動作は確かめられない（プラン作成時）
- [ ] フックの台帳に、空の `.lock` が 287 件残っている。安全に消すには、フックの側でロック取得後にファイルの同一性を確かめる変更が先に要る（プラン作成時）
- [ ] `claude agents --json` は、死んだプロセスの記録を消す。公式文書に記載が無い。`claude-logs-investigate` に書く候補（Step 1）
- [ ] 知識スキル `codex-logs`・`copilot-logs`・`kilo-logs` に、実機で確かめたロックと状態の見分け方を書く候補（Step 1）
- [ ] 実験の跡が各ツールの履歴に残っている。Kilo の 1 件は `agent-compat` のセッションとして見える（Step 1）
- [ ] Claude Code の受信ソケットに投稿する本文の形式は、公式文書に無い。版が上がると動かなくなる恐れがある（Step 2）
- [ ] `claude --resume <id> -p` は、対話で開いているセッションにも警告なしに書き込む。`claude-logs-investigate` に書く候補（Step 2）
- [ ] `codex queue` は、`exec` や閉じたスレッドにも成功と表示し、文が失われることがある。`codex-logs` か `codex-cli-use` に書く候補（Step 3）
- [ ] Copilot CLI は `/fork` で 1 プロセスが複数のセッションを持つ。`copilot-logs` に書く候補（Step 3）
- [ ] 実験の跡: `~/.codex/config.toml` にスクラッチの信頼設定が 1 件増え、`queue_1.sqlite` に使い捨てのスレッド宛ての文が 1 件残っている（Step 3）
- [ ] Codex の常駐サーバーと Kilo の停止・送信は、ユーザーの判断で作らない。できる方法は Step 3 で確かめてある（Step 4）

## 完了記録
