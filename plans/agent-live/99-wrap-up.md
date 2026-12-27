---
type: Plan Step
---

# 最後のステップ: 報告と削除の確認

> [00-overview.md](00-overview.md) の最後のステップ。手順は [plan-execution.md「完了後の後片付け」](../../../plans/guides/plan-execution.md#完了後の後片付け最後のステップ)。

## 報告事項

- [x] Windows・Linux での動作と、Cursor・Antigravity・Cline の実機での動作は確かめられない（プラン作成時） → ルールに追記（`agent-live` の README に記載済み）
- [x] フックの台帳に、空の `.lock` が 287 件残っている。安全に消すには、フックの側でロック取得後にファイルの同一性を確かめる変更が先に要る（プラン作成時） → 対応しない（害が無く、`agent-tooling` の README に「消さない」と明記済み）
- [x] `claude agents --json` は、死んだプロセスの記録を消す。公式文書に記載が無い。`claude-logs-investigate` に書いた（Step 1、反映は Step 10） → 知識スキルに記載済み
- [x] 知識スキル `codex-logs`・`copilot-logs`・`kilo-logs` に、実機で確かめたロックと状態の見分け方を書いた（Step 1、反映は Step 10） → 知識スキルに記載済み
- [x] 実験の跡が各ツールの履歴に残っている。Kilo の 1 件は `agent-compat` のセッションとして見える（Step 1） → 報告のみ
- [x] Claude Code の受信ソケットに投稿する本文の形式は、公式文書に無い。版が上がると動かなくなる恐れがある（Step 2） → ルールに追記（`agent-live` の README に記載済み）
- [x] `claude --resume <id> -p` は、対話で開いているセッションにも警告なしに書き込む。`claude-cli-use` に書いた（Step 2、反映は Step 10） → 知識スキルに記載済み
- [x] `codex queue` は、`exec` や閉じたスレッドにも成功と表示し、文が失われることがある。`codex-cli-use` に書いた（Step 3、反映は Step 10） → 知識スキルに記載済み
- [x] Copilot CLI は `/fork` で 1 プロセスが複数のセッションを持つ。`copilot-logs` に書いた（Step 3、反映は Step 10） → 知識スキルに記載済み
- [x] 実験の跡: `~/.codex/config.toml` にスクラッチの信頼設定が 1 件増え、`queue_1.sqlite` に使い捨てのスレッド宛ての文が 1 件残っている（Step 3） → 報告のみ
- [x] Codex の常駐サーバーと Kilo の停止・送信は、ユーザーの判断で作らない。できる方法は Step 3 で確かめてある（Step 4） → 対応しない（ユーザーの判断。方法は Git の履歴の `progress/03-other-control.md` に残る）
- [x] Kilo の応答中のファイル `session-turn/` を `kilo-logs` に書いた（Step 6、反映は Step 10） → 知識スキルに記載済み
- [x] 調査中に `state_5.sqlite` を `sqlite3` で開いたとき、空の `-wal` と `-shm` が `~/.codex/` にできた。害は無い。`agent-logs` も `mode=ro` で開くので、同じことが起きる見込み（Step 6） → 対応しない（害が無い）
- [x] 実験の跡: 4 ツールに使い捨てのセッションの履歴が増えた（Step 6） → 報告のみ
- [x] ほかの端末でも、入れ済みの `agent_sessions` を `skill-tools hooks update agent_sessions` で更新する必要がある（Step 7） → 報告のみ（各端末で行う）
- [x] Cline は、動作中に `ended_at` を消し、再開しても `started_at` を変えない（ソースで確認）。`cline-logs` の「無いか古い」を直した（Step 7、反映は Step 10） → 知識スキルに記載済み
- [x] フックの台帳に残る古い記録は消していない。`agent-live --prune` で消せる（Step 7） → 報告のみ（必要なら `agent-live --prune`）
- [x] **Codex の端末の多くは、停止と送信の対象外になる。** 常駐サーバーが動いていると、端末のスレッドもサーバーの中で動くため。影響を伝えたうえで、対象外のままと決まった（Step 8 の後のユーザーの回答） → ルールに追記（`agent-live` の README に記載済み）
- [x] 常駐サーバーと Codex 端末の関係を `codex-logs` に書いた（Step 8、反映は Step 10） → 知識スキルに記載済み
- [x] 停止は、VS Code の実際のタブでは `agent-live` から試していない。同じ起動方式のプロセスで確かめ、タブでの見え方は Step 2 の実測による。Step 11 で確かめる（Step 8） → ルールに追記（`agent-live` の README に記載済み）
- [x] 実験の跡: Claude Code・Codex・Copilot に使い捨てのセッションの履歴が増えた（Step 8） → 報告のみ
- [x] 承認待ちになる送信（確認を省くモードの Claude Code）と、VS Code の実際のタブへの送信は、`agent-live` からは試していない。承認待ちの挙動は Step 2 の実測とテストによる。Step 11 で、ユーザーの使い捨てのタブで確かめる（Step 9） → ルールに追記（`agent-live` の README に記載済み）
- [x] 閉じた VS Code のタブの Claude Code と、VS Code 拡張の Codex への `agent-live send` も実機では試していない（Step 9） → ルールに追記（`agent-live` の README に記載済み）
- [x] 送信の確認は、会話の記録の `queue-operation` という公開されていない形式に頼る。`claude-logs-investigate` に書いた（Step 9、反映は Step 10） → 知識スキルに記載済み
- [x] 一度 background になった Claude Code のセッションは、引数を付けて `--bg --resume` すると写しになる。存在しない ID でも成功する。引数を付けたときの写しは `claude-cli-use` に書いた（Step 9、反映は Step 10） → 知識スキルに記載済み
- [x] Claude Code の中から `claude -p` を起動すると、環境変数 `CLAUDE_CODE_ENTRYPOINT` を引き継ぎ、起動元が `vscode` と記録されうる。一覧の `ORIGIN` がずれ、`--restart` も断られる（Step 9） → 知識スキルに記載済み
- [x] 実験の跡: Claude Code・Codex・Copilot に使い捨てのセッションの履歴が増えた。`claude agents` の一覧に、止めた background のセッションが残る。`queue_1.sqlite` に、使い捨てのスレッド宛ての文が残っている可能性がある（Step 9） → 報告のみ
- [x] ふだんの作業での試用の結果は受け取っていない。使って気づいたことは新しい依頼として扱う（Step 11） → 報告のみ
- [x] Claude Code の「最後の動き」は状態が変わった時刻で、自分自身のセッションにも `stop,send` と出る（Step 11） → ルールに追記（`agent-live` の README）

## 完了記録

2026-12-27 に記録。

- **完了した範囲**: `agent-live` の一覧・絞り込み・`--watch`・`show`・停止・送信、`agent-sessions` コマンドの引き継ぎと削除、使い方スキル、知識スキルへの反映、この Mac のグローバルへの導入。
- **完了条件**: 1・2・4・5 は満たした。3 は、実機での停止と送信を使い捨てのセッションで確かめたが、VS Code の実際のタブと承認待ちの送信、VS Code 拡張の Codex への送信は未確認。
- **検証**: `just test` は 281 件すべて成功。35 件を開いた状態で、一覧の件数が Claude Code の記録と一致した。
- **計画との差分**: Step 11 の数日の試用は、結果を受け取らずに閉じた。Kilo は動作中だけを一覧に出す。Codex の常駐サーバーと Kilo の停止・送信は作っていない（どちらもユーザーの判断）。
