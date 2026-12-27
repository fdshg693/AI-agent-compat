---
type: Plan
status: implementing-in-progress
steps: # 上から実行順
  safe-warnings: done # 警告に例外の文を出さない
  sqlite-side-files: done # 計測してから、DB の開き方を決めて直す
  wrap-up: in-progress
---

# agent-logs の読み取りで、本文を漏らさず、ログの場所に何も残さない 実装プラン

## やること

保管先との送受信（`push`・`pull`）を作ったときに見つかった、読み取り側に残る 3 つを直す。

1. `push` 以外のコマンド（`export`・`search`・`sessions` など）の警告は、例外の文をそのまま出す。SQLite の例外には会話の本文が写ることがある。`push` と同じく、例外の種類だけを出す。
2. 既定の場所の DB（codex・kilo・cline・cursor）は `mode=ro` で開く。そのツールが動いていないとき、`-wal`・`-shm` がログの場所に残りうる。「ログのある場所に何も書かない」という決まりに反する。
3. タグのファイル（`tags.jsonl`）がファイルごと消えると、「タグ無し」と区別できない。次の `push` で、直近 24 時間に変わったセッションが、タグの無い版に置き換わる。README に書く。

着手の前に、[plan-writing の「プランレビュー」](../../plans/guides/plan-writing.md#プランレビューサブエージェントに1回依頼する必須)を 1 回行う。

## 読むべきファイル・実行推奨Grep

**警告の作り方を確かめるため（優先度: 高）**

- 読む: `logs/agent-logs/agent_logs/adapters/base.py` の `ReadWarning.safe` — 例外の文を除いた表示。`push` が使っている
- 読む: `logs/agent-logs/agent_logs/cli.py` で `warning:` を出している所 — `load_errors` はただの文字列で、`safe` を持たない

**DB の開き方を確かめるため（優先度: 高）**

- 読む: `logs/agent-logs/agent_logs/readers.py` の `open_sqlite`
- Grep: `open_sqlite`（`logs/agent-logs/agent_logs/adapters/`） — `antigravity` と、codex の専用 home だけが `mode="copy"`

## 触るファイル

### 変更（`logs/agent-logs/`）

- `agent_logs/cli.py` — 警告の表示
- `agent_logs/readers.py`、`agent_logs/adapters/` の `kilo.py`・`codex.py`・`cursor.py`・`cline/sdk.py` — DB の開き方
- `tests/` — 本文を含む SQLite の例外が警告に出ないこと、読んだ後に `-wal`・`-shm` が増えないこと
- `README.md`・`AGENTS.md`

## 決定事項・注意点／落とし穴

- 単純に `mode="copy"` へ替えると遅くなりうる。`kilo` の `iter_events` はセッションごとに DB を開くので、62 MB の DB をセッションの数だけコピーすることになる。コピーは 1 回の実行につき 1 つにして使い回す。
- DB の大きさ（2026-12-28、この Mac）: kilo 62 MB、Cursor の `state.vscdb` 64 MB、codex の `state_5.sqlite` 1.8 MB、cline 44 KB。変える前後で、`sessions` と `search` の時間を測って決める。
- `immutable` は使わない。WAL に残っている行が見えなくなる。
- 残ることを実物で確かめたのは、使われていない codex の専用 home の DB だけ（専用 home は一時コピーに直した）。既定の場所で残るかは、先に確かめる。
- 例外の文を消すと、原因を調べにくくなる。ファイルのパスと例外の種類（`sqlite_errorname`）は残す。
- 警告の文を変えても、`push` の承認の記録（種類・ファイル・`signature`）が無効にならないことを確かめる。

## ルール更新ポイント

- `logs/agent-logs/AGENTS.md` の「守ること」: 例外の文を出さない決まりを、`push` だけでなく全コマンドに広げる。DB の開き方の決まりを、結果に合わせて直す。

## 進め方

- **実行主体**: メインエージェント。直した後、定期実行用の `agent-logs` を入れ直す（`logs/agent-logs/README.md` の「定期実行」）。

## 計画との差分

- プランレビュー（2026-12-28）で、`safe` にツール名が無いこと、コピー中に DB が書き換わる競合、コピーの寿命が決まっていないことが分かった。`safe` にツール名と `hint` を足し、写しの前後で DB と WAL の先頭を比べて変わっていれば写し直し、寿命は 1 回の実行（`readers.snapshots`）にした。触るファイルに `base.py`・`archive.py`・`activity.py`・`stats.py`・`remote/` を足した。
- 計測: 一時 DB で、閉じた WAL の DB を `ro` で開くと `-wal`・`-shm` が残る。既定の場所の 4 つの DB はすべて WAL。写しでの `sessions` は kilo 0.07→0.08 秒、cursor 0.07→0.09 秒、`search` は差なし。よって全部を一時コピーにした。
- `-wal` が無いときだけ `immutable` で開く方式（`agent-live`）は採らない。セッションの一覧の途中でツールが起動・終了すると、行が欠けるか `-wal` が残る。

## 報告事項

## 完了記録

- 3 つとも直した。警告は全コマンドで `safe`、DB は全ツールで一時コピー、タグのファイルが消えたときの注意は README の「保管先へ送る」。
- 新しいテスト（`tests/test_readers.py`・`tests/test_warnings.py`）は、変更前のコードで失敗し、変更後に通る。全テストも通る。
