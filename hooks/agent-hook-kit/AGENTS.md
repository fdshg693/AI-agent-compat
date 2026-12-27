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
| `state.py`・`folders.py`           | 「1 回だけ」の記録 `Once` と、ほかのユーザーが書けない一時フォルダ（`antigravity/relay.py` も使う）                                               |
| `payload.py`                       | Claude Code と Codex に共通の JSON の読み書き                                                                                                     |
| `claude/` など 6 つ                | ツール別の変換（`adapter.py`）と生ペイロードの型（`payloads.py`）。`antigravity/relay.py` は文脈の受け渡し、`kilo/bridge.ts` はプラグインのひな形 |
| `declared.py`                      | 戻り値の注釈を読む。ビルドとテスト補助用で、フックには入らない                                                                                    |
| `testing/`                         | フックの作者向けのテスト補助。フックには入らない                                                                                                  |
| `build/`                           | 1 ファイルにまとめるビルダー。フックには入らない（下の「ビルドの契約」）                                                                          |
| `registration.py`                  | ツールごとの登録の置き場所、フックを起動するコマンドの組み立て（`snippet`）、設定ファイルとの照合（`check-registrations`）。フックには入らない    |
| `cli.py`・`templates/`             | コマンドと、`init` が書くひな形。フックには入らない                                                                                               |

### 守ること

- **依存の向き**: フック → キット。`agent_tooling` も `skill_tools` も import しない。共通の部分からツール別のサブパッケージを import しない（使わないツールの変換がフックに入る）。
- **標準ライブラリだけを使う。** `dependencies = []` を保つ。`pyyaml` と `ruff` を使ってよいのは `build/` だけで、extra の `build` に置く。
- **フックに入る部分（`testing/`・`build/`・`cli.py`・`registration.py`・`declared.py`・`templates/` 以外）は Python 3.11 で動かす。** 下限は `build/project.py` の `OLDEST_PYTHON` で、`requires-python` とそろえる。3.12 以降の構文と標準ライブラリを使わない。上げ下げは、アンブレラの `registry/versions.yaml` の方針で決め、手元の端末に入っている版では決めない。
- **1 ファイルにまとめても壊れない書き方にする。** 全モジュールが利用者のコードと同じ名前空間に入る。
  - 公開 API（`__init__.py` から出す名前と、`agent_hook_kit.state` から直接 import する `Once`）以外のトップレベルの名前は `_ahk_` で始め、モジュールの間でも重ねない
  - 標準ライブラリは `import json` の形だけで import する。`from dataclasses import field` は利用者の `field` と衝突する
  - キットの中は `from .events import Stop` の形だけ。別名、`from . import events`、関数の中の import は使わない
- **対応可否は `Agent` の表にだけ書く。** 実行部・ビルド・README の表が同じものを使う。出せない応答は `unsupported` に理由と代わりの手段を書く。
- 上の決まりは `tests/test_source_rules.py`・`test_process.py`・`test_readme.py` が検査する。

### 共通の型に足してよいもの

複数のツールで**意味が揃う**ものだけ。名前が同じでも効き方が違えば足さない（例: `allow` は、Claude Code では確認を省き、Codex ではエラーになる）。揃わないものは、ツール固有の型にする。

- イベントは `<agent>/events.py` の `AgentEvent`、応答は `<agent>/responses.py` の `BeforeToolOnly`・`AfterToolOnly`、引数と結果の読み取りは `<agent>/tools.py`。`adapter.py` には置かない（1 つの型を import しただけで、変換がすべて成果物に入る）。
- `Compacted` に含めるのは、圧縮が**終わった後**に届くイベントだけ。直前のイベント（`PreCompact` など）は、圧縮が取りやめになることがあるので含めない。1 回の圧縮で 2 つのイベントが届くツールでは、片方だけを `Compacted` にする。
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

- 後に回す関数の位置は、ビルドが入口の `run_hook(..., late=...)` に書く。注釈を読む `declared.py` をフックに入れず、呼ばれるたびに評価もしないため。
- Kilo の JSON は `bridge.ts` と `kilo/adapter.py` の間だけの約束。片方を変えたら両方を直す。`bridge.ts` は、拒否の throw を try の中に入れない。Python を同期で呼ばない。
- 橋渡しがいつも渡すのは、セッションの `cwd`・`parent_id`・`headless` と `pid`。Kilo への問い合わせが増える項目は `kilo/session.py` の `KiloNeed` に足し、関数の `@kilo_needs` で宣言させる。ビルドが `CONFIG.needs` に書き、宣言が無ければキーごと送らない（読むと例外になる）。
- セッションの作成・更新・削除は、イベントの中身から組み立てる。削除されたセッションは取得できない。
- 応答の無いイベントは 1 本の列で順に処理し、Kilo を待たせない。発言も、文脈を返す関数が無ければ同じ列に入れる（許可待ちの通知を、発言による消去が追い越さないように）。文脈を返す関数があると、列を待たずに動く。

### ツールを足す手順

1. `<agent>/` に `adapter.py`・`payloads.py`・`__init__.py` を書く
2. `build/kit_hooks.py` の `KIT_AGENTS` に足す。ペイロードに `hook_event_name` が無ければ `_GUARD_EVENT` にも足す（起動の判定が使う）
3. `build/hook_specs.py` の `AGENTS`・`REGISTRATION_KEYS`、`registration.py` の `REGISTRATION`・`command`・`document`・`_entries`（`document` の逆）に足す。登録の JSON が 1 つでなければ `_settings_files` にも足す。起動できないときの終了コードをツールが拒否とみなすなら、`START_FAILURE_EXIT` に、止めない終了コードを足す。配置と登録は `skill-tools` が行うので、そちらの対応が先に要る
4. `testing/samples.py` にペイロードの見本と、出力の読み方を書く
5. `tests/test_shared_hook.py`・`test_readme.py`・`test_kit_hooks.py` の一覧に足し、README の表と「ツールごとの違い」を書く

### ビルドの契約

`build/` の役割: `project.py`（設定 `agent-hook-kit.toml`）、`hook_specs.py`（`hook.yaml`）、`kit_hooks.py`（フックの検査・登録の導出・入口）、`inliner.py`（1 ファイル化）、`sourcemap.py`、`builder.py`（組み立て・整形・書き出しと照合）。

- **フックの一覧は `hook.yaml` の `agents` だけ。** `module`（必須）の `hook` を、ビルドがツールごとの入口につなぐ。ツールごとの入口を自分で書く方法は無い（0.2.0 で廃止。ビルドだけを使う書き方に戻れるため）。Kilo の `.ts` は、`build/kilo_bridge.py` が `kilo/bridge.ts` から作る。カタログの `registrations` は空のままで、イベントと対象のツールは `.ts` に書く。
- **`catalog.json` と `sourcemap.json` の形は `skill-tools` との契約。** 変えるなら `schemaVersion` を上げる。版を上げると、入れ済みの古い `skill-tools` では読めなくなる。
- `catalog.json` の `onError` は `Hook` の `on_error`。入れる側は、これで登録コマンドの形を決める。`pass` なら、ファイルが無くて起動できないときにツールを止めない終わり方にする（`registration.py` の `START_FAILURE_EXIT`。Claude Code・Codex・Cursor は 1、Copilot は 0、Antigravity は何もしない）。`deny` なら変えない。`snippet` と `skill-tools` は互いに import できないので、同じ期待値を `tests/test_registration.py` と `skill-tools` の `tests/test_hook_registrars.py` に書いてある。片方だけ変えない。
- **成果物の先頭**は、shebang、（あれば）PEP 723 のブロック、docstring、生成物の印、`__future__` の順。その次に、Claude Code 用だけに入る Copilot CLI の判定（`COPILOT_CLI=1` で `CLAUDECODE` が無ければ、何もせずに終わる）と Cursor の判定（`CURSOR_VERSION` があり `CLAUDECODE` が無ければ終わる）と `grok` の判定（`GROK_HOOK_EVENT` があれば終わる。Claude Code の Bash から起動した `grok` は `CLAUDECODE` を引き継ぐので、これだけは `CLAUDECODE` を見ない）、どのツールにも入る起動の判定（古い Python と、読み込み中の例外を `on_error` に従って終わらせる。古い Python が構文エラーにするファイルでは、判定も動かない）が入る。
- **1 つの名前空間に平らにするので、次はエラーにする。** 黙って壊れる書き方を見つけたら、直すよりも先にここへ足す。
  - 別のモジュールと重なるトップレベルの名前と、束縛の違う import（`import datetime` と `from datetime import datetime`）
  - モジュールそのものの import（`import pkg.mod`・`from pkg import mod`）、`*`、関数やブロックの中のパッケージの import
  - 宣言していない標準以外の import。`hook.yaml` の `dependencies`（`uv-script`）か `project_imports`（`uv-project`）で宣言する。PEP 723 のブロックは、ビルドが `dependencies` と `min_python` から作る。作者が書いた PEP 723 のブロック
  - 未定義の名前と、`min_python` より新しい構文（`ruff check` で見る）
  - キットの `__init__.py` からの import は、その名前を定義したモジュールだけをたどる。作者のパッケージは書いたとおりにたどる
  - `from .a import f as g` は、`g = f` に展開する。入口以外の `if __name__ == "__main__":` は落とす
- **止めたつもりで止まらないフックは作らない。** ツールが出せない応答、効かない `on_error="deny"`、一度も呼ばれないフックはエラー。一度も呼ばれない関数は警告。
- **結果を端末や置き場所で変えない。** 整形は固定した版の `ruff` を `--isolated` で動かす。印や並び順に絶対パスを使わない。
- **生成先のフォルダにある、ビルドが書かなかったファイルは消える**（`README.md` は残す）。前回の `catalog.json` が無いフォルダでは、消さずに止まる。

フックのモジュールは、登録を調べるためにビルド中に import される。

### テスト

`just test`（`just test -n 4` で並列）。型検査もテストに入る。型を変えたら、`tests/typing/right.py`（通る例）と `wrong.py`（`# E:` の行だけが型エラーになる例）も直す。

`test_kilo_bridge.py` は、ビルドしたプラグインを node で読み込み、本物の Python のフックにつなぐ（node が無ければ飛ばす）。TS の型検査はテストに無い。`bridge.ts` を変えたら、`@kilocode/plugin` を入れた一時フォルダで `tsc --noEmit --strict` を流す。

このパッケージは uv workspace のメンバーではない（[uv-workspace](../../../maintenance/docs/uv-workspace.md#メンバーにしないパッケージ)）。`uv run pytest` を直接使うとここに `uv.lock` と `.venv` ができるので、`justfile` のレシピを使う。
