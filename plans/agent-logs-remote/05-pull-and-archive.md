---
type: Plan Step
---

# Step 5: pull と、取ったものを読むコマンド

> [04-azure-store.md](04-azure-store.md) の続き。

## やること

- `agent-logs pull` で、保管先のオブジェクトを手元に写す。
- `sessions`・`show`・`search`・`stats` に `--from local|archive|all`（既定 `local`）と `--device` を足す。`stats --by device` を足す。

## 読むべきファイル・実行推奨Grep

- 優先: `infra/agent-log-archive/scripts/ingest.py` の `parse_key`・`load_records`・`_rank` — 旧形式の読み方、壊れたものの見分け、新しさの決め方
- 優先: `infra/agent-log-archive/scripts/search.py` と README の「検索」 — 今できること（日本語、2 文字の検索）
- `agent_logs/adapters/base.py`・`query.py` — アダプタの契約

## 触るファイル

### 新規

- `agent_logs/remote/pull.py`、`agent_logs/archive.py`（写しを読むアダプタ。通信しない）
- `tests/test_pull.py`・`tests/test_archive.py`

### 変更

- `agent_logs/cli.py`・`query.py`・`stats.py`・`model.py`（`device`）、`README.md`・`AGENTS.md`、`_plugin/agent-compat-tools/skills/agent-logs-cli/SKILL.md`

## 決定事項・注意点／落とし穴

- 保管先には、同じセッションの版が 2 つ以上あることがある（Step 3 の「実行中に判明した変更」）。写しも消さずに残し、読むときに 1 つを選ぶ。
- `archive.py` は `bundle.py` で形式を読み、`remote/` は読み込まない。
- 写しの場所は `$XDG_DATA_HOME/agent-logs/archive/<保管先>/`（既定 `~/.local/share/`）。キーと同じ並びにし、一時ファイルに落としてハッシュを確かめてから置き換える。会話の全文なので、フォルダは本人だけが読める権限にする。
- `--device`・`--tool`・`--since` で絞れる。`--since` は保管先の更新時刻で見る。`--dry-run` で件数とサイズを先に見られる。
- キーの各部分を検査してからパスにする。`..` や区切り文字を含むキーで、写しの外に書かない。
- 新しいものを置いてから、同じ端末・ツール・セッションの古い写しを消す。保管先から消えただけのものは残す。
- 旧形式（`{ツール}/{セッション ID}/{sha256}`、`envelope` 無し）も読む。端末は `null` と表示し、今の端末だとみなさない。端末から消えたセッションは、旧形式にしか残っていない。
- 同じツールの同じ ID が複数あれば、終了時刻の新しいものを 1 つだけ出す。同じ時刻なら、手元のログ、`v2`、旧形式の順に優先する。
- 写しには成否（`Event.ok`）と利用の記録（`Activity`）が無い。`activity` と `stats --by skill|subagent|hook|tool-name|mcp-server` は手元のログだけを読む。`--from archive`・`--from all` を断り、理由を出す。0 件と表示しない。
- 索引は作らず走査する。全端末の写しで `search` の時間を測り、60 秒を超えるなら、索引を足すか、期間の指定を勧めるだけにするかをユーザーに聞く。結論が出るまで、`infra` の検索は消さない（親プランの「infra」の条件）。

## 実行中に判明した変更

- **索引は足さない。** 写し 7,377 セッション（10,167 オブジェクト、556 MB）の `search` は 15〜19 秒、`--from all` は約 45 秒で、60 秒を超えなかった（2026-12-28、この Mac）。超えなかったので、ユーザーには聞いていない。親プランの「infra」は、この条件を満たした。
- 初回の `pull` は全件で 3 分、2 回目（差分なし）は約 17 秒。壊れたオブジェクトは無かった。写しのセッション数は、保管先の一覧と一致した。
- 端末名は `Session.to_dict` に入れない。入れると、全セッションのハッシュが変わって上げ直しになる。`sessions --json` と `search --json` でだけ足す。
- 手元のログの端末名は、設定ファイルの `device` だけを読んで付ける（`archive.this_device`）。
- `--device` は、重複の除去より先に効かせる。後だと、ほかの端末で続けたセッションが、どの端末で絞っても出ないことがある。
- 終了時刻も形式も同じ版が複数あれば、展開後のサイズが大きいものを選ぶ。
- 写しの展開後のハッシュだけでなく、`envelope` とセッション行がキーと合うかも確かめる。
- `push` と共用する処理を `remote/common.py` に分けた。

## ルール更新ポイント

- `logs/agent-logs/AGENTS.md`: 保管の形式を変えるときは版を上げ、古い版を読めるままにすること。

## 作業単位

- [x] `pull`（新旧の形式、検査、`--dry-run`）
- [x] `--from`・`--device` と重複の除去
- [x] 検索時間の計測と、索引の要否の確認
- [x] README と使い方スキル

## 進め方

- **実行主体**: メインエージェント。実データの計測では、件数・サイズ・時間だけを記録する。
