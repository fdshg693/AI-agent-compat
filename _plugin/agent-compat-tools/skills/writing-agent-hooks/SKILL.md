---
name: writing-agent-hooks
description: Python ライブラリ `agent_hook_kit` を import して、AI コーディングツール（Claude Code・Codex・Cursor・GitHub Copilot・Antigravity・Kilo Code）のフックを自分のリポジトリに作る手順とコード例。1 つの関数を書けば複数のツールで動き、型検査とテストもできる。「危険なコマンドや特定ファイルの編集を止めるフックを作りたい」「セッション開始時や編集後に文脈を渡したい」「同じフックを Claude Code と Codex の両方で動かしたい」「フックを Python で、テスト付きで書きたい」「`agent_hook_kit` を使ったコードを直したい」ときに使う。生の JSON やシェルで書く Claude Code だけのフックの仕様は writing-hooks、できあいのフックを入れるだけなら skill-tools-cli を使う。
# 前提条件: uv と、AI-agent-compat（GitHub の公開リポジトリ）への接続。ライブラリは対象プロジェクトの開発用の依存に入れる
# このスキルの設計意図は同階層の README.md 参照（人間のメンテナ向け）
meta:
  tag: []
  requires_repo_tools: agent-hook-kit
  requires_env: none
  dependencies: uv, git
  requires_install: none
  requires_hooks: none
  requires_skills: writing-hooks, skill-tools-cli
  status: experimental
  description: no description
  version: 2.2.0
---

# agent_hook_kit でフックを書く

`agent_hook_kit` は import して使う Python ライブラリ。イベントの型を受け取り、応答の型を返す関数を書く。ツールごとの JSON の違いはライブラリが吸収する。

```python
from agent_hook_kit import BeforeTool, Deny, Hook
```

書いた関数は、最後に `build` でツールごとの 1 ファイルにまとめて登録する。できたファイルは標準ライブラリだけで動くので、フックを使うだけの人にライブラリは要らない。

## 1. ライブラリを入れる

フックを置くリポジトリの直下で実行する。グローバルには入れない（`uv tool install` では、プロジェクトのコードから import できない）。

```sh
uv init --bare --python 3.13   # pyproject.toml が無いリポジトリだけ
uv add --dev "agent-hook-kit[build] @ git+https://github.com/fdshg693/AI-agent-compat@agent-hook-kit-v0.4.0#subdirectory=hooks/agent-hook-kit" pytest mypy
uv run python -c "import agent_hook_kit"   # 何も出なければ成功
uv run agent-hook-kit init                 # ひな形を書く。既存のファイルとは重ならない
```

| 失敗                                 | 直し方                                                                                                                                    |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `does not satisfy Python>=3.11`      | 依存の文字列の末尾に ` ; python_version >= '3.11'` を足し、以後は `uv run --python 3.13 ...` で動かす。プロジェクトの下限は変えない       |
| プロジェクトの `ruff` と版が衝突する | `agent-hook-kit[build]` を `agent-hook-kit` にする。ビルドだけ `uvx --from "agent-hook-kit[build] @ git+..." agent-hook-kit build` にする |

既に依存に入っているなら、その版を使う。0.x は版で書き方が変わりうるので、頼まれずに上げない。

## 2. 置き場所

```text
agent-hook-kit.toml                    設定（init が書く）
agent_hooks/
  common/git.py                        フックどうしで共有する関数（任意。普通に import できる）
  hooks/<フック ID>/body.py            ← フックの本体。ここを書く
  hooks/<フック ID>/hook.yaml          どのツール用に作るか
  generated/                           build の出力。手で直さない
registry/repo-hooks.yaml               skill-tools で配るときの入口（init が書く）
tests/test_<フック ID>.py
```

`init` が入れる `protect_generated` は動く見本。要らなければ、そのフォルダとテストを消す。フックを足すときは `hooks/` にフォルダを足す。

## 3. 本体を書く

`agent_hooks/hooks/guard_shell/body.py`:

```python
from __future__ import annotations

import re

from agent_hook_kit import BeforeTool, Deny, Hook

hook = Hook("guard_shell", on_error="deny")

FORCE_PUSH = re.compile(r"\bgit\s+push\b.*(\s--force\b(?!-)|\s-f\b)")


@hook.before_tool(tools=("shell",))
def block_force_push(event: BeforeTool) -> Deny | None:
    if event.command and FORCE_PUSH.search(event.command):
        return Deny("force push は禁止です。--force-with-lease を使ってください")
    return None
```

`agent_hooks/hooks/guard_shell/hook.yaml`:

```yaml
id: guard_shell # フォルダ名、Hook("...") と同じ
description: force push を止める
module: agent_hooks.hooks.guard_shell.body # 必須。hook を定義したモジュール
agents: # 使うツールだけ書く。cursor・copilot・antigravity・kilo も書ける
  claude: {}
  codex: {}
```

やりたいことから、登録と応答を選ぶ。

| やりたいこと                       | 登録                                                                             | 返すもの                   | 主に見る項目                                   |
| ---------------------------------- | -------------------------------------------------------------------------------- | -------------------------- | ---------------------------------------------- |
| コマンドの実行を止める             | `@hook.before_tool(tools=("shell",))`                                            | `Deny(理由)`               | `event.command`                                |
| ファイルの編集を止める             | `@hook.before_tool(tools=("write",))`                                            | `Deny(理由)`               | `event.paths`（各要素の `.path`）              |
| 編集した後に注意や手順を伝える     | `@hook.after_tool(tools=("write",))`                                             | `AddContext(文)`           | `event.paths`・`event.outcome`                 |
| 触ったファイルに合う文書を渡す     | [recipes.md の例](references/recipes.md#触ったファイルに合う文書を-1-回だけ渡す) | `AddContext(文)`           | `event.files`（フォルダを除いたもの）          |
| セッションの始めに状況を渡す       | `@hook.session_start()`                                                          | `AddContext(文)`           | `event.cwd`                                    |
| 発言を止める、発言に文脈を足す     | `@hook.prompt_submit()`                                                          | `Deny` / `AddContext`      | `event.prompt`                                 |
| 終わる前に、やり残しを片付けさせる | `@hook.stop()`                                                                   | `Continue(理由)`           | `event.continued`（`True` なら `None` を返す） |
| ユーザーの返事待ちを知らせる       | `@hook.question()`・`@hook.permission_request()`                                 | `None`（通知は自分で出す） | `event.text`・`event.target`                   |

そのまま使える本体の例は [references/recipes.md](references/recipes.md)、全イベントの項目とツールごとの対応は [references/api.md](references/api.md)。Claude Code と Codex 以外も対象にするなら、書く前に api.md の対応表を見る。1 つのツールにしか無いこと（引数や結果の書き換え、作業フォルダの変更など）は、生の JSON を読む前に、api.md の「1 つのツールだけの型」を見る。

守ること:

- 変数名は `hook`。戻り値の注釈には、実際に返す型だけを書く。登録もビルドの検査も、注釈から決まる。
- 何もしないときは `None`。許可ではなく、ツールの普段の確認に任せる意味。
- 危険な操作を止めるフックだけ `on_error="deny"` にする。ほかは既定のまま（失敗したら素通し）。`"deny"` では、フックの不具合で普段の作業も止まる。
- `Deny` の理由はモデルが読む。代わりに何をすればよいかまで書く。
- 1 つの関数で `Deny` と `AddContext` の両方を返さない。関数を 2 つに分ける。
- 本体で import できるのは、`agent_hook_kit`・標準ライブラリ・自分のパッケージ（`agent_hooks`）だけ。外部ライブラリは `hook.yaml` に宣言すれば使えるが、動かす端末に `uv` が要る（api.md）。`from agent_hooks.common.git import git_lines` のように名前を import し、モジュールごと import しない。

## 4. テストする

`tests/test_guard_shell.py`:

```python
import pytest
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.testing import HookTester

from agent_hooks.hooks.guard_shell.body import hook


@pytest.mark.parametrize("agent", [CLAUDE, CODEX], ids=lambda agent: agent.name)
def test_force_push_is_blocked(agent, tmp_path):
    tester = HookTester(hook, agent, cwd=tmp_path)

    blocked = tester.before(tester.samples.shell("git push --force"))
    assert blocked.error is None  # on_error="deny" では、壊れていても deny_reason が付く
    assert blocked.deny_reason

    assert tester.before(tester.samples.shell("git push")).no_opinion
```

```sh
uv run python -m pytest tests   # `pytest` だけでは agent_hooks を import できない
uv run mypy agent_hooks         # イベントに合わない応答も、ここで見つかる
```

止める場合と通す場合の両方を書く。

## 5. ビルドして登録する

```sh
uv run agent-hook-kit build                                  # 成功すると何も出ない。警告が出たら読む
uv run agent-hook-kit run guard_shell --agent claude --shell "git push --force"
uv run agent-hook-kit snippet guard_shell --agent claude     # コピーするファイルと、設定に足す JSON を出す
```

`run` は、できたファイルを本物と同じように 1 回起動する。

`snippet` は何も書き換えない。次の 2 つを行う。

1. 出力に出たファイルをコピーする（Claude Code なら `agent_hooks/generated/claude/guard_shell.py` を `.claude/hooks/` へ）。
2. JSON を設定ファイルに**足す**（Claude Code なら `.claude/settings.json`）。既にある `hooks` は残す。

**自分のリポジトリだけで使うフックは、コピーせずに `generated/` を直接登録してよい。** `snippet` に `--in-place` を付けると、その JSON が出る。1 は要らず、コピーし忘れも起きない。`seed_files` のあるフックと Kilo Code では使えない。

`skill-tools` があるなら、代わりに `skill-tools hooks install --source local --repo . --agent claude,codex guard_shell` で済む。

登録したら `uv run agent-hook-kit check-registrations` で確かめる。リポジトリの中の登録と今のビルドのずれ、ファイルの無い登録を、直すコマンドと一緒に出す。CI では `build --check` と並べて動かす。ホームの設定は見ない。

最後に実機で 1 回、止まることを確かめてもらう。`run` とテストでは、フックが実際に呼ばれるかは分からない。Codex は `/hooks` で信頼するまでフックを動かさない。

`generated/` もコミットし、整形やリンタの対象から外す。直すときは `body.py` を直して `build` し、コピーしたものはコピーし直す。関数を足したときは登録も見直す（`check-registrations` で分かる）。

## うまくいかないとき

| 症状                                                   | 見るところ                                                                                       |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------ |
| `cannot return ... on <ツール>` でビルドが失敗         | そのツールに無い応答。メッセージの代案に従うか、`hook.yaml` からそのツールを外す                 |
| ツールの呼び出しが全部止まる（`can't open file` など） | 登録したフックのファイルが無い。下の「全部のツールが止まったとき」                               |
| `run` では動くが、実機では何も起きない                 | コピー忘れと設定の JSON（`check-registrations` で分かる）、Codex の信頼                          |
| 止まるはずのものが `(empty: no opinion)` になる        | `run` の `stderr`。理由があれば、判断したのではなくフックが失敗している                          |
| 実機でだけ結果がおかしい                               | 環境変数 `AGENT_HOOK_KIT_LOG` にフォルダを指定して記録を取る。例外の文面が入るので、外へ貼らない |

### 全部のツールが止まったとき

登録したフックのファイルが無いと、`python3` が終了コード 2 で終わり、ツールはこれを拒否とみなす。ファイルの移動や削除、コピーする前の登録、フックをコミットしていないブランチや worktree への切り替えで起きる。

- `on_error="deny"` のフックでは、登録の対象のツールがすべて止まる。
- 既定の `"pass"` では止まらず、フックが動かないだけになる。ただし、0.4.0 より前の `snippet` や 0.36.0 より前の `skill-tools` で登録したものは止まる。登録し直すと直る。

AI 自身もシェルや編集を使えなくなるので、直すのはユーザーに頼む。別の端末で、次のどちらかをしてもらう。

- 設定に書いた場所へファイルを戻す（`generated/<ツール>/` からコピーする）
- 設定ファイルから、そのフックの登録を消す（Claude Code なら `.claude/settings.json`）

戻ったら `check-registrations` で残りを確かめる。防ぐには、先にファイルをコピーしてから登録し、消すときは登録から消す。設定ファイルをコミットするなら、フックのファイルも一緒にコミットする。

**`"deny"` でも必ず止まるわけではない。** 時間切れや `python3` が無いときは素通しになり、`tools=("write",)` ではシェルからの書き込みを拾えない。必ず守るものは、ツールの権限設定や CI でも守り、残る抜け道をユーザーに伝える。
