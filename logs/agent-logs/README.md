# agent-logs

AI コーディングツールがローカルに残すログを、ツールをまたいで一覧・検索・集計する CLI。スキル・サブエージェント・フックの利用も分析できる。ログは書き換えない。外部と通信するのは、保管先を決める `init` と、そこへ送る `push`、そこから取る `pull` だけ。書く先は `agent-logs` 自身の設定・状態・写しのフォルダと、保管先だけ。

対象: Claude Code・Cursor・Cline・Kilo Code・Antigravity・Codex・GitHub Copilot（Codex は、スキル・サブエージェントの記録だけを実データで確かめた。トークンの数え方などは公式文書とソースからの実装で、実データでは未検証。Copilot は Copilot CLI と VS Code の Copilot ハーネスのセッションで、VS Code の旧チャット `chatSessions` は未対応）。

## インストール

Python 3.11 以上。実行時の依存は無い（保管先に Azure Blob を使うときだけ、extra の `azure` が要る）。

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
agent-logs stats --by model --since 30d         # 集計（tool / project / model / day / month / source / origin / tag:<key>）
agent-logs stats --by skill --since 30d         # 利用の集計（skill / subagent / hook / tool-name / mcp-server）
agent-logs stats --by origin --since 30d        # 起動元ごとの集計（端末・VS Code・claude -p など）
agent-logs tag 1a2b3c task=refactor             # セッションにタグを付ける（ログには書かない）
agent-logs sessions --tag task=refactor         # タグで絞る。集計は stats --by tag:task
agent-logs export --since 7d --tool claude      # 選んだセッションの全文を NDJSON で標準出力へ（外部へは送らない）
agent-logs init                                 # 端末名と保管先を決める（対話。自分の端末で実行する）
agent-logs push                                 # この端末のセッションの全文を保管先へ送る
agent-logs pull                                 # 全端末のセッションを保管先から手元へ写す
agent-logs search "uv sync" --from all          # 手元のログと写しの両方から探す
agent-logs stats --by device --from all         # 端末ごとの集計
```

### 共通フィルタ

| オプション                   | 意味                                                                                                                    |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `--tool a,b`                 | 対象ツール（`claude`・`cursor`・`cline`・`kilo`・`antigravity`・`codex`・`copilot`）                                    |
| `--since` / `--until`        | ISO 日付・日時（タイムゾーン無しはローカル時刻）か相対指定（`30m`・`12h`・`7d`・`2w`）                                  |
| `--project`                  | プロジェクトのパスの部分一致。大文字小文字・`\`/`/`・ドライブレターの違いを無視する                                     |
| `--origin a,b`               | 起動元（[下記](#起動元とタグ)）。複数の起動元があるセッションは、どれか 1 つに合えば当たり                              |
| `--tag key[=value]`          | タグ。繰り返すと、すべてを満たすセッションだけ                                                                          |
| `--from`                     | 読むもの。`local`（この端末のログ。既定）・`archive`（`pull` した写し）・`all`（[下記](#ほかの端末のセッションを読む)） |
| `--device a,b`               | 端末名。`--from` と同じく `sessions`・`show`・`search`・`stats` で使える                                                |
| `--role`（`search`・`show`） | `user`・`assistant`・`system`・`tool`                                                                                   |
| `--json`                     | 一覧系（`sources`・`sessions`・`show`・`search`・`activity`）は NDJSON、`stats` は JSON 1 個                            |

`search` はマッチの前後だけを出す（`--width`、既定 120 文字）。全文は `show` で、元のレコードは `show --json --raw` で見る。ヒットが無いと終了コード 1。

`export` は選んだセッションを、セッション行のあとにそのイベント行が続く NDJSON で標準出力へ流す。外部へは送らない。`--since` / `--until` はセッションの開始・終了での選別だけで、選ばれたセッションのイベントは先頭からすべて出す。警告が 1 件でも出ると終了コード 2（他のサブコマンドは警告でも 0 のまま）。出力先が閉じたときは 0。

各ツールの読み取りに失敗しても、警告を stderr に出して他のツールは続ける。警告には、ツール・種類・場所・エラーの種類だけを出す。エラーの文には会話が写ることがあるので、どのコマンドでも出さない。

### 起動元とタグ

**起動元（`origin`）**は、ログの値からの推定。

| `origin`   | 意味               | 元の値                                                                                                              |
| ---------- | ------------------ | ------------------------------------------------------------------------------------------------------------------- |
| `terminal` | 端末の対話 CLI     | claude `cli`、codex `codex-tui`・`codex_cli_rs`、copilot `github/cli`、cline `cli`、Cursor と Antigravity の CLI    |
| `vscode`   | VS Code            | claude `claude-vscode`、codex `codex_vscode`、copilot `vscode-agent-host`（古い版は `sdk`）、cline `vscode`・旧拡張 |
| `ide`      | VS Code 以外の IDE | Cursor、旧 Antigravity IDE、VS Code の派生エディタに入れた Cline の旧拡張                                           |
| `desktop`  | デスクトップアプリ | codex `Codex Desktop`                                                                                               |
| `print`    | 非対話の 1 回実行  | claude `sdk-cli`（`claude -p`）、codex `codex_exec`                                                                 |
| `sdk`      | SDK                | claude `sdk-py`・`sdk-ts`                                                                                           |

- 表に無い値は、ログの値のまま `origin` に出る。値が無い、または決められないもの（Kilo、`~/.gemini/antigravity` の会話など）は `null`。
- ログにあった値は `origin_raw` に、出た順で全部入る。別の場所で再開したセッションには複数あり、`origin` と `stats --by origin` は最初の値を使う。
- サブエージェントに値が無ければ、親の値を使う。
- **値は親プロセスから引き継がれることがある。** Claude Code の中から起動した `claude -p` が `vscode` になる、など。VS Code の統合ターミナルで動かした CLI は `terminal` になる。自動実行かどうかは、起動元ではなくタグで見る。

**タグ**は、`agent-logs tag <セッション> key=value` か、下の書式でファイルに書くプログラムが付ける。`--remove key` で外す。サブエージェントは、孫も含めて親のタグを引き継ぎ、同じキーは自分のタグが勝つ。fork したセッションは引き継がない。

#### タグのファイルの書式

`agent-logs` を使わずに、ほかのプログラムが書いてよい。

- 場所: `AGENT_LOGS_STATE_DIR` → `$XDG_STATE_HOME/agent-logs` → `~/.local/state/agent-logs` の下の `tags.jsonl`。全 OS で同じ。`AGENT_LOGS_HOME` があるときは `XDG_STATE_HOME` を見ず、その下の `.local/state/agent-logs` を使う。
- UTF-8 の JSON を 1 行に 1 つ。追記専用で、書き換えない。複数のプロセスが同時に書くので、改行まで含めた 1 行を、追記モードで開いて 1 回の書き込みで書く。

```json
{
  "v": 1,
  "ts": "2026-01-01T00:00:00Z",
  "tool": "codex",
  "session_id": "00000000-0000-7000-8000-000000000001",
  "tags": { "via": "example", "run": "3" },
  "root": "/home/alice/work/logs/codex_home"
}
```

| 項目                 | 意味                                                                                                                                                         |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `v`                  | 書式の版。今は `1`                                                                                                                                           |
| `ts`                 | 書いた時刻（UTC の ISO 8601）。`push` が、後からタグの付いたセッションを見つけるのに使う                                                                     |
| `tool`・`session_id` | `sessions --json` の `tool` と `id`                                                                                                                          |
| `tags`               | キーは小文字の英数字と `._-` で 40 文字まで。値は 200 文字までの文字列（改行と制御文字は不可）か、そのキーを消す `null`                                      |
| `root`               | 任意。codex と copilot を専用の home（`CODEX_HOME`・`COPILOT_HOME`）で動かしたときの、その絶対パス。相対パスの行は使えない行になる。ほかのツールでは無視する |

- 専用の home で動かしたセッションは、`root` が無いと `agent-logs` から見えない。`root` は後の行で取り消せない。
- 同じキーは後の行が勝つ。使えない行は飛ばし、件数を標準エラーに `note:` で出す（終了コードは変えない）。知らない項目は無視する。
- **会話の本文・プロンプト・秘密情報を入れない。** タグは `sessions`・`stats`・`export` に出る。

### 保管先へ送る

`agent-logs push` は、この端末のセッションを、会話の全文ごと保管先へ送る。1 セッションが 1 オブジェクト。**保管先は、ローカルのログと同じ秘密として扱う**（本文の伏せ字はしない）。

1. 自分の端末で `agent-logs init` を実行し、端末名と保管先を答える。保管先につながることを確かめてから保存する。
2. `agent-logs push --dry-run` で、送る件数とサイズを見る。
3. `agent-logs push` で送る。初回は全部、次からは前回の成功以降（24 時間重ねる）に変わったものと、後からタグを付けたものだけ。

設定は `$XDG_CONFIG_HOME/agent-logs/config.toml`（既定 `~/.config/agent-logs/config.toml`、全 OS で同じ）。書式は [config.example.toml](config.example.toml)。開いているリポジトリの `.env` や設定は読まない。

- **端末名は端末ごとに変える**（小文字の英数字と `-` で 40 文字まで。`agent-mailbox` を使っているなら同じ名前にする）。Windows と WSL は別の名前にする。設定ファイルをほかの端末へ写さない。
- 送った記録がこの端末に無いのに、保管先に同じ端末名のものがあれば、確認を求める。端末から呼ばれていないとき（定期実行）は、送らずに止まる。

| オプション                    | 意味                                                                                                               |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `--remote <名前>`             | 保管先が 2 つ以上あるときに選ぶ                                                                                    |
| `--tool a,b`                  | そのツールだけ。成功時刻はツールごとに進むので、初回を分けて送れる                                                 |
| `--since <時刻>`・`--project` | 送るものを絞る。絞った回は、成功時刻を進めない                                                                     |
| `--dry-run`                   | 件数とサイズだけを出す。何も変えない                                                                               |
| `--accept-warnings`           | この回に出た警告を承認済みにする。直らない警告（壊れたファイルなど）を読んで確かめてから使う。定期実行には付けない |

終了コードは、0 が成功、2 が「一部を読めなかった」（ほかのセッションは送っている）、1 が失敗。2 と 1 では成功時刻が進まず、次の回が同じ所からやり直す。

- 承認は、その警告だけに効く。ファイルが変わったり、別の問題が出たりすれば、また止まる。ツールの一覧そのものに失敗したとき（`list`）は承認できない。承認すると成功時刻が進むので、後で直ったファイルの古いセッションは `--since` で送り直す。
- 前回の成功のときに無かったログの場所（別の home、外れていたディスクなど）が増えたら、そのツールは最初から読み直す。

**保管先にある完全な版を、不完全な版で置き換えない。**

- 読み取り中に警告が出たセッションは、保管先に前の版があれば送らない。無ければ、読めた分だけでも送る。
- イベントの数が前に送った版より少なければ、送らずに警告する。承認しても、保管先の版を残す。
- 次のときは新しい版を送り、前の版も残す: イベントの数は同じで本文が短い、前の版の大きさが分からない（状態ファイルを失ったなど）、タグのファイルに使えない行がある（タグが欠けた版かもしれない）。
- 消すのは、この端末が前に送った、同じツール・同じセッションの古い版だけ。新しい版が保管先に見えてから消す。

**タグのファイル（`tags.jsonl`）を消さない。** ファイルごと無くなると「タグ無し」と区別できず、警告も出ない。次の `push` で送り直すセッション（前回の成功の 24 時間前より後に変わったもの。最初から読み直す回は全部）は、保管先でもタグの無い版に置き換わり、タグの付いた版は消える。端末を移すときや状態フォルダを消すときは、このファイルを先に写しておく。ファイルを戻したら、`agent-logs push --since <無くなる前の時刻>` で送り直す（戻しただけでは、前に付けたタグは送り直されない）。

### ほかの端末のセッションを読む

`agent-logs pull` は、保管先にある全端末のセッションを手元に写す。写しは `--from archive`（写しだけ）か `--from all`（手元のログも）で読む。読むときは通信しない。

1. `agent-logs init` が済んでいること（`push` と同じ設定を使う）。
2. `agent-logs pull --dry-run` で、件数とサイズを見る。
3. `agent-logs pull`。次からは、手元に無いものだけを取る。

| オプション                   | 意味                                                             |
| ---------------------------- | ---------------------------------------------------------------- |
| `--remote <名前>`            | 保管先が 2 つ以上あるときに選ぶ                                  |
| `--tool a,b`・`--device a,b` | そのツール・その端末のものだけ                                   |
| `--since <時刻>`             | その時刻以降に**保管先へ送られた**ものだけ（会話の時刻ではない） |
| `--dry-run`                  | 件数とサイズだけを出す。何も変えない                             |

終了コードは、0 が成功、2 が「保管先に壊れたものがあった」（それ以外は写している）、1 が失敗。やり直せば、残りだけを取る。

- 写しは `$XDG_DATA_HOME/agent-logs/archive/<保管先>/`（既定 `~/.local/share/agent-logs/archive/<保管先>/`、全 OS で同じ）に、保管先と同じキーで置く。**会話の全文なので、ログと同じ秘密として扱う。** フォルダは本人だけが読める権限にする。要らなくなったら、フォルダごと消してよい。
- キーのハッシュと中身が合ったものだけを置く。
- 保管先で新しい版に置き換わったセッションは、新しい版を写してから古い写しを消す。保管先から消えただけのものは残す。
- 同じセッションが複数あるとき（手元のログと写し、複数の版、複数の端末）は、終了時刻の新しいものを 1 つだけ出す。同じ時刻なら、手元のログ、写しの順。`--device` を付けたときは、その端末のものの中から選ぶ。
- 端末名が無い旧形式（`<ツール>/<セッション ID>/<sha256>.jsonl.gz`）も読む。端末は `null`（`stats` では `(unknown)`）で、`--device` のどの値にも当たらない。
- 写しには、ツールの成否と、スキル・サブエージェント・フックの利用の記録が無い。`activity` と `stats --by skill|subagent|hook|tool-name|mcp-server` は手元のログだけを読み、`--from archive`・`all` を付けると終了コード 2 で断る。`show --raw` の `raw` も `null` になる。
- 索引は作らず、毎回走査する。目安は、写し 7,377 セッション（556 MB）の `search` が 15〜19 秒、`--from all` が約 45 秒（2026-12-28、Mac）。`--tool`・`--device` で絞ると速い。

### 保管先の種類

**`dir`** — フォルダ。`init` が目印のファイル `.agent-logs-store` を置き、目印が無ければ送らずに止まる（外付けディスクが外れていて、残った空のフォルダに書くのを防ぐため）。

**`azure-blob`** — Azure Blob Storage のコンテナ。コンテナは先に作っておく（`init` は作らない）。

- 要るのは、接続文字列とコンテナ名だけ。接続文字列は、アカウントキーのものでも SAS のものでもよい。SAS には、コンテナへの読み取り・作成・書き込み・一覧・削除の権限が要る。
- `init` では、接続文字列は画面に出ない。設定ファイルに平文で残したくなければ、値の代わりに `env:<環境変数の名前>` と答える（定期実行にも、その変数を渡す必要がある）。
- **接続文字列を AI の会話に貼らない。** `init` は自分の端末で実行する。
- extra の `azure` を付けて入れる（[下](#定期実行)）。

### 定期実行

スケジューラーからは、入れた `agent-logs` を絶対パスで直接呼ぶ。開発中のコードが動かないよう、`--editable` を付けずに入れる。Codex の圧縮された記録を読むには Python 3.14 が要り、それ未満では毎回警告になって成功時刻が進まない。

```sh
uv tool install --python 3.14 "agent-compat/logs/agent-logs[azure]"               # アンブレラのルートから
uv tool install --python 3.14 --reinstall "agent-compat/logs/agent-logs[azure]"   # ソースを更新した後に入れ直す
uv tool dir --bin                                                                 # agent-logs の置き場所
```

1. 端末で `agent-logs push` を実行し、終了コード 0 で終わることを確かめる。初回は端末名の確認が出ることがあり、定期実行では答えられない。
2. 次のどれかで、`<置き場所>/agent-logs push` を 1 日 1 回呼ぶ。引数は要らない。
3. スケジューラーから 1 回起動し、成功を確かめる。手では成功し、スケジューラーからだけ失敗することがある（PATH や環境変数が違うため）。

| OS         | スケジューラー                     | 呼ぶもの                                                 |
| ---------- | ---------------------------------- | -------------------------------------------------------- |
| macOS      | LaunchAgent の `ProgramArguments`  | `/Users/<名前>/.local/bin/agent-logs`・`push`            |
| Linux・WSL | systemd のユーザータイマーか cron  | `/home/<名前>/.local/bin/agent-logs push`                |
| Windows    | タスクスケジューラの「プログラム」 | `C:\Users\<名前>\.local\bin\agent-logs.exe`、引数 `push` |

Windows と WSL は、それぞれで登録する。見えるログが違う。[automation](../../../workflow/automation/README.md) の時刻トリガーを使うなら、ジョブはどの OS でも同じ形になる。

```yaml
- name: agent-logs-push
  enabled: true
  command: ["/Users/<名前>/.local/bin/agent-logs", "push"]
  schedule:
    type: daily
    time: "14:00"
```

- 保管先が 2 つ以上あるなら `--remote <名前>` を付ける。`--accept-warnings` は付けない。
- 止まっていた日の分は、次の成功で追いつく。同時に 2 つ動くことは無い。

### 保管の形式

キーは `v2/<端末名>/<ツール>/<セッション ID>/<sha256>.jsonl.gz`。中身は gzip した NDJSON で、`envelope` 行、セッション行、イベント行の順。後の 2 つは `export` と同じ。ハッシュは展開した中身のもの。

```json
{
  "record": "envelope",
  "v": 2,
  "agent_logs": "0.1.0",
  "device": {
    "name": "my-mac",
    "hostname": "Mac",
    "os": "macos",
    "os_version": "27.0",
    "cpu": "arm64",
    "wsl": false
  }
}
```

端末の情報は、送った時点のもの。ユーザー名の項目は無いが、作業フォルダのパスには入りうる。送った時刻は入らないので、保管先の更新時刻を見る。

送った記録は、状態フォルダの `push/<保管先>.json` にある。`tools.<ツール>.succeeded_at` は、最後に成功した時刻。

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

- **Session**: `id, tool, source, project, cwd, started_at, ended_at, model, title, parent_id, message_count, tool_call_count, tokens_in, tokens_out, tokens_cache_read, tokens_cache_write, cost, path, origin, origin_raw, tags`（`sessions --json` は `device` も出す）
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

codex と copilot は、[タグのファイル](#タグのファイルの書式)の `root` にある場所も、既定の場所に加えて読む。

- 同じセッションが 2 か所にあれば、既定の場所のものを使う。
- `AGENT_LOGS_<ツール>_DIR` を指定した実行では、その場所だけを読む。
- `sources` には、場所ごとに 1 行、`extra` として出る。無くなった場所は `FOUND` が `-` になるだけで、警告にはならない。

`AGENT_LOGS_HOME` はホームディレクトリ全体を、`AGENT_LOGS_APPDATA` は `%APPDATA%`（macOS は `~/Library/Application Support`、Linux は `~/.config`）を置き換える。テストはこの 2 つでフィクスチャを指す。

## 注意

- ログには会話本文・ファイル内容・環境変数などの秘密情報が平文で入りうる。`show`・`search` の出力を共有するときは中身を確認する。認証情報のファイル・表（`~/.claude/.credentials.json`、Cline の `secrets.json`、Kilo の `auth.json`・認証系の表、Codex の `auth.json`、Copilot の `config.json`・`mcp-config.json` など）は開かない。Copilot のシステムプロンプト・指示・フック入力のイベントは出力しない。
- `activity` と `stats` は、フックの出力・入力・止めた理由・コマンドラインを出さない（出すのはスクリプト名・イベント名・対象のツール・成否・時間）。保証するのはこの 2 つだけで、会話の側に写ったフックの文（止めた理由など）は `show`・`search`・`export` に出る。
- インデックスを持たず毎回走査する。`--since` はファイルの更新時刻での事前の絞り込みにも使うので、大きな環境では付けると速い。
- SQLite は、元のファイルを開かずに一時コピーを読む（読み取り専用で開いても、`-wal`・`-shm` がログの場所に残ることがあるため）。コピーは本人だけが開ける一時フォルダに置き、終わったら消す。DB を丸ごと写すので、その間は DB と同じ大きさの空きが要る。強制終了（`kill -9` など）では、`agent-logs-` で始まるフォルダが一時フォルダに残る。会話が入っているので消す。
- Codex の 7 日より古い rollout（`.jsonl.zst`）は Python 3.14 以上でだけ読む。それ未満では件数を `sources` に出して読み飛ばす。
- ログ形式は各ツールで非公開のことが多く、バージョンで変わる。読めなくなったら [AGENTS.md](AGENTS.md) の手順で直す。

## 開発

```sh
just --justfile agent-compat/logs/agent-logs/justfile test
```

構成・規約・アダプタの追加手順は [AGENTS.md](AGENTS.md)。
