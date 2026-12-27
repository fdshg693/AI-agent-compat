---
type: Plan
status: implementing-in-progress
steps: # 上から実行順
  01-research-discovery: done
  02-research-control-claude: done
  03-research-control-others: done
  04-design: done
  05-core-and-claude: done
  06-codex-copilot-kilo: done
  07-registry-and-old-cli: done
  08-stop: done
  09-send: done
  10-skill-and-docs: done
  11-dogfood: done
  99-wrap-up: paused
---

# 実行中セッションの一覧と操作（agent-live）実装プラン - 概要

## 要件

**この端末でいま開いている AI コーディングツールのセッションだけを一覧し、必要なら止める・追加の指示を送る CLI `agent-live` を作る。** `agent-logs` は終わったセッションも含む全履歴を読むので、「いま何が動いているか」を知るには情報が多すぎる。

- **一覧**: ツール、状態、リポジトリ、名前、開始時刻、最後の動き、できる操作を出す。表・JSON・自動更新（`--watch`）の 3 通り。
- **絞り込み**: 端末全体（既定）、リポジトリ、パスの部分一致、ツール、状態。サブエージェントは既定で出さず、指定したときだけ出す。条件は組み合わせられる。
- **停止**: 選んだ 1 セッションを止める。会話は残し、あとで再開できる。
- **送信**: 選んだセッションに文章を届ける。動いたまま届けられるツールではそうし、できなければ「止めて、同じセッションを文章付きで再開する」。
- どこまでできるかはツールと起動のしかたで違う。できないものは、できないと理由付きで表示する。

対象外: ほかの端末やクラウドのセッション、Web 画面・常駐アプリ、過去ログの検索（`agent-logs`）、端末をまたぐ作業依頼（`agent-mailbox`）、許可の要求への代理の応答。

### 完了条件

1. `agent-live` が、この Mac で開いている Claude Code・Codex・Copilot・Kilo のセッションを出し（待機中は `--all` で）、閉じたものを出さない。Kilo は動作中のセッションだけを出す（待機中は、閉じたものと見分けられないため）
2. 端末全体・リポジトリ・ツール・状態・サブエージェントの有無で絞れる
3. Claude Code と、Step 4 の[対応表](04-design.md#対応表)で「できる」とした組み合わせで、停止と送信が実機で動く
4. 停止・送信が、選んでいないセッションに影響しない（テストで検査する）
5. 今の `agent-sessions` コマンドの機能を引き継ぎ、一覧の CLI が 1 つだけになっている

## 現状（2026-12-27 にこの Mac で確認）

**今ある `agent-sessions` では足りない。** `hooks/agent-tooling` に、フック `agent_sessions` が書いた台帳を読む一覧 CLI がある。フックを入れた場所のセッションしか載らず（Claude Code は実際の 25 件に対して 2 件）、状態（動作中か待機中か）が無く、操作もできない。macOS では、Kilo 以外の PID も記録できていない。

| ツール              | 一覧の手がかり                                                                                                                                                                                                 | 停止・送信の手がかり                                                                                                                                                                                                                                                                                                                                                         | プロセスとセッション                                                           |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| Claude Code         | `claude agents --json`（公式）が VS Code 拡張のセッションも含む 25 件を返した。`status` は `busy`・`waiting`・`idle`。元は `~/.claude/sessions/<pid>.json`。コマンドは死んだ記録を消すので、ファイルを正にする | `claude stop` は background のセッション用。ほかは `SIGTERM`。受信ソケットへの投稿で動いたまま送れる（形式は文書に無い）。止めた後は `claude --bg --resume <id>` で同じセッションを続けられる（Step 2）                                                                                                                                                                      | 1 対 1                                                                         |
| Codex               | `state_5.sqlite` の `threads` 表（サブエージェントの区別あり）と、rollout の `task_started`・`task_complete`。開いているスレッドは `thread-writer-locks/` をロックしている。プロセスは app-server が 3 つ      | `codex queue --thread --message [--resume]`、app-server の `turn/interrupt`・`turn/steer`・`thread/loaded/list`。常駐サーバーには `codex app-server proxy` でつながる。常駐サーバーが動いていると、端末のスレッドの多くもその中で動く（Step 8）。VS Code 拡張は自分の app-server を標準入出力で使う。`queue` は端末と VS Code に届く。拡張のスレッドは止められない（Step 3） | **1 対多**                                                                     |
| Copilot             | `session-state/<id>/inuse.<pid>.lock`（CLI と VS Code で実測。強制終了では残る）                                                                                                                               | CLI は `SIGTERM` で止め、`copilot --resume=<id> -p` で続ける。動いたまま送る手段は無い（Step 3）                                                                                                                                                                                                                                                                             | CLI も `/fork` で **1 対多**になる。VS Code の `copilot-runtime` も **1 対多** |
| Kilo                | 応答中だけ `~/.local/state/kilo/session-turn/<ID>.<PID>` がある（Step 6）。待機中は閉じたものと区別できない。`kilo serve` が 3 つ                                                                              | `kilo run --session <id>`、サーバーの API。3 つとも、認証なしでは 401。`kilo` は PATH に無く、VS Code 拡張の中にだけある。パスワードを知っているサーバーなら中断も送信もできる（Step 3）                                                                                                                                                                                     | **1 対多**                                                                     |
| Cursor・Antigravity | フック `agent_sessions` の台帳だけ                                                                                                                                                                             | 未確認（この Mac に CLI が無い）                                                                                                                                                                                                                                                                                                                                             | 未確認                                                                         |
| Cline               | セッションの JSON に `status`・`pid` がある（知識スキル）。フックは無い                                                                                                                                        | 未確認（この Mac に拡張も CLI も無い）                                                                                                                                                                                                                                                                                                                                       | 未確認                                                                         |

## 実装ステップ

調査は、一覧・Claude Code の操作・ほかのツールの操作の 3 つに分ける。一覧は読むだけで済むが、操作は使い捨てのセッションでの実験が要るため。

1. [01-research-discovery.md](01-research-discovery.md) — 開いているセッションと状態の見分け方を、ツールごとに決める
2. [02-research-control-claude.md](02-research-control-claude.md) — Claude Code の停止と送信を実験する
3. [03-research-control-others.md](03-research-control-others.md) — Codex・Copilot・Kilo の停止と送信を実験する
4. [04-design.md](04-design.md) — 対応する範囲とコマンドの形を決め、ユーザーに確認する
5. [05-core-and-claude.md](05-core-and-claude.md) — パッケージを作り、Claude Code の一覧・絞り込み・`--watch` を動かす
6. [06-codex-copilot-kilo.md](06-codex-copilot-kilo.md) — 3 ツールの一覧を足す
7. [07-registry-and-old-cli.md](07-registry-and-old-cli.md) — フックの台帳を読み、`agent-sessions` コマンドを引き継いで消す
8. [08-stop.md](08-stop.md) — 停止
9. [09-send.md](09-send.md) — 送信
10. [10-skill-and-docs.md](10-skill-and-docs.md) — 使い方スキル・文書・知識スキル
11. [11-dogfood.md](11-dogfood.md) — ふだんの作業で使い、直す
12. [99-wrap-up.md](99-wrap-up.md) — 報告事項と完了記録

Step 5 の後は一覧だけの道具として、Step 8 の後は停止までの道具として使える。

## 主要な決定事項

| 決定                                                                                                                   | 理由                                                                                                                                                                        |
| ---------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `agent-logs` のサブコマンドにせず、`sessions/agent-live/` に別のパッケージを作る                                       | `agent-logs` は「読み取り専用・プロセスに触らない」を約束している。止める・送る機能を同居させると、その約束が崩れる                                                         |
| 情報源は、ツール自身の台帳や API を先に使い、フックの台帳は、それが無いツールの補いにする                              | フックは入れた場所でしか動かず、異常終了したセッションが残る。ツール自身の台帳は、フック無しで状態まで分かる                                                                |
| 今の `agent-sessions` コマンドは `agent-live` に引き継いで消す。フック `agent_sessions` は残す                         | 似た一覧が 2 つあると、どちらが正しいか分からない。フックは Cursor・Antigravity の唯一の情報源なので要る。名前は、旧コマンドや `agent-logs sessions` と紛れないように変える |
| 既定の一覧は動作中と入力待ちのセッションだけを行で出し、待機中は件数だけを添える（`--all` で全部）                     | VS Code はタブを閉じるまでプロセスを残すので、確認時は 25 件中 23 件が待機中だった。全部並べると「いま動いているもの」が埋もれる                                            |
| **プロセスを止めるのは、1 プロセス 1 セッションと確かめられたときだけ。** 1 対多のツールでは、公式の中断手段だけを使う | Codex・Kilo・Copilot では、プロセスを止めると無関係なセッションまで止まる                                                                                                   |
| ツールの安全装置を迂回しない                                                                                           | ほかのプロセスの環境変数や鍵ファイル（`~/.claude/sessions/*.key` など）から認証情報を取り出さない。送信元の権限を偽らない。届かない場合は「届かない」と返す                 |
| 送信は、動いているセッションに二重につながない                                                                         | 同じセッションを 2 つのプロセスで開くと、会話の記録が分岐したり壊れたりする恐れがある。止めたことを確かめてから再開する                                                     |
| 待機中のセッションも「動いている」とみなす                                                                             | プロセスが生きているため。`claude --bg --resume` は、実行中のセッションに使うと写しを作り、元のセッションには届かない（`claude --help`）                                    |
| 実行時の依存なし、Python 3.11 以上。macOS で実装・確認し、Windows・Linux は OS ごとの処理を 1 か所に分けて書く         | `agent-logs` と同じ条件にそろえる。手元で確かめられるのは macOS だけなので、ほかは「未確認」と明記する                                                                      |

## ユーザーへの確認事項と回答

2026-12-27 に確認し、すべて前提どおりと回答を得た。

- 今の `agent-sessions` コマンドは、機能を `agent-live` に移して消す（Step 7）
- 既定の一覧は動作中と入力待ちだけを行で出し、待機中は件数だけにする。`--all` で全部出す
- 「端末内」は、この端末で開いているセッション全部を指す。ほかの端末・クラウドのセッションと Web 画面は対象外

Step 1 の結果を受けて、同じ日に次の回答を得た。

- 完了条件 1 は、Kilo だけ「動作中のみ」に緩める

Step 4 で、同じ日に次の回答を得た。対応表・コマンド・終了コードの正本は [04-design.md「調査結果」](04-design.md#調査結果)。

- Claude Code の受信ソケット（形式は文書に無い）を、動いたままの送信に使う
- VS Code のタブの Claude Code には `--restart` を許さず、止めてタブから送るよう案内する
- Codex の常駐サーバーと Kilo は、停止も送信も作らない。一覧にだけ出す
- 残りは既定の案どおり

Step 8 の後、同じ日に次の回答を得た。

- 常駐サーバーが動いていると Codex の端末の多くが操作できないと分かったが、常駐サーバーは対象外のままにする

## 変更/新規ファイル一覧

### 新規

- `agent-compat/sessions/README.md`
- `agent-compat/sessions/agent-live/`（`agent_live/`・`tests/`・`pyproject.toml`・`justfile`・`README.md`・`AGENTS.md`・`CLAUDE.md`）
- `agent-compat/_plugin/agent-compat-tools/skills/agent-live-cli/`（`SKILL.md`・`README.md`）

### 変更

- `agent-compat/`: `README.md`・`AGENTS.md`、`_plugin/agent-compat-tools/`（`README.md`・`.claude-plugin/plugin.json`）、`logs/README.md`、`hooks/README.md`
- `agent-compat/hooks/agent-tooling/`: `pyproject.toml`・`README.md`・`AGENTS.md`・`agent_tooling/core/sessions.py`・`agent_tooling/hooks/`（`AGENTS.md`・`scenarios/agent_sessions/`・生成物）・`tests/{test_sessions_registry,test_agent_session_adapters}.py`
- アンブレラ: `pyproject.toml`（workspace）・`registry/repo-tools.yaml`・`registry/device-setup.yaml`・`registry/ai-tools.yaml`・`uv.lock`・`maintenance/docs/repo-layout.md`・`maintenance/docs/tool-companion-skills.md`
- `skills/plugins/`（`skills` サブモジュール）: 調べて分かった形式を、各ツールの `*-logs`・`claude-logs-investigate` と、`codex-cli-use`・`claude-cli-use` に書く

### 削除

- `agent-compat/hooks/agent-tooling/agent_tooling/sessions_cli.py`・`tests/test_sessions_cli.py`

## ルール更新ポイント

- `agent-compat/AGENTS.md`「このフォルダの責務」と `README.md`: `sessions/` を足す（Step 5）
- `agent-compat/sessions/agent-live/AGENTS.md`: 停止・送信の安全の約束、情報源の足し方（Step 5 で作り、Step 8・9 で足す）
- `maintenance/docs/repo-layout.md`: 置き場所の表に `sessions/` を足す（Step 5）
- 各ツールの知識スキル: 実行中セッションの台帳と状態の見分け方（Step 10）

## 進め方

- **実行主体**: メインのエージェントが順に進める。Step 1・3 のツール別の調査は、読み取りだけならサブエージェントに分けてよい。
- **実験の約束**（全ステップ共通）: 起動・停止・送信を試すのは、このプランのために作った使い捨てのセッションにだけ行う。スクラッチのフォルダで、安いモデルと短い指示を使う。ユーザーのセッションには触れない。VS Code の画面が要る実験は、ユーザーに使い捨てのタブを開いてもらう。
- `agent-compat/` はサブモジュールなので、2 段階でコミットする。`skills` の変更は `skills` サブモジュールでコミットする。
- 1 つのプランで進めるのは、アンブレラと `skills` の変更が登録と文書だけで、単独では意味を持たないため。作業単位はリポジトリごとに分け、アンブレラの分はポインタの更新と同じコミットに入れる。
- `agent-hook-kit` プランとの着手条件は Step 7 だけに関わる。プラン全体を待たせないよう、`depends_on` にせず Step 7 の本文に書く。
- push とグローバルへの導入は、その都度ユーザーの了承を得る。
