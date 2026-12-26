# API と、ツールごとの対応

agent-hook-kit 0.1.0 の内容。細かい違いと設定のキーの正本は [キットの README](https://github.com/fdshg693/AI-agent-compat/blob/agent-hook-kit-v0.1.0/hooks/agent-hook-kit/README.md)。

## イベント

`agent_hook_kit` から import する。

| 登録                              | 受け取る型     | 固有の項目                                                                                                            |
| --------------------------------- | -------------- | --------------------------------------------------------------------------------------------------------------------- |
| `@hook.session_start()`           | `SessionStart` | `source`                                                                                                              |
| `@hook.session_end()`             | `SessionEnd`   | `reason`                                                                                                              |
| `@hook.prompt_submit()`           | `PromptSubmit` | `prompt`                                                                                                              |
| `@hook.before_tool(tools=...)`    | `BeforeTool`   | `tool_name`・`kind`・`tool_input`・`paths`・`command`（シェルのときだけ）                                             |
| `@hook.after_tool(tools=...)`     | `AfterTool`    | 上に加えて `outcome`（`succeeded` / `failed` / `unknown`）・`result`・`error`                                         |
| `@hook.stop()`                    | `Stop`         | `continued`・`last_message`                                                                                           |
| `@hook.native("claude", "Event")` | `NativeEvent`  | `name`。共通の型に無いことを 1 つのツールだけでするとき。`NativeOutput({...})` で生の JSON を返す（形は検査されない） |

- 共通の項目: `agent`・`session_id`・`cwd`・`subagent`・`subagent_id`・`raw`（元の JSON）。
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

- `TellUser`（ユーザーにだけ見せる文）は 0.1.0 には無い。次の版から使える。
- `SessionEnd` は Antigravity と Kilo Code に、`PromptSubmit` は Antigravity に無い。関数は呼ばれず、ビルドが警告する。
- `BeforeTool` の `AddContext` は、その操作の前には届かない。先に読ませたいことは `Deny` の理由か `SessionStart` で渡す。
- `Ask`（ユーザーに確認）は、Codex・Cursor・Kilo Code を含めるなら使えない。`Deny` にして、理由に代わりの手順を書く。
- 操作の自動許可と、引数や結果の書き換えは、共通の応答には無い。`@hook.native` を使う。
- Cline は対象外。

## テスト補助

```python
from agent_hook_kit.testing import HookTester, ToolCall
```

- ツールの定数: `agent_hook_kit.claude.CLAUDE`、`.codex.CODEX`、`.cursor.CURSOR`、`.copilot.COPILOT`、`.antigravity.ANTIGRAVITY`、`.kilo.KILO`。
- 送る: `before(call)`・`after(call, result, failed=...)`・`prompt(text)`・`session_start()`・`session_end()`・`stop(continued=...)`・`send(生の JSON)`。
- `call` を作る: `tester.samples.shell(cmd)`・`.write(path, content)`・`.edit(path, old, new)`・`.read(path)`（Codex には無い）。ほかのツールは `ToolCall("名前", {引数})`。
- 結果を読む: `deny_reason`・`ask_reason`・`context`・`continue_reason`・`no_opinion`・`error`。関数の例外はテストに届かず、`error` に入る。
