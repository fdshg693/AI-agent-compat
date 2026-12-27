---
type: Plan Step
---

# Step 5: パッケージの土台と Claude Code の一覧

> [04-design.md](04-design.md) の続き。

## やること

`sessions/agent-live/` を作り、Claude Code のセッションを一覧・絞り込み・自動更新できるようにする。

## 読むべきファイル・実行推奨Grep

**構成と約束を合わせるため（優先度: 高）**

- `agent-compat/logs/agent-logs/`: `AGENTS.md`、`pyproject.toml`、`agent_logs/adapters/base.py`、`agent_logs/paths.py`、`tests/conftest.py`
- `agent-compat/hooks/agent-tooling/agent_tooling/sessions_cli.py` — `--watch` の描画、パイプが閉じたときの扱い、Windows の端末の設定
- `agent-compat/hooks/agent-tooling/agent_tooling/core/sessions.py` — PID の生存確認（Windows で `os.kill(pid, 0)` を使わない理由）

**登録の漏れを防ぐため（優先度: 中）**

- Grep: `agent-logs` をアンブレラの `pyproject.toml`・`registry/`・`maintenance/` に
- `maintenance/docs/repo-tools-config.md`・`maintenance/docs/uv-workspace.md`

## 触るファイル

### 新規

- `agent-compat/sessions/README.md`
- `agent-compat/sessions/agent-live/`: `pyproject.toml`・`justfile`・`README.md`・`AGENTS.md`・`CLAUDE.md`
- `agent_live/`: `model.py`（1 件の形）、`process.py`（生存・開始時刻。OS の違いはここだけ）、`repo.py`（リポジトリの判定）、`query.py`（絞り込みと並び）、`render.py`（表・JSON・自動更新）、`cli.py`、`providers/base.py`・`providers/claude.py`
- `tests/`（架空の台帳を使う）

### 変更

- `agent-compat/AGENTS.md`・`README.md` — `sessions/` を責務に足す
- アンブレラの `pyproject.toml`（workspace のメンバー）・`uv.lock`、`registry/repo-tools.yaml`（冒頭の置き場所の説明も）・`registry/device-setup.yaml`、`maintenance/docs/repo-layout.md`

## 決定事項・注意点／落とし穴

| 決定                                                                                          | 理由                                                                                          |
| --------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| コマンド・絞り込み・1 件の項目・終了コードは [Step 4 の調査結果](04-design.md#調査結果)に従う | ユーザーに確認済み                                                                            |
| 停止と送信の可否は、Step 8・9 まで「まだ対応していない」とする                                | 項目の形を後から変えずに済み、できない操作をできると見せない                                  |
| `agent-logs` にも `agent-tooling` にも依存しない                                              | 3 つは別々に配布する。同じ小さい処理は写しを持つ（`agent-logs` の `is_link_like` と同じ扱い） |
| 1 ツールの失敗で全体を止めず、警告を標準エラーに出して続ける                                  | ツールの更新で形式が変わっても、ほかのツールは見えるようにする                                |
| 一覧は会話の本文を読まない・出さない。名前だけを出す                                          | 一覧は画面共有や AI の文脈に入りやすい。中身は `agent-logs show` で見る                       |
| PID が生きていても、台帳の開始時刻と合わなければ閉じたものとみなす                            | PID は使い回される。停止を足したとき、無関係なプロセスを止めないための前提になる              |

- 落とし穴: `claude agents --json` は、死んだプロセスの記録を `sessions/` から消す。一覧のたびには呼ばず、ファイルの形式を読めないときの代わりにだけ使う。
- 落とし穴: `unknown` も既定の一覧に出す。隠すのは `idle` だけ。
- 落とし穴: 起動直後は `status` が無い。`kind` は、ファイルでは `bg`、コマンドでは `background`。
- 落とし穴: Claude Code の `procStart` は UTC の文字列、`ps` の `lstart` は現地時刻。そのまま比べると必ず食い違う。`lstart` は言語の設定でも表記が変わるので、`LC_ALL=C` を付けて呼ぶ。
- 落とし穴: `sessions/` には `.json` の隣に `.key` がある。拡張子で選び、`.key` は開かない。テストで確かめる。
- 落とし穴: アンブレラの workspace に足すまでは、アンブレラの中で `uv run --project` が使えないことがある。途中の確認は、スクラッチの仮想環境に入れて行う。
- 落とし穴: git の判定をセッションごとに実行すると遅い。`cwd` が同じものはまとめ、消えたフォルダでも落ちないようにする。

## ルール更新ポイント

- `agent-compat/AGENTS.md`「このフォルダの責務」: `sessions/agent-live/` の役割と、`agent-logs` との分担
- `maintenance/docs/repo-layout.md`: 置き場所の表とサブモジュールの表
- `sessions/agent-live/AGENTS.md`: 情報源の足し方、開かないファイル、テストで実データを読まないこと

## 中断メモ

- **済んだこと**: パッケージ・テスト・`agent-compat` 側の文書（`488f6e2`）。アンブレラの登録も書き、`uv run agent-live` とテスト、登録簿の検査が通ることを確かめた
- **残り**: アンブレラのコミットだけ。変更はアンブレラの作業ツリーに未ステージで残っている（`pyproject.toml`・`uv.lock`・`registry/repo-tools.yaml`・`registry/device-setup.yaml`・`maintenance/docs/repo-layout.md`・`maintenance/docs/repo-tools-config.md` と `agent-compat` のポインタ）
- **次にやること**: 最後の作業単位にチェックを付けて `done` にし、`agent-compat` でコミットしてから、上のファイルをアンブレラでコミットする
- **再開条件**: `workflow` サブモジュールにある、ほかの作業の未コミットの変更が片付くこと（ポインタ更新の事前検査が止まる）

## 実行中に判明した変更

- 一覧の JSON は配列にせず、`{"sessions": [...], "hidden_idle": n}` にした。隠した待機中の件数を JSON でも伝えるため。`--watch --json` は同じ形を 1 行ずつ出す。
- `--tool` の選択肢は、情報源がある `claude` だけ。`--subagents` は Step 6 で足す。
- リポジトリの判定は git を起動せず、`.git` を直接読む。
- 照合: `claude agents --json` と、38 件すべての PID・ID・状態が一致した（`busy` 2・`idle` 36、すべて VS Code）。`waiting` と、端末・background などの起動元は、架空の記録でだけ確かめた。

## 作業単位

- [x] パッケージの骨組みを作り、Claude Code のセッションを一覧する
- [x] リポジトリ・パス・ツール・状態での絞り込みと JSON 出力を足す
- [x] `--watch` を足す
- [x] この Mac の `claude agents --json` と件数・状態を突き合わせ、README と AGENTS を書く
- [ ] アンブレラの workspace・登録簿・文書に足す（ポインタの更新と同じコミット）

## 進め方

- **実行主体**: メインのエージェント。
