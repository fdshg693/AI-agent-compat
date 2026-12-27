# 用途別の本体の例

どれも `agent_hooks/hooks/<フック ID>/body.py` にそのまま置ける。`hook.yaml` は SKILL.md の「本体を書く」と同じ形で、`id` と `module` を変える。

- [コマンドの実行を止める](../SKILL.md#3-本体を書く)（`guard_shell`）
- [ファイルの編集を止める](#ファイルの編集を止める)
- [編集した後に手順を伝える](#編集した後に手順を伝える)
- [触ったファイルに合う文書を 1 回だけ渡す](#触ったファイルに合う文書を-1-回だけ渡す)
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

## 触ったファイルに合う文書を 1 回だけ渡す

文書を `paths` 付きの Claude Code の Rule（`.claude/rules/**/*.md`）として置けるなら、`skill-tools` で入れる配布フックの `scoped_rules` で足りる。文書の置き場所や選び方を自分で決めたいときだけ、次を書く。

`agent_hooks/hooks/docs_for_files/body.py`:

```python
from __future__ import annotations

import fnmatch
from pathlib import Path

from agent_hook_kit import AddContext, BeforeTool, Compacted, Hook, SessionStart
from agent_hook_kit.state import Once

hook = Hook("docs_for_files")

# リポジトリの直下から見たパスの形と、渡す文書。fnmatch の * は / もまたぐ
DOCS = {
    "src/api/*": "docs/api.md",
    "*.sql": "docs/sql.md",
}
MAX_CHARS = 9_000


def repository(cwd: str) -> Path | None:
    folders = (Path(cwd), *Path(cwd).parents)
    return next((folder for folder in folders if (folder / ".git").exists()), None)


@hook.before_tool(tools=("read", "write", "shell"))
def add_docs(event: BeforeTool) -> AddContext | None:
    root = repository(event.cwd)
    if root is None:
        return None
    paths = [Path(file.path) for file in event.files]  # フォルダは入らない
    touched = [path.relative_to(root).as_posix() for path in paths if path.is_relative_to(root)]
    once = Once(hook.id, event, scope="agent")
    parts: list[str] = []
    room = MAX_CHARS
    for pattern, name in DOCS.items():
        doc = root / name
        if not any(fnmatch.fnmatch(path, pattern) for path in touched) or not doc.is_file():
            continue
        part = f"{name}:\n{doc.read_text(encoding='utf-8')}"
        if len(part) > MAX_CHARS:
            part = f"{name} は長いので、作業を続ける前に自分で読んでください"
        # 入りきらない文書は claim しない。次の呼び出しで渡る
        if len(part) <= room and once.claim(part):
            parts.append(part)
            room -= len(part) + 2
    return AddContext("\n\n".join(parts)) if parts else None


@hook.compacted()
def forget(event: Compacted) -> None:
    Once(hook.id, event, scope="agent").reset()


# Codex は、/clear で session_id が変わるか分かっていない。Claude Code は変わるので要らない
@hook.session_start(agents=("codex",))
def forget_at_clear(event: SessionStart) -> None:
    if event.source == "clear":
        Once(hook.id, event, scope="agent").reset()
```

`agent_hooks/hooks/docs_for_files/hook.yaml`:

```yaml
id: docs_for_files
description: 触ったファイルに合う文書を渡す
module: agent_hooks.hooks.docs_for_files.body
agents:
  claude: {}
  codex:
    registration_overrides:
      PreToolUse:
        additionalContextLimit: 10000 # トークン
```

テスト（`tmp_path` に `.git` フォルダと `docs/api.md` を作っておく）: `tester.before(tester.samples.write("src/api/a.py", "x")).context` が 1 回目だけ文書になり、`tester.compacted()` の後にもう一度渡る。

- **`tools` に `shell` を入れる。** Codex には読み取り専用のツールが無く、ファイルはシェルで読む。
- **`before_tool` で渡す。** `after_tool` にしても、文脈が届くのはどちらも実行の後。`before_tool` なら、コマンドの中の `cd` で動く前の `cwd` を基準にできる。成功したときだけ渡したいなら `after_tool` にする。最初の編集より前に必ず読ませたいなら、文脈では間に合わないので `Deny` の理由で伝える。
- **長さに上限がある。** Claude Code は約 10,000 字、Codex は既定で約 2,500 トークンを超えると、全文は渡らない。Codex は `additionalContextLimit` で上げられる。
- **`claim` のキーに本文を入れる。** 文書を書き換えたら、もう一度渡る。
- **`scope="agent"` にする。** サブエージェントには、親に渡した文脈が見えない。
- Cursor・Copilot・Antigravity には `Compacted` が無い。足すなら `forget` に `agents=("claude", "codex")` を付ける。圧縮の後の渡し直しはできない。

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
