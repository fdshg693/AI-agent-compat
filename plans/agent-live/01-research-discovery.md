---
type: Plan Step
---

# Step 1: 開いているセッションと状態の見分け方

> [00-overview.md](00-overview.md) の続き。

## やること

「開いている」「動作中」「入力待ち」「待機中」を、ツールごとに何を見て判断するかを決める。ツールのデータは読むだけにし、製品コードは書かない。

## 調査観点

**共通**

- 4 つの状態を、どのツールでも同じ意味で使えるか。判断できないツールは `unknown` にする
- 台帳に残った古い記録と、使い回された PID を見分ける方法（PID の生存に加えて、開始時刻の一致を見る）
- 1 回の一覧にかかる時間。`--watch` を 2〜3 秒ごとに回せるか

**Claude Code**

- `claude agents --json` と `~/.claude/sessions/<pid>.json` のどちらを正にするか。前者は公式だが、`entrypoint`（端末か VS Code か）と最後に動いた時刻が無く、起動の時間もかかる。後者は非公開の形式。既定の案は「ファイルを読み、読めなければコマンドに切り替える」
- 許可待ち・質問待ちで `waiting` になるか。VS Code 拡張でも同じか
- `claude -p`・Agent SDK・background・`CLAUDE_CONFIG_DIR` を変えたセッションが載るか
- 実行中のサブエージェントを知る方法（`<sessionId>/subagents/` の更新時刻など）

**Codex**

- どの app-server がどのスレッドを開いているか。候補は `thread/loaded/list`、開いている rollout ファイル、`thread-writer-locks/`。VS Code 拡張の app-server には外から問い合わせられない前提で、ファイルだけで分かる範囲を決める
- 動作中の判定に、rollout の末尾（`task_started` があり、`task_complete`・`turn_aborted` が無い）を使えるか。異常終了したときの見え方
- 常駐サーバーに問い合わせるだけで、スレッドの読み込みなどの副作用が起きないか

**Copilot・Kilo**

- Copilot: 使用中に `inuse.<pid>.lock` ができるか、終了と異常終了で消えるか。CLI と VS Code の違い。動作中の判定に使えるイベント
- Kilo: 認証なしで、`kilo.db` だけから動作中を判定できるか。どの `kilo serve` のセッションかを対応づけられるか

**Cursor・Antigravity・Cline**

- 実機で確かめられないので、知識スキルと公式文書から分かることだけをまとめ、「未確認」と書く。フックの台帳だけで出せる項目を決める

情報源の順: 知識スキル → 公式文書（`web-lookup`）→ 手元の実機。

## 調査結果

詳細と、実測か未確認かの区別は [progress/01-discovery.md](progress/01-discovery.md)。

| ツール              | 開いている                                                           | 動作中                                                       | 入力待ち                                    | 待機中                                 | PID の共有                         |
| ------------------- | -------------------------------------------------------------------- | ------------------------------------------------------------ | ------------------------------------------- | -------------------------------------- | ---------------------------------- |
| Claude Code         | `~/.claude/sessions/<pid>.json` があり、PID と開始時刻が合う         | `status: busy`                                               | `status: waiting`（理由は `waitingFor`）    | `status: idle`                         | しない                             |
| Codex               | `thread-writer-locks/<id>.lock` がロックされている（有無では見ない） | rollout の最後が `task_started`                              | **見分けられず、動作中に見える**            | 最後が `task_complete`・`turn_aborted` | `exec` はしない。app-server はする |
| Copilot CLI         | `inuse.<pid>.lock` があり、PID がロックより前に始まっている          | `events.jsonl` の依頼が終わっていない                        | `permission.requested` に対応する完了が無い | 最後が `session.usage_checkpoint`      | **することがある**                 |
| Kilo                | **動作中のときだけ分かる**                                           | 完了時刻の無い assistant メッセージがあり、Kilo が動いている | **見分けられず、動作中に見える**            | **閉じたものと見分けられない**         | する。どのプロセスかも分からない   |
| Cursor・Antigravity | フックの台帳（未確認）                                               | `unknown`                                                    | `unknown`                                   | `unknown`                              | 不明                               |
| Cline               | JSON の `pid` が生きていて `ended_at` が無い（未確認）               | `unknown`                                                    | `unknown`                                   | `unknown`                              | 不明                               |

- 4 つの状態は共通で使える。ただし Codex と Kilo の「動作中」には許可待ちが混ざる。
- 強制終了すると、4 ツールとも「動作中」の記録が残る。記録だけで判断せず、プロセスかロックの生存を必ず確かめる。
- Claude Code はファイルを正にする。`claude agents --json` は死んだ記録を消すので、一覧では、ファイルを読めないときの代わりにだけ使う。
- `--watch` は 2〜3 秒ごとに回せる見込み。遅いのは `lsof`（0.24 秒）だけ。
- Step 3 で訂正・確認した点: Copilot CLI は `/fork` で PID を共有する。Codex 拡張のスレッドと VS Code の Copilot もロックを持つ。詳細は [progress/03-other-control.md](progress/03-other-control.md)。

## 作業単位

- [x] Claude Code の情報源と状態の判定を決める
- [x] Codex の情報源と状態の判定を決める
- [x] Copilot・Kilo の情報源と状態の判定を決める
- [x] 残り 3 ツールで出せる項目をまとめ、Step 4〜7 に反映する

## 進め方

- **実行主体**: メインのエージェント。文書とソースを読む部分は、ツールごとに読み取り専用のサブエージェントへ分けてよい。
- 状態の変化を見るために使い捨てのセッションを起動する。ユーザーのセッションは一覧で見るだけにし、会話の中身を progress に書かない。
