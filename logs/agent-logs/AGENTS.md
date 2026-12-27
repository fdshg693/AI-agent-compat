## `agent-logs/` — AI コーディングツールのローカルログの検索・集計・保管

Python パッケージ `agent-logs`（本体は依存なし、Python 3.11+）、コマンド `agent-logs`。使い方は [README.md](README.md)。

### どこに何があるか

| パス                              | 中身                                                                                                                                                                                     |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `agent_logs/model.py`             | 正規化スキーマ（`Session`・`Event`・`Activity`・`SourceInfo`・`Filters`）                                                                                                                |
| `agent_logs/adapters/base.py`     | アダプタの契約（`detect()`・`iter_sessions(filters)`・`iter_events(session)`・`iter_activities(session)`）                                                                               |
| `agent_logs/adapters/<tool>.py`   | ツールごとの読み取り。docstring に正本の知識スキルと、トークンの数え方などの判断を書く                                                                                                   |
| `agent_logs/adapters/<tool>/`     | 保存形式が複数あるツールのパッケージ（例: `cline/`）。アダプタと docstring は `__init__.py`、読み取りは形式ごとのモジュール                                                              |
| `agent_logs/adapters/__init__.py` | アダプタの登録簿                                                                                                                                                                         |
| `agent_logs/paths.py`             | ルートの解決（`AGENT_LOGS_HOME` ほか）、パス正規化、Junction を辿らない走査                                                                                                              |
| `agent_logs/readers.py`           | JSONL のストリーム読み、JSON、SQLite の一時コピー                                                                                                                                        |
| `agent_logs/timeutil.py`          | 時刻の正規化（ISO・epoch・protobuf・Cursor の `<timestamp>` タグ）                                                                                                                       |
| `agent_logs/query.py`・`stats.py` | フィルタ・検索・集計（アダプタを横断）                                                                                                                                                   |
| `agent_logs/tags.py`              | タグのファイル（場所・読み書き・検証）。セッションへの付与と継承は `query.py` の `with_inherited`                                                                                        |
| `agent_logs/activity.py`          | スキル・サブエージェント・フックの利用（`Activity`）の横断と、写しの除去。フックのコマンドからスクリプト名だけを取り出す `script_name`、`SKILL.md` の読み取りを見分ける `skills_read_by` |
| `agent_logs/archive.py`           | `pull` した写しを読むアダプタ。通信しない。どの版を使うかは `query.py` の `_newest`                                                                                                      |
| `agent_logs/bundle.py`            | 保管の形式（キー・`envelope`・ハッシュ・読み書き）。通信しない                                                                                                                           |
| `agent_logs/remote/`              | 保管先との送受信。設定 `config.py`、端末の情報 `device.py`、状態とロック `state.py`、`init.py`、`push.py`、`pull.py`                                                                     |
| `agent_logs/remote/stores/`       | 保管先の契約（`Store`）と種類の表（`__init__.py`）、種類ごとの実装（`directory.py`・`azure_blob.py`）                                                                                    |
| `agent_logs/cli.py`               | サブコマンドと出力                                                                                                                                                                       |
| `tests/fixtures/<tool>/`          | 架空のログ。`home/` が `~`、`appdata/` が `%APPDATA%` に当たる。SQLite は `<name>.db.sql` で置く                                                                                         |

### 守ること

- **ログは読み取り専用。** ログのある場所に何も書かない。SQLite は必ず `readers.open_sqlite` で開く。一時コピーを読むので、元の DB を開かない（`mode=ro` でも、ほかに開いているプロセスが無い WAL の DB には `-wal`・`-shm` が残る）。セッションごとに開く大きい DB は `shared=True` にして、1 回の実行（`readers.snapshots`）で 1 つのコピーを使い回す。セッションごとに別の DB には付けない（コピーが溜まる）。
- **外部と通信してよいのは `agent_logs/remote/` だけ。** 使うのは `push`・`pull`・`init` だけで、`cli.py` のそのコマンドの関数の中で読み込む。ほかのコマンドが読み込まないことを `tests/test_remote_config.py` で守る。サブコマンドを足したら、そこの一覧にも足す。
- **保管先の作り方を知らない。** `infra/` のコード・`.env`・Terraform の出力を読まず、接続情報は `agent-logs` の設定ファイルだけから取る。開いているリポジトリの設定は読まない。
- **例外の文を出さない。** SQLite などの例外は、会話の本文を写すことがある。警告は `ReadWarning.safe` で出し、`note:` や `error:` にも、ログを読んで出た例外の文を入れない。直し方の案内は `self.warn` の `hint=` に渡す。`self.warn` の文そのものは `push` の承認の記録（`signature`）の元なので、変えると承認が無効になる。毎回変わる値（一時コピーのパスなど）も入れない。
- **秘密を出さない。** 接続情報を、表示・例外・状態ファイルに入れない（`StoreError` の文と `Store.target()` も）。
- **`push` は、読めなかったことを成功として記録しない。** 決まりは `remote/push.py` の docstring。アダプタは次を守る。
  - セッションのある場所を `places()` で返す。無かった場所が現れると、`push` は最初から読み直す。開けなければ警告になる。
  - `self.warn` に、ファイル（`file=`）かセッション（`session=`）を渡す。多くのセッションが共有する DB・索引は `kind="index"`。`kind` は承認の記録に残るので、名前を変えない。
- **保管の形式（`bundle.py`）を変えるときは `bundle.VERSION` を上げ、古い版も読めるままにする。** 端末から消えたセッションは、古い版でしか残っていない。`Session.to_dict`・`Event.to_dict` の項目も形式の一部で、項目を 1 つ足すだけで全セッションが上げ直しになる（端末名 `Session.device` を出さないのはこのため）。毎回変わる値（上げた時刻など）を入れない。中身が同じでも上げ直しになる。
- **写しで答えられないことは、断る。** 写しには `Event.ok`・`Activity`・`raw` が無い。それを使う集計に `--from archive`・`all` が付いたら、0 件と出さずに終了コード 2 で止める（`cli.py` の `_needs_logs`）。
- **`pull` は、手元の写しを減らさない側に倒す。** 消すのは、保管先に同じセッションの別の版があり、それを手元に置けたときだけ。決まりは `remote/pull.py` の docstring。キーは `bundle.parse_any_key` で検査してからパスにする。
- **`export` も同じ。** ネットワークを使わず、ログのある場所へ書き込まない。正規化結果は標準出力の NDJSON だけで、アップロードしない。
- **認証情報を開かない。** 各アダプタの docstring に読まないファイル・表・フィールドを書き、テストで確かめる。
- **手元に書くのは、`agent-logs` 自身の状態と設定だけ。** `tag` は状態フォルダの `tags.jsonl` に追記だけをする。`init` は設定ファイルと `push/<保管先>.json`、`push` は `push/` の下だけに書く（一時ファイルは終わったら消す）。`pull` は写しのフォルダ（`paths.archive_dir`）と、ロックの `pull/` だけに書く。ほかに書くのは、`readers.py` が作る一時コピーだけ（SIGTERM・SIGHUP で止まっても `clean_exit` で消す）。
- **タグの書式は公開している。** `agent-logs` を import しないプログラム（agentflow）も書く。変えるときは `tags.VERSION` を上げ、README と書く側も直す（無視されても困らない任意の項目を足すだけなら、版は上げない）。壊れた行は `note:` で知らせ、警告にしない（追記専用で残り続けるので、`export` の終了コードが 2 のままになる）。
- **起動元（`origin`）は、確かめた値だけを対応させる。** `set_origin` に、ログの値と、意味を確かめた値の対応表を渡す。確かめていない値は別の値に寄せず、ログのまま出す。値が無ければ `null`。場所から決まるツールは `derive_origin` を使う。値の意味の正本は知識スキル。
- **ツール名からアダプタを引かない。** セッションの続きを読むときは `Session.adapter`（`query.py` が入れる）を使う。同じツールのアダプタは、場所ごとに複数ありうる。
- **タグの行の `root` にある場所も読む（codex と copilot だけ）。** `adapters.with_extra_roots` が場所ごとにアダプタを足す。対応するアダプタは `reads_extra_roots` を立て、`extra_root` があるときは付随するファイル（DB・索引）もその下だけから読む。環境変数の場所と組み合わせない。無くなった場所は警告にせず、`sources` に「無い」と出すだけにする（`export` の終了コードを 2 にしないため）。
- **サブエージェントは、`parent_id` の有無ではなく `Session.is_subagent` で見分ける。** codex の `parent_id` には fork 元も入る。`source` で分からないツールは `Session.child` を立てる。親が一覧に出ない・後に出ることがあるツールは `parent_session` を書く（タグと起動元の継承に使う）。
- **`iter_activities` は、1 回の利用を 1 件の `Activity` に組み立てて返す。** 複数の記録に分かれた利用を、集計する側に組み立て直させない。`Event` と `export` の出力は変えない。
  - 読める種類を `activity_kinds` で宣言する。宣言しない種類は「対応していない」と表示され、0 件とは区別される。形を確かめていない種類は宣言しない。
  - 一部しか記録に残らない種類は、宣言したうえで `activity_gaps` に足りない範囲を書く（`activity` が標準エラーに出す）。Cursor と Antigravity のフックは、止めた・文脈を足した実行だけが残るので、件数は実行回数ではない。Cursor の IDE のセッションでは、フックは対応していない。
  - fork で写された記録と元の記録で、`key` を同じ値にする。
  - 推定で数えたものは `evidence="inferred"` にする。`SKILL.md` を読んだことからの推定は、同じセッションの同じスキルを 1 回とし、名前とコマンドの判定は `activity.py` の `skill_from_path`・`skills_read_by` を使う。
- **ツールの成否は `Event.ok` に入れる。** `stats` だけが使い、`to_dict` では出さない（`export` の行を変えない）。分からないものと、人・権限ルール・フックが拒否した呼び出しは `None`。失敗とは数えない。
  - 結果の記録（`tool_result`）に付ける。呼び出しと結果が 1 つの記録に入るツールは `tool_call` に付ける。両方には付けない。
  - 成否を知るのに別のファイルを読む必要があるツール（Cursor）は、`iter_events` ではなく `iter_tool_events` で付ける。`export` と `search` に、余計な読み取りと警告を増やさないため。
- **候補のスキルは `iter_skill_candidates` で返す。** 名前と時刻の組を返し、`lists_skill_candidates` を立てる。候補の一覧が記録に残るツールだけが対象で、入れてあるファイルは調べない。
- 集計の対応も宣言する。MCP のツール名が `mcp__<server>__<tool>` の形なら `mcp_tool_names`、`Activity.tokens_total` がサブエージェントの実行全体の値なら `subagent_totals` を立てる（Claude Code の値は全体ではないので立てない）。
- **サブエージェントの費用は、子ごとに 1 回だけ足す。** 子セッションの合計を使い、孫は孫の行に入れる。時間は記録された値（再開した分は足す）、無ければ子セッションの長さ。
- **フックの本文を `Activity` に入れない。** 標準出力・標準エラー・入力・止めた理由・コマンドラインは持たず、`name` には `script_name` の結果だけを入れる（取り出せなければ `None`）。偽の秘密の値を入れたフィクスチャで、出力に出ないことを確かめる。
- **フィクスチャに実ログを入れない。** 値はすべて架空（ユーザー名は `alice` など）。このサブモジュールは公開リポジトリ。実データで分かったことは構造だけを知識スキルに書く。
- SQLite のバイナリをコミットしない。`<name>.db.sql` を置けば `tests/conftest.py` がテスト時に `<name>.db` を作る。
- **仕様の正本は知識スキル。** アダプタの docstring・このファイルに形式の説明を重複させない。形式が変わったら先に知識スキルを直す。
- 1 アダプタ・1 ファイルの失敗で全体を止めない（`self.warn` して続ける）。取れない値は `None`（0 にしない）。
- パッケージの中で Junction・symlink を辿らない（`paths.walk_files`・`list_dir`）。
- 本体に実行時の依存を足さない（`dependencies = []`）。agent-tooling にも依存しない。保管先の SDK は extra にし、その保管先を使うときだけ読み込む。
- テストは実ログを読まない。`fixture_home("<tool>")` が `AGENT_LOGS_HOME`・`AGENT_LOGS_APPDATA` をフィクスチャに向け、ツール固有の環境変数を消す。

### アダプタを足す・直す手順

1. 知識スキル（`skills/plugins/ai-tools-knowledge/skills/<tool>-logs/`、Claude Code は `cc-knowledge/skills/claude-logs-investigate/`）に所在・形式・秘密情報・トークンの数え方と、スキル・サブエージェント・フックがどう記録されるか（されないか）を書く（`skills` サブモジュールでコミット）。
2. `agent_logs/adapters/<tool>.py`（保存形式が複数あるなら `adapters/<tool>/` のパッケージ）を書き、`adapters/__init__.py` に登録する。`places()` も書く。確かめた種類の利用を `iter_activities` で返し、`activity_kinds` に宣言する。成否が分かるなら `Event.ok` に入れる。起動元（`origin`）を決める。
3. `tests/fixtures/<tool>/` に架空のフィクスチャを作る（秘密情報が出ないことを確かめるための偽の値も入れる）。利用の記録は `tests/fixtures/<tool>-activity/` に分け、`activities` フィクスチャで読む。
4. `tests/test_<tool>.py` を書き、`just --justfile agent-compat/logs/agent-logs/justfile test`。
5. 実機で `agent-logs sources --tool <tool>`・`sessions`・`stats`・`activity` を流し、件数・警告・所要時間を確かめる（本文を記録・共有しない）。
6. README の「対象の場所と上書き」を更新する。

### 保管先の種類を足す手順

1. `agent_logs/remote/stores/<種類>.py` に `Store` を満たすクラスを書き、`stores/__init__.py` の `_TYPES` に足す。契約（一覧を途中で切らない、途中までのオブジェクトを残さない、など）はそこの docstring。
2. 要る値を `settings` に宣言する。秘密の値は `secret=True` にする。`init` が隠して聞き、設定では `env:<変数名>` でも書けるようになる。
3. SDK は `pyproject.toml` の extra と `dev` に足し、使う関数の中で読み込む。無ければ、入れ方を 1 行で示す `ValueError` にする。
4. SDK の例外の文を出さない（URL に署名が入る）。`StoreError` には、キー・例外の型・状態コードだけを入れる。
5. テストは、本物の SDK を手元の模擬サーバーにつなぐ（`tests/test_azure_store.py`）。偽の秘密をエラーの応答にも入れ、どの操作の失敗でも出ないことを確かめる。
6. `config.example.toml` と README の「保管先の種類」に足す。

### コマンド

アンブレラのルートから実行する。

```sh
just --justfile agent-compat/logs/agent-logs/justfile test
just --justfile agent-compat/logs/agent-logs/justfile run sources
uv run agent-logs sessions --since 1d
```

このフォルダは `agent-compat` サブモジュールの中。`agent-compat` でコミットしてから、アンブレラで `git add agent-compat` する。
