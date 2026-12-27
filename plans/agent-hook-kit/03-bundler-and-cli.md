---
type: Plan Step
---

# Step 3: ビルダーの移設と CLI

> [02-core-claude-codex.md](02-core-claude-codex.md) の続き。

## やること

`agent-tooling` のビルダーをキットへ移し、どのリポジトリのフックでも 1 ファイルにまとめてカタログを出せるようにする。`agent-tooling` は移した先を使う。あわせて、別のリポジトリで始めるための CLI を付ける。

## 読むべきファイル・実行推奨Grep

**移す対象と固定値を把握するため（優先度: 高）**

- 読む: `agent-compat/hooks/agent-tooling/agent_tooling/hooks/build/` の 5 ファイル — 特に `inliner.py` の import 解決と名前の衝突検査、`sourcemap.py` の `SOURCE_ROOT_PREFIX`・`BUILD_COMMAND`、`hook_specs.py` の許可キー
- 読む: `agent_tooling/hooks/AGENTS.md`「ビルド契約」と `hooks/generated/README.md`
- Grep: `agent_tooling|agent-compat/hooks` を `hooks/build/` に — 引数にすべき固定値

**受け取る側の契約を守るため（優先度: 高）**

- 読む: `tools/skill-tools/skill_tools/hooks/catalog.py`・`sourcemap.py`・`upstream.py`、`tools/skill-tools/docs/hooks.md` — `schemaVersion` と必須のキー、書き戻し先のパスの制約

**再生成の仕掛けを直すため（優先度: 中）**

- 読む: `maintenance/lefthook/submodule.yml` の `regenerate hook generated files`、`agent-compat/hooks/agent-tooling/tests/test_builder.py`

## 触るファイル

### 新規

- `agent-compat/hooks/agent-hook-kit/agent_hook_kit/build/` — 移設したビルダー（パッケージ名・ルート・出力先を設定で受ける）
- 同 `agent_hook_kit/cli.py` — `init`（ひな形）、`build`（`--check` 付き）、`run`（サンプルのペイロードで 1 回動かす）、`snippet`（登録用 JSON を表示）、`--version`
- 同 `tests/` のビルダーと CLI のテスト

### 変更

- `agent-compat/hooks/agent-tooling/agent_tooling/hooks/build/` — キットを呼ぶ入口だけを残す。`entries.py` の `ENTRIES` は廃止する
- 同 `pyproject.toml`（`[dependency-groups]` の `dev` にキットを足し、`[tool.uv.sources]` で `../agent-hook-kit` を editable で指す）・`justfile`・`tests/test_builder.py`
- `maintenance/lefthook/submodule.yml` — キットのソースの変更でも `generate` を動かす。今の対象から漏れている `agent_tooling/notify/**` も足す
- `maintenance/scripts/check/run_workspace_tests.py` — キットのテストも CI で走らせる。今は workspace のメンバーだけを回すので、`exclude` のキットは対象外
- `workflow/auto-refactor/scope.toml` — `[[generated]]` の対象にキットを足す
- `agent_tooling/hooks/generated/README.md` — ビルダーの場所とインライン化の説明
- `maintenance/docs/hook-distribution.md`・`agent_tooling/hooks/AGENTS.md`

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                                                                                                                           | 理由                                                                                                                                          |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| 移設だけのコミットを先に作り、`generated/` が 1 バイトも変わらないことを条件にする。汎用化と新機能はその後                                                                                                                                     | 差分が出たら移設の誤りだと分かる                                                                                                              |
| 生成物の先頭の印（`GENERATED_MARK`）などのパス表記も、移設の間は今の値を設定で渡す                                                                                                                                                             | 上の条件を保つため。変えるなら別のコミットにする                                                                                              |
| `catalog.json` と `sourcemap.json` の形は変えない                                                                                                                                                                                              | `skill-tools` との契約。版を上げると、入れ済みの古い `skill-tools` で読めなくなる                                                             |
| 登録は、デコレータのイベント・`tools`・戻り値の注釈から導く。`hook.yaml` に `registrations` があればそちらを使う。`agent-tooling` の今の `hook.yaml` はそのまま読める                                                                          | 1 つの共通イベントが複数の登録になる Antigravity や、応答によって登録先が変わる Cursor・Copilot（拒否は実行前、文脈は実行後）も同じ形で書ける |
| フックの一覧は `hook.yaml` の `agents` だけにする。ソースと出力は規約（`adapters/<agent>/<id>.py`、Kilo は隣の `.ts` も）から決め、キットのフックは `hook.yaml` に本体のモジュールを書く。後者の入口（本体と変換をつなぐ数行）はビルダーが作る | `ENTRIES` の 38 件はすべて規約どおりで、二重に持つ理由が無い                                                                                  |
| 1 ファイル化は、今の平らにする方式を続ける。移設の後に、別名の import は代入に展開し、モジュールそのものの import はビルドエラーにする                                                                                                         | 今はどちらも黙って壊れ、実行時に `NameError` になる。フックに入る既存のソースには該当が無いので、生成物は変わらない                           |
| キットのフックは、生成物の先頭（`__future__` の直後）で Python の版を調べる。下限（既定 3.9）より古ければ、そのツールの「判断しない」出力（`on_error="deny"` なら拒否）と標準エラーの 1 行で終わる                                             | 起動時に落ちると、拒否フックは効かず、Copilot では全操作が拒否になる                                                                          |
| 生成物の構文は `ruff check --target-version` で下限に合わせて検査し、違反はビルドエラーにする                                                                                                                                                  | 構文エラーは先頭の版の判定より前に起きる。`ast.parse` の `feature_version` には見逃しがある                                                   |
| 整形は、キットが版を固定した ruff と、キットが渡す設定だけで行う。失敗したらビルドを止める                                                                                                                                                     | 今は実行した場所の ruff と設定を使い、失敗しても黙って未整形で続ける。別のリポジトリや端末で結果が変わり、`--check` が誤って落ちる            |
| CLI は設定ファイルへの書き込みをしない。`snippet` は表示だけ                                                                                                                                                                                   | 登録ファイルへのマージと所有権の管理は `skill-tools` にある。二重に持たない。`skill-tools` を使わない人も手で貼れる                           |
| 対応しない応答の検査はビルドで行い、ツール名・イベント・代わりの手段を示して止める                                                                                                                                                             | 動かしてから気づくのでは遅い（概要の決定）                                                                                                    |

- 落とし穴: `agent-tooling` の生成物にキットのソースが混ざると、`sourcemap.json` の行の出どころが `agent-tooling` の外になる。`hooks upstream` がキットのソースへ書き戻せるかを確かめる。別のリポジトリのフックでは、出どころがインストール済みのパッケージの中になるので、書き戻しの対象外にする。キットのソースは `agent_tooling` の外にあり、今の `SOURCE_ROOT_PREFIX` とパッケージ内の相対パスの組では表せないので、パッケージごとに接頭辞を持たせる。`source` は安全な相対パスが必須なので、`sourceStart` の無い区間（ビルダーが書いた行と同じ扱い）で表す。
- 落とし穴: アンブレラの venv の editable はメインのチェックアウトを指す。worktree でビルドすると別の版のキットが混ざる（今の `PYTHONPATH` の注意と同じ問題がキットにも起きる）。
- 落とし穴: キットを変えると、配布中のフックの生成物も変わる。`generate-check` がキットの変更も検出することをテストで固定する。
- 落とし穴: `on_error="deny"` でも、拒否できるイベント（`BeforeTool`・`PromptSubmit`）の関数が無ければ効かない。Codex で `tools=("read",)` だけにすると、一度も呼ばれない。どちらもビルドで知らせる（`Agent.responses`・`Agent.tool_names` から分かる）。
- 落とし穴: ビルダーは `pyyaml` と `ruff` を使う。フックに入る部分は依存なしのまま保ち、ビルド用の依存は CLI 側に分ける。

## ルール更新ポイント

- `agent-compat/hooks/agent-hook-kit/AGENTS.md`: ビルドの契約（`agent_tooling/hooks/AGENTS.md` の「ビルド契約」から移し、元はリンクにする）
- `agent-compat/hooks/agent-tooling/AGENTS.md`: キットへの依存の扱い（`dependencies = []` の決まりとの関係）と、CLI 2 本が使う `core/`・`hooks/common/`・`scoped_rules` の探索にはキットを import しない決まり
- `maintenance/docs/hook-distribution.md`: 流れの図にキットを足し、ビルダーの場所と lefthook の対象を直す

## 作業単位

- [x] ビルダーをキットへ移す（生成物はバイト一致。lefthook と `scope.toml` の対象も同時に変える）
- [x] パッケージ名・パス・出力先を設定で受け、`agent-tooling` 以外の一時プロジェクトでビルドできるようにする
- [x] キットの変換を含むフックのビルドと、対応しない応答の検査
- [x] CLI（`init`・`build`・`run`・`snippet`）
- [x] 一時プロジェクトで `init` → `build` → `skill-tools hooks install` → 起動までを通すテスト

## 実行中に判明した変更

- 設定は `agent-hook-kit.toml` に置いた。Python のプロジェクトでないリポジトリでも使えるように、`pyproject.toml` には入れない。`agent-tooling` も同じファイルを使う。
- `hook.yaml` のキーは `module`（`hook` を定義したモジュールのドット区切りの名前）。`module` と `adapters/<agent>/<id>.py` が両方あるとエラーにする。Step 5 でツールごとに順に移すなら、ここを緩める。
- 呼ばれない関数（Codex の `tools=("read",)` だけなど）は警告、フック全体が呼ばれないときと、効かない `on_error="deny"` はエラーにした。同じ本体を複数のツールで使うと、片方だけ呼ばれない関数は普通にありうるため。
- 平らにした後の未定義の名前も、`ruff` の F821 で見つけてエラーにする。
- `build.py` が隣の `agent-hook-kit` を検索パスの先頭に入れるので、worktree で別の版のキットは混ざらない。
- `hooks upstream` は、キットのソースがリポジトリの中（`kit_source`）なら書き戻せ、外なら書き戻しの対象外と報告されることを、`skill-tools` を実際に動かして確かめた。

## 進め方

- **実行主体**: メインのエージェント。
