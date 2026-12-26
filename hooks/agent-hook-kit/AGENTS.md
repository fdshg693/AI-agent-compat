## `agent-hook-kit/` — フック開発キット

フックを書くための道具（型・ツール差の吸収・テスト補助）。フックの中身は持たない。使い方と、ツールごとの違いは [README.md](README.md)。

### どこに何があるか

| パス（`agent_hook_kit/`）   | 中身                                                                            |
| --------------------------- | ------------------------------------------------------------------------------- |
| `events.py`・`responses.py` | 共通のイベントと応答の型                                                        |
| `hook.py`                   | `Hook` とデコレータ。イベントごとの型変数で、合わない応答を型エラーにする       |
| `agent.py`                  | `Agent`。ツール 1 つ分の対応表と変換の関数を持つデータ                          |
| `runtime.py`・`log.py`      | 実行部（読み取り・分岐・出力・失敗時の扱い）とデバッグログ                      |
| `payload.py`・`shell.py`    | Claude Code と Codex に共通の JSON の読み書き、シェルのコマンドからのパスの推定 |
| `claude/`・`codex/`         | ツール別の変換（`adapter.py`）と生ペイロードの型（`payloads.py`）               |
| `testing/`                  | フックの作者向けのテスト補助。フックには入らない                                |

### 守ること

- **依存の向き**: フック → キット。`agent_tooling` も `skill_tools` も import しない。共通の部分からツール別のサブパッケージを import しない（使わないツールの変換がフックに入る）。
- **標準ライブラリだけを使う。** `dependencies = []` を保つ。
- **フックに入る部分（`testing/` 以外）は Python 3.9 で動かす。** 登録は `python3` で起動し、macOS では 3.9.6 になりうる。`match`、`dataclass(slots=)`、実行時に評価される `X | Y` を使わない。`requires-python` が 3.11 以上なのは、開発とビルドのため。
- **1 ファイルにまとめても壊れない書き方にする。** 全モジュールが利用者のコードと同じ名前空間に入る。
  - 公開 API（`__init__.py` から出す名前）以外のトップレベルの名前は `_ahk_` で始め、モジュールの間でも重ねない
  - 標準ライブラリは `import json` の形だけで import する。`from dataclasses import field` は利用者の `field` と衝突する
  - キットの中は `from .events import Stop` の形だけ。別名、`from . import events`、関数の中の import は使わない
- **対応可否は `Agent` の表にだけ書く。** 実行部・ビルド・README の表が同じものを使う。出せない応答は `unsupported` に理由と代わりの手段を書く。
- 上の決まりは `tests/test_source_rules.py`・`test_process.py`・`test_readme.py` が検査する。

### 共通の型に足してよいもの

複数のツールで**意味が揃う**ものだけ。名前が同じでも効き方が違えば足さない（例: `allow` は、Claude Code では確認を省き、Codex ではエラーになる）。揃わないものは、生ペイロードの型か `hook.native` で扱う。分からない値は「不明」を表す値にし、「いいえ」に丸めない。

### 変換の書き方

- 終了コードは使わず、JSON で返す。出すキーは、そのイベントで許されたものだけにする。Codex は、知らないキーが 1 つあると拒否ごと捨てる。
- 判断に要る項目（ツール名・引数・パス・プロンプト）が無ければ `problems` に入れる。そのほかの欠落と型違いは `None` にして進める。例外にするのは、イベント名が読めないときだけ。
- 契約が変わっていないかは、`skills/plugins/` の知識スキル（`writing-hooks`・`codex-hooks`）と公式文書で確かめる。

### テスト

`just test`。型検査もテストに入る。型を変えたら、`tests/typing/right.py`（通る例）と `wrong.py`（`# E:` の行だけが型エラーになる例）も直す。

このパッケージは uv workspace のメンバーではない（[uv-workspace](../../../maintenance/docs/uv-workspace.md#メンバーにしないパッケージ)）。`uv run pytest` を直接使うとここに `uv.lock` と `.venv` ができるので、`justfile` のレシピを使う。
