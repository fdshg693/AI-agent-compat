---
type: Plan Step
---

# Step 2: 専用 home のセッションを読む

> [01-origin-and-tags.md](01-origin-and-tags.md) の続き。

## やること

agentflow は codex と copilot_cli を、ログディレクトリの下の専用 home（`codex_home`・`copilot_cli_home`）で動かす。今の `agent-logs` は既定の場所しか読まないので、これらは一覧にも保管にも出ない。タグの行に `root` があれば、その場所も読む。

## 読むべきファイル・実行推奨Grep

**アダプタの選び方を確かめるため（優先度: 高）**

- 読む: `agent_logs/adapters/__init__.py` の `load_many`、`codex.py`・`copilot.py` の `root()`
- Grep: `by_name` — `cli.py`・`query.py`・`stats.py`（2 か所）・`activity.py`。どれも「ツール名からアダプタは 1 つ」を前提にしている

**書かれる値を確かめるため（優先度: 中）**

- 読む: `workflow/agentflow/src/agentflow/cores/codex/core.py`・`copilot_cli/core.py` の `HOME_NAME` と `emit("session", ...)`

## 触るファイル

### 新規

- `tests/test_extra_roots.py`

### 変更

- `agent_logs/adapters/base.py`・`__init__.py`・`codex.py`・`copilot.py` — 場所を渡せるようにする
- `agent_logs/tags.py` — 行の `root` を読む
- `agent_logs/model.py` — `Session.adapter`
- `agent_logs/query.py`・`cli.py`・`stats.py`・`activity.py` — セッションから、それを読んだアダプタを引く
- `README.md`・`AGENTS.md`

## 決定事項・注意点／落とし穴

- 対応するのは codex と copilot だけ。ほかのツールの `root` は無視する。
- 先に `by_name` をやめてから、場所を足す。順を逆にすると、専用 home のセッションを既定の場所のアダプタで読んでしまう。
- 同じツールの同じ ID が 2 か所にあれば、既定の場所を優先する。
- `AGENT_LOGS_<TOOL>_DIR` を指定した実行では、追加の場所を読まない（その場所だけを見たいときの指定なので）。`agentflow` の `runs` が出すコマンドもこれを使っている。
- 無くなった場所（使い捨てのクローンなど）は警告にしない。警告は `export` の終了コードを 2 にし、`push` の進みを止める。`sources` に「無い」と出すだけにする。
- 追加の場所では、付随するファイルもその場所のものだけを読む。codex の `state_db()` は `CODEX_SQLITE_HOME` を優先するので、そのままだと別の場所の DB と組み合わせてしまう。
- `root` は絶対パスだけを受け付ける。認証情報のファイルを開かない決まりは、追加の場所でも同じ。専用 home には `auth.json` がある。

## 実行中に判明した変更

- 使われていない専用 home の DB を `mode=ro` で開くと、`-wal`・`-shm` が残った（この Mac の実物で確認）。追加の場所の DB は一時コピーで読む。
- `sources` は、追加の場所ごとに 1 行（`extra`）にまとめた。実行ごとに増えうるため。
- `root` が相対パスの行は、タグごと使えない行として飛ばす。`root` は任意の項目なので、書式の版は 1 のまま。

## ルール更新ポイント

- `logs/agent-logs/AGENTS.md`: ツール名からアダプタを引かないこと。

## 作業単位

- [x] セッションからアダプタを引く形に直す（出力は変わらない）
- [x] 追加の場所を読む

## 進め方

- **実行主体**: メインエージェント。
