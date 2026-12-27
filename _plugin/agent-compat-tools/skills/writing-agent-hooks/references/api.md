# API と、ツールごとの対応

agent-hook-kit 0.4.0 の内容。細かい違いと設定のキーの正本は [キットの README](https://github.com/fdshg693/AI-agent-compat/blob/main/hooks/agent-hook-kit/README.md)。

## イベント

`agent_hook_kit` から import する。

| 登録                              | 受け取る型          | 固有の項目                                                                                                            |
| --------------------------------- | ------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `@hook.session_start()`           | `SessionStart`      | `source`                                                                                                              |
| `@hook.session_end()`             | `SessionEnd`        | `reason`                                                                                                              |
| `@hook.prompt_submit()`           | `PromptSubmit`      | `prompt`                                                                                                              |
| `@hook.before_tool(tools=...)`    | `BeforeTool`        | `tool_name`・`kind`・`tool_input`・`paths`・`files`・`command`・`command_cwd`（シェルのときだけ）                     |
| `@hook.after_tool(tools=...)`     | `AfterTool`         | 上に加えて `outcome`（`succeeded` / `failed` / `unknown`）・`result`・`error`                                         |
| `@hook.stop()`                    | `Stop`              | `continued`・`last_message`                                                                                           |
| `@hook.subagent_start()`          | `SubagentStart`     | `agent_type`（`Explore` など）。文脈はサブエージェントに届く                                                          |
| `@hook.subagent_stop()`           | `SubagentStop`      | `agent_type`・`continued`・`last_message`。`Continue` はサブエージェントを続けさせる                                  |
| `@hook.compacted()`               | `Compacted`         | 無し。会話の圧縮が終わった。前に渡した文脈は消えたとみなす                                                            |
| `@hook.question()`                | `Question`          | `text`。ユーザーに質問して待っている                                                                                  |
| `@hook.permission_request()`      | `PermissionRequest` | `tool_name`・`target`・`message`。許可を待っている。ここから答えることはできない                                      |
| `@hook.native("claude", "Event")` | `NativeEvent`       | `name`。共通の型に無いことを 1 つのツールだけでするとき。`NativeOutput({...})` で生の JSON を返す（形は検査されない） |

- 共通の項目: `agent`・`session_id`・`cwd`・`subagent`・`subagent_id`・`parent_session_id`・`transcript_path`・`folders`（Cursor と Antigravity だけ）・`raw`（元の JSON）。
- どの登録にも `agents=("claude", "codex")` を付けて、関数を呼ぶツールを絞れる。ほかのツールでは、登録も応答の検査もしない。
- 2 つ以上の応答を返すときはタプルにする。`return Ask("..."), AddContext("...")`、注釈は `tuple[Ask | AddContext, ...] | None`。
- `tools` は `read`・`write`・`shell`・`other` から選ぶ。省くと全部。MCP のツールは `other`。
- `paths` の各要素は `path`（絶対パス）・`operation`（`read` / `write` / `delete`）・`certain`・`is_folder`。`certain` が `False` のものは[シェルのコマンドからの推定](#シェルのコマンドから拾うパス)で漏れがあるので、拒否の根拠にしない。
- 検索では、探す範囲のフォルダが `paths` に入る。`src/**` のような glob と照合すると、検索しただけで一致する。ファイルだけを見るなら次を使う。
  - `event.files`: `paths` からフォルダを除いたもの。まだ無いファイルは残る。シェルの `rg foo .` にも効く。
  - `before_tool`・`after_tool` の `searches=False`: 検索ツール（Claude Code の `Glob`・`Grep` など）では関数を呼ばない。`tools` に `other` を含めずに書けば、登録の matcher からも外れて、起動の無駄が無くなる。シェルの `rg foo .` には効かない。
- Codex には読み取り専用のツールが無い。読み取りを見るなら `tools=("read", "shell")` にする。

## シェルのコマンドから拾うパス

`a.py`・`b.py`・`a b.py`・`sub/c.py`・`sub/d.py` があるフォルダで実行した場合。実在するものだけを、どれも `read` として拾う。

<!-- shell-table: hooks/agent-hook-kit/tests/test_readme.py compares it with the code -->

| 形                                                 | 例                               | 拾うパス               |
| -------------------------------------------------- | -------------------------------- | ---------------------- |
| `cat`・`less`・`more`・`type`・`nl`・`wc`・`bat`   | `nl -ba a.py`                    | `a.py`                 |
| `head`・`tail`                                     | `head -n 5 a.py b.py`            | `a.py`・`b.py`         |
| `sed`・`awk`（先頭のスクリプトは除く）             | `awk 1 a.py`                     | `a.py`                 |
| `grep`・`rg`・`findstr`（先頭のパターンは除く）    | `rg foo sub`                     | `sub`                  |
| PowerShell の `Get-Content`・`gc`・`Select-String` | `Get-Content -Path a.py -Tail 5` | `a.py`                 |
| 入力のリダイレクト（出力の先は拾わない）           | `cat < a.py > b.py`              | `a.py`                 |
| `;`・`&&`・パイプでつないだコマンドと、途中の `cd` | `cd sub && cat c.py`             | `sub/c.py`             |
| 引用符と、空白のエスケープ                         | `cat a\ b.py`                    | `a b.py`               |
| `\` での区切り                                     | `type sub\c.py`                  | `sub/c.py`             |
| ワイルドカード（`*`・`?`・`[ ]`）                  | `cat sub/*.py`                   | `sub/c.py`・`sub/d.py` |
| `( )` の中                                         | `(cd sub && cat c.py); cat a.py` | `sub/c.py`・`a.py`     |
| `bash`・`sh`・`zsh`・`dash` の `-c`                | `bash -lc 'cat a.py'`            | `a.py`                 |
| 引用符の中のワイルドカード                         | `cat 'sub/*.py'`                 | —                      |
| `{ }` の展開                                       | `cat {a,b}.py`                   | —                      |
| 変数、`for`・`if` の中                             | `for f in a.py; do cat $f; done` | —                      |
| `$( )` の中                                        | `echo $(cat a.py)`               | —                      |
| 前に別のコマンドや変数の代入が付く形               | `sudo cat a.py`                  | —                      |
| `git`・`python`・`ls`・`find` など、表に無いもの   | `git diff a.py`                  | —                      |
| 書き込み                                           | `cp a.py b.py`                   | —                      |

- ワイルドカードで拾うのは、1 回の呼び出しで 100 件まで。調べるファイル名も 2 万件で打ち切る。`**` は `*` と同じで、下の階層までは探さない。
- `sed -i` での書き換えも `read` になる。

## 応答の対応表

× の組み合わせを注釈に書くと、ビルドエラーになる。

<!-- support-table: hooks/agent-hook-kit/tests/test_readme.py compares it with the code -->

| イベント → 応答                | claude | codex | cursor | copilot | antigravity | kilo |
| ------------------------------ | ------ | ----- | ------ | ------- | ----------- | ---- |
| `SessionStart` → `AddContext`  | ○      | ○     | ○      | ○       | ○           | ○    |
| `PromptSubmit` → `Deny`        | ○      | ○     | ○      | ×       | ×           | ×    |
| `PromptSubmit` → `AddContext`  | ○      | ○     | ×      | ×       | ×           | ○    |
| `BeforeTool` → `Deny`          | ○      | ○     | ○      | ○       | ○           | ○    |
| `BeforeTool` → `Ask`           | ○      | ×     | ×      | ○       | ○           | ×    |
| `BeforeTool` → `AddContext`    | ○      | ○     | ○      | ○       | ○           | ○    |
| `AfterTool` → `AddContext`     | ○      | ○     | ○      | ○       | ×           | ○    |
| `Stop` → `Continue`            | ○      | ○     | ○      | ○       | ○           | ×    |
| `SessionStart` → `TellUser`    | ○      | ○     | ×      | ×       | ×           | ×    |
| `PromptSubmit` → `TellUser`    | ○      | ○     | ×      | ×       | ×           | ×    |
| `BeforeTool` → `TellUser`      | ○      | ○     | ×      | ×       | ×           | ×    |
| `AfterTool` → `TellUser`       | ○      | ○     | ×      | ×       | ×           | ×    |
| `Stop` → `TellUser`            | ○      | ○     | ×      | ×       | ×           | ×    |
| `SubagentStart` → `AddContext` | ○      | ○     | ×      | ○       | ×           | ×    |
| `SubagentStart` → `TellUser`   | ○      | ○     | ×      | ×       | ×           | ×    |
| `SubagentStop` → `Continue`    | ○      | ○     | ○      | ○       | ×           | ×    |
| `SubagentStop` → `TellUser`    | ○      | ○     | ×      | ×       | ×           | ×    |
| `Compacted` → `TellUser`       | ○      | ○     | ×      | ×       | ×           | ×    |

- `TellUser` は、ユーザーにだけ見せる文。
- `SessionEnd` は Antigravity と Kilo Code に、`PromptSubmit` は Antigravity に無い。関数は呼ばれず、ビルドが警告する。
- `BeforeTool` の `AddContext` は、その操作の前には届かない。先に読ませたいことは `Deny` の理由か `SessionStart` で渡す。
- `Ask`（ユーザーに確認）は、Codex・Cursor・Kilo Code を含めるなら使えない。`Deny` にして、理由に代わりの手順を書く。
- 操作の自動許可と、引数や結果の書き換えは、共通の応答には無い。Claude Code には下の型がある。ほかのツールでは `@hook.native` を使う。
- `Question`・`PermissionRequest` は Cursor に無く、`PermissionRequest` は Antigravity にも無い。
- `Compacted` は Cursor・Copilot・Antigravity に無い。Claude Code では `SessionStart`（`source` が `compact`）と同じ起動で動くので、登録に自分で matcher を書くなら `compact` を含める。
- `SubagentStart`・`SubagentStop` は Antigravity と Kilo Code に無い。Copilot では、サブエージェントの終わりに `Stop` も動く。
- Cline は対象外。

## 1 つのツールだけの型

`agent_hook_kit.<ツール>` から import する。

| ツール      | `@hook.on(<型>)` で受けるイベント                                 | 応答                                                            | 値を読む関数                                                                                                |
| ----------- | ----------------------------------------------------------------- | --------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Claude Code | `ClaudeCwdChanged`・`ClaudePromptExpansion`・`ClaudeNotification` | `ClaudeAllowWithInput`・`ClaudeReplaceResult`・`ClaudeFeedback` | `claude_read`・`claude_read_result`・`claude_web_fetch_result`・`claude_skill`・`claude_allow_with_command` |
| Codex       | `CodexInterrupt`                                                  | —                                                               | —                                                                                                           |
| Antigravity | `AntigravityModelCall`・`AntigravityStopped`                      | —                                                               | `antigravity_asks_review`                                                                                   |
| Kilo Code   | `KiloSessionChanged`・`KiloSessionDeleted`・`KiloAnswered`        | —                                                               | `kilo_root_session`・`kilo_headless`                                                                        |

- 応答は共通のイベントの関数から返す。ほかのツールも作るフックでは、その関数に `agents=("claude",)` を付ける。
- `ClaudeAllowWithInput` は、ユーザーへの確認を省く。確認を残すなら `Ask` と組にして返す。
- 読む関数は、別のツールの呼び出しなら `None` を返す。
- Kilo Code で `kilo_root_session` と `Stop.last_message` を使う関数には、`@kilo_needs("root_session", "last_message")` を付ける。付けずに読むと例外になる。

## 1 回だけ渡す

```python
from agent_hook_kit.state import Once

once = Once(hook.id, event, scope="agent")
```

- `once.claim(キー)` は、そのキーで初めてのときだけ `True`。フックが同時に動いても、`True` は 1 つだけ。本当に渡すものだけを `claim` する。
- `once.reset()` は、同じ `scope` の記録を消す。`@hook.compacted()` の関数で呼ぶと、圧縮の後にもう一度渡る。
- `scope="agent"` はメインとサブエージェントを別に数える（文脈を渡すならこちら）。`scope="session"` は `session_id` ごと。
- 記録できないときは毎回 `True` になる。拒否や回数の制限の根拠にしない。
- `HookTester` は、テスターごとに別の記録を使う。

使う例は [recipes.md](recipes.md#触ったファイルに合う文書を-1-回だけ渡す)。

## 登録に値を足す

登録するイベントと matcher は、デコレータと `tools` から決まる。`timeout` などを足すときは、`hook.yaml` のツールの欄に書く。

```yaml
agents:
  codex:
    registration_defaults: # すべての登録に足す
      timeout: 10
    registration_overrides: # イベントごと。こちらが優先。matcher も置き換えられる
      PreToolUse:
        additionalContextLimit: 10000
```

イベント名は `snippet` の出力に出るもの。Kilo Code では使えない。

## 引数付きで起動するコマンド

`@hook.command("--name")` を付けた関数（`Command` を受け、終了コードか `None` を返す）は、`python3 <できたファイル> --name a b` で動く。`command.args` は `("a", "b")`。

## 外部ライブラリ

`hook.yaml` のツールの欄に `runner: uv-script` と `dependencies: ["pyyaml>=6"]` を書く。フックを動かす端末に `uv` が要り、Kilo Code では使えない。登録は `snippet` でも `skill-tools` でもできる。

## 0.2.0 から上げるとき

- できたフックが動く Python の下限が 3.11 になった。`agent-hook-kit.toml` に `min_python = "3.9"` などがあれば、`3.11` に変えるか行を消す。`python3` が 3.11 より古い端末では、フックは何もしない（`on_error="deny"` なら拒否する）。
- 上げたら `build` し、`check-registrations` が示すとおりに登録し直す。前の登録のままだと、フックのファイルが無いときにツールが全部止まる。Codex は `/hooks` での信頼もやり直しになる。
- `skill-tools` で配るなら、入れる側の `skill-tools` を 0.36.0 以降にする。古いものは新しい `catalog.json` を読めない。

## 0.1.0 から上げるとき

上に加えて、`hook.yaml` の `module` が必須になり、設定の `adapters` は廃止された（残っているとエラー）。`init` で作ったフックはそのまま動く。

## テスト補助

```python
from agent_hook_kit.testing import HookTester, ToolCall
```

- ツールの定数: `agent_hook_kit.claude.CLAUDE`、`.codex.CODEX`、`.cursor.CURSOR`、`.copilot.COPILOT`、`.antigravity.ANTIGRAVITY`、`.kilo.KILO`。
- 送る: `before(call)`・`after(call, result, failed=...)`・`prompt(text)`・`session_start()`・`session_end()`・`stop(continued=...)`・`subagent_start(agent_type)`・`subagent_stop(agent_type, continued=...)`・`compacted()`・`send(生の JSON)`・`command("--name", ...)`。
- `call` を作る: `tester.samples.shell(cmd)`・`.write(path, content)`・`.edit(path, old, new)`・`.read(path)`（Codex には無い）。ほかのツールは `ToolCall("名前", {引数})`。
- 結果を読む: `deny_reason`・`ask_reason`・`context`・`continue_reason`・`no_opinion`・`error`。関数の例外はテストに届かず、`error` に入る。
