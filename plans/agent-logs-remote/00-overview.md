---
type: Plan
status: implementing-in-progress
steps: # 上から実行順
  01-origin-and-tags: done
  02-extra-roots: done
  03-push: done
  04-azure-store: done
  05-pull-and-archive: done
  99-wrap-up: todo
---

# agent-logs のアップロードとダウンロード 実装プラン - 概要

全体の順序（知識スキル・agentflow・infra・registry との関係）は、アンブレラの親プラン `plans/agent-logs-remote-rollout.md` にある。

## 要件

- `agent-logs push` で、この端末のセッションの全文を保管先へ上げられる。`agent-logs pull` で、ほかの端末の分も含めて手元に取り、`sessions`・`show`・`search`・`stats` で読める。
- 上げるものに端末の情報（端末名・ホスト名・OS と版・CPU・WSL か）を付ける。
- セッションごとに、どこから起動したか（VS Code 拡張・端末・デスクトップ・`-p`・SDK）が分かる。
- セッションに任意のタグを付けられる。agentflow 経由かどうかと、どのワークフローの何回目かは、このタグで分かる。
- `agent-logs` は保管先の作り方を知らない。`infra/` のコード・`.env`・Terraform の出力を読まず、接続情報は自分の設定ファイルだけから取る。保管先の種類は差し替えられる。

対象外:

- 全文検索の索引（今の `infra/agent-log-archive` の SQLite）。Step 5 で走査の時間を測ってから、要るかをユーザーと決める。
- 本文の秘密の伏せ字。保管先を、ローカルログと同じ秘密として扱う（今と同じ）。
- 既にある旧形式のオブジェクトの書き換えと削除。読むだけにする。
- VS Code の統合ターミナルで動かした CLI の見分け。ログには `cli` としか残らない。
- ログに残っていない過去の実行へのタグの後付け。agentflow の専用 home にある Cline の記録（独自の形式）を読むこと。
- 利用イベント（OpenTelemetry。`infra/ai-logs`）。

## 実装ステップ

1. [01-origin-and-tags.md](01-origin-and-tags.md) — 起動元とタグ。送信が無くても、手元の集計で役に立つ
2. [02-extra-roots.md](02-extra-roots.md) — 専用 home で動いたセッションを読む
3. [03-push.md](03-push.md) — 保管の形式、設定、フォルダへの `push`
4. [04-azure-store.md](04-azure-store.md) — Azure Blob への `push` と、定期実行
5. [05-pull-and-archive.md](05-pull-and-archive.md) — `pull` と、取ったものを読むコマンド
6. [99-wrap-up.md](99-wrap-up.md) — 報告事項と完了記録

どのステップの後で止めても使える。例外は 1 つで、Step 4 で定期実行を切り替えてから Step 5 が終わるまで、`infra` の `just search` に新しいセッションが入らない（今の取り込みは `v2/` を無視する）。その間は、手元のログを `agent-logs search` で探す。Step 4 が終わるまで、今の `infra/agent-log-archive` の定期実行を止めない。

## 主要な決定事項

| 決定                                                                                                                                    | 理由                                                                                                                                                           |
| --------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 新しい CLI を作らず、`agent-logs` に `push`・`pull`・`init`・`tag` を足す                                                               | 読み取り・絞り込み・表示を共有できる。取ったものを同じコマンドで読める                                                                                         |
| 通信するコードは `agent_logs/remote/` だけに置き、`push`・`pull`・`init` 以外から読み込まない。テストで守る                             | 「読むだけのコマンドは外部へ送らない」という今の保証を残す                                                                                                     |
| 保管先は、置く・取る・一覧・消すだけの小さな契約（`Store`）にする。最初に作るのはフォルダ（`dir`）と Azure Blob（`azure-blob`）         | `infra` に縛られない。`dir` はテストに使え、契約が Azure の都合に寄るのも防ぐ                                                                                  |
| Azure の SDK は追加の依存（`agent-logs[azure]`）にし、使うときだけ読み込む                                                              | 本体の依存なしを保つ                                                                                                                                           |
| 端末の情報は、オブジェクトの先頭に足す 1 行（`record: "envelope"`）に入れる。Blob のメタデータは使わない                                | メタデータは保管先ごとに制限が違い、手元に写すと失われる                                                                                                       |
| キーは `v2/{端末名}/{ツール}/{セッション ID}/{sha256}.jsonl.gz`                                                                         | 今の形式は端末を区別せず、同じ ID を 2 台で上げると互いの分を消す。端末ごとの取得も前方一致でできる                                                            |
| 起動元（`origin`）はログから推定し、タグとは別の項目にする                                                                              | 起動元は間違うことがある。agentflow が起動した codex の記録 3 件は、すべて `codex_vscode` だった（2026-12-28、この Mac）。書いた側が分かっているタグと混ぜない |
| タグは、`agent-logs` の状態フォルダにある追記専用のファイルに置く。書式を README で公開し、書く側は `agent-logs` を import しなくてよい | agentflow が `agent-logs` に依存せずに書ける。ツールのログには何も書かない                                                                                     |

## 変更/新規ファイル一覧

すべて `logs/agent-logs/` の下（`_plugin/` を除く）。

### 新規

- `agent_logs/tags.py`、`agent_logs/archive.py`、`agent_logs/bundle.py`（保管の形式。通信しない）
- `agent_logs/remote/{__init__,common,config,device,init,push,pull,state}.py`、`agent_logs/remote/stores/{__init__,directory,azure_blob}.py`
- `config.example.toml`
- `tests/test_{origin,tags,extra_roots,remote_config,push,azure_store,pull,archive}.py` とフィクスチャ

### 変更

- `agent_logs/{model,cli,query,stats,activity}.py`、`agent_logs/adapters/`（`base`・`__init__` と各ツール）
- `pyproject.toml`、`README.md`、`AGENTS.md`、アンブレラの `uv.lock`（コミットのフックが更新する）
- `agent-compat/AGENTS.md`・`agent-compat/README.md`・`logs/README.md`（「読み取り専用」の説明）
- `_plugin/agent-compat-tools/skills/agent-logs-cli/SKILL.md`

## ルール更新ポイント

- `logs/agent-logs/AGENTS.md` の「守ること」（Step 3）: 「外部送信なし」を「通信するのは `remote/` だけで、使うのは `push`・`pull`・`init` だけ」に、「実行時の依存を足さない」を「本体には足さない。保管先の SDK は extra」に改める。`export` の「アップロードしない」は残す。
- 同（Step 2）: ツール名からアダプタを引かないこと、`root` の場所の読み方。
- 同（Step 1）: 起動元の決め方と、確かめていない値を推測で埋めないこと。
- `agent-compat/AGENTS.md`（Step 3）: `logs/agent-logs/` の責務に、保管先への送受信を足す。保管先を作るのは `infra/` の担当と書く。

## 進め方

- **実行主体**: メインエージェントが `steps` の順に進める。Step 4 の実際の Azure への送信と、定期実行の切り替えの前に、ユーザーの確認を取る。
