# agent-logs

AI コーディングツールがローカルに残すログを、ツールをまたいで一覧・検索・集計する CLI。スキル・サブエージェント・フックの利用も分析できる。読み取り専用で、ログを書き換えず、外部へ送らない。

対象: Claude Code・Cursor・Cline・Kilo Code・Antigravity・Codex・GitHub Copilot（Codex は、スキル・サブエージェントの記録だけを実データで確かめた。トークンの数え方などは公式文書とソースからの実装で、実データでは未検証。Copilot は Copilot CLI と VS Code の Copilot ハーネスのセッションで、VS Code の旧チャット `chatSessions` は未対応）。

## インストール

Python 3.11 以上。実行時の依存は無い。

```sh
uv tool install --editable agent-compat/logs/agent-logs   # アンブレラのルートから
# または
just --justfile agent-compat/logs/agent-logs/justfile install
```

インストールせずに使うなら `uv run --project agent-compat/logs/agent-logs agent-logs ...`（アンブレラの uv workspace に入っているので `uv run agent-logs ...` でも動く）。

## 使い方

```sh
agent-logs sources                              # ツールごとのログの場所・有無・件数・最終更新
agent-logs sessions --since 7d                  # セッション一覧（新しい順、既定 50 件）
agent-logs sessions --tool claude,kilo --project ai/tools --json
agent-logs show 1a2b3c                          # 1 セッションの正規化イベント（ID・前方一致・<tool>:<id>）
agent-logs show claude:1a2b3c --kind tool_call --json --raw
agent-logs search "uv sync"                     # 本文とツール呼び出しの横断検索（大文字小文字を区別しない）
agent-logs search "Edit|Write" -e --kind tool_call --since 3d
agent-logs activity --kind skill --since 7d     # スキル・サブエージェント・フックの利用を 1 回 1 行で（新しい順、既定 50 件）
agent-logs stats --by model --since 30d         # 集計（tool / project / model / day / month / source）
agent-logs stats --by skill --since 30d         # 利用の集計（skill / subagent / hook / tool-name / mcp-server）
agent-logs export --since 7d --tool claude      # 選んだセッションの全文を NDJSON で標準出力へ（外部へは送らない）
```

### 共通フィルタ

| オプション                   | 意味                                                                                         |
| ---------------------------- | -------------------------------------------------------------------------------------------- |
| `--tool a,b`                 | 対象ツール（`claude`・`cursor`・`cline`・`kilo`・`antigravity`・`codex`・`copilot`）         |
| `--since` / `--until`        | ISO 日付・日時（タイムゾーン無しはローカル時刻）か相対指定（`30m`・`12h`・`7d`・`2w`）       |
| `--project`                  | プロジェクトのパスの部分一致。大文字小文字・`\`/`/`・ドライブレターの違いを無視する          |
| `--role`（`search`・`show`） | `user`・`assistant`・`system`・`tool`                                                        |
| `--json`                     | 一覧系（`sources`・`sessions`・`show`・`search`・`activity`）は NDJSON、`stats` は JSON 1 個 |

`search` はマッチの前後だけを出す（`--width`、既定 120 文字）。全文は `show` で、元のレコードは `show --json --raw` で見る。ヒットが無いと終了コード 1。

`export` は選んだセッションを、セッション行のあとにそのイベント行が続く NDJSON で標準出力へ流す。外部へは送らない。`--since` / `--until` はセッションの開始・終了での選別だけで、選ばれたセッションのイベントは先頭からすべて出す。警告が 1 件でも出ると終了コード 2（他のサブコマンドは警告でも 0 のまま）。出力先が閉じたときは 0。

各ツールの読み取りに失敗しても、警告を stderr に出して他のツールは続ける。

### スキル・サブエージェント・フックの分析

| 知りたいこと                                                                  | コマンド                                                   |
| ----------------------------------------------------------------------------- | ---------------------------------------------------------- |
| どのスキルが何回・いくつのセッションで・どう起動されたか。最後に使われた日時  | `agent-logs stats --by skill`                              |
| 候補に出たのに、利用の記録が無いスキル                                        | `agent-logs stats --by skill --unused`                     |
| どの種類のサブエージェントが何回起動され、トークンと時間をどれだけ使ったか    | `agent-logs stats --by subagent`                           |
| どのフックが操作を止め、どのフックが失敗し、どれだけ時間がかかったか          | `agent-logs stats --by hook`                               |
| どのツール・MCP サーバーの呼び出しがよく失敗するか                            | `agent-logs stats --by tool-name`・`stats --by mcp-server` |
| 上の集計の元になった 1 回ずつの利用（失敗したものだけ、止めたものだけ、など） | `agent-logs activity --kind hook --status blocked,error`   |

行はツールごとに分かれる（`claude:<名前>`）。記録のされ方がツールで違うので、件数をツール間で比べない。対応していないツールと、一部しか読めないツールは、標準エラーに `note:` で出る。

- `FAILED` は記録から失敗と分かった数、`KNOWN` は成否が分かる数。`FAILED` の空欄は「分からない」で、0 ではない。人・権限ルール・フックが拒否した呼び出しは失敗に数えない。
- フックの件数と時間は、記録された実行だけの値。Claude Code は、何も出さずに成功したフックを `Stop` 以外では記録しない。
- サブエージェントのトークン・ツール呼び出し数・時間は子の実行全体の値で、同じ子を再開しても 1 回だけ足す。孫の分は孫の行に入る。`CHILDREN` は、トークンの列に入っている子の数。`USES` より少なければ、残りの分は合計に入っていない。

ツールごとの対応範囲と読み方の注意は、使い方スキルの[「利用の記録の読み方」](../../_plugin/agent-compat-tools/skills/agent-logs-cli/SKILL.md#利用の記録の読み方)にまとめてある。

## 正規化スキーマ

- **Session**: `id, tool, source, project, cwd, started_at, ended_at, model, title, parent_id, message_count, tool_call_count, tokens_in, tokens_out, tokens_cache_read, tokens_cache_write, cost, path`
- **Event**: `session_id, tool, ts, role, kind, tool_name, call_id, text, model, tokens_*, cost`（`--raw` で `raw`）
  - `kind`: `message`・`reasoning`・`tool_call`・`tool_result`・`system`・`summary`・`usage`・`turn_end`・`raw`（未知のレコード）
- **Activity**（`activity` の 1 行 = 1 回の利用）: `session_id, tool, kind, ts, name, trigger, status, duration_ms, call_id, child_id, tokens_total, evidence`
  - `kind` は `skill`・`subagent`・`hook`。`status` は `ok`・`error`・`blocked`・`null`（記録が無い）
  - `evidence` は、利用の記録があれば `recorded`、`SKILL.md` を読んだことなどからの推定なら `inferred`
- 取れない値は `null`（0 と区別する）。時刻は UTC の ISO 8601。`project` はパスを正規化したもの（`C:/Users/...`）。
- `tokens_in` はキャッシュ読み出しを含まない入力（キャッシュ分は `tokens_cache_read`）。入力にキャッシュを含めて記録するツール（Codex・Cline の SDK セッション・Copilot）は差し引いて揃える。Kilo の `tokens_out` は reasoning を含む。
- トークンは 1 応答につき 1 回だけ数える。セッション合計はツール自身の累計値があればそれを使う（ツールごとの詳細は各アダプタの docstring）。
- fork したセッションのログは、元のセッションの履歴の写しで始まる。写しを除くのは `activity` と `stats --by skill|subagent|hook` だけ。`sessions`・`export` と、ほかの `stats`（`tool-name`・`mcp-server` を含む）は写しも数えるので、件数やトークンが実際より多くなりうる。

## 対象の場所と上書き

| ツール      | 既定の場所                                                                                                    | 上書き                                               |
| ----------- | ------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| claude      | `~/.claude/projects/`                                                                                         | `AGENT_LOGS_CLAUDE_DIR`・`CLAUDE_CONFIG_DIR`         |
| cursor      | `~/.cursor/projects/*/agent-transcripts/`（補完に `~/.cursor/chats/`・`%APPDATA%/Cursor/User/globalStorage`） | `AGENT_LOGS_CURSOR_DIR`                              |
| cline       | `~/.cline/data/`・`%APPDATA%/Code/User/globalStorage/saoudrizwan.claude-dev/`                                 | `AGENT_LOGS_CLINE_DIR`・`CLINE_DATA_DIR`             |
| kilo        | `~/.local/share/kilo/kilo.db`                                                                                 | `AGENT_LOGS_KILO_DIR`                                |
| antigravity | `~/.gemini/{antigravity,antigravity-cli,antigravity-ide}/`                                                    | `AGENT_LOGS_ANTIGRAVITY_DIR`（`~/.gemini` の代わり） |
| codex       | `~/.codex/sessions/`・`archived_sessions/`                                                                    | `AGENT_LOGS_CODEX_DIR`・`CODEX_HOME`                 |
| copilot     | `~/.copilot/session-state/<id>/`（`events.jsonl` の無いディレクトリは読まない）                               | `AGENT_LOGS_COPILOT_DIR`・`COPILOT_HOME`             |

`AGENT_LOGS_HOME` はホームディレクトリ全体を、`AGENT_LOGS_APPDATA` は `%APPDATA%`（macOS は `~/Library/Application Support`、Linux は `~/.config`）を置き換える。テストはこの 2 つでフィクスチャを指す。

## 注意

- ログには会話本文・ファイル内容・環境変数などの秘密情報が平文で入りうる。`show`・`search` の出力を共有するときは中身を確認する。認証情報のファイル・表（`~/.claude/.credentials.json`、Cline の `secrets.json`、Kilo の `auth.json`・認証系の表、Codex の `auth.json`、Copilot の `config.json`・`mcp-config.json` など）は開かない。Copilot のシステムプロンプト・指示・フック入力のイベントは出力しない。
- `activity` と `stats` は、フックの出力・入力・止めた理由・コマンドラインを出さない（出すのはスクリプト名・イベント名・対象のツール・成否・時間）。保証するのはこの 2 つだけで、会話の側に写ったフックの文（止めた理由など）は `show`・`search`・`export` に出る。
- インデックスを持たず毎回走査する。`--since` はファイルの更新時刻での事前の絞り込みにも使うので、大きな環境では付けると速い。
- SQLite は `mode=ro` で開く（Antigravity は一時コピーを読む）。
- Codex の 7 日より古い rollout（`.jsonl.zst`）は Python 3.14 以上でだけ読む。それ未満では件数を `sources` に出して読み飛ばす。
- ログ形式は各ツールで非公開のことが多く、バージョンで変わる。読めなくなったら [AGENTS.md](AGENTS.md) の手順で直す。

## 開発

```sh
just --justfile agent-compat/logs/agent-logs/justfile test
```

構成・規約・アダプタの追加手順は [AGENTS.md](AGENTS.md)。
