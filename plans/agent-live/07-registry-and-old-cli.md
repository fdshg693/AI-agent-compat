---
type: Plan Step
---

# Step 7: フックの台帳を読み、旧コマンドを引き継ぐ

> [06-codex-copilot-kilo.md](06-codex-copilot-kilo.md) の続き。

## やること

フック `agent_sessions` の台帳を情報源に足し、Cursor・Antigravity を出せるようにする。Cline は、セッションの JSON の `pid` と `ended_at` で開いているかを見る（実機では未確認）。3 ツールとも状態は `unknown` にして既定の一覧に出し、停止と送信は「未確認のため対応しない」とする。そのうえで `agent-sessions` コマンドを消し、一覧の CLI を `agent-live` 1 つにする。

## 読むべきファイル・実行推奨Grep

**引き継ぐ機能を漏らさないため（優先度: 高）**

- `agent-compat/hooks/agent-tooling/agent_tooling/{sessions_cli,core/sessions}.py`、`README.md`「Agent Sessions」、`tests/{test_sessions_registry,test_sessions_cli}.py`
- Grep: `agent-sessions`・`sessions_cli` をアンブレラ全体に（使っている箇所）

**フックの更新手順のため（優先度: 中）**

- `maintenance/docs/hook-distribution.md`、`agent-compat/hooks/agent-tooling/agent_tooling/hooks/AGENTS.md`「agent_sessions」

## 触るファイル

### 新規

- `agent_live/providers/registry.py` とテスト、`providers/cline.py` とテスト

### 変更

- `agent-compat/hooks/agent-tooling/`: `agent_tooling/core/sessions.py`（macOS の PID の不具合）、`agent_tooling/hooks/AGENTS.md`、`agent_tooling/hooks/scenarios/agent_sessions/{body,definition}.py`（説明文）、`pyproject.toml`・`README.md`・`AGENTS.md`、`tests/test_sessions_registry.py`、フックの生成物
- `agent-compat/hooks/README.md`、`agent-compat/plans/agent-hook-kit/99-wrap-up.md`（報告事項の行き先）

### 削除

- `agent_tooling/sessions_cli.py`・`tests/test_sessions_cli.py`

## 決定事項・注意点／落とし穴

| 決定                                                                                                          | 理由                                                                                                                                                |
| ------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| 同じセッションがツール自身の台帳にもあれば、そちらを使う                                                      | フックの台帳は、状態を持たず、古い記録が残る                                                                                                        |
| ツール自身の台帳を読めるツールでは、フックの台帳だけにあるセッションを出さない                                | 異常終了の残りが「開いている」ように見えるのを防ぐ。確認時、Claude Code と Kilo の記録 30 件のほとんどが古いものだった                              |
| 掃除（`--prune`）は明示したときだけ行い、`.json` だけを対象にする。`.lock` は消さない                         | 旧コマンドは一覧のたびに重複を消していた。見るだけの操作で書き込まない。空の `.lock` が 287 件残っているが、消すと排他が壊れるので報告事項に回す    |
| 台帳から来たセッションは、`pid_source` に関係なく「PID を共有しているか不明」とし、合図での停止の対象にしない | 台帳にはプロセスの開始時刻が無く、`agent` と記録された PID が 1 対多のサーバーのこともある。PID は生存の確認にだけ使う                              |
| `AGENT_SESSIONS_DIR`・`AGENT_SESSIONS_TTL` を引き継ぐ                                                         | フックが同じ変数で台帳の場所を決めている                                                                                                            |
| macOS で PID を記録できない不具合をここで直す                                                                 | `core/sessions.py` の `_ps_value` が、見出しの出ない `ps -o comm=` の 2 行目を読んでいる。Cursor などでは、PID が無いと 12 時間は閉じたと分からない |

- 落とし穴: `agent-hook-kit` プランも `agent-tooling` を触る。2026-12-27 の時点では、残りは Codex の実機確認とアンブレラの push だけで、`core/sessions.py` とは重ならない。ただし、その実機確認は `agent_sessions` の台帳も見るので、先に済ませてもらうか、PID の修正後の結果として記録する。PID の不具合は、そのプランの報告事項にも載っているので、直したら行き先を書く。
- 落とし穴: `.lock` は、ロックを取れたものだけを消しても安全にならない。先に開いて待っていたフックが消えたファイルのロックを取り、別のフックが新しい `.lock` を作るので、両方が同時に書ける。
- 落とし穴: 旧コマンドは、同じ PID の記録を最新の 1 件だけ残して消す。PID の修正が実環境に入った後に使うと、PID を共有する Codex などの有効な記録まで消える。入れ済みのフックの更新は、旧コマンドを消した後に行う。
- 落とし穴: アンブレラの Codex 用 `agent_sessions` など、ユーザーが意図して外したフックがある（`agent-hook-kit` の Step 12 の「計画との差分」）。更新で戻さない。
- 落とし穴: `core/sessions.py` はフックの成果物に埋め込まれる。直したら再生成し、入れ済みのフックを更新するまで、実環境の動きは変わらない。

## ルール更新ポイント

- `agent-compat/hooks/agent-tooling/README.md`・`AGENTS.md`: コマンドの説明を `agent-live` への案内に替え、台帳の形式を「`agent-live` が読む契約」と書く
- `agent-compat/hooks/README.md`・`agent_tooling/hooks/AGENTS.md`: 旧コマンドの案内を直す

## 作業単位

- [ ] macOS の PID の不具合を`_ps_value` のテスト付きで直し、フックを再生成する
- [ ] 台帳を情報源に足し、重なりの扱いと掃除を入れる
- [ ] 旧コマンドを消し、参照と文書を直す
- [ ] 入れ済みのフックを、入っているリポジトリごとに更新する（グローバルはユーザーの了承を得てから）

## 進め方

- **実行主体**: メインのエージェント。`just hooks-update`・`just sub-agent-hooks-update` は、この端末に `skill-tools.hooks.yaml` が無いので使えない。入れ済みのフックは `skill-tools hooks update --source local` で更新する。
