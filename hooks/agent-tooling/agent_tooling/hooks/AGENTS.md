## `hooks/` — 複数シナリオの注入フック

ネイティブ discovery が拾わないネスト `AGENTS.md` と、Claude Ruleを触ったパスへ注入するフック、およびAIエージェントのセッションを登録・一覧するフックを、独立した scenario として実装・配布するソースとビルド成果。

各エージェントツール自体の Hooks 仕様を調べるときは [REFERENCES.md](REFERENCES.md)。

### 編集してよい場所

- `core/` — ツール非依存のパス正規化・コマンド解析・glob照合・注入文の組み立て
- `scenarios/` — 配布・登録のメタデータ `hook.yaml` と、`agent-hook-kit` で書いたフックの本体 `body.py`、フックごとの入力・探索の処理、seed
- `../notify/` — 端末種別ごとの通知（音・視覚通知）。フックの本体から呼ぶ共通処理で、約束事は [../notify/AGENTS.md](../notify/AGENTS.md)
- `build/build.py` — ビルドの起動口。ビルダーの本体は [agent-hook-kit](../../../agent-hook-kit/AGENTS.md#ビルドの契約) の `agent_hook_kit/build/`、このパッケージの設定は [`agent-hook-kit.toml`](../../agent-hook-kit.toml)

`generated/` は生成物。手編集しない。`generated/sourcemap.json`（配布ファイルの行範囲 → 元のソースの行、再ビルドのコマンド。形式は [generated/README.md](generated/README.md)）は skill-tools の `hooks upstream` が読む契約で、形を変えるなら `SOURCEMAP_SCHEMA_VERSION`（`schemaVersion`）を上げる。ソースまたは `.claude/rules/` を変えたら `just --justfile agent-compat/hooks/agent-tooling/justfile generate`（lefthook も同じ入力変更で再生成する）。`nested_agents_md` は `AGENTS.md` だけを読み、`scoped_rules` は `.claude/rules/**/*.md` だけを読む。入力を相互に fallback させない。`agent_sessions` はファイルを読まず、開始/終了/CWD変更を `core/sessions.py` のレジストリ（env `AGENT_SESSIONS_DIR`、既定はユーザー単位）へ適用するだけで、コンテキストを注入しない。

### フックを足す

[agent-hook-kit](../../../agent-hook-kit/README.md) で書く。書き方はこの 1 通りで、標準入力や生の JSON を自分で扱うと `tests/test_hook_rules.py` が失敗する（[agent-tooling の「守ること」](../../AGENTS.md#守ること)）。

1. `scenarios/<id>/body.py` に `hook = Hook("<id>")` と関数を書く。ツールごとの違いは、`nested_agents_md` の `SETTINGS` のように `event.agent` で引く設定にする
2. `scenarios/<id>/hook.yaml` に `module: agent_tooling.hooks.scenarios.<id>.body` と `agents` を書く。登録は関数から導かれる。`timeout`・`statusMessage` などの値や matcher を変えるだけなら `registration_defaults`・`registration_overrides` を、対象のツールやイベントを自分で決めるときだけ `registrations` を書く
3. 「1 回だけ」の記録は、自分で書かずに `agent_hook_kit.state` の `Once` を使う。文脈を渡すなら `scope="agent"` にし、`@hook.compacted` で `reset()` する。実際に渡すものだけを `claim` する（長さの上限があるなら `core/new_texts.py`）。付け外しする印や数は対象外（`notify` の `marks.py`、`common/long_run_state.py`）
4. 触ったファイルだけを見るなら `event.files`、検索したフォルダも見るなら `event.paths` を使う
5. テストは `agent_hook_kit.testing.HookTester` で書き、ビルドする

エージェントを足すときは、`hook.yaml` の `agents` に足し、`body.py` の設定にそのツールの値を足す。

### Claude 専用フック

旧 `.claude/hooks/*.py` の11本（`block_large_read` / `inject_env_vars` / `long_run_collector` / `long_run_statement_collector` / `task_tracker_session` / `summarize_read` / `summarize_webfetch` / `translate_prompt` / `recommend_skills` / `skill_usage_tracker` / `skill_enquete_stop`）も scenario として扱う。

- 書き方は「フックを足す」と同じ。`hook.yaml` の `agents` は `claude` だけ。ツールの引数と結果は、`agent_hook_kit.claude` の関数（`claude_read` など）で読む
- フックどうしで共有する処理（`aim_client`・`long_run_state`・`skill_enquete_state`・`skill_frontmatter`・`env`）は `common/` に置く。`common/` はキットを import しないので、イベントは渡さず、読み取った値を渡す
- `HOOK_LOG` の記録は `with debug_log(hook.id) as log:` で書く。`inject_env_vars` は、環境変数の値を記録にもユーザーへの表示にも出さない
- パスは `hooks/common/paths.py` に従う。フック自身の `config/<id>.yaml`・`.env`・`state/`・`logs/`・`alert.wav` は `hook_dir()`（配置されたファイルの隣。`.claude/hooks/` に置けば従来と同じ場所）、プロジェクト側（`.claude/tasks/`、スキルの roots）は `resolve_project_dir(cwd)`（`CLAUDE_PROJECT_DIR` → イベントの `cwd` → git top level → cwd）
- `stop_alert` の音・視覚通知の実装は `../notify/`（OS ごとのバックエンド。Windows はポップアップ、macOS は通知センター、それ以外は何もしない）。`stop_alert` の本体（`scenarios/stop_alert/body.py`）は `STOP_ALERT_*`・`.env`・`alert.wav` の場所・通知ヘルパーの場所・Windows の通知状態のディレクトリ（`STOP_ALERT_STATE_DIR` → `%LOCALAPPDATA%\agent-tooling\notify`）を解決して引数で渡すだけ。音・窓を出す前に `notify_suppression()` でポップアップのボタンで選んだスヌーズ（音も窓も止める）・消音（音だけ止める）を判定し、`enabled` に合成してログに `suppressed` を残すのも本体。macOS で同じセッションの通知を置き換えるには `ClaudeNotify.app` のビルドが要る（[../notify/AGENTS.md](../notify/AGENTS.md)）
- 子プロセスで自分を再実行するもの（`stop_alert` のポップアップ）は `__file__` ではなく `sys.argv[0]` を使い、受ける側はキットの `@hook.command("--popup")` で書く。インライン先の `if __name__ == "__main__":` は消えるため。`--popup` の引数は `text seconds project session_id state_dir`（後ろから省略可、空文字は未指定）
- リポジトリ構造前提のもの（`recommend_skills` / `skill_usage_tracker` / `skill_enquete_stop`）は `distributable: false`。非stdlib依存は `runner: uv-script` + `dependencies`（`skill_usage_tracker`）か `runner: uv-project` + `project_imports`（`recommend_skills`）で宣言する
- 生成物には Copilot CLI・Cursor・`grok` の判定が入る（「ビルド契約」）。Claude 専用フックだけでなく、共通 5 本（`nested_agents_md`・`scoped_rules`・`agent_sessions`・`notify`・`agent_mailbox`）の Claude 版にも入る。`kilo:stop_alert` は Kilo 用なので入らない
- テストは `../../tests/claude_hooks/`。振る舞いは生成物を一時 `<project>/.claude/hooks/` にコピーして stdin JSON で流す
- `stop_alert` は Kilo でも動く。本体は Claude Code と同じ `scenarios/stop_alert/body.py`。Kilo の `notify` と重なるので、どちらか一方だけ入れる。`alert.wav`・`.env`・`logs/` は `.kilo/plugin/` に置く

### `hook.yaml`

scenario ごとの配布・登録メタデータ。ビルドが検証し、ファイルの一覧と合わせて `generated/catalog.json` に集約する（形式は [generated/README.md](generated/README.md)）。リポジトリ直下の `repo-hooks.yaml` がカタログの所在を指し、`skill-tools` はそこから読む。

```yaml
id: nested_agents_md # = ディレクトリ名
description: 1行の説明
module: agent_tooling.hooks.scenarios.nested_agents_md.body # 必須。hook を定義した本体
distributable: true # 既定 true。false はこのリポジトリへの自己インストール専用
requires_tools: [aim] # 任意。repo-tools.yaml のキー（存在しなければビルドエラー）
agents:
  claude:
    runner: python # python（既定）/ uv-script（dependencies 必須）/ uv-project（distributable: false 必須）
    project_imports: [yaml] # runner: uv-project のときだけ。残してよい非stdlib import
    registrations: # 任意。省くと本体の関数から導く。kilo は書かない（配置だけで有効）
      - event: PreToolUse
        matcher: Read|Edit|Write|Bash # 任意（CwdChanged のように非対応なら省略）
        timeout: 10 # ツール別に許可されたキーのみ
      - event: SessionStart
        matcher: compact
    seed_files: # 任意。初回だけ置く設定テンプレート
      - source: config.example.yaml # scenario ディレクトリ相対
        path: config/nested_agents_md.yaml # インストール先ディレクトリ相対
  codex:
    registration_defaults: # 任意。導いた登録のすべてに足す値（registrations とは一緒に書けない）
      timeout: 10
    registration_overrides: # 任意。イベントごとの値。matcher も書ける
      PreToolUse:
        additionalContextLimit: 4000
  kilo: {}
```

- 配布ファイル（`files` / `main`）は書かない。`agents` と置き場所の規約から決まる（Kilo の `main` は TS）。
- `registrations` に `command` / `args` / `type` / `commandWindows` / `hooks` は書けない。コマンド文字列は配置先に依存するので installer が組み立てる。
- 許可キー: claude `event matcher timeout statusMessage async`、codex `event matcher timeout statusMessage additionalContextLimit async`、cursor・antigravity・copilot `event matcher timeout`（Copilot は `timeout` を `timeoutSec` の別名として読む）。増やすときは `agent_hook_kit/build/hook_specs.py` の `REGISTRATION_KEYS` を更新する。

### 検証コマンド

```text
just --justfile agent-compat/hooks/agent-tooling/justfile test
just --justfile agent-compat/hooks/agent-tooling/justfile rules-check
just --justfile agent-compat/hooks/agent-tooling/justfile generate-check
```

Cline は stdin JSON の command hook が無いので生成対象に出さない。GitHub Copilot は `nested_agents_md`・`scoped_rules` を作らない（ネストした `AGENTS.md`・`CLAUDE.md` と `.claude/rules/` を Copilot が自分で読む）。Kilo だけプラグイン形（薄い TS が隣の Python を spawn）。scenario ごとに TS + Python の 2 ファイルで、TS はビルドが作る。

worktree で流しても、`build.py` は隣にある `agent-hook-kit` とフックのソースを使う（アンブレラの venv の editable はメインのチェックアウトを指すので、起動口が検索パスの先頭に入れている）。テストは venv のものを使うので、worktree では `PYTHONPATH` の先頭に、その worktree の `agent-tooling` と `agent-hook-kit` を入れる。

### ビルド契約

[agent-hook-kit の「ビルドの契約」](../../../agent-hook-kit/AGENTS.md#ビルドの契約)に従う。成果物の形、平坦化で禁止される書き方、Copilot CLI・Cursor・`grok` の判定、`generated/` から消えるファイルはそこにある。

### 配置は skill-tools

lefthook もこのディレクトリの作業も、各ツールの hooks.json / 慣例ディレクトリへはコピーしない。配置と登録は `skill-tools hooks install`（[tools/skill-tools/docs/hooks.md](../../../../../tools/skill-tools/docs/hooks.md)）が `generated/catalog.json` を読んで行う。登録するイベント・matcher・オプションの正本は各 `scenarios/<id>/hook.yaml` で、コマンド文字列（配置先パス・runner）は installer が組み立てる。ソースの `body.py` ではなく `generated/` を配置・実行する。

- 他プロジェクト: `skill-tools hooks install --agent <agent> <hook-id>`（配置先・登録ファイルの既定表は [tools/skill-tools/docs/hooks.md](../../../../../tools/skill-tools/docs/hooks.md)）
- このリポジトリ: 入れるフックはアンブレラの `.claude/skill-tools.hooks.yaml`（gitignore。サンプル `.claude/skill-tools.hooks.example.yaml` をコピーして編集）の `hooks.install` で選び、リポジトリ直下で `just hooks-install`（`skill-tools hooks sync`）。フックの中身を変えたら `just hooks-update`。成果物は gitignore
- 全体の流れと設計判断: [maintenance/docs/hook-distribution.md](../../../../../maintenance/docs/hook-distribution.md)

各ツール固有の注意（登録内容そのものは `hook.yaml` を見る）:

- Codex: `nested_agents_md` と `scoped_rules` は `.codex/hooks.json` の同じ matcher に2 commandとして並ぶ。`additionalContextLimit` は hooks.json 側のキー。`.codex/hooks.json` の定義・並び順を変えたら（`notify` の追加・`hooks update` を含む）Codex の `/hooks` で信頼し直す（信頼状態は `config.toml` の `[hooks.state]`）
- Claude Code: `permissionDecision` を返すのは、拒否する `protect_generated`・`block_large_read` と、コマンドの書き換えに許可が要る `inject_env_vars` だけ。`CwdChanged` は matcher 非対応なので `hook.yaml` に書かない
- Cursor: `postToolUse` の matcher は `Shell|Read|Write|Grep|Delete`（Shell だけに落とさない）。command はプロジェクトルート相対
- Antigravity: 同じスクリプトを `PreToolUse`（必ず `decision` を返す）と `PreInvocation`（文脈を渡す）の両方に登録する。渡し方は `injectSteps[].systemMessage.systemMessage`
- GitHub Copilot: 登録は camelCase のイベント名（`sessionStart` など）。camelCase 名のペイロードには**イベント名が入らない**ので、キットがフィールドの形で判別する。PascalCase 名で登録したときの Claude 互換のペイロードは受けない。サブエージェント内のイベントには `agentId`・`parentAgentId` が付き、`sessionId` はサブエージェントの ID になる。`preToolUse` は非 0 終了・クラッシュで呼び出しを拒否する（fail-closed）ので、拒否が目的の `protect_generated` だけが登録する。ほかのフックは無出力で常に exit 0。Copilot はリポジトリの `.claude/settings.json` の `hooks` も読むので、Claude 用フックを文字列の `command` で登録すると Copilot でも（`agent: claude` として、PascalCase のペイロードで）走る。`command` + `args` 形式では Copilot が `args` を捨てて `python3` だけを起動し、ペイロードを Python のコードとして読んで失敗し、引数に真偽値などを含むツール（`grep` の `-n: true` など）を拒否する。そのため Claude Code 用の登録には `"bash": "exit 0"`・`"powershell": "exit 0"` を足してあり、Copilot はそちらを動かして何もしない（`skill-tools` 0.36.0 以降で入れ直した登録だけ）。文字列の `command` で登録されて起動しても、生成物の Copilot CLI の判定で何もせずに終わる（「ビルド契約」）
- Kilo: TS はキットの橋渡し（`agent_hook_kit/kilo/bridge.ts`）からビルドが作る。フックごとの TS は書かない

#### protect_generated（生成物への直接編集の拒否）

編集したファイルから上へたどって見つかる `.agents/protect-generated.json` をすべて読み、当たったファイルへの編集を拒否して、直すソースと再生成のコマンドを伝える。書式は `scenarios/protect_generated/body.py` の docstring。設定はコミットし、どのツールでも同じものを使う（配置先ごとの seed にすると、コピーがツールの数だけでき、git に載らない）。

- ファイル全体が生成物のものだけを書く。一部だけが生成の `README.md` などは書かない
- **止めるのは編集ツールだけ。** シェルからの書き込みは止まらない。再生成もそのまま動く
- 設定が壊れていると、そのフォルダの下の編集をすべて拒否する。設定ファイル自体の編集は通す
- 競合の解消などで直接編集したいときは、`PROTECT_GENERATED_DISABLE=1` を付けてツールを起動する
- 不具合はそのツールの編集をすべて止める。使うリポジトリにだけ入れ、グローバルには入れない

#### agent_sessions（開始/終了/CWD変更の登録）

`agent_sessions` は注入せず、開始でエントリ作成・終了で削除・CWD変更で更新を、env `AGENT_SESSIONS_DIR`（既定はユーザー単位。Windows=`%TEMP%\agent-sessions`、POSIX=`$XDG_RUNTIME_DIR`→`$XDG_CACHE_HOME`→`~/.cache`）配下のレジストリへ適用するだけ。1 artifact がペイロードで分岐する。

- Claude: `SessionStart` / `CwdChanged` / `SessionEnd`（**無出力**）
- Codex: `SessionStart` / `SessionEnd`（**無出力**。CWD変更イベントは無く開始時CWDを保持）
- Cursor: `sessionStart` / `sessionEnd`（CWDは `workspace_roots[0]`。クラウドでは発火しない）
- Antigravity: 初回 `PreInvocation`（`invocationNum==0`）を疑似開始、`Stop`（`fullyIdle`）を疑似終了、`PreToolUse`（`run_command` の `args.Cwd`）でCWD更新。PreToolUseは `{"decision":"allow"}`、Stop/PreInvocationは `{}`
- GitHub Copilot: `sessionStart`（`source` が `resume` でも開始）/ `sessionEnd`（**無出力**。CWD変更イベントは無く開始時CWDを保持）。サブエージェントのイベントは無視。PID は取れない（Copilot の PID の環境変数が無く、親は呼び出しごとのシェル。Windows では短命の `python.exe` のシムになることもある）ので `pid_source: "unknown"` で登録し、TTL に任せる
- Kilo: `KiloSessionChanged`（`session.created` / `session.deleted` / `session.updated`。`pid_source: "host"`、`session.idle` は終了扱いしない）

#### notify（ユーザーの操作が要るときの通知）

`notify` は注入せず、ユーザーの操作が要るイベントでセッション単位の通知を出し、応答したイベントで消す。`agent_sessions` と同じく 1 artifact がペイロードのイベント名で分岐する。どのイベントで出す・消すか・文言は `scenarios/notify/body.py`、投稿・削除・整形は `../notify/`（`notify_post`／`notify_remove`／`format_title`）。通知の identifier はセッション ID で、同じセッションの通知は最新の 1 件だけ残る。

- Claude: 出す＝`PreToolUse`（`AskUserQuestion`・`ExitPlanMode`）/ `PermissionRequest`（`AskUserQuestion`・`ExitPlanMode` を除く。`PreToolUse` と同時に発火し、同じ identifier の投稿が macOS で取り消し合って表示されないため。除く集合は `PreToolUse` の matcher と揃える）/ `Notification`（`elicitation_dialog|elicitation_url_dialog`）/ `Stop`、消す＝`UserPromptSubmit` / `PostToolUse`（同じ matcher）/ `SessionEnd`（同期。ヘルパーを 2 秒で打ち切る）。それ以外は `async: true`。**無出力**（`UserPromptSubmit` の stdout はコンテキストに入る）
- Codex: 出す＝`PreToolUse`（`^request_user_input$`）/ `PermissionRequest` / `Stop`（`<proposed_plan>` を含めばプラン確認待ち）、消す＝`UserPromptSubmit` / `PostToolUse`（同じ matcher）/ `Interrupt`・`SessionEnd`（同期・`timeout: 3`。ヘルパーを 2 秒で打ち切る）。それ以外は `async: true`（codex の許可キーに `async` を足し、skill-tools の `catalog.py` も同じ変更で受け付ける）。**無出力で常に exit 0**（Codex は exit 2 を Stop・UserPromptSubmit・PreToolUse のブロックとして扱う）。ヘルパーは `CodexNotify.app`
- Kilo: 出す＝`session.status` の idle（ルートのみ。本文は最後のアシスタント発言）/ `permission.asked` / `question.asked`、消す＝`permission.replied`・`question.replied`・`question.rejected` / `chat.message`・`session.deleted`（ルートのみ。子の `chat.message` はサブエージェントの起動）。セッションの親と最後の発言は `@kilo_needs("root_session", "last_message")` で橋渡しに調べさせる。橋渡しはイベントを 1 本の列で順に処理し（`asked` → `replied` が入れ替わらないように）、Kilo を待たせない。ヘルパーは `KiloNotify.app`
- Antigravity: 出す＝`PreToolUse`（`ask_question`）/ `Stop`（`fullyIdle` のときだけ。`NO_TOOL_CALL`＝完了で、同じ会話で先に `write_file` が `args.ArtifactMetadata.RequestFeedback` でプランの確認を求めていたら 📋 プラン確認待ち。`ERROR`・`MAX_*`＝停止の通知。本文は `transcriptPath` の最後の `PLANNER_RESPONSE`）、消す＝`PostToolUse`（`ask_question`）/ `PreInvocation`（このフックが通知を出した印のファイルがあるときだけ）/ `Stop`（`USER_CANCELED`）。許可待ちに当たるイベントが無いので許可待ちは対象外。サブエージェント（`conversationId` ≠ `rootConversationId`）のイベントは無視し、identifier は `rootConversationId`。キャンセルでは Stop が来ないので、❓ は次の入力（`PreInvocation`）まで残る。`async` が無く全部同期なので、ヘルパー・osascript を 2 秒で打ち切る（`timeout: 5`）。**常に JSON を 1 つ出して exit 0**（PreToolUse は `{"decision":"allow"}`、それ以外は `{}`。Stop で `continue` を返さない）。ヘルパーは `AntigravityNotify.app`
- GitHub Copilot: 出す＝`notification`（`permission_prompt` は 🔐 許可待ち、`elicitation_dialog` は ❓ 質問。本文は `message`）/ `agentStop`（✅ 完了。本文は `transcriptPath` の `events.jsonl` の、トップレベルに `agentId` の無い最後の `assistant.message`）、消す＝`userPromptSubmitted`・`postToolUse`（このフックが通知を出した印のファイルがあるときだけ。ツールごとの呼び出しを軽く保つ）/ `sessionEnd`。`agent_idle` は `agentStop` と同じターンで重なるので使わない。サブエージェントの `agentStop`・`userPromptSubmitted`・`sessionEnd` は無視し、`notification`・`postToolUse` は `parentAgentId` に寄せる（サブエージェント内の許可待ちも親セッションの通知になる）。identifier は `sessionId`。`notification` 以外は同期なので、ヘルパー・osascript を 2 秒で打ち切る（`timeout: 5`）。**無出力で常に exit 0**（`agentStop` で `decision` を返さない）。`notification` は cloud agent では発火しない。ヘルパーは `CopilotNotify.app`
- 対応は macOS（`ClaudeNotify.app` 等のヘルパーが無いと、出すのは osascript になり、消すことはできない）と WSL（Windows のトースト通知。Tag で置き換え・削除する）。Windows などは何もしない
- Claude の Stop は `stop_alert` と重なる。両方は入れない（Windows は `stop_alert`、macOS は `notify` を使う）

#### agent_mailbox（セッション開始時の依頼・返信のお知らせ）

[agent-mailbox](../../../../../tools/agent-mailbox/README.md) の受信箱を 1 会話に 1 回だけ取り、この環境宛の依頼・返信・着手中の依頼があれば知らせる。設定の読み込み・場所の判定・取得・文面は `scenarios/agent_mailbox/`、イベントの受け方とヘッドレスの判定は同じフォルダの `body.py`。端末ごとの設定（`~/.config/agent-mailbox/config.toml`）が要るので、グローバルに入れて使う。

| ツール      | イベント                                              | 出し方                                                                | 動かさない場合                                                                                      |
| ----------- | ----------------------------------------------------- | --------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Claude      | `SessionStart`（`startup`・`resume`・`clear`）        | `systemMessage`（ユーザー）と `additionalContext`（AI）               | `CLAUDE_CODE_SESSION_ATTENDED` が `0`。変数が無い版だけ `CLAUDE_CODE_ENTRYPOINT` が `sdk-` で始まる |
| Codex       | 同上（最初の入力を送った時に動く）                    | 同上                                                                  | `transcript_path` の 1 行目の `payload.source` が `exec`                                            |
| Antigravity | `SessionStart`                                        | `injectSteps[].systemMessage.systemMessage`（AI だけ）。無ければ `{}` | サブエージェント（`conversationId` ≠ `rootConversationId`）。`agy -p` は見分けられない              |
| Kilo        | `chat.message`（橋渡しがセッションごとに 1 回へ絞る） | `output.parts` に `synthetic: true` のテキストを足す（AI だけ）       | `parentID` がある。`permission` の `question` が `deny`（`kilo run`）                               |

- `AGENT_MAILBOX_DISABLE=1` でどのツールでも止まる。無人で起動する側が渡す（`agentflow` の `agy` コアなど）。判定に使う値が読めなければ対話とみなして知らせる
- 起動を止めない。常に exit 0 で、通信は名前解決を含めて 4 秒で打ち切り、再送しない。未設定の端末では何も出さない
- サーバーには、リポジトリ・サブモジュール・ブランチと、フォルダ（`cwd`）・worktree のルート（`root`）を実パスで送る。git の外や bare リポジトリでは `root` が `null`。イベントがフォルダを渡さなければ、フックのプロセスの現在地で代用せず、`cwd`・`root` の項目ごと送らない（サーバーはフォルダの条件を無視して、余分に知らせる）。パスの正規化と、宛先に合うかの判定はサーバーだけが行う
- 後回し（`snooze`）の期限が来た依頼（サーバーが `snoozed_until` を付けたもの）は、未着手でも着手中でも、見出しを「後回しにした依頼（期限が来ました）」にする。隠している間のものは、サーバーが返さない
- トークンの失効と設定の誤りだけをユーザーに 1 行で知らせる（Antigravity・Kilo では AI に伝言を頼む）。通信・サーバー・git の失敗は、配置したフックの隣の `logs/agent_mailbox.log` に残すだけ
- 届いた件名・本文は `<mailbox-text>` で囲み、囲みに似た文字列と見えない文字を除く。囲みの外に出すのは、1 行にした送信元・宛先（依頼と返信のそれぞれ）と受信可能時刻だけ。人間宛と受信待ちのものは、件数も出さない（何を知らせるかはサーバーが決める）。文面は 4,000 文字・5 件までで、入らない依頼は途中で切らずに丸ごと省く
- 設定・場所の判定・文字の除去・宛先と受信可能時刻の出し方は CLI と同じ規則を持つ（[フックとそろえている規則](../../../../../tools/agent-mailbox/README.md#フックとそろえている規則)）。片方を変えたら、もう片方と両方のテストを変える

レジストリの場所（`AGENT_SESSIONS_DIR`）と形式は [agent-compat/hooks/agent-tooling/README.md](../../README.md#agent-sessions) を参照。一覧は [agent-live](../../../../sessions/agent-live/README.md)。

### テスト

`just --justfile agent-compat/hooks/agent-tooling/justfile test`（実エージェントは起動しない）。

テストでは `COPILOT_CLI`・`CLAUDECODE`・`GROK_HOOK_EVENT` を環境から外す（`tests/conftest.py` の autouse fixture と `tests/claude_hooks/conftest.py` の `HOOK_ENV_VARS`）。Copilot CLI と `grok` の判定のテスト（`tests/claude_hooks/test_copilot_guard.py`・`test_builder.py`）は、これらを明示的に足して流す

- 探索結果がソースと generated で一致すること
- generated の shebang の次がエントリ docstring であること、`from .` / `from agent_tooling.` / 非 stdlib import が残っていないこと（`test_generated_matches_builder_contract`。lefthook の `generate-check` と二重にしない）
- `catalog.json` が `hook.yaml` に一致し、参照ファイルが実在すること、生成物が最新であること（`test_builder.py`）。`hook.yaml` の検証・seed コピー・PEP 723・インライナーの拒否条件は、ビルダーのある `agent-hook-kit` のテストで固定する
- `nested_agents_md`・`protect_generated` は、`HookTester` で本体を、stdin JSON で生成物を試す（`test_adapters.py`・`test_codex_parity.py`・`test_protect_generated.py`）。Kilo の TS は node で本物の Python とつなぐ（`tests/kilo/nested_agents_md.test.mjs`）
- フックのモジュールが、ツールとの JSON のやり取りを自作していないこと（`test_hook_rules.py`）
- `notify`・`stop_alert` は、本体が import した `../notify/` の関数を差し替え、`HookTester` でイベントごとの呼び出しと内容を検証する（`test_notify_adapters.py`・`claude_hooks/test_claude_only_hooks.py`）。Kilo の `notify` は node で本物の Python とつなぐ（`tests/kilo/notify.test.mjs`）
- `agent_sessions` は `AGENT_SESSIONS_DIR` を一時ディレクトリへ差し替え、6ツール分の start/cwd/end でファイル作成・更新・削除と `pid_source` を検証する（`test_agent_session_adapters.py`。Kilo の TS は `tests/kilo/agent_sessions.test.mjs`、レジストリ本体は `test_sessions_registry.py`）
- `agent_mailbox` は`HookTester` の本体を手元の模擬サーバーにつないで 4 ツール分の出力を検証する（`test_agent_mailbox.py`。Kilo の TS は `tests/kilo/agent_mailbox.test.mjs`）
