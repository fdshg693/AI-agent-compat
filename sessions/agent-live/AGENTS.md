## `agent-live/` — いま開いているセッションの一覧

Python パッケージ `agent-live`（依存なし、Python 3.11+）、コマンド `agent-live`。使い方は [README.md](README.md)。

### どこに何があるか

| パス                               | 中身                                                                          |
| ---------------------------------- | ----------------------------------------------------------------------------- |
| `agent_live/model.py`              | 1 件の形（`Session`）と、操作の可否（`Action`）                               |
| `agent_live/providers/base.py`     | 情報源の契約とルートの解決（`AGENT_LIVE_HOME` ほか）                          |
| `agent_live/providers/<tool>.py`   | ツールごとの読み取り。docstring に、読む場所と開かないファイルを書く          |
| `agent_live/providers/__init__.py` | 情報源の登録簿                                                                |
| `agent_live/process.py`            | プロセスの生存・開始時刻・引数と、ロックの保持。**OS の違いはここだけに書く** |
| `agent_live/repo.py`               | フォルダからリポジトリを求める（git は起動しない）                            |
| `agent_live/query.py`              | 収集・絞り込み・並び・ID の解決                                               |
| `agent_live/render.py`             | 表・JSON・`--watch`                                                           |
| `agent_live/cli.py`                | 引数と終了コード                                                              |

### 守ること

- **一覧は読むだけ。** ツールのフォルダに書かず、サーバーやデーモンを起動しない。例外は 2 つだけ。Claude Code のファイルが 1 つも読めないときの `claude agents --json`（死んだ記録を消す副作用がある）と、明示したときの `--prune`（`providers/registry.py`。フックの台帳の `.json` だけを、フックと同じロックを取って消す。`.lock` は、待っているフックがいると排他が壊れるので消さない）。
- **認証情報を開かず、会話の本文を解釈しない。** `~/.claude/sessions/*.key` は拡張子で除く。状態と会話が同じファイルにあるとき（Codex・Copilot）は、行の種類を先頭のバイトで見分け、状態の行だけを解釈する。どちらもテストで確かめる。
- **PID の共有を必ず申告する。** 停止はこの値で決まる。`pid_shared=False` は、同じプロセスにほかのセッションが無いと確かめられたときだけ。何も送っていない画面の分のロックも数える。自分のサブエージェントは数えない。サブエージェント自身は常に `True`。起動のしかたを見分けられなければ `None`。
- **フックの台帳は、自分の台帳が無いツールにだけ使う。** 異常終了の記録が残るので、ほかのツールで使うと閉じたものが開いて見える。`pid_source` が何であっても `pid_shared` は `None`。場所・ファイル名・項目・ロックは `hooks/agent-tooling` の `core/sessions.py` との契約で、片方を変えたらもう片方も変える。
- **ツールのロックは取らずに問い合わせる**（`process.held_locks`）。取るとツールの書き込みを邪魔する。保持者の PID は、ロックの顔ぶれが同じ間は使い回すので、停止の直前には `--watch` の途中の値を使わず、新しいプロセスで取り直す。
- **SQLite は `providers.base.query` で開く。** 読み取り専用でも、`-wal` が無いときに普通に開くとツールのフォルダにファイルができる。
- `ps` の引数には利用者の指示文が入ることがある。起動のしかたの判定にだけ使い、出力しない。
- **記録があるだけで「開いている」としない。** PID の生存に加えて開始時刻を照合する。PID は使い回されるので、将来の停止で無関係なプロセスを止めないための前提になる。照合できなかったときは `state_basis` に書く。
- **分からないものは分からないと出す。** 状態は `unknown`、`pid_shared` は `None`（共有しているとみなす）、操作は「できない」と理由。
- **ID の候補が複数なら選ばない。** 同じ ID が 2 つのプロセスで開いていることもある。
- 1 つの情報源の失敗で全体を止めない（`self.warn` して続ける）。
- ツール由来の文字列は `render._clean` を通して出す（制御文字で端末を操作されないため）。
- 実行時の依存を足さない。`agent-logs`・`agent-tooling` にも依存しない（別々に配布するので、同じ小さい処理は写しを持つ）。
- テストは実データを読まない。`claude_home`・`machine` フィクスチャが、ルート・プロセスの表・ロック・`claude` コマンドを架空のものに替える。SQLite は `tests/fixtures/*.sql` から作り、`.db` をコミットしない。値はすべて架空にする（公開リポジトリ）。

### 情報源を足す手順

1. `agent_live/providers/<tool>.py` に `Provider` を継承したクラスを書く。`sessions()` は待機中も含めて、開いているものだけを返す。絞り込みはしない。
2. `providers/__init__.py` に登録する。
3. `tests/conftest.py` に架空の台帳を作るフィクスチャを足し、死んだ記録・使い回された PID・壊れたファイルをテストする。
4. 実機で、ツール自身の一覧と件数・状態を突き合わせる。
5. README の「読む場所」と対応ツールの説明を直す。

### コマンド

アンブレラのルートから実行する。

```sh
just --justfile agent-compat/sessions/agent-live/justfile test
just --justfile agent-compat/sessions/agent-live/justfile run --all
```

このフォルダは `agent-compat` サブモジュールの中。`agent-compat` でコミットしてから、アンブレラで `git add agent-compat` する。
