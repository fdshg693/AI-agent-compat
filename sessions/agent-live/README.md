# agent-live

この端末でいま開いている AI コーディングツールのセッションを、状態付きで一覧する CLI。会話の本文は読まない（過去のセッションや中身を見るのは [agent-logs](../../logs/agent-logs/README.md)）。

開発中。今は **Claude Code の一覧だけ**で、ほかのツール・停止・メッセージの送信にはまだ対応していない。確認した OS は macOS だけで、Linux・Windows の処理は書いてあるが未確認。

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
agent-live --watch                  # 3 秒ごとに更新（--interval で変更、Ctrl-C で終了）
agent-live show 1a2b3c4d            # 1 件の詳細（ID・一意な前方一致・<tool>:<id>）
```

### 絞り込み

条件はすべて組み合わせられる（AND）。

| オプション      | 意味                                                                                                                               |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `--repo [PATH]` | `PATH`（省略時は今いるフォルダ）を含む git リポジトリ。worktree は元のリポジトリにまとめ、サブモジュールは別のリポジトリとして扱う |
| `--project`     | 作業フォルダのパスの部分一致。大文字小文字と `\`・`/` の違いを無視する。アンブレラとサブモジュールをまとめて見るときに使う         |
| `--tool a,b`    | ツール（今は `claude` だけ）                                                                                                       |
| `--state a,b`   | `busy`・`waiting`・`idle`・`unknown`                                                                                               |
| `--all`         | 待機中（`idle`）も行で出す                                                                                                         |

### 状態

| 値        | 意味                                                             |
| --------- | ---------------------------------------------------------------- |
| `waiting` | 許可や質問への答えを待っている                                   |
| `busy`    | 動作中                                                           |
| `unknown` | 開いているが状態が分からない（Claude Code では起動直後に起きる） |
| `idle`    | 応答を終え、次の指示を待っている                                 |

VS Code の拡張は、タブを閉じるまでセッションを残す。`idle` が多いのはそのため。

### JSON

一覧は `{"sessions": [...], "hidden_idle": <隠した待機中の件数>}`。`--watch --json` は、同じ形を 1 回の更新につき 1 行で出す。`show --json` は 1 件だけを出す。

1 件の項目: `tool`・`id`・`state`・`state_basis`（状態の根拠）・`name`・`cwd`・`repo`・`origin`（`terminal`・`vscode`・`background`・`print`（`claude -p`）・`sdk`・`unknown`。知らない値はツールの記録のまま）・`pid`・`pid_shared`（`null` は不明）・`parent_id`・`started_at`・`last_activity_at`・`stop`・`send`（それぞれ `available` と、できない理由の `reason`）。取れない値は `null`、時刻は UTC。

### 終了コード

| 値  | 意味                                   |
| --- | -------------------------------------- |
| 0   | 成功（一覧は 0 件でも 0）              |
| 1   | 指定した ID のセッションが開いていない |
| 2   | 引数の誤り、ID の候補が複数            |

読み取りに失敗したツールがあっても、標準エラーに警告を出して残りを表示する。

## 読む場所

| ツール | 場所                            | 上書き                                       |
| ------ | ------------------------------- | -------------------------------------------- |
| claude | `~/.claude/sessions/<pid>.json` | `AGENT_LIVE_CLAUDE_DIR`・`CLAUDE_CONFIG_DIR` |

`AGENT_LIVE_HOME` はホームディレクトリ全体を置き換える。

- `CLAUDE_CONFIG_DIR` を変えて起動したセッションは、同じ値を付けて `agent-live` を実行しないと出ない。
- Claude Code のファイルの形式は公開されていない。1 つも読めないときは `claude agents --json` に切り替える。このコマンドは、死んだプロセスの記録を Claude Code のフォルダから消す。
- セッションの名前は会話の内容から付くことがある。画面共有では名前の列に注意する。

## 開発

```sh
just --justfile agent-compat/sessions/agent-live/justfile test
```

構成と約束は [AGENTS.md](AGENTS.md)。
