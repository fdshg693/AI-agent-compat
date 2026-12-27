---
type: Plan Step
---

# Step 4: Azure Blob への push と定期実行

> [03-push.md](03-push.md) の続き。

## やること

- `azure-blob` の `Store` を足し、今あるコンテナへ `push` できるようにする。
- `agent-logs push` をそのままスケジューラーから呼べるようにし、この Mac の定期実行を切り替える。

## 読むべきファイル・実行推奨Grep

- 優先: `infra/agent-log-archive/scripts/upload.py` の `AzureStore` と `connect` — 今の例外の扱いと、秘密を出さない失敗表示
- 優先: `maintenance/docs/dependency-policy.md` — 依存を足すときの決まり
- `workflow/automation/README.md` の時刻トリガー — ジョブの書き方、`sync` が消すもの
- 公式の文書: `azure-storage-blob` の接続文字列（SAS を含む形）と、上書きしない書き込み。`web-lookup` の `ms` で調べる

## 触るファイル

### 新規

- `agent_logs/remote/stores/azure_blob.py`、`tests/test_azure_store.py`

### 変更

- `pyproject.toml` — extra `azure`（`azure-storage-blob`。範囲は今の `requirements.txt` と同じ `>=12.19.0,<13`）
- `config.example.toml`・`README.md` — Azure の項目、extra 付きの入れ方、OS ごとの定期実行の書き方

## 決定事項・注意点／落とし穴

- 要るのは接続文字列とコンテナ名だけ。`agent-logs` のコードと文書に、`infra/agent-log-archive` のパスを必要な手順として書かない。
- 接続文字列は設定ファイルに直接書くか、環境変数の名前で指す。表示・例外・ログに出さない。AI の会話に貼らせず、`init` で本人が入れる。
- SDK が無いときは、入れ方を 1 行で示して止まる。
- 新しいキーは `v2/` で始まるので、今の取り込み（`ingest.py`）は無視し、今の `upload.py` も消さない。両方を同時に動かしても壊れない。
- 切り替えるまでは両方が同じ会話を上げるので、容量が一時的に増える。
- **切り替えの順**: 手で `push` が全ツール成功 → 新しいジョブを登録 → スケジューラーからの成功を 1 回確かめる → 古いジョブを消す。今の失敗は手で動かすと再現せず（2026-12-28 に全ツールの読み取りが終了コード 0）、スケジューラーからの起動でだけ起きている。だから、手での成功だけで切り替えない。
- この Mac には `agent-logs` コマンドが入っていない。`uv tool install` に extra と `--python 3.14` を付けて入れる。3.14 未満では codex の圧縮された記録（`.jsonl.zst`）を読めず、毎回警告になる。定期実行用は `--editable` にしない（開発中のコードが動くため）。更新のしかたも README に書く。
- 今の `agent_logs/__init__.py` は版を隣の `pyproject.toml` から読むので、`--editable` なしで入れると起動時に落ちる（Step 3 で確認）。無ければ `importlib.metadata` から読むように、先に直す。
- ジョブからは、入れた `agent-logs` を絶対パスで直接呼ぶ。今の「シェルのラッパー → uv → Python → uv」という重なりを無くす。
- `timer.yaml` は手元のファイルなので、ユーザーの確認を取ってから変える。

## 実行中に判明した変更

- 環境変数は、値を `env:<変数名>` と書いて指す。種類に関係なく、秘密の項目すべてで使える（`remote/config.py`）。
- `init` は、`dir` しか無かった時は聞かなかった種類を聞くようになった。コンテナは作らず、一覧が取れることだけを確かめる。
- 通常のインストールは、ソースの隣に `build/` を作る。`.gitignore` に足した。
- テストは本物の SDK を模擬サーバーにつなぐので、SDK を `dev` にも足した。

## ルール更新ポイント

- `logs/agent-logs/AGENTS.md`: 保管先の種類を足す手順（契約、extra、秘密を出さないテスト）。

## 作業単位

- [x] `azure-blob` の `Store` と extra
- [ ] 実際のコンテナへの初回の `push`（ユーザーの確認後）と、件数の確認
- [ ] 定期実行の文書と、この Mac の切り替え

## 進め方

- **実行主体**: メインエージェント。接続文字列の入力はユーザーが行う。スケジューラーからの成功を待つ間は `paused` にし、Step 5 に進んでよい。

## 中断メモ

- **済んだこと**: `azure-blob` の `Store`・extra・文書（`20a22bf`）。この Mac に `~/.local/bin/agent-logs` を、extra 付き・Python 3.14・`--editable` なしで入れた。スケジューラーに近い最小の環境で、全ツールの `push --dry-run` が終了コード 0（一時の `dir` の保管先に対して。3,216 件、約 183 MB、48 秒、警告なし）
- **残り**: 実際のコンテナへの初回の `push` と、定期実行の切り替え
- **次にやること**: `agent-logs push --dry-run` で件数を見せ、確認を取ってから `agent-logs push`。その後、確認を取って `timer.yaml` に新しいジョブを足す（古いジョブは残す）
- **再開条件**: ユーザーが自分の端末で `agent-logs init` を済ませること（保管先の名前は `main`、種類は `azure-blob`）
