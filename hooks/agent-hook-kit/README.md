# agent-hook-kit

AI コーディングツールのフックを、型付きの Python で 1 回書いて複数のツールで動かすための道具。ツールごとの JSON の読み書き、失敗時の扱い、1 ファイルへのビルドと登録の生成を引き受ける。できたフックの依存は、[宣言した外部ライブラリ](#外部ライブラリを使う)のほかは標準ライブラリだけで、使う側にこのパッケージは要らない。

**0.x の間は、版の間の互換性を約束しない。** 版を固定して使う（[入れ方](#入れ方)）。変更は [CHANGELOG.md](CHANGELOG.md)。

対応は Claude Code・Codex・Cursor・GitHub Copilot・Antigravity・Kilo Code。実機で確かめたのは、`BeforeTool` の `Deny`（Claude Code・Copilot CLI）と `AddContext`（Claude Code）だけ。

## 入れ方

要るのはフックを書く側だけで、Python 3.11 以上と [uv](https://docs.astral.sh/uv/) を使う（`pip` でも、下の `"agent-hook-kit[build] @ ..."` をそのまま渡せば入る）。PyPI には無く、このリポジトリのタグ `agent-hook-kit-v<版>` から入れる。タグの無い版もあるので、[タグの一覧](https://github.com/fdshg693/AI-agent-compat/tags)から選ぶ。

**Python のプロジェクトでなければ、`uvx` で動かす。** 環境は汚れない。

```sh
KIT="git+https://github.com/fdshg693/AI-agent-compat@agent-hook-kit-v0.4.0#subdirectory=hooks/agent-hook-kit"
uvx --from "agent-hook-kit[build] @ $KIT" agent-hook-kit --version
uv run --no-project --with "agent-hook-kit @ $KIT" --with pytest python -m pytest tests   # フックのテスト
```

**`pyproject.toml` があれば、開発用の依存にする。** 以後は `uv run agent-hook-kit ...` と `uv run python -m pytest` で動く。

```sh
uv add --dev "agent-hook-kit[build] @ $KIT" pytest
```

`build` の extra は `ruff` の版を 1 つに固定している（整形の結果を揃えるため）。プロジェクトの `ruff` と版が合わずに解決できないときは、ビルドだけ `uvx` にし、開発用の依存は extra 無しの `agent-hook-kit` にする。型検査とテストはそれで足りる。

## 始め方

以下の `agent-hook-kit` は、上のどちらかの形で呼ぶ。フックを置くリポジトリの直下で実行する。

```sh
agent-hook-kit init    # ひな形を書く。既にあるファイルは上書きしない
agent-hook-kit build   # agent_hooks/generated/ に、ツールごとの 1 ファイルとカタログを作る（成功すると何も表示しない）
agent-hook-kit run protect_generated --agent codex --write generated/a.py   # 試しに 1 回動かす
```

ひな形は、`generated/` への書き込みを止めるフックとそのテスト。`body.py` を書き換えるか、`hooks/` にフォルダを足して自分のフックにする。

## 配る

`generated/` はコミットし、整形やリンタの対象から外す。CI では `agent-hook-kit build --check` で、作り直し忘れを見つける。使う側へは、次のどちらかで入れる。

- `skill-tools hooks install --source local --repo <このリポジトリ> --agent claude,codex protect_generated`（[skill-tools](https://github.com/fdshg693/AI-tools/tree/main/skill-tools) が要る。`init` が書く `registry/repo-hooks.yaml` からカタログを探す）
- `agent-hook-kit snippet protect_generated --agent claude` が出す JSON を、設定ファイルへ手で貼る（コピーするファイルは標準エラーに出る）。このコマンドは何も書き換えない

自分のリポジトリだけで使うフックは、コピーせずに `generated/` の中のファイルを直接登録できる。`agent-hook-kit snippet protect_generated --agent claude --in-place` が、git リポジトリの直下から見たパスで JSON を出す。コピーし忘れによるずれが無くなる。`seed_files` のあるフックと Kilo Code では使えない（決まった場所に置かないと動かないため）。

### 登録のずれを見つける

`agent-hook-kit check-registrations` は、この git リポジトリの登録を今のビルドと比べ、ずれがあれば直すコマンドと一緒に出して終了コード 1 で終わる。`build --check` と一緒に CI で使える。登録は手書きでも `skill-tools` で入れたものでもよい。

見るのは、`generated/` か、各ツールのフックのフォルダ（`.claude/hooks/` など）の中のファイルを起動する登録。

- **ビルドにあるフック**: ファイルの有無と中身、イベント・matcher・`timeout` などの値、`python3` と `uv` のどちらで起動するか、[ファイルが無いときにツールを止めるかどうか](#失敗したとき)。コマンドの文字列の全体は比べない
- **ビルドに無いフック**: 自分で書いたものとみなし、ファイルがあるかだけを見る
- Kilo Code は登録が無いので、`.kilo/plugin/` に置いたファイルを比べる

どこにも登録していないフックは、誤りにしない。登録が外れたことにも気づきたいフックは `--require <フック ID>` で指定する。どれか 1 つのツールに登録があれば通る。

読むのは、`snippet` が貼り先として示す JSON と、`.claude/settings.local.json`、`.github/hooks/` の直下のほかの JSON だけ。ホームの設定や `.codex/config.toml` の登録と、フックを無効にする設定は見ない。

## 書き方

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

このモジュールを `hook.yaml` に書くと、ツールごとの入口はビルドが作る。変数の名前は `hook`、ID は `hook.yaml` と同じにする。

- `None` は「判断しない」。許可の意味ではなく、ツールの普段の確認に任せる。
- 戻り値の注釈には、実際に返す応答だけを書く。注釈と本体のずれは型検査（mypy・pyright）が見つける。
- 一度に 2 つ以上を返すときは、応答をタプルにする（`return Ask("..."), AddContext("...")`。注釈は `tuple[Ask | AddContext, ...] | None`）。
- ツールを絞る関数には、`agents=("claude", "codex")` を付ける。ほかのツールでは無いものとして扱い、登録も応答の検査もしない。
- 同じイベントに関数を複数登録できる。文脈はつなげて渡し、`Deny` が出たらそれだけを返して残りの関数は呼ばない。

## イベントと応答

| 登録                              | 受け取る型          | 固有の項目                                                                                                           |
| --------------------------------- | ------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `@hook.session_start()`           | `SessionStart`      | `source`                                                                                                             |
| `@hook.session_end()`             | `SessionEnd`        | `reason`                                                                                                             |
| `@hook.prompt_submit()`           | `PromptSubmit`      | `prompt`                                                                                                             |
| `@hook.before_tool(tools=...)`    | `BeforeTool`        | `tool_name`・`kind`・`tool_input`・`tool_use_id`・`paths`・`files`・`command`・`command_cwd`                         |
| `@hook.after_tool(tools=...)`     | `AfterTool`         | 上に加えて `outcome`（`succeeded` / `failed` / `unknown`）・`result`・`error`                                        |
| `@hook.stop()`                    | `Stop`              | `continued`（前回の `Continue` で続いた応答か）・`last_message`                                                      |
| `@hook.subagent_start()`          | `SubagentStart`     | `agent_type`（`Explore` など、ツールが付けた種類の名前）。文脈はサブエージェントに届く                               |
| `@hook.subagent_stop()`           | `SubagentStop`      | `agent_type`・`continued`・`last_message`（サブエージェントの最後の返答）。`Continue` はサブエージェントを続けさせる |
| `@hook.compacted()`               | `Compacted`         | 固有の項目は無い。会話の圧縮が終わった。前に渡した文脈は、モデルに残っていないとみなす                               |
| `@hook.question()`                | `Question`          | `text`。ユーザーに質問して待っている。答えの前に動く                                                                 |
| `@hook.permission_request()`      | `PermissionRequest` | `tool_name`・`target`（コマンド・パス・URL）・`message`。許可を待っている。ここから答えることはできない              |
| `@hook.native("claude", "Event")` | `NativeEvent`       | `name`。共通のイベントや応答に無いものを、ツールの名前のまま扱う。応答は `NativeOutput`（生の JSON）                 |

どのイベントにも `agent`・`session_id`・`cwd`・`subagent`（`yes` / `no` / `unknown`）・`subagent_id`・`parent_session_id`・`folders`（開いているフォルダ。Cursor と Antigravity だけ）・`transcript_path`・`raw` がある。分からない値は `None`。`tools` は `read`・`write`・`shell`・`other` から選び、省くとすべてのツールが対象になる。どのツール名が当たるかは、`agent-hook-kit snippet` が出す matcher で分かる。MCP のツールは、ファイルを書くものも `other` になる。

`paths` の要素は `path`・`operation`（`read` / `write` / `delete`）・`certain`・`is_folder` を持つ。`files` は、そこからフォルダを除いたもの（まだ無いファイルは残る）。

- `path` は、`cwd` を基準にした絶対パス。`..` は畳んであり、シンボリックリンクは解決していない（`link/../a` のような書き方では、OS が開くファイルと違うことがある）。区切り文字は OS のもの。まだ無いファイルのこともある
- パッチは、ファイルごとに 1 つずつになる。移動は、元の `delete` と先の `write`
- `write` のツールだけを受ける関数では、`certain` は常に `True`

応答の可否。× を返すと、送らずにエラーとして扱う（`on_error` に従う）。

<!-- support-table: tests/test_readme.py がコードの表と比べる -->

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

`SessionEnd` は、Antigravity と Kilo Code に無い。`PromptSubmit` は Antigravity に無い。`Question` と `PermissionRequest` は Cursor に無く、`PermissionRequest` は Antigravity にも無い。`SubagentStart` と `SubagentStop` は Antigravity と Kilo Code に無い。`Compacted` は Cursor・Copilot・Antigravity に無い。無いイベントの関数は呼ばれず、ビルドが警告する。

### ツールごとの違い

- **`BeforeTool` の文脈は、実行の前には届かない。** 届く時点と、関数が動く時点はツールで違う。

  | ツール          | 関数が動く時点 | 文脈が届く場所                                     |
  | --------------- | -------------- | -------------------------------------------------- |
  | Claude Code     | 実行の前       | ツールの結果の横（次のモデル呼び出し）             |
  | Codex           | 実行の前       | 次のモデル呼び出し。結果との前後は未確認           |
  | Cursor・Copilot | **実行の後**   | ツールの結果の直後。拒否・失敗した呼び出しには無い |
  | Kilo Code       | **実行の後**   | ツールの結果の末尾。拒否・失敗した呼び出しには無い |
  | Antigravity     | 実行の前       | 次のモデル呼び出しの直前。ファイルに貯めて渡す     |

- **Cursor・Copilot・Kilo Code では、拒否も確認もしない `before_tool` の関数は、実行の後（`postToolUse`・`tool.execute.after`）に動く。** 関数を分けるかどうかは戻り値の注釈で決まる。`Deny`（または `Ask`）と `AddContext` の両方を返す関数はビルドエラーになるので、2 つに分ける。注釈が `None` だけの関数も後に動くが、`on_error="deny"` のフックでは前に動く。
- **Copilot の `preToolUse` は、フックの起動に失敗しただけで操作を止める**（`python3` が無いなど）。`Deny` か `Ask` を注釈に書いた関数か、`on_error="deny"` があるときだけ登録される。
- **Copilot の `Ask` は、cloud agent と autopilot では拒否になる。**
- **`Question` と `PermissionRequest` の元のイベントは、ツールで違う。** Copilot はどちらも `notification` から作るので、分かるのは文面だけ。Claude Code は、質問とプランの承認でも `PermissionRequest` を出す（`tool_name` で見分ける）。
- **サブエージェントの開始と終了は、数が合うとは限らない。** Claude Code は、圧縮などの内部の処理が終わったときにも、開始なしに `SubagentStop` を出す。`agent_type` が空のものは、キットが関数に渡さない。`--agent` で起動したセッションではそのエージェントの名前が入り、見分けられない。
- **Copilot では、サブエージェントの終わりに `Stop` も動く。** 先に子の `session_id` で `Stop`、次に親の `session_id` で `SubagentStop` が来る。`subagent_id` はどちらも同じ。
- **Cursor の `SubagentStart` は受け取るだけで、`SubagentStop` には `subagent_id` が無い。** どちらも文書だけに基づき、実機では確かめていない。
- **`Compacted` は、圧縮が終わった後だけを表す。** メインでもサブエージェントでも動き、`subagent_id` で見分ける。圧縮の直前のイベントしか無いツール（Cursor・Copilot）は対応しない。圧縮が取りやめになることがあるため。ここから文脈は足せない。
- **Claude Code の `Compacted` は、`SessionStart`（`source` が `compact`）から作る。** `PostCompact` では `TellUser` の文が捨てられるため。`session_start` の関数もあれば、同じ 1 回の起動で、書いた順に両方が動く。`registrations` に `SessionStart` の matcher を自分で書くときは、`compact` を含める。Codex は `PostCompact`、Kilo Code は `session.compacted` から作る（Kilo Code は実機では確かめていない）。
- **`Stop.last_message` は、Copilot と Antigravity では transcript の末尾から読む。** 参照したときに初めて読む。Kilo Code では[宣言](#kilo-code-に問い合わせる値)が要る。Cursor では `None`。
- **`Continue` には上限がある。** Cursor は既定で 5 回、Copilot は連続 8 回。Antigravity の `Stop` は裏の処理が残っていても動く（`fullyIdle` で見分ける）。
- **Cursor の `SessionStart` は待たれない。** 最初の応答に文脈が間に合うとは限らない。サブエージェントかどうかも分からない（`unknown`）。
- **Cursor は `.cursor/hooks.json` を Agents Window で使う場合だけに対応する。** 端末版は同じファイルを読むが、入力の形と失敗時の扱いが違う。
- **Cursor は `.claude/settings.json` のフックも実行する。** 二重に動かないよう、Claude Code 用の成果物は Cursor から起動されると何もしない（`CURSOR_VERSION` があり `CLAUDECODE` が無いとき）。Cursor でも使うなら Cursor 用を入れる。Copilot CLI も同じ。
- **端末版の `grok`（Grok Build）では、このキットで作った Claude Code 用のフックは 1 つも動かない。`on_error="deny"` のフックによる保護も効かない。** `grok` も `.claude/settings.json` と `~/.claude/settings.json` のフックを実行するが、入力の形が違って正しく判断できないので、`GROK_HOOK_EVENT` があれば何もせずに終わる。`grok` は Claude Code の Bash から起動すると `CLAUDECODE` を引き継ぐので、Copilot CLI・Cursor と違い `CLAUDECODE` があっても終わる。`grok` 用のフックは作れない。`grok` 2.0.25 の文書に基づき、実機では未確認。
- **Copilot のペイロードにはイベント名が無い。** キーの形から推定する。登録は camelCase のイベント名だけに対応する。
- **Copilot の `view`・検索・`apply_patch` と、Cursor の `Grep`・`StrReplace`・`ApplyPatch` の引数名は、公式文書に無い。** パスが読めなければ「判断できない」として `on_error` に従う。検索だけは、読めないと `cwd` 全体とみなす。
- **Kilo Code の `SessionStart` は、そのセッションの最初の発言で動く。** Kilo を起動し直すと、続きのセッションでも動く。`Stop` は、中断やエラーの後と、サブエージェントの終わりにも動く。
- **Kilo Code では、何も返さない関数を待たない。** 対象は発言とバスのイベントで、届いた順に 1 つずつ動く。15 秒で次へ進むが、フックは止めない（10 分で止める）。ツールの前後の関数と、文脈を返す関数は待ち、15 秒で打ち切る。
- **Kilo Code の `native` は、バスのイベント（`permission.asked` など）を受けるだけ。** 応答は返せない。
- **Codex には読み取り専用のツールが無い。** `tools=("read",)` だけでは一度も呼ばれない。`("read", "shell")` にして、`paths` の推定を使う。
- **`paths` の `certain` が `False` のものは、シェルのコマンドからの推定。** 拾うのは `cat`・`grep` などの読み取りだけで、漏れがある。拾う形と拾わない形は[使い方スキルの表](../../_plugin/agent-compat-tools/skills/writing-agent-hooks/references/api.md#シェルのコマンドから拾うパス)にある。シェルからの書き込みは拾わない。拒否の根拠にすると抜け道になる。
- **検索の `paths` は、探す範囲。** フォルダのこともある。シェルの `rg foo .` も同じ。ファイルだけを見るなら `event.files` を使う。検索ツール（Claude Code の `Grep`・`Glob` など）で関数を呼ばないなら、`before_tool`・`after_tool` に `searches=False` を付ける。シェルの検索には効かない。`tools` を省くか `other` を含めると、登録は全部のツールのままで、呼ばれてから外す。
- **成否が `unknown` になるもの。** Codex の MCP 以外と、Kilo Code のシェル。失敗したコマンドも成功と同じ形で届く。Kilo Code では、失敗したツールの `AfterTool` は動かない。
- **`session_id` は、サブエージェントの中では、Claude Code と Codex が親の ID。** Copilot・Antigravity・Kilo Code は子の ID で、Cursor は未確認。Copilot の `SubagentStart`・`SubagentStop` は例外で、親の ID になる。状態を保存するキーには `subagent_id` も使う。

### ツール固有のイベント・応答・値

1 つのツールにしか無いものにも型がある。そのツールのパッケージから import する。

| ツール      | イベント（`@hook.on(<型>)`）                                      | 応答                                                                                | 引数と結果を読む関数                                                                                        |
| ----------- | ----------------------------------------------------------------- | ----------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Claude Code | `ClaudeCwdChanged`・`ClaudePromptExpansion`・`ClaudeNotification` | `ClaudeAllowWithInput`（実行前）、`ClaudeReplaceResult`・`ClaudeFeedback`（実行後） | `claude_read`・`claude_read_result`・`claude_web_fetch_result`・`claude_skill`・`claude_allow_with_command` |
| Codex       | `CodexInterrupt`                                                  | —                                                                                   | —                                                                                                           |
| Antigravity | `AntigravityModelCall`・`AntigravityStopped`                      | —                                                                                   | `antigravity_asks_review`                                                                                   |
| Kilo Code   | `KiloSessionChanged`・`KiloSessionDeleted`・`KiloAnswered`        | —                                                                                   | `kilo_root_session`・`kilo_headless`                                                                        |

- `@hook.on(A, B)` のように、複数の型を 1 つの関数で受けられる。共通のイベントのデコレータと重ねるときは、`on` を一番上に書く。
- 応答は、共通のイベントの関数から返す。ほかのツールもビルドするフックでは、その関数に `agents=("claude",)` を付ける。付けないとビルドエラーになる。
- **`ClaudeAllowWithInput` は、ユーザーへの確認を省く。** Claude Code は、引数の書き換えを許可と一緒にしか受け取らない。確認を残すなら `Ask` と組にして返す。
- 読む関数は、別のツールの呼び出しなら `None` を返す。
- `KiloSessionChanged` は、1 回の発言の間に何度も届く更新のたびに Python を起動する。終わりだけでよければ `KiloSessionDeleted` を使う。
- `KiloSessionChanged.pid` は Kilo 本体の PID。フックの親プロセスをたどらなくてよい。
- `kilo_headless(event)` は、`kilo run` のように人に聞けない実行なら `True`、分からなければ `None`。
- 型の無い値が要るときは、`claude_payload(event)` などが返す生ペイロード（`TypedDict`）か、`@hook.native("claude", "Event")` を使う。Kilo Code の生ペイロードは、Kilo の形ではなくキットの橋渡しが作る形になる。

### Kilo Code に問い合わせる値

次の 2 つは、Kilo への問い合わせが増えるので、使う関数に `@kilo_needs(...)` を付ける。付けた関数が動くイベントでだけ問い合わせる。

```python
@hook.stop()
@kilo_needs("root_session", "last_message")
def done(event: Stop) -> None:
    root = kilo_root_session(event)  # 一番上の親の id と cwd。自分が一番上なら自分
    print(root.id if root else event.session_id, event.last_message)
```

付けずに読むと例外になり、テストでも `error` で分かる。Kilo が答えなければ `None`。ほかのツールでは宣言は無視され、`kilo_root_session` は `None` を返す。

### 1 回だけ渡す

同じ文を何度も渡さないための記録。`agent_hook_kit.state` から import する。

```python
from agent_hook_kit.state import Once


@hook.before_tool(tools=("read", "write"))
def add_rule(event: BeforeTool) -> AddContext | None:
    once = Once(hook.id, event, scope="agent")
    return AddContext(RULE) if once.claim("rule") else None


@hook.compacted()
def forget(event: Compacted) -> None:
    Once(hook.id, event, scope="agent").reset()
```

- `claim(key)` は、そのキーで初めてのときだけ `True` を返す。フックが同時に動いても、`True` になるのは 1 つだけ。文が変わったら渡し直すなら、キーに文のハッシュも入れる。
- **`claim` するのは、実際に渡すものだけにする。** `claim` した後に文字数の上限などで切った文は、もう渡らない。
- `scope="agent"` は、メインとサブエージェントを 1 つずつ別に記録する。文脈を渡すならこちらを使う。サブエージェントには、親に渡した文脈が見えない。Cursor はサブエージェントかどうかが分からないので、`session_id` だけで分ける。
- `scope="session"` は `session_id` ごとに記録する。サブエージェントも親の ID になる Claude Code と Codex では、親と共有する（[ツールごとの違い](#ツールごとの違い)）。
- `reset()` は、同じ `scope` の記録だけを消す。サブエージェントの圧縮で呼んでも、親の `agent` の記録は残る。`Compacted` の無いツールでは、圧縮の後に渡し直せない。
- 記録できないとき（`session_id` が無い、どのサブエージェントか分からない、書き込めない）は、`claim` が毎回 `True` を返す。回数の制限や拒否の根拠には使わない。
- 置き場所は一時フォルダの下で、環境変数 `AGENT_HOOK_KIT_STATE` にフォルダを指定すると変わる。14 日間新しい記録が増えなかったものは、次に新しい記録を作るときに消える。
- `HookTester` は、テスターごとに別の場所（`tester.state_folder`）を使う。`agent-hook-kit run --payload` は普段の場所を使うので、同じペイロードの 2 回目は渡らない。

数を数える、値を覚えるといった状態は扱わない。

### フックではないコマンド

できたファイルを、人や別のプロセスが引数付きで起動するときの入口。

```python
@hook.command("--sound")
def sound(command: Command) -> int | None:
    print("played")  # 標準出力はそのまま出る
    return 0  # 終了コード。None は 0
```

`python3 <できたファイル> --sound a b` で動き、`command.args` は `("a", "b")`、`command.agent` はどのツール用のファイルかを表す。例外は終了コード 1 になり、`on_error` は関係しない。登録していない引数で起動すると、フックとして動く。

Claude Code 用のファイルは、Copilot CLI や Cursor の中から起動すると、コマンドでも何もしない（[ツールごとの違い](#ツールごとの違い)）。`grok` のシェルから起動したコマンドは動く見込み（シェルには `GROK_HOOK_EVENT` が渡らない。実機では未確認）。

## ビルド

### `hook.yaml`

`<package>/hooks/<フック ID>/hook.yaml` に置く。

```yaml
id: protect_generated # フォルダ名と同じ
description: 生成物への直接編集を止める
module: agent_hooks.hooks.protect_generated.body # 必須。hook を定義したモジュール
agents: # 作るツール
  claude: {}
  codex:
    registration_defaults: # 任意。関数から導いた登録のすべてに足す値
      timeout: 10
    registration_overrides: # 任意。イベントごとに足す値。registration_defaults より優先する
      PreToolUse:
        additionalContextLimit: 10000
  cursor:
    registrations: # 任意。書くと、関数から導いた登録の代わりに使う
      - event: preToolUse
        matcher: Write
        timeout: 5
```

`agents` に書けるのは `claude`・`codex`・`cursor`・`antigravity`・`copilot`・`kilo`。Kilo Code だけは、Python のファイルと、それを呼ぶ TypeScript のプラグインの 2 つができる。`.kilo/plugin/` に両方を置けば動き、登録は要らない（`registrations` と `registration_*` も書けない）。

登録するイベントと matcher は、デコレータと `tools` から決まる。`timeout` などを足すだけなら `registration_defaults` と `registration_overrides` を使う。関数を足したときに登録も増える。

- `registration_overrides` のイベント名は、そのツールの登録に出る名前で書く（`agent-hook-kit snippet` で分かる）。導いた登録に無い名前はエラーになる。
- `matcher` は `registration_overrides` にだけ書け、導いた matcher を置き換える。`event` はどちらにも書けない。
- `registrations` と一緒には書けない。

`registrations` を書くと、そこに無いイベントの関数は呼ばれない。受けるイベントが 1 つも登録に無い関数は、ビルドが警告する。matcher の中身までは比べないので、matcher が狭くて呼ばれない関数は見つからない。

ほかに `distributable`・`requires_tools`・`seed_files`（初回だけ置く設定ファイル）を書ける。

### 外部ライブラリを使う

標準ライブラリで足りるなら使わない。使うと、フックを動かす端末に `uv` が要る。`hook.yaml` のツールごとの欄に宣言した分だけを import できる。

```yaml
agents:
  claude:
    runner: uv-script # `uv run --script` で起動する
    dependencies: ["pyyaml>=6"] # 成果物の先頭に PEP 723 のブロックとして入る
```

自分のリポジトリの uv プロジェクトにしか無いパッケージは、`runner: uv-project` と `project_imports: [<import 名>]` で宣言する（`uv run --project` で起動する。ほかのリポジトリでは動かないので `distributable: false` も要る）。

- ビルドがフックのモジュールを import するので、トップレベルで import するライブラリは、ビルドする環境にも入れる。関数の中で import すれば要らない。
- Kilo Code では使えない。プラグインは `python3` で起動する。
- `uv-project` は、git リポジトリの直下を uv プロジェクトとして起動する。

### `agent-hook-kit.toml`

| キー                          | 意味                                                                                                     |
| ----------------------------- | -------------------------------------------------------------------------------------------------------- |
| `package`（必須）             | フックのパッケージのフォルダ                                                                             |
| `hooks`・`generated`          | `hook.yaml` を探すフォルダと、生成先。パッケージからの相対パス。生成先の余分なファイルは消える           |
| `min_python`                  | できたフックが動く Python の下限。既定は `3.11` で、それより前は指定できない                             |
| `build`・`check`              | `sourcemap.json` に載せる再ビルドのコマンド。リポジトリの直下で動く形にする                              |
| `source_prefix`・`kit_source` | 設定ファイルがリポジトリの直下に無いときの、そこまでのパス。キットが同じリポジトリにあるときの、そのパス |
| `generated_by`                | 生成物の先頭に書く、生成元のパス。既定はこの設定ファイル                                                 |

### エラーになるもの

- 応答の表で × の応答を、戻り値の注釈に書いた。注釈が無い
- Cursor・Copilot・Kilo Code で、1 つの関数が `Deny`（`Ask`）と `AddContext` の両方を返す
- Antigravity で文脈を足すのに、`registrations` に `PreInvocation` が無い
- `on_error="deny"` なのに、拒否できるイベントで呼ばれない。どのイベントでも呼ばれない
- 1 ファイルにまとめると壊れる書き方。`from pkg import module` のようにモジュールを import せず、使う名前を import する。別のモジュールと同じトップレベルの名前を付けない
- `min_python` より新しい構文、[宣言していない外部ライブラリ](#外部ライブラリを使う)の import

`module` に書いたモジュールは、ビルドのときに import される。トップレベルに副作用を置かない。

## 失敗したとき

| `on_error`       | 関数の例外、読めない入力、必要な項目の欠落                   |
| ---------------- | ------------------------------------------------------------ |
| `"pass"`（既定） | 素通しにする                                                 |
| `"deny"`         | ツールの実行前とプロンプト送信なら拒否し、ほかは素通しにする |

**`"deny"` でも、時間切れと、起動前の失敗は、必ず止まるとは限らない**（`python3` が無い、フックのファイルが無いなど）。どれもフックの中のコードが動く前か、止められた後に起きる。Python が `min_python` より古いときと、読み込みの途中の例外は、ビルドが入れた判定が `on_error` に従って終わらせる。ただし、古い Python が読めない構文（3.9 での `match` など）がファイルにあると、判定も動かず構文エラーで終わる。例外は Kilo Code で、プラグインが呼び出しの失敗と時間切れ（15 秒）に気づけるので、これらも拒否する。

**登録したフックのファイルが無いと、ツールが全部止まることがある。** `python3` は、ファイルが無いと終了コード 2 で終わる。Claude Code・Codex・Cursor はこれを拒否とみなし、Copilot の `preToolUse` は 0 以外をすべて拒否する。

- `"pass"` のフックでは、`snippet` と `skill-tools`（0.36.0 以降）が、止めない終わり方をするコマンドで登録する。フックは動かず、Claude Code などでは失敗として表示される。Copilot では debug のログにしか残らない。
- `"deny"` のフックと、0.4.0 より前の `snippet` で登録したフックは止まる。AI もシェルや編集を使えなくなるので、別の端末でファイルを元の場所に戻すか、設定ファイルから登録を消す。この状態は [`check-registrations`](#登録のずれを見つける) で見つかる。
- 登録はファイルをコピーした後に足し、消すときは登録から消す。

- 必要な項目の欠落で呼ばれなくなるのは、`before_tool` と `prompt_submit` の関数だけ。`after_tool` は、パスが読めないと `paths` が空のまま呼ばれる。
- 知らないイベントは、`"deny"` でも素通しにする。
- 「判断しない」は無出力。Antigravity だけは毎回 JSON を返す（`PreToolUse` は `{"decision": "allow"}`。普段の確認は残る）。
- 終了コードは常に 0（[コマンド](#フックではないコマンド)を除く）。フックの本体の `print` と子プロセスの標準出力は標準エラーへ回すので、JSON は壊れない。
- 理由は標準エラーに 1 行で出る。環境変数 `AGENT_HOOK_KIT_LOG` にフォルダを指定すると、`<フック ID>.jsonl` に実行ごとの記録を足す。ペイロードの値は書かないが、例外の文面とスタックトレースは入る。

## テスト

```python
from agent_hook_kit.codex import CODEX
from agent_hook_kit.testing import HookTester

from agent_hooks.hooks.protect_generated.body import hook


def test_generated_files_are_protected(tmp_path):
    tester = HookTester(hook, CODEX, cwd=tmp_path)
    result = tester.before(tester.samples.write("generated/a.py", "x"))
    assert result.deny_reason
    assert result.error is None
```

`HookTester` は、ツールが実際に送る形のペイロードを作ってフックに渡し、出力の JSON から `deny_reason`・`ask_reason`・`context`・`continue_reason` を読み取る。どれも無いことは `no_opinion` で確かめる（`output is None` は Antigravity で成り立たない）。`before` は、文脈が後から届くツールでは、その段階まで続けて送る。ほかに `after`・`prompt`・`session_start`・`session_end`・`stop` と、生のペイロードを送る `send`、コマンドを動かして終了コードを返す `command` がある。

- 関数の中の例外はテストに届かず、`error` に入る。`on_error="deny"` のフックは、壊れていても `deny_reason` が付くので、`error` も確かめる。
- `tester.samples` は、そのツールの名前と引数で呼び出しを作る（`read`・`write`・`edit`・`shell`）。Codex には `read` が無く、`ValueError` になる。ほかの呼び出しは `ToolCall(<ツール名>, <引数>)` で作る（`agent_hook_kit.testing` から import する）。
- ツールの定数は `agent_hook_kit.<ツール>` にある（`CLAUDE`・`CODEX`・`CURSOR`・`COPILOT`・`ANTIGRAVITY`・`KILO`）。
- リポジトリの直下で `python -m pytest` を実行する。`pytest` だけでは、フックのパッケージを import できない。

ツールのペイロードの形は公式文書と公開ソースに基づき、実機で確かめたのは一部だけ（冒頭）。Kilo Code では Python の側だけを試すので、プラグインは実際に読み込んで確かめる。

## できないこと

- **Cline のフック。** 標準入力の JSON を受け取るコマンドのフックが無い。
- **操作の自動許可（`allow`）と、ツールの引数・結果の書き換えを、共通の応答で返すこと。** ツールごとに効き方が違う。Claude Code には[固有の応答](#ツール固有のイベント応答値)がある。ほかのツールでは `@hook.native` で受け、`NativeOutput` で生の JSON を返す（形は検査されない）。
- **Python 以外で書くこと。** Kilo Code の TypeScript もビルドが作る。
- **置き場所へのコピーと、設定ファイルへの登録。** [配る](#配る)の方法を使う。

## 開発

決まりは [AGENTS.md](AGENTS.md)。

```sh
just --justfile agent-compat/hooks/agent-hook-kit/justfile test
just --justfile agent-compat/hooks/agent-hook-kit/justfile typecheck
```
