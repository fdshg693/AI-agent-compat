---
type: Plan Step
---

# Step 3: Codex・Copilot・Kilo の停止と送信の実験

> [02-research-control-claude.md](02-research-control-claude.md) の続き。

## やること

3 ツールで、選んだ 1 セッションだけを止める・送る方法があるかを、使い捨てのセッションで確かめる。

## 調査観点

**Step 1 の残り（VS Code の使い捨てのタブで、最初に確かめる）**

- Codex 拡張で開いたスレッドが、動作中と待機中に `thread-writer-locks/` のロックを持つか
- Copilot のチャットで `inuse.<pid>.lock` ができるか。複数のチャットで PID が同じになるか

**Codex**

- `codex queue --thread <id> --message <文>`: 動作中・待機中・閉じているときの届き方。`--resume` の有無の違い。VS Code 拡張が開いているスレッドにも届くか
- 常駐サーバーのスレッド: 制御用ソケット（WebSocket。`codex app-server proxy` はバイトを渡すだけ）経由の `turn/interrupt`（要 `threadId`・`turnId`）と `turn/steer`（要 `expectedTurnId`）。スレッドの状態で許可待ち（`waitingOnApproval`）が分かるか
- VS Code 拡張の app-server のスレッド: 外から中断できる公式の手段があるか。無ければ停止は「できない」とする
- `codex exec`・単独で動く TUI: 1 プロセス 1 セッションか。`SIGINT`・`SIGTERM` で記録が残るか
- 止めた後の `codex exec resume <id> "<文>"`
- CLI（0.179.0）と常駐サーバー（0.180.0）の版の違いで失敗しないか

**Copilot**

- CLI: `SIGINT`・`SIGTERM` の動きと、`copilot --resume <id> -p "<文>"` での再開。1 プロセス 1 セッションなのは Step 1 で確認済み
- VS Code の `copilot-runtime`: 複数のセッションを持つか。外からの手段が無ければ「できない」とする

**Kilo**

- 実験では `PWD` もスクラッチに合わせる。Kilo は作業フォルダを `PWD` から記録する
- 実行ファイルの探し方。`kilo` は PATH に無く、VS Code 拡張の `bin/kilo` だけがある
- ユーザーが自分で起動し、パスワードを知っているサーバー: 版 7.11.3 の API の中断と送信。パスワードは `KILO_SERVER_PASSWORD` から受け取る
- VS Code 拡張のサーバー: パスワードを渡してもらう公式の方法があるか。無ければ一覧だけにする
- 動いていないセッションへの `kilo run --session <id> "<文>"`。別のサーバーが同じセッションを開いているときの影響

## 調査結果

詳細と、未確認の点は [progress/03-other-control.md](progress/03-other-control.md)。

| ツール・起動のしかた             | 停止                                                          | 動いたまま送る                                           | 閉じた後・止めた後に送る          |
| -------------------------------- | ------------------------------------------------------------- | -------------------------------------------------------- | --------------------------------- |
| Codex `exec`                     | `SIGTERM`                                                     | **できない**（`queue` は受け付けるが、返事の前に終わる） | `codex exec resume <id> "<文>"`   |
| Codex 端末                       | `SIGTERM`。**実行中のコマンドが残る**                         | `codex queue`                                            | 同上                              |
| Codex VS Code 拡張               | **できない**                                                  | `codex queue`                                            | 同上（タブを閉じた後）            |
| Codex 常駐サーバー               | `turn/interrupt`（応答だけ中断）                              | `turn/steer`・`turn/start`                               | 同上                              |
| Copilot CLI                      | `SIGTERM`。**PID を共有していないときだけ**                   | **できない**                                             | `copilot --resume=<id> -p "<文>"` |
| Copilot VS Code                  | **できない**                                                  | **できない**                                             | 同上（タブを閉じた後。未確認）    |
| Kilo `run`                       | `SIGTERM`。**実行中のコマンドが残る**。PID は対応づけられない | できない                                                 | `kilo run --session <id> "<文>"`  |
| Kilo（パスワードを知るサーバー） | `POST /session/<id>/abort`（応答だけ中断）                    | `POST /session/<id>/prompt_async`                        | 同左                              |
| Kilo VS Code 拡張                | **できない**（パスワードを受け取る公式の方法が無い）          | **できない**                                             | 使わない（下記）                  |

- `codex queue` は、いまの応答が終わった後に届く。VS Code の画面にも出る。成功の表示は「受け付けた」だけの意味なので、届いたかは rollout で確かめる。
- **閉じたスレッドへ `codex queue` を使わない。** 後で `exec resume` すると、送った文が返事の無いまま失われる。
- 二重に開くと、Codex と Copilot は自分で断る。**Kilo は警告なしに書き込む**ので、`agent-live` の側で防ぐ。待機中かどうかを Kilo では見分けられないため、開いていないと確かめる方法が無い。
- **Copilot CLI は 1 プロセス 1 セッションではなかった**（`/fork` すると元のセッションが裏で動き続ける）。Step 1 の表を訂正した。同じ PID のロックを数えれば分かる。
- Step 1 の残り: Codex 拡張は動作中も待機中もロックを持つ。VS Code の Copilot は同じロックを作り、複数のチャットで PID が同じ。どちらも、まだ何も送っていない画面の分までロックがある。

## 作業単位

- [x] Codex の停止と送信を試す
- [x] Copilot の停止と送信を試す
- [x] Kilo の停止と送信を試す
- [x] できる組み合わせを表にし、Step 4・8・9 に反映する

## 進め方

- **実行主体**: メインのエージェント。
- 常駐サーバーや VS Code のプロセス自体は止めない。ユーザーのセッションが載っているため。
- 拡張のプロセスの環境変数を読んでパスワードを取り出さない。
- 1 つのツールに時間がかかりすぎるときは、「一覧だけ」と決めて先へ進み、報告事項に書く。
