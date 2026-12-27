# API と、ツールごとの対応

agent-hook-kit 0.2.0 の内容。細かい違いと設定のキーの正本は [キットの README](https://github.com/fdshg693/AI-agent-compat/blob/agent-hook-kit-v0.2.0/hooks/agent-hook-kit/README.md)。

## イベント

`agent_hook_kit` から import する。

| 登録                              | 受け取る型          | 固有の項目                                                                                                            |
| --------------------------------- | ------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `@hook.session_start()`           | `SessionStart`      | `source`                                                                                                              |
| `@hook.session_end()`             | `SessionEnd`        | `reason`                                                                                                              |
| `@hook.prompt_submit()`           | `PromptSubmit`      | `prompt`                                                                                                              |
| `@hook.before_tool(tools=...)`    | `BeforeTool`        | `tool_name`・`kind`・`tool_input`・`paths`・`command`・`command_cwd`（シェルのときだけ）                              |
| `@hook.after_tool(tools=...)`     | `AfterTool`         | 上に加えて `outcome`（`succeeded` / `failed` / `unknown`）・`result`・`error`                                         |
| `@hook.stop()`                    | `Stop`              | `continued`・`last_message`                                                                                           |
| `@hook.question()`                | `Question`          | `text`。ユーザーに質問して待っている                                                                                  |
| `@hook.permission_request()`      | `PermissionRequest` | `tool_name`・`target`・`message`。許可を待っている。ここから答えることはできない                                      |
| `@hook.native("claude", "Event")` | `NativeEvent`       | `name`。共通の型に無いことを 1 つのツールだけでするとき。`NativeOutput({...})` で生の JSON を返す（形は検査されない） |

- 共通の項目: `agent`・`session_id`・`cwd`・`subagent`・`subagent_id`・`parent_session_id`・`transcript_path`・`folders`（Cursor と Antigravity だけ）・`raw`（元の JSON）。
- どの登録にも `agents=("claude", "codex")` を付けて、関数を呼ぶツールを絞れる。ほかのツールでは、登録も応答の検査もしない。
- 2 つ以上の応答を返すときはタプルにする。`return Ask("..."), AddContext("...")`、注釈は `tuple[Ask | AddContext, ...] | None`。
- `tools` は `read`・`write`・`shell`・`other` から選ぶ。省くと全部。MCP のツールは `other`。
- `paths` の各要素は `path`（絶対パス）・`operation`（`read` / `write` / `delete`）・`certain`。`certain` が `False` のものはシェルのコマンドからの推定で漏れがあるので、拒否の根拠にしない。
- Codex には読み取り専用のツールが無い。読み取りを見るなら `tools=("read", "shell")` にする。

## 応答の対応表

× の組み合わせを注釈に書くと、ビルドエラーになる。

<!-- support-table: hooks/agent-hook-kit/tests/test_readme.py compares it with the code -->

| イベント → 応答               | claude | codex | cursor | copilot | antigravity | kilo |
| ----------------------------- | ------ | ----- | ------ | ------- | ----------- | ---- |
| `SessionStart` → `AddContext` | ○      | ○     | ○      | ○       | ○           | ○    |
| `PromptSubmit` → `Deny`       | ○      | ○     | ○      | ×       | ×           | ×    |
| `PromptSubmit` → `AddContext` | ○      | ○     | ×      | ×       | ×           | ○    |
| `BeforeTool` → `Deny`         | ○      | ○     | ○      | ○       | ○           | ○    |
| `BeforeTool` → `Ask`          | ○      | ×     | ×      | ○       | ○           | ×    |
| `BeforeTool` → `AddContext`   | ○      | ○     | ○      | ○       | ○           | ○    |
| `AfterTool` → `AddContext`    | ○      | ○     | ○      | ○       | ×           | ○    |
| `Stop` → `Continue`           | ○      | ○     | ○      | ○       | ○           | ×    |
| `SessionStart` → `TellUser`   | ○      | ○     | ×      | ×       | ×           | ×    |
| `PromptSubmit` → `TellUser`   | ○      | ○     | ×      | ×       | ×           | ×    |
| `BeforeTool` → `TellUser`     | ○      | ○     | ×      | ×       | ×           | ×    |
| `AfterTool` → `TellUser`      | ○      | ○     | ×      | ×       | ×           | ×    |
| `Stop` → `TellUser`           | ○      | ○     | ×      | ×       | ×           | ×    |

- `TellUser` は、ユーザーにだけ見せる文。
- `SessionEnd` は Antigravity と Kilo Code に、`PromptSubmit` は Antigravity に無い。関数は呼ばれず、ビルドが警告する。
- `BeforeTool` の `AddContext` は、その操作の前には届かない。先に読ませたいことは `Deny` の理由か `SessionStart` で渡す。
- `Ask`（ユーザーに確認）は、Codex・Cursor・Kilo Code を含めるなら使えない。`Deny` にして、理由に代わりの手順を書く。
- 操作の自動許可と、引数や結果の書き換えは、共通の応答には無い。Claude Code には下の型がある。ほかのツールでは `@hook.native` を使う。
- `Question`・`PermissionRequest` は Cursor に無く、`PermissionRequest` は Antigravity にも無い。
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

## 引数付きで起動するコマンド

`@hook.command("--name")` を付けた関数（`Command` を受け、終了コードか `None` を返す）は、`python3 <できたファイル> --name a b` で動く。`command.args` は `("a", "b")`。

## 外部ライブラリ

`hook.yaml` のツールの欄に `runner: uv-script` と `dependencies: ["pyyaml>=6"]` を書く。フックを動かす端末に `uv` が要り、Kilo Code では使えない。登録は `skill-tools` で行う（`snippet` は対応しない）。

## 0.1.0 から上げるとき

`hook.yaml` の `module` が必須になり、設定の `adapters` は廃止された（残っているとエラー）。`init` で作ったフックはそのまま動く。

## テスト補助

```python
from agent_hook_kit.testing import HookTester, ToolCall
```

- ツールの定数: `agent_hook_kit.claude.CLAUDE`、`.codex.CODEX`、`.cursor.CURSOR`、`.copilot.COPILOT`、`.antigravity.ANTIGRAVITY`、`.kilo.KILO`。
- 送る: `before(call)`・`after(call, result, failed=...)`・`prompt(text)`・`session_start()`・`session_end()`・`stop(continued=...)`・`send(生の JSON)`・`command("--name", ...)`。
- `call` を作る: `tester.samples.shell(cmd)`・`.write(path, content)`・`.edit(path, old, new)`・`.read(path)`（Codex には無い）。ほかのツールは `ToolCall("名前", {引数})`。
- 結果を読む: `deny_reason`・`ask_reason`・`context`・`continue_reason`・`no_opinion`・`error`。関数の例外はテストに届かず、`error` に入る。
