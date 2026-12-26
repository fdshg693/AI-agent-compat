# 用途別の本体の例

どれも `agent_hooks/hooks/<フック ID>/body.py` にそのまま置ける。`hook.yaml` は SKILL.md の「本体を書く」と同じ形で、`id` と `module` を変える。

- [コマンドの実行を止める](../SKILL.md#3-本体を書く)（`guard_shell`）
- [ファイルの編集を止める](#ファイルの編集を止める)
- [編集した後に手順を伝える](#編集した後に手順を伝える)
- [セッションの始めに状況を渡す](#セッションの始めに状況を渡す)
- [終わる前にやり残しを片付けさせる](#終わる前にやり残しを片付けさせる)
- [フックどうしで関数を共有する](#フックどうしで関数を共有する)

## ファイルの編集を止める

```python
from __future__ import annotations

from pathlib import Path

from agent_hook_kit import BeforeTool, Deny, Hook

hook = Hook("protect_generated", on_error="deny")


@hook.before_tool(tools=("write",))
def protect(event: BeforeTool) -> Deny | None:
    for path in event.paths:
        if "generated" in Path(path.path).parts:
            return Deny(f"{path.path} は生成物です。元のファイルを直してください")
    return None
```

テスト: `tester.before(tester.samples.write("generated/a.py", "x")).deny_reason`

`path.path` は絶対パス。親フォルダの名前にも当たるので、リポジトリの中だけを見たいときは `event.cwd` からの相対にして比べる。

## 編集した後に手順を伝える

```python
from __future__ import annotations

from agent_hook_kit import AddContext, AfterTool, Hook

hook = Hook("after_edit")


@hook.after_tool(tools=("write",))
def remind_migration(event: AfterTool) -> AddContext | None:
    if event.outcome == "failed":
        return None
    if any(path.path.endswith("schema.sql") for path in event.paths):
        return AddContext("schema.sql を変えたので、マイグレーションも追加してください")
    return None
```

テスト: `tester.after(tester.samples.write("db/schema.sql", "x")).context`

Antigravity ではビルドエラーになる（`AfterTool` に文脈を足せない）。

## セッションの始めに状況を渡す

`git_lines` は[下](#フックどうしで関数を共有する)で作る共有の関数。

```python
from __future__ import annotations

from agent_hook_kit import AddContext, Hook, SessionStart

from agent_hooks.common.git import git_lines

hook = Hook("session_context")


@hook.session_start()
def show_changes(event: SessionStart) -> AddContext | None:
    changed = git_lines(event.cwd, "status", "--short")
    if not changed:
        return None
    return AddContext("未コミットの変更:\n" + "\n".join(changed))
```

テスト: `tester.session_start().context`

## 終わる前にやり残しを片付けさせる

```python
from __future__ import annotations

from agent_hook_kit import Continue, Hook, Stop

from agent_hooks.common.git import git_lines

hook = Hook("finish_check")


@hook.stop()
def check_conflicts(event: Stop) -> Continue | None:
    if event.continued:  # 一度続けさせた後。ここで抜けないと終わらなくなる
        return None
    conflicted = git_lines(event.cwd, "diff", "--name-only", "--diff-filter=U")
    if conflicted:
        return Continue("コンフリクトが残っています: " + ", ".join(conflicted))
    return None
```

テスト: `tester.stop().continue_reason` と、`tester.stop(continued=True).no_opinion`

Kilo Code では使えない（`Stop` に応答を返せない）。

## フックどうしで関数を共有する

`agent_hooks/common/__init__.py`（空でよい）と `agent_hooks/common/git.py` を作る。`build` が、使ったフックのファイルへ一緒にまとめる。

```python
from __future__ import annotations

import subprocess


def git_lines(cwd: str, *args: str) -> list[str]:
    """Output lines of a git command; empty when it fails."""
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5)
    return done.stdout.splitlines() if done.returncode == 0 else []
```

1 ファイルにまとめるので、別のモジュールと同じトップレベルの名前を付けない。
