# agent-hook-kit

AI コーディングツールのフックを、型付きの Python で 1 回書いて複数のツールで動かすための道具。ツールごとの JSON の読み書きと、失敗時の扱いを引き受ける。実行時の依存は標準ライブラリだけ。

**開発中（0.1）。** 対応は Claude Code と Codex。Cursor・Copilot・Antigravity・Kilo Code と、1 ファイルにまとめるビルド・CLI はまだ無い。Claude 用のフックを実環境に登録するのもビルドができてからにする（Copilot CLI が `.claude/settings.json` のフックも実行するので、それを避ける判定をビルドが入れる）。

## 書き方

```python
from __future__ import annotations

import sys

from agent_hook_kit import BeforeTool, Deny, Hook, run_hook
from agent_hook_kit.claude import CLAUDE

hook = Hook("protect_generated", on_error="deny")


@hook.before_tool(tools=("write",))
def protect(event: BeforeTool) -> Deny | None:
    for path in event.paths:
        if path.certain and "/generated/" in path.path:
            return Deny(f"{path.path} は生成物です。元のファイルを直してください")
    return None


if __name__ == "__main__":
    sys.exit(run_hook(hook, CLAUDE))  # Codex なら agent_hook_kit.codex の CODEX
```

- `None` は「判断しない」。許可の意味ではなく、ツールの普段の確認に任せる。
- 戻り値の注釈には、実際に返す応答だけを書く。注釈と本体のずれは型検査（mypy・pyright）が見つける。
- 同じイベントに関数を複数登録できる。文脈はつなげて渡し、`Deny` が出たらそれだけを返して残りの関数は呼ばない。

## イベントと応答

| 登録                              | 受け取る型     | 固有の項目                                                                                       |
| --------------------------------- | -------------- | ------------------------------------------------------------------------------------------------ |
| `@hook.session_start()`           | `SessionStart` | `source`                                                                                         |
| `@hook.session_end()`             | `SessionEnd`   | `reason`                                                                                         |
| `@hook.prompt_submit()`           | `PromptSubmit` | `prompt`                                                                                         |
| `@hook.before_tool(tools=...)`    | `BeforeTool`   | `tool_name`・`kind`・`tool_input`・`tool_use_id`・`paths`・`command`                             |
| `@hook.after_tool(tools=...)`     | `AfterTool`    | 上に加えて `outcome`（`succeeded` / `failed` / `unknown`）・`result`・`error`                    |
| `@hook.stop()`                    | `Stop`         | `continued`（前回の `Continue` で続いた応答か）・`last_message`                                  |
| `@hook.native("claude", "Event")` | `NativeEvent`  | `name`。共通のイベントに無いものを、ツールの名前のまま受ける。応答は `NativeOutput`（生の JSON） |

どのイベントにも `agent`・`session_id`・`cwd`・`subagent`（`yes` / `no` / `unknown`）・`subagent_id`・`raw` がある。`tools` は `read`・`write`・`shell`・`other` から選び、省くとすべてのツールが対象になる。

応答の可否。× を返すと、送らずにエラーとして扱う（`on_error` に従う）。

<!-- support-table: tests/test_readme.py がコードの表と比べる -->

| イベント → 応答               | claude | codex |
| ----------------------------- | ------ | ----- |
| `SessionStart` → `AddContext` | ○      | ○     |
| `PromptSubmit` → `Deny`       | ○      | ○     |
| `PromptSubmit` → `AddContext` | ○      | ○     |
| `BeforeTool` → `Deny`         | ○      | ○     |
| `BeforeTool` → `Ask`          | ○      | ×     |
| `BeforeTool` → `AddContext`   | ○      | ○     |
| `AfterTool` → `AddContext`    | ○      | ○     |
| `Stop` → `Continue`           | ○      | ○     |

### ツールごとの違い

- **`BeforeTool` の文脈は、実行の前には届かない。** Claude Code ではツールの結果の横に付き、次のモデル呼び出しで届く。Codex での結果との前後は未確認。
- **Codex には読み取り専用のツールが無い。** `tools=("read",)` だけでは一度も呼ばれない。`("read", "shell")` にして、`paths` の推定を使う。
- **`paths` の `certain` が `False` のものは、シェルのコマンドからの推定。** 拾うのは `cat`・`grep` などの読み取りだけで、漏れがある。シェルからの書き込みは拾わない。拒否の根拠にすると抜け道になる。
- **Claude Code の `Grep`・`Glob` の `paths` は、探す範囲。** フォルダのこともある。
- **Codex のツールの成否は、MCP 以外は `unknown`。** 失敗したシェルも成功と同じ形で届く。
- **Codex の `session_id` は、サブエージェントの中でも親の ID。** 状態を保存するキーには `subagent_id` も使う。

### ツール固有の値

`claude_payload(event)`（`agent_hook_kit.claude`）と `codex_payload(event)`（`agent_hook_kit.codex`）が、型付きの生ペイロードを返す。別のツールのイベントなら `None`。

## 失敗したとき

| `on_error`       | 関数の例外、読めない入力、必要な項目の欠落                   |
| ---------------- | ------------------------------------------------------------ |
| `"pass"`（既定） | 素通しにする                                                 |
| `"deny"`         | ツールの実行前とプロンプト送信なら拒否し、ほかは素通しにする |

**`"deny"` でも、時間切れと、起動前の失敗は防げない**（`python3` が無い、フックのファイルが無い、import に失敗したなど）。どれもフックの中のコードが動く前か、止められた後に起きる。

- 知らないイベントは、`"deny"` でも素通しにする。
- 終了コードは常に 0。フックの本体の `print` と子プロセスの標準出力は標準エラーへ回すので、JSON は壊れない。
- 理由は標準エラーに 1 行で出る。環境変数 `AGENT_HOOK_KIT_LOG` にフォルダを指定すると、`<フック ID>.jsonl` に実行ごとの記録を足す。ペイロードの値は書かないが、例外の文面とスタックトレースは入る。

## テスト

```python
from agent_hook_kit.testing import HookTester


def test_generated_files_are_protected(tmp_path):
    tester = HookTester(hook, CODEX, cwd=tmp_path)
    call = tester.samples.write("generated/a.py", "x")
    assert tester.before(call).deny_reason
```

`HookTester` は、ツールが実際に送る形のペイロードを作ってフックに渡し、出力の JSON から `deny_reason`・`ask_reason`・`context`・`continue_reason` を読み取る。ほかに `after`・`prompt`・`session_start`・`session_end`・`stop` と、生のペイロードを送る `send` がある。関数の中の例外はテストに届かないので、`capsys` で標準エラーを見る。

ツールのペイロードの形は公式文書と公開ソースに基づく。実機ではまだ確かめていない。

## 開発

決まりは [AGENTS.md](AGENTS.md)。

```sh
just --justfile agent-compat/hooks/agent-hook-kit/justfile test
just --justfile agent-compat/hooks/agent-hook-kit/justfile typecheck
```
