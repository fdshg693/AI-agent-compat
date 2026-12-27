## `agent-live/` — いま開いているセッションの一覧

Python パッケージ `agent-live`（依存なし、Python 3.11+）、コマンド `agent-live`。使い方は [README.md](README.md)。

### どこに何があるか

| パス                               | 中身                                                                 |
| ---------------------------------- | -------------------------------------------------------------------- |
| `agent_live/model.py`              | 1 件の形（`Session`）と、操作の可否（`Action`）                      |
| `agent_live/providers/base.py`     | 情報源の契約とルートの解決（`AGENT_LIVE_HOME` ほか）                 |
| `agent_live/providers/<tool>.py`   | ツールごとの読み取り。docstring に、読む場所と開かないファイルを書く |
| `agent_live/providers/__init__.py` | 情報源の登録簿                                                       |
| `agent_live/process.py`            | プロセスの生存と開始時刻。**OS の違いはここだけに書く**              |
| `agent_live/repo.py`               | フォルダからリポジトリを求める（git は起動しない）                   |
| `agent_live/query.py`              | 収集・絞り込み・並び・ID の解決                                      |
| `agent_live/render.py`             | 表・JSON・`--watch`                                                  |
| `agent_live/cli.py`                | 引数と終了コード                                                     |

### 守ること

- **一覧は読むだけ。** ツールのフォルダに書かず、サーバーやデーモンを起動しない。例外は Claude Code のファイルが 1 つも読めないときの `claude agents --json` だけ（死んだ記録を消す副作用がある）。
- **認証情報と会話の本文を開かない。** `~/.claude/sessions/*.key` は拡張子で除く。開かないことをテストで確かめる。
- **記録があるだけで「開いている」としない。** PID の生存に加えて開始時刻を照合する。PID は使い回されるので、将来の停止で無関係なプロセスを止めないための前提になる。照合できなかったときは `state_basis` に書く。
- **分からないものは分からないと出す。** 状態は `unknown`、`pid_shared` は `None`（共有しているとみなす）、操作は「できない」と理由。
- **ID の候補が複数なら選ばない。** 同じ ID が 2 つのプロセスで開いていることもある。
- 1 つの情報源の失敗で全体を止めない（`self.warn` して続ける）。
- ツール由来の文字列は `render._clean` を通して出す（制御文字で端末を操作されないため）。
- 実行時の依存を足さない。`agent-logs`・`agent-tooling` にも依存しない（別々に配布するので、同じ小さい処理は写しを持つ）。
- テストは実データを読まない。`claude_home` フィクスチャが、ルート・プロセスの表・`claude` コマンドを架空のものに替える。値はすべて架空にする（公開リポジトリ）。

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
