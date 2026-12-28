---
name: agent-logs-cli
description: AI コーディングツール（Claude Code・Cursor・Cline・Kilo Code・Antigravity・Codex・GitHub Copilot）がこの PC に残すローカルログを、ツールをまたいで一覧・検索・集計する `agent-logs` CLI の使い方を説明する。「前にどのツールで何をしたか探したい」「過去のセッションで特定のコマンドやファイル名が出た箇所を横断検索したい」「ツール別・モデル別・日別のセッション数やトークンを集計したい」「どのスキル・サブエージェント・フックがどれだけ使われ、失敗し、時間やトークンを使っているか分析したい」「使われていないスキルを探したい」「よく失敗するツールや MCP サーバーを知りたい」「端末・VS Code・`claude -p` のどこから起動したセッションか知りたい」「セッションにタグを付けて絞り込み・集計したい」「どのツールのログがどこにあるか確かめたい」「この端末の会話ログを保管先へ送りたい（push）」「ほかの端末のセッションを取ってきて読みたい・検索したい（pull）」ときに使う。個々のツールのログ形式そのものを知りたいときは各ツールの `*-logs` 知識スキル（Claude Code は claude-logs-investigate）、いま開いているセッションの一覧・停止・送信は agent-live-cli を使う。
# 前提条件: `agent-logs` コマンドが PATH 上にあること（アンブレラのルートで `uv tool install --editable agent-compat/logs/agent-logs`）。このスキルはインストール・セットアップは一切行わない
# このスキルの設計意図は同階層の README.md 参照（人間のメンテナ向け）
meta:
  tag: []
  requires_repo_tools: agent-logs
  requires_env: none
  dependencies: none
  requires_install: uv tool install --editable agent-compat/logs/agent-logs
  requires_hooks: none
  requires_skills: claude-logs-investigate, cursor-logs, cline-logs, kilo-logs, antigravity-logs, codex-logs, copilot-logs
  status: experimental
  description: no description
  version: 1.5.0
---

# agent-logs CLI の使い方

`agent-logs` は各 AI コーディングツールのローカルログを共通の形（Session / Event と、スキル・サブエージェント・フックの利用 1 回を表す Activity）に揃えて、一覧・検索・集計する CLI。ログは書き換えない。外部へ送るのは `push` だけ。ほかに通信するのは、保管先から取る `pull` と、接続を確かめる `init` だけ。インデックスを持たず毎回走査する。

`export` は正規化した Session / Event を手元の NDJSON として標準出力へ流すだけで、外部へは送らない。

終わったものも含む全履歴を読むので、どれがいま動いているかは分からない。それは `agent-live`（`agent-live-cli` スキル）で見る。

フラグの正本は `agent-logs <subcommand> --help`。オプション表はこのスキルに転記しない。

## どのサブコマンドで何が分かるか

| 知りたいこと                                     | コマンド                                                                            |
| ------------------------------------------------ | ----------------------------------------------------------------------------------- |
| どのツールのログがどこにあり、何件あるか         | `agent-logs sources`                                                                |
| 最近のセッションの一覧（ツール・プロジェクト別） | `agent-logs sessions --since 7d [--tool ..] [--project ..]`                         |
| ある語・コマンド・ファイル名が出た箇所           | `agent-logs search "<語>" [--kind tool_call] [-e]`                                  |
| 1 セッションの流れ                               | `agent-logs show <id>`（ID・前方一致・`<tool>:<id>`）                               |
| 件数・トークン・コストの集計                     | `agent-logs stats --by tool\|project\|model\|day\|month\|source`                    |
| どこから起動したか（端末・VS Code・`-p` など）   | `agent-logs stats --by origin`、絞るなら `--origin terminal,print`                  |
| 印を付けたセッションだけを見る・集計する         | `agent-logs tag <id> key=value` で付け、`--tag key[=value]`・`stats --by tag:<key>` |
| どのスキルが何回・どう起動され、最後はいつか     | `agent-logs stats --by skill`                                                       |
| 候補に出たのに使われた記録が無いスキル           | `agent-logs stats --by skill --unused`                                              |
| サブエージェントの種類ごとの回数・トークン・時間 | `agent-logs stats --by subagent`                                                    |
| 操作を止めた・失敗した・遅いフック               | `agent-logs stats --by hook`                                                        |
| よく失敗するツール・MCP サーバー                 | `agent-logs stats --by tool-name`・`--by mcp-server`                                |
| この端末のセッションの全文を保管先へ送る         | `agent-logs push`（先に `--dry-run`。下の「保管先へ送る」）                         |
| ほかの端末のセッションも探す・集計する           | `agent-logs pull` の後に `--from all`（下の「ほかの端末のセッションを読む」）       |
| 上の集計の元になった 1 回ずつの利用              | `agent-logs activity --kind skill\|subagent\|hook [--name ..] [--status ..]`        |

進め方の目安:

1. 初めての環境や「件数がおかしい」ときは `sources` で、各ツールが見つかっているか、どの場所を読んでいるか（NOTE 列）を先に確かめる。
2. 探し物は `search` で当たりを付け、出たセッション ID を `show` で開く。`search` はマッチ前後の断片だけを出す。全文は `show --full`、元のレコードは `show --json --raw`。
3. 利用の分析は `stats --by skill` などで全体を見てから、気になる行を `activity --name <名前>` で 1 回ずつに分け、`SESSION` の ID を `show` で開く。
4. 大きな環境では `--since` を付ける（ファイルの更新時刻で先に絞るので速くなる）。
5. 後続処理に渡すなら `--json`（一覧系は NDJSON、`stats` は JSON 1 個）。

`search` はヒットが無いと終了コード 1 で終わる。エラーではない。

## 欠けている値の読み方

取れない値は `null`（表では空欄）で、0 とは区別される。ツールによって取れないものがあるので、集計の比較では次を前提にする。

- **トークン・コスト**: Cursor は取れない。Codex・Antigravity・Copilot はトークンだけでコストが無い（Copilot は金額を USD で記録しない）。Claude Code のサブエージェントのセッションにはコストが無い。`stats` の合計は「値があるセッションだけの合計」なので、ツール間の比較には使わない。
- **入力トークン**: `tokens_in` はキャッシュ読み出しを含まない（キャッシュ分は `tokens_cache_read`）。Kilo の `tokens_out` は reasoning を含む。
- **本文**: Antigravity は `brain/<id>/.system_generated/logs/transcript*.jsonl` がある会話だけ本文が読める。無い会話はメタデータだけでイベントが 0 件になる（`conversations/<id>.db` の protobuf は v1 では読まない）。Cursor の CLI チャットと IDE の composer はメタデータだけで、本文は agent-transcripts から読む。
- **Copilot**: Copilot CLI と VS Code の Copilot ハーネスのセッション（`~/.copilot/session-state/`）だけを読む。どちらかは `source`（`cli`・`vscode`）で分かる。VS Code の旧チャット（`chatSessions`）は読まないので、古い VS Code の会話は出ない。システムプロンプト・指示・フック入力は出さない。
- **Codex**: 実データで確かめたのはスキル・サブエージェントの記録だけで、トークンの数え方などは未検証。7 日より古い `.jsonl.zst` は Python 3.14 以上でだけ読み、それ未満では `sources` に件数だけ出る。

## 起動元とタグの読み方

- **起動元（`origin`）は推定。** 親プロセスの値が引き継がれることがあり、Claude Code の中から起動した `claude -p` が `vscode` と出ることがある。VS Code の統合ターミナルの CLI は `terminal` になる。
- **自動実行かどうかはタグで見る。** 起動元の `print`・`sdk` だけで判断しない。タグが無いことは、手で動かした証拠にはならない（記録を始める前の実行にも付いていない）。
- `null`（`stats` では `(unknown)`）は「分からない」。Kilo は常に `null`。見慣れない値は、ログにあった値がそのまま出ている。
- 別の場所で再開したセッションは起動元を複数持つ（`origin_raw`）。`--origin` はどれかに合えば当たり、`stats --by origin` は最初の値で 1 回だけ数える。だから両者の件数は一致しないことがある。
- サブエージェントは親のタグを引き継ぐ。`--tag` の件数には子も入る。fork したセッションには引き継がれない。
- タグに会話の本文・プロンプト・秘密情報を入れない。タグを付けるのは、ユーザーに頼まれたときだけにする。
- ほかのプログラムからタグを書くときの書式は README の「タグのファイルの書式」。

## 利用の記録の読み方

`stats --by skill|subagent|hook|tool-name|mcp-server` と `activity` の数字は、「実際に起きた回数」ではなく「ログに残った回数」。残り方がツールで違うので、行はツールごとに分かれている。ツール間で件数を比べない。

| ツール      | スキル                        | サブエージェント                                  | フック                                             | MCP サーバー |
| ----------- | ----------------------------- | ------------------------------------------------- | -------------------------------------------------- | ------------ |
| Claude Code | ○                             | ○                                                 | 一部（無言で成功した実行は `Stop` 以外残らない）   | ○            |
| Copilot     | ○                             | ○（子は別セッションにならず、トークンは合計だけ） | ○（毎回残る。スクリプト名は無く、イベント名まで）  | —            |
| Codex       | 明示の指定は記録、ほかは推定  | ○（種類の名前が無いことが多い）                   | —                                                  | ○            |
| Kilo Code   | ○                             | ○                                                 | —                                                  | —            |
| Cursor      | 手動の添付は記録、ほかは推定  | ○                                                 | 一部（CLI だけ。拒否と `sessionStart` の文脈だけ） | —            |
| Antigravity | 明示の指定は記録、ほかは推定  | ○                                                 | 一部（拒否・止めた終了・注入だけ）                 | —            |
| Cline       | ○（SDK 形式のセッションだけ） | ○（同左。種類の名前が無いことがある）             | —                                                  | —            |

- **「—」は未対応で、0 回ではない。** 実行時にも標準エラーに `note:` で出る。結果を伝えるときは、この注記も伝える。
- **`inferred`（推定）**: `SKILL.md` を読んだことなどから数えたもの。スキルを直す・調べるために読んだだけの場合も入る。確かな利用だけを見るなら、`USES` から `INFERRED` を引く。
- **`FAILED` と `KNOWN`**: `FAILED` は失敗と分かった数、`KNOWN` は成否が分かる数。失敗の割合は `KNOWN` を分母にする。`FAILED` の空欄は「分からない」で、0 ではない。人・権限ルール・フックが拒否した呼び出しは失敗に入らない。Codex の `exec` は、中で動かしたコマンドの失敗を含まない。
- **フックの件数と時間**: 「一部」のツールでは記録された実行だけの値なので、実行回数・止めた割合・平均的な遅さとして読まない。「どのフックが止めたか・失敗したか」を探すのに使う。
- **サブエージェントのトークンと時間**: 子の実行全体の値で、再開しても子ごとに 1 回だけ足す。孫は孫の行に入る。時間の記録が無い Codex・Antigravity では子セッションの長さを使うので、待ち時間を含む。
- **`--unused`**: 候補の一覧が残る Claude Code だけが対象。`disable-model-invocation` のスキルは候補に出ないので載らない。`plugin:name` と `name` は別のスキルとして数える。「記録が無い」だけなので、これだけを根拠に削除を勧めない。`--since` を広げて確かめる。
- **fork したセッション**: 元の履歴の写しを含む。`activity` と `--by skill|subagent|hook` は写しを除くが、`--by tool-name|mcp-server` とセッション単位の集計（`--by tool|project|model|day` など）は写しも数えるので、多めに出る。
- スキルごとのトークンは出せない（記録がスキル自体の費用を表さない）。

数え方・欠損の理由・ファイル形式の詳細は各ツールの知識スキル（`claude-logs-investigate`・`cursor-logs`・`cline-logs`・`kilo-logs`・`antigravity-logs`・`codex-logs`・`copilot-logs`）が正本。CLI の結果がおかしいと思ったら、まずそちらで形式を確かめる。

## 保管先へ送る（`push`・`init`）

`push` は、会話の全文を、設定ファイルで決めた保管先へ送る。

- **ユーザーに頼まれたときだけ実行する。** 先に `agent-logs push --dry-run` で件数とサイズを見せる。
- **`init` は自分で実行しない。** 端末名と保管先を対話で聞くので、ユーザーに自分の端末で実行してもらう。接続情報を会話に貼らせず、設定ファイル（`~/.config/agent-logs/config.toml`）を開かない。
- 終了コード 2 は「一部を読めなかった」。ほかのセッションは送られている。警告の文（ファイルと理由）をユーザーに伝え、直せるものは直す。
- **`--accept-warnings` を自分の判断で付けない。** 警告の中身を見せ、直らないと確かめたうえで、ユーザーが決める。
- 「同じ端末名のセッションが既にある」で止まったら、別の端末の設定を写した疑いがある。ユーザーに確かめる。

決まりの全体は `agent-compat/logs/agent-logs/README.md` の「保管先へ送る」。

## ほかの端末のセッションを読む（`pull`・`--from`）

既定では、この端末のログだけを読む。ほかの端末の分と、この端末からもう消えた分は、`pull` で手元に写してから `--from all`（写しだけなら `--from archive`）で読む。

- **`pull` は、頼まれたときか、ユーザーに確かめてから実行する。** 全端末の会話の全文が手元に写る。先に `agent-logs pull --dry-run` で件数とサイズを見せる。絞るなら `--device`・`--tool`・`--since`（保管先へ送られた時刻）。
- 写しは、最後に `pull` した時点のもの。「見つからない」と答える前に、その端末が `push` しているか、最近 `pull` したかを確かめる。
- `sessions`・`show`・`search`・`stats` に使える。`--device <端末名>` で絞り、`stats --by device` で端末ごとに集計する。
- 端末が空欄（`null`、`stats` では `(unknown)`）なのは、端末名を記録していなかった古い形式。どの端末のものかは分からない。この端末のものと決めつけない。
- `activity` と `stats --by skill|subagent|hook|tool-name|mcp-server` は、`--from archive`・`all` を断る。写しに記録が無いため。全端末の利用の集計はできないと伝え、手元の分だけを出す。
- 索引が無いので、全部を探すと数十秒かかる。`--tool`・`--device` で絞ると速い。

## 秘密情報

ログには会話本文・ファイル内容・環境変数などが平文で入りうる。

- `show`・`search` の出力をそのまま外部（Issue・チャット・外部 API）へ貼らない。ユーザーに見せる前に、必要な部分だけに絞る。
- 件数や傾向だけが要るなら、会話の本文を出さない `sessions`・`stats`・`activity` で済ませる（`sessions` の題名には、最初の発言が入ることがある）。
- フックの出力・入力・止めた理由を出さないのは `activity` と `stats` だけ。会話に写ったものは `show`・`search`・`export` に出る。
- 認証情報のファイル（`~/.claude/.credentials.json`、Codex・Kilo の `auth.json`、Copilot の `config.json`・`mcp-config.json` など）は CLI も開かない。自分で開いて補わない。

## 前提条件

- `agent-logs` が PATH 上にあること。無ければこのスキルでは対処せず、`agent-compat/logs/agent-logs/README.md` のインストール手順を案内する（アンブレラ内なら `uv run agent-logs ...` でも動く）。
- ログの場所を変えているときは `AGENT_LOGS_<TOOL>_DIR` などの環境変数で上書きできる（一覧は README の「対象の場所と上書き」）。
- 専用の home（`CODEX_HOME`・`COPILOT_HOME`）で動かした codex と copilot のセッションは、タグのファイルに `root` が書かれていれば一緒に出る（`sources` の `extra` 行）。出ないときは、その home を `AGENT_LOGS_<TOOL>_DIR` に指定して読む。
- 読めなくなったツールがあれば、形式変更の疑いがある。直し方は `agent-compat/logs/agent-logs/AGENTS.md`。
