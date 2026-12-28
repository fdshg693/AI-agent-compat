# agent-live

この端末でいま開いている AI コーディングツールのセッションを状態付きで一覧し、選んだ 1 つを止める、または文を送る CLI。会話の本文は表示しない（過去のセッションや中身を見るのは [agent-logs](../../logs/agent-logs/README.md)）。

開発中。一覧・停止・送信ができる。対象は Claude Code・Codex・GitHub Copilot・Kilo Code と、実機で未確認の Cursor・Antigravity・Cline。確認した OS は macOS だけで、Linux・Windows の処理は書いてあるが未確認。

macOS でも、次は `agent-live` から実機で試していない（同じ起動方式のプロセスやテストで確かめた）。

- VS Code の実際のタブで開いている Claude Code の停止と、そこへの送信
- 許可の確認を省くモードで承認待ちになる送信
- タブを閉じた後の Claude Code への送信、VS Code 拡張の Codex への送信

## インストール

Python 3.11 以上。実行時の依存は無い。

```sh
uv tool install --editable agent-compat/sessions/agent-live   # アンブレラのルートから
```

インストールせずに使うなら、アンブレラの中で `uv run agent-live ...`。

## 使い方

```sh
agent-live                          # 動作中・入力待ち・状態不明のセッション。待機中は件数だけ
agent-live --all                    # 待機中も出す
agent-live --repo                   # 今いる git リポジトリのセッションだけ（--repo PATH で場所を指定）
agent-live --state waiting --json   # 入力待ちだけを JSON で
agent-live --subagents              # 実行中のサブエージェントも出す（PARENT 列に親の ID）
agent-live --watch                  # 3 秒ごとに更新（--interval で変更、Ctrl-C で終了）
agent-live show 1a2b3c4d            # 1 件の詳細（ID・一意な前方一致・<tool>:<id>）
```

### 停止

```sh
agent-live stop 1a2b3c4d            # 内容を表示し、確認してから止める
agent-live stop 1a2b3c4d --yes      # 確認しない（端末でない実行では必須）
```

止めるのはセッションのプロセスで、会話は残る。成功すると、続け方（再開のコマンドなど）を表示する。**動作中に止めると、途中だった応答は失われる。** 一度に止めるのは 1 つだけ。

| ツール・起動のしかた                                       | 停止                                                                                  |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Claude Code（端末・VS Code・`-p`・Agent SDK）              | できる（`SIGTERM`）                                                                   |
| Claude Code（background）                                  | できる（`claude stop`）                                                               |
| Codex（`exec`・自分のプロセスで動く端末）                  | できる（`SIGTERM`）。同じプロセスにほかのスレッドが無いとき                           |
| Copilot CLI                                                | できる（`SIGTERM`）。同じプロセスにほかのセッションが無いとき（`/fork` すると増える） |
| Codex の常駐サーバー、Codex・Copilot の VS Code 拡張、Kilo | できない。動いている画面で止める                                                      |
| Cursor・Antigravity・Cline                                 | できない（未確認）                                                                    |

- **Codex の端末は、常駐サーバーが動いていると止められないことが多い。** 端末は画面だけを受け持ち、スレッドはサーバーの中で動く（`ORIGIN` が `server` になる）。0.179.0 では、`-c` を付けた端末だけが自分のプロセスで動いた。
- Codex の端末を動作中に止めると、実行中だったコマンドが残る。残ったものは PID とプログラム名を表示するだけで、終わらせない。
- VS Code のタブの Claude Code を止めると、タブに「Claude Code stopped unexpectedly」と出る。異常ではなく、同じタブで文を送れば続けられる。
- サブエージェントだけ、`agent-live` を実行しているセッション自身、ほかの開いているセッションを中で起動しているセッションは、止められない。
- 確認の間に閉じた・別のプロセスになった・動き始めたセッションは、止めずに終了コード 3 を返す。
- 10 秒待っても終わらなければ失敗（終了コード 4）にする。強制終了（`SIGKILL`）はしない。
- Windows では、プロセスに終了を頼む手段が無いので、Claude Code の background だけが対象になる（未確認）。

### 送信

```sh
agent-live send 1a2b3c4d "テストも直して"          # 動いたまま届ける
agent-live send 1a2b3c4d --file message.txt        # ファイルから（標準入力からも可）
agent-live send 1a2b3c4d -- "- で始まる文"         # - で始まる文は -- の後に
agent-live send 1a2b3c4d "続けて" --restart        # 止めて、同じセッションを文章付きで再開する
agent-live send codex:<完全な ID> "続けて"         # 閉じたセッションを再開する
```

動いたまま届けられないときに、勝手に止めることはない。`--restart` は停止と同じように確認し、`--yes` で省く。**途中だった応答は失われる。**

| ツール・起動のしかた                       | 動いたまま                        | `--restart`          | 閉じた後                     |
| ------------------------------------------ | --------------------------------- | -------------------- | ---------------------------- |
| Claude Code（端末）                        | できる                            | background で続く    | background で続く            |
| Claude Code（VS Code）                     | できる                            | できない（下記）     | background で続く            |
| Claude Code（background）                  | できる。`/`・`!` で始まる文は断る | background で続く    | background で続く            |
| Claude Code（`-p`・Agent SDK）             | できない                          | background で続く    | background で続く            |
| Codex（自分のプロセスで動く端末・VS Code） | できる（`codex queue`）           | できない（要らない） | 返事まで待つ（`codex exec`） |
| Codex（`exec`）                            | できない（文が失われる）          | 返事まで待つ         | 返事まで待つ                 |
| Codex の常駐サーバー                       | できない。表示している端末で送る  | できない             | 返事まで待つ                 |
| Copilot CLI                                | できない                          | 返事まで待つ         | 返事まで待つ（`copilot -p`） |
| Copilot（VS Code）                         | できない                          | できない             | 返事まで待つ                 |
| Kilo・Cursor・Antigravity・Cline           | できない                          | できない             | できない                     |

- **許可の確認を省くモード（`bypassPermissions` など）の Claude Code では、文が承認待ちになる。** タブや端末の枠で「Deliver」を押すと届き、5 分で期限が切れる。保留と不達は外から見分けられないので、どちらも終了コード 5 で返す。
- 端末と VS Code の Claude Code には「別のセッションからのメッセージ」として届き、ユーザー本人の入力とは区別される。使っている受信口の形式は公開されておらず、版が上がると動かなくなることがある。
- 動作中の Codex には、いまの応答が終わってから届く。それまで届いたことを確かめられないので、終了コード 5 で返す。
- VS Code のタブの Claude Code は `--restart` できない。続きが元のタブに映らず、そこで送ると二重に開く恐れがある。`agent-live stop` で止めて、同じタブから送る。
- 閉じたセッションには `<ツール>:<完全な ID>` が要る。開いていないと確かめられないときは再開しない。
- background で続くセッションは、`claude attach <短い ID>` で見る。許可の確認もそこで答える。
- 再開では、元のフォルダで、ツールの既定の権限を使う。`codex exec` と `copilot -p` は許可を聞けず、要る操作は断られる。変えるときは、ツールの引数を `--resume-arg` で渡す（例: `--resume-arg=--permission-mode=acceptEdits`）。一度 background になった Claude Code のセッションは起動時の設定を保ち、引数を付けると写しになるので断る。
- Claude Code を再開する文も、`/`・`!` で始まるものは断る（コマンドとして実行されるため）。
- 止めた後に再開が失敗したら、送れなかった文と、手で再開するコマンドを表示する。
- `agent-live` を実行しているセッション自身と、サブエージェントには送れない。
- 文は 100,000 バイトまで。前後の空白は除く。実行中は `ps` などで、同じ端末の利用者に見えることがある。

### 絞り込み

条件はすべて組み合わせられる（AND）。

| オプション      | 意味                                                                                                                               |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `--repo [PATH]` | `PATH`（省略時は今いるフォルダ）を含む git リポジトリ。worktree は元のリポジトリにまとめ、サブモジュールは別のリポジトリとして扱う |
| `--project`     | 作業フォルダのパスの部分一致。大文字小文字と `\`・`/` の違いを無視する。アンブレラとサブモジュールをまとめて見るときに使う         |
| `--tool a,b`    | ツール（`claude`・`codex`・`copilot`・`kilo`・`cursor`・`antigravity`・`cline`）                                                   |
| `--state a,b`   | `busy`・`waiting`・`idle`・`unknown`                                                                                               |
| `--all`         | 待機中（`idle`）も行で出す                                                                                                         |
| `--subagents`   | 実行中のサブエージェントも行で出す                                                                                                 |

### 状態

| 値        | 意味                                                                                    |
| --------- | --------------------------------------------------------------------------------------- |
| `waiting` | 許可や質問への答えを待っている                                                          |
| `busy`    | 動作中                                                                                  |
| `unknown` | 開いているが状態が分からない（Claude Code の起動直後、Cursor・Antigravity・Cline など） |
| `idle`    | 応答を終え、次の指示を待っている                                                        |

VS Code の拡張は、タブを閉じるまでセッションを残す。`idle` が多いのはそのため。

ツールごとの制限:

- **Claude Code の `LAST ACTIVITY` は、状態が最後に変わった時刻。** 長い応答の途中では進まない。サブエージェントは記録の更新時刻。
- `agent-live` を実行しているセッション自身にも `stop,send` と出るが、実行すると断る。
- **Codex と Kilo の許可待ちは `busy` に見える。** 記録に違いが無く、`waiting` にはならない。
- **Kilo は動作中のセッションだけを出す。** 待機中は、閉じたものと見分けられない。`--all` か `--state idle` を付けると、その旨を標準エラーに出す。
- **Cursor・Antigravity は、フック `agent_sessions` を入れた場所のセッションだけを出す。** 状態は分からず、いつも `unknown`。PID が分からない記録は、最後の動きから 12 時間で閉じたとみなす（`AGENT_SESSIONS_TTL` で秒数を変える）。
- **Cline の状態も `unknown`。** 記録された値は `show` の根拠に出す。プロセスを記録しない旧形式のタスクは出さない。
- まだ何も送っていない Codex・Copilot の画面は、セッションとして数えない。
- サブエージェントは、Claude Code と Copilot では親が動作中か入力待ちのときだけ出す（強制終了で残った記録と見分けるため）。親より長く動くものは、親が待機中になると見えなくなる。

### フックの台帳の掃除

```sh
agent-live --prune                  # 閉じたセッションの記録を消してから一覧する
```

フック `agent_sessions` の台帳には、異常終了したセッションの記録が残る。一覧には出ないので、消さなくても困らない。`--prune` は全ツールの記録が対象で（絞り込みは一覧にだけ効く）、消した件数を標準エラーに出す。`.lock` ファイルは残す。一覧だけのときは何も消さない。`--watch`・`show` とは一緒に使えない。

### JSON

一覧は `{"sessions": [...], "hidden_idle": <隠した待機中の件数>}`。`--watch --json` は、同じ形を 1 回の更新につき 1 行で出す。`show --json` は 1 件だけを出す。

1 件の項目: `tool`・`id`・`state`・`state_basis`（状態の根拠）・`name`・`cwd`・`repo`・`origin`（`terminal`・`vscode`・`background`・`print`（`claude -p`・`codex exec`・`copilot -p`・`kilo run`）・`sdk`・`server`（常駐サーバーなど）・`unknown`。知らない値はツールの記録のまま）・`pid`・`pid_shared`（同じプロセスにほかのセッションもあるか。`null` は不明。自分のサブエージェントは数えない）・`parent_id`・`started_at`・`last_activity_at`・`stop`・`send`（それぞれ `available` と、できない理由の `reason`）。取れない値は `null`、時刻は UTC。

### 終了コード

| 値  | 意味                                                 |
| --- | ---------------------------------------------------- |
| 0   | 成功（一覧は 0 件でも 0）                            |
| 1   | 指定した ID のセッションが開いていない               |
| 2   | 引数の誤り、ID の候補が複数                          |
| 3   | 実行しなかった（できない、確認で中止、`--yes` なし） |
| 4   | 実行したが失敗した                                   |
| 5   | 受け付けられたが、届いたことを確かめられない         |

読み取りに失敗したツールがあっても、標準エラーに警告を出して残りを表示する。

## 読む場所

記録の形式と状態の見分け方の正本は知識スキル（`skills/plugins/ai-tools-knowledge/skills/<tool>-logs/`、Claude Code は `skills/plugins/cc-knowledge/skills/claude-logs-investigate/`）。ここには、`agent-live` が開く場所と制限だけを書く。

| ツール              | 場所                                                                                                                 | 上書き                                                                                |
| ------------------- | -------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| claude              | `~/.claude/sessions/<pid>.json`、サブエージェントは `~/.claude/projects/*/<id>/subagents/*.meta.json`                | `AGENT_LIVE_CLAUDE_DIR`・`CLAUDE_CONFIG_DIR`                                          |
| codex               | `~/.codex/thread-writer-locks/` のロック、`state_5.sqlite`、rollout のターンの開始と終了                             | `AGENT_LIVE_CODEX_DIR`・`CODEX_HOME`（DB は `CODEX_SQLITE_HOME` も）                  |
| copilot             | `~/.copilot/session-state/<id>/` の `inuse.<pid>.lock`・`workspace.yaml`・`events.jsonl`                             | `AGENT_LIVE_COPILOT_DIR`・`COPILOT_HOME`                                              |
| kilo                | `~/.local/state/kilo/session-turn/`、`~/.local/share/kilo/kilo.db`                                                   | `AGENT_LIVE_KILO_STATE_DIR`・`XDG_STATE_HOME`、`AGENT_LIVE_KILO_DIR`・`XDG_DATA_HOME` |
| cursor・antigravity | フックの台帳 `agent-sessions/`（Windows は `%TEMP%`、ほかは `$XDG_RUNTIME_DIR`・`$XDG_CACHE_HOME`・`~/.cache` の順） | `AGENT_SESSIONS_DIR`                                                                  |
| cline               | `~/.cline/data/sessions/<id>/<id>.json`                                                                              | `AGENT_LIVE_CLINE_DIR`・`CLINE_DATA_DIR`                                              |

`AGENT_LIVE_HOME` はホームディレクトリ全体を置き換える。

- `CLAUDE_CONFIG_DIR` を変えて起動したセッションは、同じ値を付けて `agent-live` を実行しないと出ない。
- Claude Code のファイルの形式は公開されていない。1 つも読めないときは `claude agents --json` に切り替える。このコマンドは、死んだプロセスの記録を Claude Code のフォルダから消す。
- 一覧と停止では、Codex・Copilot の会話の記録から、状態を表す行だけを取り出す。本文は解釈も表示もしない。
- 送信では、届いたかを調べるために、送った文を含む新しい行を会話の記録から探す。閉じた Claude Code のセッションでは、元のフォルダと起動のしかたも読む。
- Codex のロックは macOS では `F_GETLK` と `lsof`、Linux では `/proc/locks` で調べる。Windows では調べる方法が無く、警告を出して、フックの台帳にあるものだけを出す。
- フックの台帳は [agent-tooling](../../hooks/agent-tooling/README.md#agent-sessions) が書く。Claude Code・Copilot・Kilo の記録もあるが、自分の台帳を持つツールなので使わない。
- どのツールの形式も公開された仕様ではない。版が上がると読めなくなることがある。
- セッションの名前は会話の内容から付くことがある。Codex で名前がまだ無いものは、最初の発言を出さずに空にする。画面共有では名前の列に注意する。

## 開発

```sh
just --justfile agent-compat/sessions/agent-live/justfile test
```

構成と約束は [AGENTS.md](AGENTS.md)。
