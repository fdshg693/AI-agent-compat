# Step 1 試作とライブラリ調査の詳細

試作のコードはスクラッチで行い、残していない。環境: macOS arm64、Python 3.14.7（Homebrew）と 3.9.6（`/usr/bin/python3`）、uv 0.13.15、ruff 0.16.2。

## 既存ライブラリ（2026-12-26 時点）

| 名前                                                                       | 言語・依存             | 対応ツール                                                                    | 状況                                   | 足りない点                                                                         |
| -------------------------------------------------------------------------- | ---------------------- | ----------------------------------------------------------------------------- | -------------------------------------- | ---------------------------------------------------------------------------------- |
| [typed-agent-hooks](https://github.com/nimashoghi/typed-agent-hooks) 0.4.0 | Python 3.10+、pydantic | Codex・Claude・Antigravity                                                    | MIT、2026-11-24 更新、スター 0         | Cursor・Copilot・Kilo が無い。実行時に依存が要る。1 ファイル化と登録の生成をしない |
| [agenthooks](https://github.com/speakeasy-api/agenthooks) v0.7.7           | Go 1.25+               | Claude・Cursor・Codex・Gemini・OpenCode・Kimi・OpenClaw・Antigravity・Copilot | MIT、2026-12-16 更新、スター 9         | Python ではなく、コンパイルした実行ファイルを配る形。Kilo が無い                   |
| [agent-hooks](https://github.com/jason810496/agent-hooks) 0.2.0            | Python 3.10+、依存なし | Claude・Codex                                                                 | Apache-2.0、2026-07-16 更新、スター 12 | 2 ツールだけ。1 ファイル化が無い                                                   |
| [cchooks](https://github.com/GowayLee/cchooks) 0.1.5                       | Python 3.8+、依存なし  | Claude                                                                        | MIT、2026-04-08 更新、スター 131       | 1 ツールだけ                                                                       |
| [weykon/agent-hooks](https://github.com/weykon/agent-hooks)                | Rust                   | Claude・Cursor・Codex ほか                                                    | MIT、2026-03-22 が最後                 | 登録の道具で、本体の型は無い                                                       |

取り入れた考え方: 「判断しない」と「許可」を分ける、できない応答は近いものに変えずエラーにする（agenthooks の `Strict`、typed-agent-hooks の `SharedOutputError`）、処理中の標準出力を標準エラーへ逃がす（typed-agent-hooks）。Kilo は OpenCode の派生なので、agenthooks の OpenCode 用の橋渡しは Step 4 の参考になる。

## 書き方の比較

採用した形（イベントごとのデコレータ。戻り値の注釈が「返しうる応答」の宣言を兼ねる）:

```python
hook = Hook("protect_generated", on_error="deny")

@hook.before_tool(tools=("write",))
def protect(event: BeforeTool) -> Deny | None:
    for p in event.paths:
        if p.certain and is_generated(p.path):
            return Deny(f"{p.path} is generated")
    return None
```

- pyright と mypy の両方で、応答の種類の誤り・属性名の誤り・注釈に無い応答を返す誤りがエラーになった。
- 1 関数の形（`def handle(event) -> Response | None`）では、イベントに合わない応答の組み合わせを pyright が見逃した。どのイベントを使うかも静的に決まらず、登録を導けない。
- ビルド時に `typing.get_type_hints` で注釈を読み、応答の可否の検査と登録の導出ができた。導いた登録は、`nested_agents_md` の今の `hook.yaml` とイベントが 4 ツールとも一致した。matcher は対象ツールの粒度だけ違う（今の Cursor は `Grep|Delete` も含む等）ので、移行では `hook.yaml` の上書きを残す。

## 1 ファイル化の比較

|                                    | (a) 平らにする（今の方式） | (b) モジュールを文字列で埋め込み、独自の finder で import |
| ---------------------------------- | -------------------------- | --------------------------------------------------------- |
| 名前の衝突                         | ビルドでエラー             | 起きない                                                  |
| 別名・モジュール参照               | 今は**黙って壊れる**（下） | そのまま動く                                              |
| 生成物の読みやすさ・整形・静的検査 | 普通の Python              | 本体が文字列の中                                          |
| `sourcemap.json` の行対応          | 保てる                     | 保てる（ソースに `'''` があると埋め込みに工夫が要る）     |
| 起動時間の中央値（3.14 / 3.9）     | 30.1 / 37.0 ms             | 31.0 / 37.2 ms                                            |

同じ計測で、空のスクリプトは 20.5 / 23.6 ms、今の `nested_agents_md`（Claude 版）は 40.9 / 42.3 ms。試作は中身が小さいので、キットが今より速いという意味ではない。差が小さいことだけを根拠にする（各 60 回）。

(a) を採る。`agent-tooling` の残りのフックのために (a) は必ず残るので、方式を 2 つ持たない。

今のインライナーで、ビルドが通って実行時に `NameError` になる書き方が 3 つ見つかった。フックは例外を素通しにするので、壊れても気づけない。「失敗したら止める」フックなら、全部の操作を拒否する。

| 書き方                   | 直し方（試作で確認済み）                         |
| ------------------------ | ------------------------------------------------ |
| `from .a import f as g`  | 埋め込む位置に `g = f` を出す                    |
| `from pkg import module` | ビルドエラーにする（名前を import する形を案内） |
| `import pkg.module`      | ビルドエラーにする                               |

追加の検査を今の `agent-tooling` の全ソースに当てると、該当は `sessions_cli.py` の 1 件だけで、これは CLI でありフックには入らない。既存の生成物は変わらない。

## Python の下限

- 今の生成物は、すべて 3.9.6 で構文エラーにならない。`nested_agents_md` の 5 ツール分は 3.9.6 で実行もできた（`pyyaml` を使う 2 本は、依存が無いので読み込めない）。
- `ast.parse(feature_version=(3, 9))` は、同じ引用符を入れ子にした f 文字列を見逃した。`ruff check --target-version py39` は検出した。
- 先頭（`__future__` の直後）で版を調べて終わる形は、本体が 3.9 の構文で書かれていれば、`tomllib` のような新しい標準ライブラリの import より先に効いた。

## キットの参照

キットを `agent-hook-kit`、利用側を `agent-tooling` に見立てた 2 パッケージで、依存は `[dependency-groups] dev` に置いて試した。

| 方法                                           | アンブレラ                                                  | `agent-compat` だけの clone   |
| ---------------------------------------------- | ----------------------------------------------------------- | ----------------------------- |
| 両方をメンバーにして `workspace = true`        | ○                                                           | × `is not a workspace member` |
| 両方をメンバーにして `path`                    | × `Workspace members must be declared as workspace sources` | ○                             |
| キットを `exclude` に入れて `path`（editable） | ○                                                           | ○                             |
