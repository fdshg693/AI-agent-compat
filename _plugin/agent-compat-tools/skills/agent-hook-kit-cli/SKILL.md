---
name: agent-hook-kit-cli
description: AI コーディングツール（Claude Code・Codex・Cursor・GitHub Copilot・Antigravity・Kilo Code）のフックを、型付きの Python で 1 回書いて複数のツールで動かす `agent-hook-kit`（ライブラリと CLI）の使い方と判断基準を説明する。「同じフックを Claude Code と Codex の両方で動かしたい」「自分のリポジトリでフックを一から作って配りたい」「フックをテスト付きで書きたい」「`agent-hook-kit` の build や run がエラーになる」「作ったフックが止めるはずの操作を止めない」ときに使う。各ツールのフックの仕様（イベント・JSON・設定ファイル）そのものは writing-hooks・codex-hooks・copilot-hooks、できあいのフックを入れるだけなら skill-tools-cli を使う。
# 前提条件: `agent-hook-kit`（extra の build 付き）を呼べること。このスキルはインストール・セットアップは一切行わない
# このスキルの設計意図は同階層の README.md 参照（人間のメンテナ向け）
meta:
  tag: []
  requires_repo_tools: agent-hook-kit
  requires_env: none
  dependencies: none
  requires_install: uv tool install --editable "agent-compat/hooks/agent-hook-kit[build]"
  requires_hooks: none
  requires_skills: writing-hooks, codex-hooks, copilot-hooks, skill-tools-cli
  status: experimental
  description: no description
  version: 1.0.0
---

# agent-hook-kit の使い方

フックの本体を Python で 1 回書くと、ツールごとの JSON の読み書きと、1 ファイルへのビルドをキットが引き受ける。できたフックは標準ライブラリだけで動き、使う側にキットは要らない。

イベントと応答の一覧、ツール別の対応表、`hook.yaml` と設定のキーの正本は [README](https://github.com/fdshg693/AI-agent-compat/blob/main/hooks/agent-hook-kit/README.md)（使っている版のものは、URL の `main` をタグ `agent-hook-kit-v<版>` に変えて開く）。**本体を書く前に、README の対応表と「ツールごとの違い」を読む。** フラグの正本は `agent-hook-kit <subcommand> --help`。ここには転記しない。

## 使うかどうか

| 状況                                                         | 選ぶもの                                                         |
| ------------------------------------------------------------ | ---------------------------------------------------------------- |
| 2 つ以上のツールで同じことをしたい。配る。テストを付けたい   | このキット                                                       |
| 1 つのツールで、数行のシェルで済む                           | 直接書く（writing-hooks・codex-hooks・copilot-hooks）            |
| 欲しいフックが既に配られている                               | `skill-tools hooks list` で探して入れる（skill-tools-cli）       |
| 自動許可、引数の書き換えなど、共通の応答に無いことが主な目的 | 1 つのツールだけなら `hook.native`。複数なら、ツールごとに分ける |
| Cline                                                        | 使えない                                                         |

## 進め方

1. `init` でひな形を書く。生成物への書き込みを止めるフックとテストが入る。既存のファイルと重なると、何も書かずに止まる。
2. `body.py` と `hook.yaml` を直す。先にテストを書くと、対応していない組み合わせに早く気づく。
3. `build` する。**警告も読む。** 「呼ばれない関数」は、そのツールでは何も起きないという意味。
4. `run` を、止めるはずの入力と、通すはずの入力の両方で試す。`python3` が古い端末にも配るなら `--python /usr/bin/python3` も付ける。古い Python だけで起きる例外は、ビルドでは見つからない。
5. `generated/` を含めてコミットし、`skill-tools hooks install` か `snippet` で入れる。
6. **使うツールの実機で 1 回ずつ確かめる。** `run` とテストは、設定ファイルへの登録と、ツールが実際に送る JSON を試していない。Codex は、`/hooks` で信頼するまでフックを動かさない。

`generated/` のファイルや、入れた先のコピーは直接直さない。`body.py` を直して `build` し、入れ直す。

## 迷うところ

- **`on_error`**: 危険な操作を止めるフックだけ `"deny"` にする。通知や文脈の追加は既定の `"pass"` のままにする。`"deny"` では、フックの不具合で普段の作業も止まる。
- **`"deny"` を最後の砦にしない。** 時間切れと、`python3` が無いなどの起動の失敗は、Kilo Code 以外では素通しになる。必ず守りたいものは、ツールの権限設定や CI でも守る。
- **`None` と許可は違う。** `None` は「判断しない」で、普段の確認が残る。
- **シェルのコマンドは `paths` で拒否しない。** `certain` が `False` のものは推定で、シェルからの書き込みは拾えない。ファイルの書き込みを止めるなら `tools=("write",)` で受け、シェル経由は残る抜け道としてユーザーに伝える。
- **`Ask` は対応するツールが少ない。** Codex・Cursor・Kilo Code を含めるなら、`Deny` にして理由に代わりの手順を書く。
- **`Deny` の理由はモデルが読む。** 「禁止」だけでなく、次に何をすればよいかを書く。
- **1 つの関数で拒否と文脈の追加を両方しない。** ツールによって動く時点が違い、ビルドエラーになる。関数を 2 つに分ける。
- **`before_tool` の `AddContext` は、その操作には間に合わない。** 実行の前に読ませたいことは `Deny` の理由で返すか、`SessionStart` で渡す。

## 結果の読み方

| 見えるもの                             | 意味と次の手                                                                                                                                                |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `run` の `stdout: (empty: no opinion)` | 素通し。標準エラーに理由があれば、判断したのではなく失敗している（`on_error="pass"`）。Antigravity では空にならず、`{"decision": "allow"}` が素通しにあたる |
| `run` の出力が 2 組ある                | そのツールでは文脈が後のイベントで届くので、続けて送っている                                                                                                |
| テストで `deny_reason` がある          | 本体の例外でも付く。`error is None` も一緒に確かめる                                                                                                        |
| `build --check` の `is out of date`    | ソースと生成物がずれている。整形ツールが `generated/` を書き換えていないかも見る                                                                            |
| ビルドエラー                           | 多くは「止めたつもりで止まらない」組み合わせの検出。避けるために注釈を実際の戻り値とずらさない                                                              |
| 実機で何も起きないのに、`run` では動く | 登録・信頼・matcher の問題。`snippet` の出力と設定ファイルを比べる                                                                                          |
| 実機で動いているのに、結果がおかしい   | 環境変数 `AGENT_HOOK_KIT_LOG` にフォルダを指定して記録を取る。例外の文面が入るので、外へ貼らない                                                            |

## 前提条件

- `agent-hook-kit --version` が通ること（`uvx` や `uv run` 経由でもよい）。通らなければこのスキルでは対処せず、[README の「入れ方」](https://github.com/fdshg693/AI-agent-compat/blob/main/hooks/agent-hook-kit/README.md#入れ方)を案内する。
- `install agent-hook-kit[build]` と出たら、extra の `build` が無い。
- 0.x の間は、版が上がると書き方が変わりうる。リポジトリで固定している版を、頼まれずに上げない。
