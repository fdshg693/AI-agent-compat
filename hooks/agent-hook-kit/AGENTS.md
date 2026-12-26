## `agent-hook-kit/` — フック開発キット

フックを書くための道具（型・ツール差の吸収・ビルド・CLI・テスト補助）。フックの中身は持たない。使い方と、ツールごとの違いは [README.md](README.md)。

### どこに何があるか

| パス（`agent_hook_kit/`）          | 中身                                                                                                                                              |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `events.py`・`responses.py`        | 共通のイベントと応答の型                                                                                                                          |
| `hook.py`                          | `Hook` とデコレータ。イベントごとの型変数で、合わない応答を型エラーにする                                                                         |
| `agent.py`                         | `Agent`。ツール 1 つ分の対応表と変換の関数を持つデータ                                                                                            |
| `runtime.py`・`log.py`             | 実行部（読み取り・分岐・出力・失敗時の扱い）とデバッグログ                                                                                        |
| `tools.py`・`patch.py`・`shell.py` | ツールの引数の読み取り（ツール名とキーの表）、パッチとシェルのコマンドからのパスの取り出し                                                        |
| `payload.py`                       | Claude Code と Codex に共通の JSON の読み書き                                                                                                     |
| `claude/` など 6 つ                | ツール別の変換（`adapter.py`）と生ペイロードの型（`payloads.py`）。`antigravity/relay.py` は文脈の受け渡し、`kilo/bridge.ts` はプラグインのひな形 |
| `declared.py`                      | 戻り値の注釈を読む。ビルドとテスト補助用で、フックには入らない                                                                                    |
| `testing/`                         | フックの作者向けのテスト補助。フックには入らない                                                                                                  |
| `build/`                           | 1 ファイルにまとめるビルダー。フックには入らない（下の「ビルドの契約」）                                                                          |
| `cli.py`・`templates/`             | コマンドと、`init` が書くひな形。フックには入らない                                                                                               |

### 守ること

- **依存の向き**: フック → キット。`agent_tooling` も `skill_tools` も import しない。共通の部分からツール別のサブパッケージを import しない（使わないツールの変換がフックに入る）。
- **標準ライブラリだけを使う。** `dependencies = []` を保つ。`pyyaml` と `ruff` を使ってよいのは `build/` だけで、extra の `build` に置く。
- **フックに入る部分（`testing/`・`build/`・`cli.py`・`declared.py`・`templates/` 以外）は Python 3.9 で動かす。** 登録は `python3` で起動し、macOS では 3.9.6 になりうる。`match`、`dataclass(slots=)`、実行時に評価される `X | Y` を使わない。`requires-python` が 3.11 以上なのは、開発とビルドのため。
- **1 ファイルにまとめても壊れない書き方にする。** 全モジュールが利用者のコードと同じ名前空間に入る。
  - 公開 API（`__init__.py` から出す名前）以外のトップレベルの名前は `_ahk_` で始め、モジュールの間でも重ねない
  - 標準ライブラリは `import json` の形だけで import する。`from dataclasses import field` は利用者の `field` と衝突する
  - キットの中は `from .events import Stop` の形だけ。別名、`from . import events`、関数の中の import は使わない
- **対応可否は `Agent` の表にだけ書く。** 実行部・ビルド・README の表が同じものを使う。出せない応答は `unsupported` に理由と代わりの手段を書く。
- 上の決まりは `tests/test_source_rules.py`・`test_process.py`・`test_readme.py` が検査する。

### 共通の型に足してよいもの

複数のツールで**意味が揃う**ものだけ。名前が同じでも効き方が違えば足さない（例: `allow` は、Claude Code では確認を省き、Codex ではエラーになる）。揃わないものは、ツール固有の型にする。

- イベントは `<agent>/events.py` の `AgentEvent`、応答は `<agent>/responses.py` の `BeforeToolOnly`・`AfterToolOnly`、引数と結果の読み取りは `<agent>/tools.py`。`adapter.py` には置かない（1 つの型を import しただけで、変換がすべて成果物に入る）。
- 2 つ目のツールでも同じ意味だと確かめられたら、共通の型へ上げる。
- `tests/typing/real_hooks.py` は、`agent-tooling` のフックの骨格。型を変えたら、ここが通ることを確かめる。

分からない値は「不明」を表す値にし、「いいえ」に丸めない。

### 変換の書き方

- 終了コードは使わず、JSON で返す（`Hook.command` のコマンドだけは、フックの実行部を通らず、標準出力と終了コードをそのまま使う。起動の判定も、コマンドなら 1 で終わる）。出すキーは、そのイベントで許されたものだけにする。Codex は、知らないキーが 1 つあると拒否ごと捨てる。
- 判断に要る項目（ツール名・引数・パス・プロンプト）が無ければ `problems` に入れる。そのほかの欠落と型違いは `None` にして進める。例外にするのは、イベント名が読めないときだけ。
- 契約が変わっていないかは、`skills/plugins/` の知識スキル（`writing-hooks`・`codex-hooks` など）と公式文書で確かめる。

### ツールの癖の置き場所

癖は `Agent` のデータとして書き、実行部とビルドにツール名の分岐を足さない。

| 癖                                                   | 書く場所                                                                     |
| ---------------------------------------------------- | ---------------------------------------------------------------------------- |
| 実行の前に文脈を足せず、後のイベントで足す           | `late_events`（Cursor・Copilot・Kilo）。どの関数を後に回すかは `declared.py` |
| 文脈を貯めて、別のイベントで渡す                     | `relay`・`relay_events`（Antigravity）                                       |
| 「判断しない」でも JSON が要る                       | `silence`（Antigravity）                                                     |
| `native` の応答を受け取れない                        | `native_output=False`（Kilo）                                                |
| ツール名、引数のキー、省ける引数、パッチを渡すツール | `adapter.py` の `_ahk_ToolTable`                                             |

- 後に回す関数の位置は、ビルドが入口の `run_hook(..., late=...)` に書く。Python 3.9 は `Deny | None` の注釈を評価できないので、実行時には決められない。
- Kilo の JSON は `bridge.ts` と `kilo/adapter.py` の間だけの約束。片方を変えたら両方を直す。`bridge.ts` は、拒否の throw を try の中に入れない。Python を同期で呼ばない。
- 橋渡しがいつも渡すのは、セッションの `cwd`・`parent_id`・`headless` と `pid`。Kilo への問い合わせが増える項目は `kilo/session.py` の `KiloNeed` に足し、関数の `@kilo_needs` で宣言させる。ビルドが `CONFIG.needs` に書き、宣言が無ければキーごと送らない（読むと例外になる）。
- セッションの作成・更新・削除は、イベントの中身から組み立てる。削除されたセッションは取得できない。
- 応答の無いイベントは 1 本の列で順に処理し、Kilo を待たせない。発言も、文脈を返す関数が無ければ同じ列に入れる（許可待ちの通知を、発言による消去が追い越さないように）。文脈を返す関数があると、列を待たずに動く。

### ツールを足す手順

1. `<agent>/` に `adapter.py`・`payloads.py`・`__init__.py` を書く
2. `build/kit_hooks.py` の `KIT_AGENTS` に足す。ペイロードに `hook_event_name` が無ければ `_GUARD_EVENT` にも足す（起動の判定が使う）
3. `build/hook_specs.py` の `AGENTS`・`REGISTRATION_KEYS`、`cli.py` の `REGISTRATION`・`_command`・`_document` に足す。配置と登録は `skill-tools` が行うので、そちらの対応が先に要る
4. `testing/samples.py` にペイロードの見本と、出力の読み方を書く
5. `tests/test_shared_hook.py`・`test_readme.py`・`test_kit_hooks.py` の一覧に足し、README の表と「ツールごとの違い」を書く

### ビルドの契約

`build/` の役割: `project.py`（設定 `agent-hook-kit.toml`）、`hook_specs.py`（`hook.yaml`）、`kit_hooks.py`（共通の型で書いたフックの検査・登録の導出・入口）、`inliner.py`（1 ファイル化）、`sourcemap.py`、`builder.py`（組み立て・整形・書き出しと照合）。

- **フックの一覧は `hook.yaml` の `agents` だけ。** `module` があれば、その `hook` をツールごとの入口につなぐ。無ければ `<adapters>/<agent>/<id>.py` を入口にする（Kilo は隣の `.ts` も要る）。`module` のフックの `.ts` は、`build/kilo_bridge.py` が `kilo/bridge.ts` から作る。カタログの `registrations` は空のままで、イベントと対象のツールは `.ts` に書く。
- **`catalog.json` と `sourcemap.json` の形は `skill-tools` との契約。** 変えるなら `schemaVersion` を上げる。版を上げると、入れ済みの古い `skill-tools` では読めなくなる。
- **成果物の先頭**は、shebang、（あれば）PEP 723 のブロック、docstring、生成物の印、`__future__` の順。Claude Code 用には Copilot CLI の判定が入る（`COPILOT_CLI=1` で `CLAUDECODE` が無ければ、何もせずに終わる）。`module` のフックには、その次に Cursor の判定（Claude Code 用だけ。`CURSOR_VERSION` があり `CLAUDECODE` が無ければ終わる）と、起動の判定（古い Python と、読み込み中の例外を `on_error` に従って終わらせる）が入る。
- **1 つの名前空間に平らにするので、次はエラーにする。** 黙って壊れる書き方を見つけたら、直すよりも先にここへ足す。
  - 別のモジュールと重なるトップレベルの名前と、束縛の違う import（`import datetime` と `from datetime import datetime`）
  - モジュールそのものの import（`import pkg.mod`・`from pkg import mod`）、`*`、関数やブロックの中のパッケージの import
  - 宣言していない標準以外の import。`hook.yaml` の `dependencies`（`uv-script`）か `project_imports`（`uv-project`）で宣言する。`module` のフックの PEP 723 のブロックは、ビルドが `dependencies` と `min_python` から作る（`module` が無い入口は、自分で書く）。入口以外の PEP 723
  - 未定義の名前と、`min_python` より新しい構文（`ruff check` で見る）
  - キットの `__init__.py` からの import は、その名前を定義したモジュールだけをたどる。作者のパッケージは書いたとおりにたどる
  - `from .a import f as g` は、`g = f` に展開する。入口以外の `if __name__ == "__main__":` は落とす
- **止めたつもりで止まらないフックは作らない。** ツールが出せない応答、効かない `on_error="deny"`、一度も呼ばれないフックはエラー。一度も呼ばれない関数は警告。
- **結果を端末や置き場所で変えない。** 整形は固定した版の `ruff` を `--isolated` で動かす。印や並び順に絶対パスを使わない。
- **生成先のフォルダにある、ビルドが書かなかったファイルは消える**（`README.md` は残す）。前回の `catalog.json` が無いフォルダでは、消さずに止まる。

`module` のフックは、登録を調べるためにビルド中に import される。

### テスト

`just test`（`just test -n 4` で並列）。型検査もテストに入る。型を変えたら、`tests/typing/right.py`（通る例）と `wrong.py`（`# E:` の行だけが型エラーになる例）も直す。

`test_kilo_bridge.py` は、ビルドしたプラグインを node で読み込み、本物の Python のフックにつなぐ（node が無ければ飛ばす）。TS の型検査はテストに無い。`bridge.ts` を変えたら、`@kilocode/plugin` を入れた一時フォルダで `tsc --noEmit --strict` を流す。

このパッケージは uv workspace のメンバーではない（[uv-workspace](../../../maintenance/docs/uv-workspace.md#メンバーにしないパッケージ)）。`uv run pytest` を直接使うとここに `uv.lock` と `.venv` ができるので、`justfile` のレシピを使う。
