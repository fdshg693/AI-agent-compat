---
type: Plan Step
---

# Step 1: 起動元とタグ

> [00-overview.md](00-overview.md) の続き。

## やること

- `Session` に `origin`（そろえた値）と `origin_raw`（ログにあった値の一覧）を足す。
- タグのファイルを読み、`Session` に `tags` を付ける。`agent-logs tag <セッション> key=value` で手でも付けられるようにする。
- `sessions`・`search`・`stats`・`export` に `--origin` と `--tag key[=value]` を足す。`stats --by` に `origin` と `tag:<key>` を足す。

## 読むべきファイル・実行推奨Grep

**起動元の値を確かめるため（優先度: 高）**

- 読む: `sessions/agent-live/agent_live/providers/claude.py` の `_ORIGINS` — そろえる語彙（`terminal`・`vscode`・`print`・`sdk`）
- 読む: `agent_logs/adapters/` の `claude.py`・`codex.py`・`copilot.py`・`cursor.py`・`antigravity.py`・`cline/`・`kilo.py` の `_summarize` と docstring
- 読む: 知識スキル `claude-logs-investigate/log-format.md` の「起動のしかた」、`codex-logs`・`copilot-logs` の `SKILL.md`

**出力の形を変える影響を確かめるため（優先度: 高）**

- 読む: `agent_logs/model.py`・`stats.py`（`GROUP_KEYS`）、`tests/test_export.py`
- 読む: `infra/agent-log-archive/scripts/ingest.py` の `SESSION_FIELDS` — セッション行の知らない項目は無視する（確認済み。切り替えまでこのまま動く）

## 触るファイル

### 新規

- `agent_logs/tags.py` — タグのファイルの場所・読み書き・検証
- `tests/test_origin.py`・`tests/test_tags.py`、各ツールのフィクスチャへの追加

### 変更

- `agent_logs/model.py`・`cli.py`・`query.py`・`stats.py`、各アダプタ
- `README.md`・`AGENTS.md`、`_plugin/agent-compat-tools/skills/agent-logs-cli/SKILL.md`

## 決定事項・注意点／落とし穴

**起動元の対応**（2026-12-28 にこの Mac の実ログで、値と件数だけを確かめた）

| ツール                           | 見る値                                     | 対応                                                                                                             |
| -------------------------------- | ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------- |
| claude                           | レコードの `entrypoint`                    | `cli`→`terminal`、`claude-vscode`→`vscode`、`sdk-cli`→`print`、`sdk-py`・`sdk-ts`→`sdk`                          |
| codex                            | `session_meta` の `originator`             | `codex_vscode`→`vscode`、`codex_cli_rs`・`codex-tui`→`terminal`、`codex_exec`→`print`、`Codex Desktop`→`desktop` |
| copilot                          | `workspace.yaml` の `client_name`          | `github/cli`→`terminal`、`vscode-agent-host`→`vscode`、`sdk` で `vscode.metadata.json` がある→`vscode`           |
| cursor・antigravity・cline・kilo | 今の `source` が IDE か CLI を表すものだけ | `ide`・`terminal`。Cline の旧 VS Code 拡張は `vscode`。決められないものは `null`                                 |

- codex の `source` は使わない。`vscode` の値が、`codex-tui`（13 件）と `Codex Desktop`（35 件）にも付いている。
- 知らない値は `origin` にそのまま入れる（`agent-live` と同じ）。値が無ければ `null`。
- 1 つのセッションに複数の値があるもの（claude で 8 件。別の場所で再開したもの）は、最初の値を `origin` にし、`origin_raw` に出た順で全部入れる。`--origin` はどれか 1 つに合えば当たりにする。
- サブエージェントに値が無ければ、親の値を使う。親を読めないときは `null`。
- 値は親プロセスから引き継がれることがある（Claude Code の中から起動した `claude -p`、agentflow が起動した codex）。README とスキルに「起動元は推定。自動実行かどうかはタグで見る」と書く。

**タグのファイル**

- 場所は `AGENT_LOGS_STATE_DIR` → `$XDG_STATE_HOME/agent-logs` → `~/.local/state/agent-logs` の下の `tags.jsonl`。全 OS で同じ規則にする。`AGENT_LOGS_HOME` があるときは、その下だけを見る（テストが実物を読まないため）。
- 1 行は `v`・`ts`・`tool`・`session_id`・`tags`・`root`（任意。Step 2 で使う）。同じキーは後の行が勝ち、値が `null` なら消す。
- 複数のプロセスが同時に書く。1 行を 1 回の追記で書き、書き換えはしない。壊れた行は飛ばし、件数を `note:` で出す。`warning:` にはしない。追記専用で壊れた行が残り続けるため、警告にすると `export` の終了コードが 2 のままになり、今の定期アップロードも新しい `push` も全ツールで進まなくなる。
- キーは小文字の英数字と `._-` で 40 文字まで、値は 200 文字までの文字列。改行と制御文字は断る。本文やプロンプトを入れない決まりを README に書く。
- サブエージェントは、孫も含めて親のタグを引き継ぎ、自分のタグが勝つ。引き継ぐのは `source` がサブエージェントのものだけ。codex の `parent_id` には fork 元も入るので、`parent_id` だけで引き継ぐと、人が fork したセッションに `via=agentflow` が付く。
- `Event` の出力は変えない。セッション行に項目が増えるので、今の定期アップロードでは、対象期間のセッションが 1 回だけ上げ直される。

**実行中に判明した変更**

- copilot は `last_client_name` も見る。始めたホストと最後に使ったホストが違うセッションが 1 件あり、「複数の値は出た順で全部」の規則に合わせた。
- antigravity のルート `antigravity` は IDE・CLI・エージェントマネージャの共用なので `null`。`antigravity-cli`→`terminal`、`antigravity-ide`→`ide`。
- codex の古い形式（`session_meta` が無い 19 件）には `originator` が無く、`null` になる。
- 場所から決めた値（cursor・antigravity・Cline の旧形式）は、ログにあった値ではないので `origin_raw` を `null` にする。
- `--origin`・`--tag` は `activity` にも付けた。`stats --by skill` などで絞った行を、同じ条件で 1 回ずつに分けるため。
- テストは、フィクスチャを増やさず、一時コピーの値を書き換えて確かめる。

## ルール更新ポイント

- `logs/agent-logs/AGENTS.md`: 新しいツールを足すときに `origin` を決めること、対応を確かめていない値は、別の値に寄せずログのまま出すこと（値が無ければ `null`）。タグの書式を変えるときは `v` を上げ、書く側（agentflow）も直すこと。

## 作業単位

- [x] `origin`・`origin_raw` と `--origin`・`stats --by origin`
- [x] タグのファイルと `tag` コマンド、`--tag`・`stats --by tag:<key>`
- [x] README・AGENTS.md・使い方スキル

## 進め方

- **実行主体**: メインエージェント。最後に実機で `stats --by origin` を流し、件数だけを上の表と比べる。
