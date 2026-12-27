# Step 1 調査: 6 ツールのフック契約（2026-12-26 時点）

前半が横断の表と採否、後半がツール別の詳細（出典つき）。詳細は、知識スキル・既存アダプタ・公式文書・公開ソースを読んだもので、**実機では確かめていない**。設計を左右する次の点だけは、一次情報を直接読み直して確認した。

- Codex は未知のキーがあると出力全体を捨てる（`deny_unknown_fields`）。`ask`・単独の `allow` は未対応。出力の検査コードは `rust-v0.179.0`（手元の版）と `main` で同じ
- Cursor の `preToolUse` は `ask` を強制しない。許可系のフックは不正な JSON で操作を止める。Claude Code の設定（`~/.claude/settings.json` を含む）を既定で読む
- Antigravity の `PreToolUse` の `decision` は任意（省略は `allow`）。終了コード 2 を含む非 0 はすべて素通し
- Kilo は `tool.execute.before` の後に、元の `args` でツールを実行する（その場の変更だけが効く）

## 横断の表

「—」は無し。( ) は代用。

### イベント

| 共通の型             | Claude                              | Codex              | Cursor                              | Copilot                             | Antigravity                      | Kilo                             |
| -------------------- | ----------------------------------- | ------------------ | ----------------------------------- | ----------------------------------- | -------------------------------- | -------------------------------- |
| `SessionStart`       | `SessionStart`                      | `SessionStart`     | `sessionStart`                      | `sessionStart`                      | `SessionStart`                   | (`chat.message` の初回)          |
| `SessionEnd`         | `SessionEnd`                        | `SessionEnd`       | `sessionEnd`                        | `sessionEnd`                        | —                                | —                                |
| `PromptSubmit`       | `UserPromptSubmit`                  | `UserPromptSubmit` | `beforeSubmitPrompt`                | `userPromptSubmitted`               | —                                | `chat.message`                   |
| `BeforeTool`（拒否） | `PreToolUse`                        | `PreToolUse`       | `preToolUse`                        | `preToolUse`                        | `PreToolUse`                     | `tool.execute.before`            |
| `BeforeTool`（文脈） | `PreToolUse`                        | `PreToolUse`       | (`postToolUse`)                     | (`postToolUse`)                     | (`PreToolUse` + `PreInvocation`) | (`tool.execute.after`)           |
| `AfterTool`          | `PostToolUse`・`PostToolUseFailure` | `PostToolUse`      | `postToolUse`・`postToolUseFailure` | `postToolUse`・`postToolUseFailure` | `PostToolUse`                    | `tool.execute.after`（成功だけ） |
| `Stop`               | `Stop`                              | `Stop`             | `stop`                              | `agentStop`                         | `Stop`                           | (`session.status` の idle)       |

### 応答

○ = 共通の応答として出せる、× = ビルドでエラーにする。

| 応答                                | Claude     | Codex        | Cursor               | Copilot                     | Antigravity                        | Kilo                      |
| ----------------------------------- | ---------- | ------------ | -------------------- | --------------------------- | ---------------------------------- | ------------------------- |
| `BeforeTool` → `Deny`               | ○          | ○            | ○                    | ○                           | ○                                  | ○（TS が throw）          |
| `BeforeTool` → `Ask`                | ○          | × 実行される | × 強制されない       | ○ cloud・autopilot では拒否 | ○                                  | ×                         |
| `BeforeTool` → `AddContext`         | ○ 結果の横 | ○            | ○ 実行後・結果の直後 | ○ 実行後・結果の後          | ○ 次のモデル呼び出しの前           | ○ 結果の末尾              |
| 1 つの関数で `Deny` と `AddContext` | ○          | ○            | × 別イベント         | × 別イベント                | ○                                  | ○                         |
| `AfterTool` → `AddContext`          | ○          | ○            | ○                    | ○                           | × `overwriteResult` の代用は未検証 | ○ MCP は `content` に足す |
| `SessionStart` → `AddContext`       | ○          | ○            | ○ 待たれない         | ○                           | ○                                  | ○                         |
| `PromptSubmit` → `AddContext`       | ○          | ○            | ×                    | × 出典が食い違う            | —                                  | ○                         |
| `PromptSubmit` → `Deny`             | ○          | ○            | ○                    | × 出典が食い違う            | —                                  | × 見え方が未確認          |
| `Stop` → `Continue`                 | ○          | ○            | ○ 既定 5 回まで      | ○ 8 回まで                  | ○                                  | ×                         |

### 失敗時（ツール実行の前）

| 状況           | Claude | Codex                    | Cursor     | Copilot    | Antigravity | Kilo（TS しだい）    |
| -------------- | ------ | ------------------------ | ---------- | ---------- | ----------- | -------------------- |
| 無出力・終了 0 | 通す   | 通す                     | 通す       | 通す       | 通す        | 通す                 |
| 不正な JSON    | 通す   | 通す                     | **止める** | 通す       | 通す        | 通す（既存 TS）      |
| 終了コード 2   | 止める | 止める（標準エラー必須） | 止める     | 止める     | **通す**    | —                    |
| その他の非 0   | 通す   | 通す                     | 通す       | **止める** | 通す        | 通す（既存 TS）      |
| 時間切れ       | 通す   | 通す                     | 通す       | 通す       | 通す        | 本体に時間切れが無い |

## 採否

**共通の型に入れる**: 上の 6 イベント。応答は `None`（判断しない）・`AddContext`・`Deny`・`Ask`・`Continue`。共通の項目は、セッション ID（Codex は親の ID、Copilot は子の ID になるので、サブエージェントの ID も別に持つ）、cwd、ツールの種類（読む・書く・シェル・その他）と元の名前、触るパスの一覧、シェルのコマンド、サブエージェントかどうか（Cursor は判別できないので「不明」を持つ）、生ペイロード。

**入れない**（ツール固有のイベント・応答として、型付きの生ペイロードで扱う）

| もの                                         | 理由                                                                                                                                  |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| 許可の明示（`allow`）                        | 意味が 4 通り。確認を省く（Claude）、エラー（Codex）、通常の確認に回す（Antigravity）、不明（Cursor）。「判断しない」は `None` で表す |
| 入力の書き換え                               | 全体の置換（Claude）と浅いマージ（Antigravity）があり、引数の名前もツールごとに違う                                                   |
| ツール結果の差し替え                         | 対象（MCP だけ等）も形もツールごとに違う                                                                                              |
| ユーザーへの表示                             | Antigravity の `systemMessage` はモデル向けで、Claude と逆                                                                            |
| 許可要求・通知・サブエージェントの開始と終了 | 揃うツールが半分ほど                                                                                                                  |

**実行部が守ること**（素直に書くと拒否が消える、または全操作が止まる組み合わせへの対策）

1. 終了コードは常に 0。拒否は JSON で返す（終了コード 2 は Antigravity で素通し、非 0 は Copilot で拒否）
2. 標準出力には JSON を 1 つだけ書く。フックの本体が動く間の標準出力は標準エラーへ逃がす（余計な `print` 1 つで、Cursor は操作を止め、Codex は `Stop` をエラーにする）
3. 出力は、イベントごとに許されたキーだけにする（Codex は未知のキー 1 つで拒否ごと捨てる。`continue:false` を拒否と一緒に返しても同じ）
4. 拒否の理由が空なら、既定の文を入れる（Codex は空の理由の拒否を無効にする）
5. `Stop` には文脈を足せない（Claude は会話が続き、Codex は出力が無効になる）
6. 時間切れと、フックの起動前の失敗（`python3` が無い等）は、フックの中では防げない。「失敗したら止める」が効くのは例外と不正な入力まで。登録側の設定（Claude の `onFailure`、Cursor の `failClosed`）は `skill-tools` が受け付けるキーに無い

---

# ツール別の詳細

## Claude Code / Codex フック契約表(2026-12-26時点)

**出典の略号**(行番号は本日取得時点)

- `CS` / `CR`: `skills/plugins/cc-knowledge/skills/writing-hooks/` の `SKILL.md` / `hooks.md`
- `XK` / `XR`: `skills/plugins/ai-tools-knowledge/skills/codex-hooks/` の `SKILL.md` / `references/hooks.md`
- `AT`: `agent-compat/hooks/agent-tooling/`
- `CH`: https://code.claude.com/docs/en/hooks.md(生Markdownの行)
- `XD`: https://developers.openai.com/codex/hooks (本文抽出後の行)
- `XS`: https://github.com/openai/codex/tree/main/codex-rs の `hooks/src/` 以下。**mainブランチのソース**で、リリース版と同じとは限らない(XD:1087も同旨)。XSだけが根拠の項目は「main」と付記した。

実機での動作確認はしていません。

### A. イベント名

| 共通概念         | Claude Code                                                         | Codex                                                                                                                                                                  |
| ---------------- | ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| セッション開始   | `SessionStart`(CH:41)                                               | `SessionStart`(XD:613)。開いた時ではなく最初の入力時に発火(AT `agent_tooling/adapters/codex/agent_mailbox.py:6`)                                                       |
| セッション終了   | `SessionEnd`(CH:75)                                                 | `SessionEnd`。メインスレッドのみ。30分アイドルでも発火(XD:650-654)                                                                                                     |
| プロンプト送信   | `UserPromptSubmit`                                                  | `UserPromptSubmit`                                                                                                                                                     |
| ツール前         | `PreToolUse`                                                        | `PreToolUse`                                                                                                                                                           |
| ツール後(成功)   | `PostToolUse`                                                       | `PostToolUse`                                                                                                                                                          |
| ツール失敗       | `PostToolUseFailure`(CH:50)                                         | **none**。Bashの非0終了は `PostToolUse` に来る(XD:851-853)。その他の関数ツールは失敗時に発火しない(main: `core/src/tools/registry.rs:1345`)。apply_patch失敗時は未確認 |
| 応答終了         | `Stop`。APIエラーは `StopFailure`、中断は `Interrupt`(CH:3121-3123) | `Stop`。中断は `Interrupt`(XD:1069)                                                                                                                                    |
| サブエージェント | `SubagentStart` / `SubagentStop`                                    | 同名                                                                                                                                                                   |
| 許可要求         | `PermissionRequest`                                                 | `PermissionRequest`。承認が必要な時だけ(XD:793-796)                                                                                                                    |
| 通知             | `Notification`                                                      | **none**(XD:397-411の一覧に無い)                                                                                                                                       |

### B. 入力JSONキー

| 項目                         | Claude Code                                                                                                                       | Codex                                                                                                                                                             |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| セッションID                 | `session_id`(CH:814)                                                                                                              | `session_id`。サブエージェント内では**親のID**(XD:455)                                                                                                            |
| cwd                          | `cwd`                                                                                                                             | `cwd`。ローカルのツールでは、呼び出しごとの実行cwdが入りうる(main: `events/pre_tool_use.rs:30-32`)                                                                |
| イベント名                   | `hook_event_name`                                                                                                                 | `hook_event_name`                                                                                                                                                 |
| ツール名 / 引数 / 呼び出しID | `tool_name` / `tool_input` / `tool_use_id`。`PermissionRequest` に `tool_use_id` は無い(CH:2428)                                  | 同名(XD:728-730)。`PermissionRequest` に `tool_use_id` は無い(XD:804-809)                                                                                         |
| ツール結果                   | `tool_response`。組み込みツールは構造化オブジェクト(CH:2561, 2622)。失敗イベントは `error`(文字列)と `is_interrupt`(CH:2690-2691) | `tool_response`。MCPは呼び出し結果(XD:869)。Bashとapply_patchは**文字列**(main: `core/src/tools/context.rs:444, 571`)                                             |
| サブエージェント判定         | `agent_id` の有無。`agent_type` だけなら `--agent` のメインでも付く(CH:829-830)                                                   | `agent_id` / `agent_type`。ツール系・許可・プロンプトでは任意キー(main: `hooks/schema/generated/*.input.schema.json`)。`Stop` / `SessionStart` のスキーマには無い |
| トランスクリプト             | `transcript_path`。書き込みが遅れうる(CH:816)。`SubagentStop` は `agent_transcript_path` も(CH:2975)                              | `transcript_path`(**null可**、形式は非安定。XD:456, 469)。`SubagentStop` は `agent_transcript_path`(null可)                                                       |
| プロンプト本文               | `prompt`                                                                                                                          | `prompt`(XD:976)                                                                                                                                                  |
| Stopループ判定               | `stop_hook_active`。連続8回で強制終了(CH:3131-3133)                                                                               | `stop_hook_active`(XD:1045)。回数上限は未確認                                                                                                                     |
| 最終応答                     | `last_assistant_message`                                                                                                          | `last_assistant_message`(null可、XD:1046)                                                                                                                         |
| 開始 / 終了理由              | `source` / `reason`                                                                                                               | `source` / `reason`(常に `other`、XD:660)                                                                                                                         |
| 固有                         | `permission_mode`(一部イベントのみ)、`prompt_id`、`effort`                                                                        | `turn_id`、`model`、`permission_mode`                                                                                                                             |

### C. ツール名と引数

| 操作                 | Claude Code                                                                                                                            | Codex                                                                                                                                                                                                                                             |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 読む                 | `Read`: `file_path` str、`offset` / `limit` number(CH:2104-2106)                                                                       | **専用ツール無し**。通常はシェル経由(AT `adapters/codex/nested_agents_md.py:11-14`)                                                                                                                                                               |
| 作成                 | `Write`: `file_path` str、`content` str(CH:2084-2085)                                                                                  | `apply_patch`: `command` str(パッチ全文。XD:730)                                                                                                                                                                                                  |
| 編集                 | `Edit`: `file_path`、`old_string`、`new_string` str、`replace_all` bool(CH:2093-2096)                                                  | 同上                                                                                                                                                                                                                                              |
| シェル               | `Bash`: `command` **str**、`description`、`timeout`(**ms**)、`run_in_background`(CH:2034-2037)。Windowsは `PowerShell` もある(CH:2065) | `Bash`: `command` **str**。unified execの `exec_command` も `Bash` として届き、引数 `cmd` は `command` に変換される(main: `core/src/tools/handlers/unified_exec/exec_command.rs:415-425`)。`write_stdin` では `PreToolUse` を再実行しない(XD:441) |
| 検索                 | `Glob`: `pattern`、`path`。`Grep`: `pattern`、`path`、`glob`、`output_mode`、`-i`、`multiline`(CH:2114-2128)                           | 専用ツール無し。シェル経由。`WebSearch` はフック対象外(XD:439)                                                                                                                                                                                    |
| サブエージェント起動 | `Agent`: `prompt`、`description`、`subagent_type`、`model`                                                                             | `spawn_agent`(matcherは `Agent` も可。XD:438)。引数は未確認                                                                                                                                                                                       |
| 質問                 | `AskUserQuestion`: `questions[]`                                                                                                       | `request_user_input`: `questions[]`(AT `adapters/codex/notify.py:49, 61-66`)                                                                                                                                                                      |

**パス**

- Claudeの `Read` / `Write` / `Edit` の `file_path` は、フック実行前に必ず絶対パスになる。Windowsでは `\` 区切り(公式hooksページ「PreToolUse input」)。`Glob` / `Grep` の `path` が常に絶対かは未確認。
- Codexはパッチ内の文字列そのまま。既存アダプタは相対ならcwd基準で解決し、絶対も受ける(AT `agent_tooling/core/scoped.py:29-38`)。

**パッチ形式**(main: `apply-patch/src/parser.rs` 冒頭の文法)

```
*** Begin Patch
*** Add File: <path>        （以降の行は +）
*** Update File: <path>     （任意で *** Move to: <path>、@@、+/-/空白の行）
*** Delete File: <path>
*** End Patch
```

1回の呼び出しに複数ファイルが入りうる。

### D. イベント別の応答

`HSO` は `hookSpecificOutput` の略。`hookEventName` が必須です。

#### PreToolUse

| 応答             | Claude Code                                                                           | Codex                                                                                                                                   |
| ---------------- | ------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| 判断なし         | 空出力 + exit 0                                                                       | 同じ                                                                                                                                    |
| allow            | `HSO.permissionDecision:"allow"`。deny / askルールは上書きできない(CR:215)            | **単独のallowはエラー扱い**で、ツールは続行(main: `engine/output_parser.rs:456-460`)。`updatedInput` 併用時のみ有効(XD:783-785)         |
| deny             | `HSO.permissionDecision:"deny"` + `permissionDecisionReason`(理由はClaudeへ。CH:2220) | 同じ形。**空でない理由が必須**で、無いとdenyが無効(main: `output_parser.rs:464-471`)。旧形 `{"decision":"block","reason"}` も可(XD:746) |
| ask              | `"ask"` 対応(`"defer"` もある)                                                        | **未対応**。フック失敗となりツールは**続行**(XD:787-789)                                                                                |
| 文脈追加         | `HSO.additionalContext`。ツール結果の横に付き、次のモデルリクエストで届く(CH:2222)    | `HSO.additionalContext`(XD:756)。ツール結果との順序は未確認                                                                             |
| 入力書き換え     | `HSO.updatedInput`。入力**全体を置換**。allowまたはaskと併用(CH:2221)                 | `"allow"` + `updatedInput`。Bash / apply_patchは文字列 `command` 必須(XD:781)                                                           |
| ユーザー向け     | `systemMessage`                                                                       | `systemMessage`(警告表示)                                                                                                               |
| `continue:false` | ターン終了。呼び出し自体は止めないのでdeny併用が必要(CH:1203)                         | **未対応**。同じJSONのdenyも無効になり続行(main: `output_parser.rs:137-161`)                                                            |

#### PermissionRequest

| 応答         | Claude Code                                                             | Codex                                                                                             |
| ------------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| allow / deny | `HSO.decision:{"behavior":"allow"}` / `{"behavior":"deny","message":…}` | 同じ形(XD:818-840)。複数ならdeny優先                                                              |
| ask          | 値は無い。出力なしで通常のプロンプトへ                                  | 同じ                                                                                              |
| 書き換え     | allow時に `decision.updatedInput`、`updatedPermissions`(CH:2464-2465)   | 予約フィールドで未対応。返すと**allowも無効**(XD:845、main: `output_parser.rs:404-417`)で判断なし |
| 停止         | deny時に `decision.interrupt:true`                                      | 同上、未対応                                                                                      |
| 文脈追加     | 専用フィールドの記載なし                                                | スキーマに無く、返すと出力全体が無効(main)                                                        |
| ユーザー向け | `systemMessage`                                                         | `systemMessage`                                                                                   |

#### PostToolUse(Claudeは PostToolUseFailure も)

| 応答                          | Claude Code                                                          | Codex                                                                                                       |
| ----------------------------- | -------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `decision:"block"` + `reason` | 理由を結果の横に追加。**元の結果も見える**(CH:2594)                  | **結果を理由で置換**(XD:887)                                                                                |
| 文脈追加                      | `HSO.additionalContext`(結果の横)                                    | `HSO.additionalContext`(developer context)                                                                  |
| 結果の差し替え                | `HSO.updatedToolOutput`。ツールの出力形状と一致が必要(CH:2598, 2622) | 無し。`updatedMCPToolOutput` は未対応でエラー(XD:897)。`updatedToolOutput` は未知キーで出力全体が無効(main) |
| `continue:false`              | ターン終了                                                           | 結果を停止文に置換して**モデルは続行**(XD:893)                                                              |
| allow / deny / 入力書き換え   | 不可(実行済み)                                                       | 不可                                                                                                        |

#### UserPromptSubmit

| 応答               | Claude Code                                                                    | Codex                                                                       |
| ------------------ | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------- |
| 拒否               | `{"decision":"block","reason"}`。理由はユーザー向けで文脈には入らない(CH:1692) | 同じ形(XD:993)。空でない `reason` が必須(main)                              |
| 文脈追加           | プレーンstdoutまたは `HSO.additionalContext`。プロンプトと一緒に届く           | 同じ(developer context)                                                     |
| プロンプト書き換え | **不可**(公式「Decision control」)                                             | 該当フィールド無し。`updatedInput` は無効出力(main: `output_parser.rs:541`) |
| `continue:false`   | ターン終了                                                                     | 送信を停止(main: `events/user_prompt_submit.rs`)                            |

#### SessionStart / SubagentStart

| 応答         | Claude Code                                                                                   | Codex                                                                          |
| ------------ | --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| 文脈追加     | `HSO.additionalContext`。最初のプロンプトの前に届く。プレーンstdoutは `SessionStart` のみ有効 | `HSO.additionalContext` または**両イベントともプレーンstdout**(XD:626, 697)    |
| ブロック     | 不可(CH:1334)                                                                                 | `SessionStart` は `continue:false` で停止、`SubagentStart` は無視(XD:645, 710) |
| ユーザー向け | `systemMessage`                                                                               | `systemMessage`                                                                |

#### Stop / SubagentStop

| 応答             | Claude Code                                                                            | Codex                                                                      |
| ---------------- | -------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| 強制継続         | `{"decision":"block","reason"}`                                                        | 同じ形。`Stop` では `reason` が**新しいユーザープロンプト**になる(XD:1062) |
| 文脈追加         | `HSO.additionalContext`。**これだけでも会話が継続する**(公式「Stop decision control」) | **`HSO` 自体がスキーマに無く、返すと出力全体が無効**(main)                 |
| `continue:false` | ターン終了。exit 2より優先                                                             | 他フックの継続判断より優先(XD:1066)                                        |
| プレーンstdout   | 無害(モデルには届かない)                                                               | **エラー**(XD:1048)                                                        |

#### SessionEnd / Notification

- Claudeの `SessionEnd` はJSON出力を破棄する(CH:4045)。`Notification` は `systemMessage` と `continue` を破棄し、`terminalSequence` だけ有効(CH:2921)。
- Codexの `SessionEnd` の出力は参考扱いで、動作に影響しない(XD:680)。

### E. 失敗時の動作

| 状況                | Claude Code                                                                        | Codex                                                                                                                                                       |
| ------------------- | ---------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| exit 0 + 空         | 成功、続行                                                                         | 成功、続行(XD:496)。`Stop` も空ならよい(main: `events/stop.rs`)                                                                                             |
| exit 0 + 不正JSON   | 非ブロックエラー、**開く**(CH:883)                                                 | フック失敗、**開く**(main)。未知のキーが1つあるだけでも不正(`additionalProperties:false`)                                                                   |
| exit 0 + プレーン文 | `UserPromptSubmit` / `SessionStart` などは文脈へ、他は無視                         | `SessionStart` / `SubagentStart` / `UserPromptSubmit` は文脈へ、`PreToolUse` / `PermissionRequest` / `PostToolUse` は無視、`Stop` / `SubagentStop` はエラー |
| その他の非0         | 開く。ただし**有効なJSONがあればexit codeを無視して適用**(CH:882)                  | フック失敗、**開く**。stdoutは読まない(main)                                                                                                                |
| タイムアウト        | 開く。出力は破棄(公式「Timeouts」)                                                 | フック失敗、**開く**(main: `engine/command_runner.rs:389`)                                                                                                  |
| 閉じる設定          | `onFailure:"block"`(v2.1.295以降)。`Stop` / `SubagentStop` と非同期では無効(CR:84) | `onFailure:"block"` が**mainにある**(`protocol/src/hooks.rs:167-170`)。公式ページに記載がなく、リリース済みかは未確認                                       |

**exit 2の効果**

| イベント                         | Claude Code(CH:1128-1149) | Codex                                                                              |
| -------------------------------- | ------------------------- | ---------------------------------------------------------------------------------- |
| `PreToolUse`                     | 拒否                      | 拒否。**stderrが空なら失敗扱いで続行**(main: `pre_tool_use.rs:285-300`)            |
| `PermissionRequest`              | **判断として読まれない**  | stderrがあれば**拒否**(main: `events/permission_request.rs`)。公式ページに記載なし |
| `UserPromptSubmit`               | 拒否                      | 拒否(stderr必須)                                                                   |
| `PostToolUse`                    | stderrをClaudeへ          | stderrで結果を置換                                                                 |
| `Stop` / `SubagentStop`          | 継続させる                | 継続させる(stderr必須)                                                             |
| `SessionStart` / `SubagentStart` | ユーザーに表示のみ        | 単なる失敗(main)                                                                   |
| `SessionEnd`                     | ユーザーに表示のみ        | 失敗として報告(XD:680)                                                             |
| `Notification`                   | 無視                      | イベント無し                                                                       |

**既定タイムアウト(秒)**

|                    | Claude Code                                             | Codex    |
| ------------------ | ------------------------------------------------------- | -------- |
| 通常(command)      | 600                                                     | 600      |
| `UserPromptSubmit` | **30**                                                  | 600      |
| `SessionEnd`       | 全体で1.5。`timeout` 指定で最大60まで延長(CH:4047-4049) | 1(最大3) |
| `Interrupt`        | 30                                                      | 1(最大3) |

### F. 登録

| 項目          | Claude Code                                                                                                                | Codex                                                                                                                                  |
| ------------- | -------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| ファイル      | `~/.claude/settings.json`、`.claude/settings.json`、`.claude/settings.local.json`、プラグイン `hooks/hooks.json`(CR:53-60) | `~/.codex/` または `<repo>/.codex/` の `hooks.json` か `config.toml` の `[hooks]`(XR:42-45)。同一レイヤーでの混在は警告                |
| 構造          | `hooks.<Event>[].{matcher,hooks[]}`                                                                                        | 同じ                                                                                                                                   |
| matcher       | 英数字と `_ - 空白 , \|` だけなら完全一致、他はアンカーなしJS正規表現(CH:324-325)                                          | 公式は「正規表現」(XD:391)。mainは英数字と `_ \|` だけなら**完全一致**、他は正規表現(`engine/matcher.rs:12-22`)                        |
| matcher非対応 | `UserPromptSubmit`、`Stop` など(無視される)                                                                                | `UserPromptSubmit`、`Stop`、`Interrupt`(無視される)                                                                                    |
| 別名          | 無し                                                                                                                       | `apply_patch` は `Edit` / `Write` でも一致。入力の `tool_name` は `apply_patch` のまま(XD:719-721)                                     |
| `timeout`     | 秒                                                                                                                         | 秒                                                                                                                                     |
| 非同期        | `async:true`(commandのみ)。**`timeout` は適用されない**(CH:4558)。`asyncRewake` もある                                     | `async:true`。`timeout` は有効、同時8本まで(XD:585-606)。`SessionEnd` は常に同期                                                       |
| コマンド形式  | `args` を付けるとシェルを介さない                                                                                          | 文字列の `command` と `commandWindows`                                                                                                 |
| 文脈の上限    | 1文字列10,000**文字**(CR:212)                                                                                              | 約2,500**トークン**。`additionalContextLimit` で変更(XD:508, 533)                                                                      |
| 信頼          | 対話時はフォルダの信頼ダイアログを承認するまで全フック停止。`-p` / SDKでは**確認なしで実行**(CH:4651-4652)                 | プロジェクトの信頼に加え、**定義ごとに `/hooks` で承認**。変更すると再承認まで停止(XR:56-58)。回避は `--dangerously-bypass-hook-trust` |

### 出典間の食い違い

1. **Claude、exit 2とJSON**: CS:35とCR:186, 192は「JSONは無視」。公式は「フィールドを読む。ただし `PreToolUse` は `allow` でも拒否のまま」(CH:882)。公式を採用。
2. **Claude、exit 1**: CR:187は「非ブロックエラー」。公式は有効なJSONがあれば適用(CH:882)。
3. **Codex、`source`**: XR:396に `fork` が無い。公式にはある(XD:621)。
4. **Codex、イベント一覧**: XRに `Interrupt`、`PreModelRequest`、`PostModelRequest` が無い(XD:915, 1069)。
5. **Codex、`Stop` のJSON**: XK:38は「必須」。空出力は成功(XD:496、main)。
6. **Codex、matcher**: 上のF表のとおり、公式とmainで説明が違う。

### 素朴な共通抽象を壊す点

1. **Codexで `ask` を返すとツールが実行される。** 「確認を求める」が「素通し」になるため、ライブラリ側でdenyへの変換か例外が必要。
2. **Codexの単独 `allow` はエラー。** 共通の `Allow()` は、Codexでは空出力にする。
3. **Codexは未知のキー1つで出力全体を捨て、denyも消える。** Claude用の `terminalSequence` などを混ぜない。イベントごとの許可キーで直列化する。
4. **Codexの `PreToolUse` で `deny` と `continue:false` を併用するとdenyが無効。** Claudeの公式が勧める組み合わせがそのまま穴になる。
5. **Codexは空の理由を許さない。** 理由なしのdeny、block、exit 2はすべて素通しになる。既定の理由文を必ず入れる。
6. **`PermissionRequest` のexit 2は意味が違う。** Claudeは無視、Codex(main)は拒否。exit codeではなくJSONに統一する。
7. **`PostToolUse` のblockは、Claudeでは追記、Codexでは結果の置換。** `continue:false` も、Claudeは終了、Codexは続行。
8. **`Stop` への文脈追加は、Claudeでは会話を継続させ、Codexでは無効出力になる。**
9. **Codexには読み取り・検索ツールが無い。** `FileRead` イベントはシェル文字列からの推測になる。
10. **`apply_patch` は1回で複数ファイル、作成・更新・削除・移動を含む。** `path: str` ではなくファイル操作のリストで表す。
11. **matcherの `Edit` が一致しても、Codexの `tool_name` は `apply_patch`。**
12. **ツール失敗の表現が違う。** Claudeは別イベントで `tool_response` の代わりに `error`。Codexは `PostToolUse` のままで、exit codeの独立したキーは無い。
13. **`updatedInput` はClaudeでは全体置換。** `command` だけ返すと他の引数が消える。
14. **Codexの `session_id` はサブエージェントでも親のID。** 状態の保存キーには `agent_id` も使う。
15. **プレーンstdoutは危険。** Codexの `Stop` ではエラー。Codexの `SessionStart` で `[` から始まる文も、JSONと見なされ失敗する(main: `output_parser.rs:363-366`)。常にJSONか空を出す。
16. **既定はどちらもfail-open。** 例外で落ちたポリシーフックは通してしまう。ライブラリで例外を捕まえ、明示的なdenyを出す必要がある。タイムアウトはフック内では防げない。
17. **非同期フックの `systemMessage` は、Claudeではユーザーに見えずモデルに届く**(CH:4569)。Codexでは警告として表示される。

## Cursor / GitHub Copilot フック契約表

**最初に知っておくこと: 公式の Cursor ドキュメントは、いま "Grok Build" という名前です。** `cursor.com/docs/hooks.md` は `docs.grok.com/build/agents-window/hooks.md` へ 308 で転送されます。契約は 2 つあります。

- **Agents Window**: `.cursor/hooks.json`。以下の「Cursor」はこちらです。
- **Terminal UI (TUI)**: `.grok/hooks/*.json`。`.cursor/hooks.json` と `.claude/settings.json` も読みますが、入出力と失敗時の扱いが違います。

`cursor-agent` CLI がどちらの契約に従うかは**未確認**です。

**出典の略号**（URL の行番号は、2026-12-26 に取得した本文での番号）

| 略号 | 出典                                                                                                                |
| ---- | ------------------------------------------------------------------------------------------------------------------- |
| CU   | https://cursor.com/docs/hooks.md                                                                                    |
| C3   | https://cursor.com/docs/reference/third-party-hooks.md                                                              |
| TUI  | https://docs.x.ai/build/features/hooks.md                                                                           |
| CP   | https://docs.github.com/en/copilot/reference/hooks-reference （指定の hooks-configuration もこのページになる）      |
| TUT  | https://docs.github.com/en/copilot/tutorials/copilot-cli-hooks                                                      |
| USE  | https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/use-hooks                                  |
| VS   | https://code.visualstudio.com/docs/agent-customization/hooks                                                        |
| REF  | `skills/plugins/ai-tools-knowledge/skills/copilot-hooks/references/hooks.md`（「実測」は Windows の CLI 1.0.120）   |
| HELP | `skills/plugins/ai-tools-knowledge/skills/copilot-cli-docs/output/topics/hooks.txt`                                 |
| AD   | `agent-compat/hooks/agent-tooling/agent_tooling/adapters/`                                                          |
| PRO  | https://github.com/nizos/probity/blob/main/src/vendors/github-copilot/adapter.ts （第三者の実装）                   |
| GAI  | https://github.com/git-ai-project/git-ai/blob/main/src/commands/checkpoint_agent/presets/cursor.rs （第三者の実装） |

### A. イベント

| 共通の概念       | Cursor (CU:49-69)                                                        | Copilot camelCase / PascalCase (CP:279-294, REF:111-126)                                                   |
| ---------------- | ------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| 開始 / 終了      | `sessionStart` / `sessionEnd`                                            | `sessionStart`/`SessionStart`、`sessionEnd`/`SessionEnd`                                                   |
| プロンプト送信   | `beforeSubmitPrompt`                                                     | `userPromptSubmitted`/`UserPromptSubmit`。別に `userPromptTransformed`（別名なし）                         |
| ツール前         | `preToolUse`                                                             | `preToolUse`/`PreToolUse`                                                                                  |
| ツール後         | `postToolUse`                                                            | `postToolUse`/`PostToolUse`（成功時だけ）                                                                  |
| ツール失敗       | `postToolUseFailure`（拒否・タイムアウトも含む、CU:983）                 | `postToolUseFailure`/`PostToolUseFailure`                                                                  |
| 応答終了         | `stop`                                                                   | `agentStop`/`Stop`                                                                                         |
| サブエージェント | `subagentStart` / `subagentStop`                                         | `subagentStart`、`subagentStop`/`SubagentStop`。組み込みの `general-purpose` はどちらも発火しない (CP:583) |
| 許可要求         | **none** (C3:221)                                                        | `permissionRequest`/`PermissionRequest`（CLI のみ）                                                        |
| 通知             | **none** (C3:220)                                                        | `notification`（CLI のみ、非同期）                                                                         |
| その他           | `preCompact`、`afterAgentResponse`、`afterAgentThought`、`workspaceOpen` | `preCompact`、`errorOccurred`                                                                              |

`SubagentStart` と `Notification` の PascalCase 登録は出典が食い違います。REF:142 は「別名なし」、HELP:47 と `AD/copilot/payload.py:26,30` は名前として扱っています。

**Cursor の専用イベント**

| イベント                                                                        | 拒否                                | 備考                             |
| ------------------------------------------------------------------------------- | ----------------------------------- | -------------------------------- |
| `beforeShellExecution`、`beforeMCPExecution`                                    | 可（`allow`/`deny`/`ask`、CU:1132） |                                  |
| `beforeReadFile`、`beforeTabFileRead`                                           | 可（`allow`/`deny`、CU:1231,1266）  |                                  |
| `subagentStart`                                                                 | 可（`ask` は `deny` 扱い、CU:1052） |                                  |
| `beforeSubmitPrompt`                                                            | `continue:false` で可 (CU:1324)     |                                  |
| `afterShellExecution`、`afterMCPExecution`、`afterFileEdit`、`afterTabFileEdit` | 不可                                | 出力欄は記載なし、または「なし」 |

クラウドの Cursor では、`sessionStart`、`sessionEnd`、MCP、Tab、`workspaceOpen` は動きません (CU:113-119)。

### B. 入力 JSON のキー

| 項目                 | Cursor                                                                                                                                         | Copilot camelCase 登録                                                                                                                        | Copilot PascalCase 登録                                                             |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| セッション ID        | `conversation_id`（共通、CU:873）。開始・終了には同じ値の `session_id` もある (CU:1412)                                                        | `sessionId`                                                                                                                                   | `session_id`                                                                        |
| cwd                  | **共通欄にない。** `preToolUse`、`postToolUse`、`postToolUseFailure`、`beforeShellExecution` に `cwd`。ほかは `workspace_roots[]` (CU:869-884) | `cwd`                                                                                                                                         | `cwd`                                                                               |
| イベント名           | `hook_event_name`（camelCase の値）                                                                                                            | **多くのイベントで入らない**（実測、REF:144）。例外は `notification` の `hook_event_name:"Notification"` と `permissionRequest` の `hookName` | `hook_event_name`                                                                   |
| 時刻                 | 記載なし                                                                                                                                       | `timestamp`（数値、ミリ秒）                                                                                                                   | `timestamp`（ISO 8601）                                                             |
| ツール名             | `tool_name`                                                                                                                                    | `toolName`                                                                                                                                    | `tool_name`（`PreToolUse` では Claude 名、CP:468）                                  |
| ツール引数           | `tool_input`（object）。MCP 専用イベントでは **JSON 文字列** (CU:1141)                                                                         | `toolArgs`。`permissionRequest` は `toolInput`                                                                                                | `tool_input`                                                                        |
| 結果                 | `tool_output`（**JSON 文字列**、CU:974）。シェルは `output`、MCP は `result_json`                                                              | `toolResult.{resultType,textResultForLlm}`                                                                                                    | `tool_result.{result_type,text_result_for_llm}`（`tool_response` ではない、CP:519） |
| 失敗                 | `error_message`、`failure_type`、`is_interrupt`                                                                                                | `error`（文字列）                                                                                                                             | `error`                                                                             |
| サブエージェントの印 | ツールイベントには記載なし（**未確認**）。`subagentStart` に `subagent_id`、`parent_conversation_id`                                           | `agentId`、`agentType`、`parentAgentId`                                                                                                       | `agent_id`、`agent_type`、`parent_agent_id`                                         |
| transcript           | `transcript_path`（null あり）。`subagentStop` に `agent_transcript_path`                                                                      | `transcriptPath`（`agentStop`、`subagentStart`/`subagentStop`、`preCompact` だけ）                                                            | `transcript_path`                                                                   |
| プロンプト           | `prompt`                                                                                                                                       | `prompt`（開始時は `initialPrompt?`）                                                                                                         | `prompt`（`initial_prompt?`）                                                       |
| 停止ループ           | `loop_count`（数値）、`status`                                                                                                                 | `stop_hook_active`（ここだけ snake_case の真偽値、CP:563）                                                                                    | `stop_hook_active`                                                                  |
| 停止時の応答本文     | なし（`afterAgentResponse.text`）                                                                                                              | `agentStop` はなし、`subagentStop` は `response`                                                                                              | `SubagentStop` は `last_assistant_message`                                          |

**`toolArgs` の型は出典が食い違います。**

- object: 実測 (REF:143)、USE:190 の例。
- JSON 文字列: TUT:324-326。
- 型の記載が `unknown`: CP:445。
- PRO:50-51 は「現在は object、旧形式は文字列」として両方を受けています。ライブラリも両方を受けるのが安全です。

`PermissionRequest` は PascalCase で登録しても camelCase のままです。ただしサブエージェントの欄は snake_case です (HELP:47-48)。

**TUI**: `hookEventName`、`sessionId`、`cwd`、`workspaceRoot`、`toolName`、`toolInput` (TUI:57)。

### C. ツール名と引数

| 操作   | Cursor                                                                                                                                                                   | Copilot（実行時名 → Claude 名、CP:470-482）                                                                                       |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------- |
| 読む   | `Read`: `path` または `file_path`                                                                                                                                        | `view` → `Read`: 引数の公式記載なし。`path` かどうかは**未確認**                                                                  |
| 新規   | `Write`: パスは同上。本文のキーは**未確認**                                                                                                                              | `create` → `Write`: `path`、`file_text`（文字列、PRO:26-30）                                                                      |
| 編集   | 公式の matcher 値は `Write` (CU:796, C3:243)。第三者は `StrReplace`、`ApplyPatch` も処理 (GAI:84,363)。`StrReplace` のパスは `file_path` か `path`、置換キーは**未確認** | `edit` → `Edit`: `path`、`old_str`、`new_str` (PRO:34-41)。`str_replace_editor`、`apply_patch` も `Edit` になるが引数は**未確認** |
| シェル | `Shell`: `command`、`working_directory` (CU:913)。`cwd` が空文字の例あり (GAI:484-486)                                                                                   | `bash`/`powershell` → `Bash`: `command`（ほかは**未確認**）                                                                       |
| 検索   | `Grep`: 引数は**未確認**。`Glob` は Claude 名の対応外 (C3:248)                                                                                                           | `grep`/`rg` → `Grep`、`glob` → `Glob`: 引数は**未確認**                                                                           |

- **絶対パスと相対パス**: Cursor の `beforeReadFile` と `afterFileEdit` の `file_path` は絶対パスです (CU:1203,1219)。`tool_input` 側は保証がなく、既存アダプタは両方のキーと相対パスを受けます (`AD/cursor/scoped_rules.py:25-28`)。Copilot も保証の記載がなく、PRO は `cwd` を基準に絶対化しています。
- Cursor の `afterFileEdit.edits[]` は `{old_string,new_string}` です (CU:1204)。
- PascalCase で登録しても、Copilot の引数キーが Claude のもの（`file_path` など）に変わるかは**未確認**です。

### D. イベントごとの応答

#### Cursor

| イベント                                      | 出力 JSON                                                                          | 注意                                                                                                |
| --------------------------------------------- | ---------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `preToolUse`                                  | `{"permission":"allow"\|"deny","user_message","agent_message","updated_input":{}}` | **`ask` はスキーマを通るが強制されない** (CU:937)。文脈の追加欄はない。メッセージは拒否時だけ       |
| `beforeShellExecution` / `beforeMCPExecution` | `{"permission":"allow"\|"deny"\|"ask","user_message","agent_message"}`             | 書き換え欄なし                                                                                      |
| `beforeReadFile`                              | `{"permission":"allow"\|"deny","user_message"}`                                    | `ask` は**未確認**                                                                                  |
| `postToolUse`                                 | `{"additional_context","updated_mcp_tool_output"}`                                 | 文脈はツール結果の直後に入る。結果の差し替えは MCP だけ                                             |
| `postToolUseFailure`                          | `{"additional_context"}`                                                           | 失敗結果の直後に入る                                                                                |
| `beforeSubmitPrompt`                          | `{"continue":false,"user_message"}`                                                | **文脈の追加も書き換えも欄がない**                                                                  |
| `sessionStart`                                | `{"env":{},"additional_context"}`                                                  | 初期のシステム文脈に入る。待たずに進む。`continue:false` は無視 (CU:1423)                           |
| `stop` / `subagentStop`                       | `{"followup_message":"..."}`                                                       | 続行を強制。既定の上限は 5 回 (`loop_limit`)。`subagentStop` は `status:"completed"` のときだけ有効 |
| `subagentStart`                               | `{"permission":"allow"\|"deny","user_message"}`                                    | 文脈の追加欄なし                                                                                    |
| `preCompact`                                  | `{"user_message"}`                                                                 | 止められない                                                                                        |
| `sessionEnd`、`after*`                        | なし                                                                               |                                                                                                     |

- 複数フックの判定は `deny` > `ask` > `allow` です (CU:674)。
- `preToolUse` の `allow` が通常の承認を省くかは**未確認**です。
- Claude 形式の `hookSpecificOutput`（`permissionDecision`、`updatedInput`）と `{"decision":"block","reason"}` も受けます (C3:83-142)。`additionalContext` を入れ子で受けるかは**未確認**です。

#### Copilot

| イベント                                    | 出力 JSON（トップレベル）                                                                    | 注意                                                                                                                        |
| ------------------------------------------- | -------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `preToolUse`                                | `{"permissionDecision":"allow"\|"deny"\|"ask","permissionDecisionReason","modifiedArgs":{}}` | `deny` では理由が必須。`ask` は cloud と autopilot で拒否になる (CP:716)。`additionalContext` は記載なし                    |
| `permissionRequest`                         | `{"behavior":"allow"\|"deny","message","interrupt":true}`                                    | `ask` なし。sandbox 回避の要求には `allow` が効かない (CP:785)                                                              |
| `postToolUse`                               | `{"modifiedResult":{"resultType":"success","textResultForLlm"},"additionalContext"}`         | 同じターンでツール出力の後に付く。合計 10 KB まで (CP:758)                                                                  |
| `postToolUseFailure`                        | `{"additionalContext"}`                                                                      | exit 2 では stdout が失敗表示に足される                                                                                     |
| `userPromptSubmitted`                       | 設定ファイルのフックの出力は捨てられる (CP:408)                                              | **食い違い**: HELP:52 は `additionalContext` を足せるとし、VS は「送信を止められる」とする（JSON の形は記載なし）。頼らない |
| `userPromptTransformed`                     | `{"modifiedTransformedPrompt"}`                                                              | モデル向けの本文だけを書き換える                                                                                            |
| `sessionStart`                              | `{"additionalContext"}`                                                                      | 複数は空行で連結。止められない                                                                                              |
| `subagentStart`                             | `{"additionalContext"}`                                                                      | 子の最初のユーザーメッセージの前に付く。止められない                                                                        |
| `agentStop`                                 | `{"decision":"block","reason"}`                                                              | `reason` が次のプロンプトになる。連続 8 回で打ち切り (CP:740)                                                               |
| `subagentStop`                              | 同上と `modifiedResponse`                                                                    | `block` が優先                                                                                                              |
| `notification`                              | `{"additionalContext"}`                                                                      | ユーザーメッセージとして入り、アイドルなら処理が始まりうる                                                                  |
| `sessionEnd`、`errorOccurred`、`preCompact` | なし                                                                                         |                                                                                                                             |

- **ユーザー向けメッセージ**: 専用の欄は記載がありません。使えるのは進捗行 `{"type":"progress","message":"..."}` (CP:173) と、拒否にならないイベントでの exit 2 の stderr (CP:882) です。
- `hookSpecificOutput` の入れ子を受けるかは**未確認**です。

#### TUI（Cursor 系の別契約）

- `PreToolUse` は `{"decision":"deny","reason"}`、`UserPromptSubmit` は `{"decision":"block","reason"}` です。
- **それ以外のイベントは stdout を無視します** (TUI:59-69)。文脈の追加手段は記載がありません。

### E. 失敗時の扱い

| 結果                     | Cursor の許可系フック                                 | Cursor のその他                                | Copilot `preToolUse`         | Copilot `permissionRequest` | Copilot のその他                           |
| ------------------------ | ----------------------------------------------------- | ---------------------------------------------- | ---------------------------- | --------------------------- | ------------------------------------------ |
| exit 0・出力なし         | 通す。`failClosed:true` なら止める (CU:758)           | 何もしない                                     | 通常の許可処理               | 通常の許可処理              | 何もしない                                 |
| exit 0・不正 JSON        | **常に止める**（`failClosed:false` でも、CU:226,758） | **未確認**                                     | 出力なし扱いで通す (CP:195)  | 同左                        | 出力なし扱い                               |
| exit 2                   | 拒否                                                  | 「止める」とあるがイベント別の効果は**未確認** | 拒否（JSON が `allow` でも） | 拒否。stderr は無視         | 警告を出して続行。`agentStop` は止まらない |
| その他の非 0・クラッシュ | 通す（`failClosed` で止める）                         | 続行                                           | **拒否** (CP:883)            | 記録して続行                | 記録して続行                               |
| タイムアウト             | 通す（`failClosed` で止める）                         | 続行                                           | **通す** (CP:884)            | 続行                        | 続行                                       |
| 既定の時間               | "platform default"。値は**未確認** (CU:756)           | 同左                                           | 30 秒                        | 30 秒                       | 30 秒                                      |

- Cursor の許可系フックは `beforeShellExecution`、`beforeMCPExecution`、`beforeReadFile`、`beforeTabFileRead`、`subagentStart`、`preToolUse` です。`beforeSubmitPrompt` は**含まれません** (CU:226)。
- Copilot に `failClosed` 相当の設定は見つかりませんでした。Copilot の HTTP フックは `preToolUse` でも通します (CP:488)。
- TUI は不正 JSON も**通します**。`failClosed` は `PreToolUse` と `UserPromptSubmit` だけに効きます。既定時間は `PostToolUse`/`Stop`/`SubagentStop` が 600 秒、`UserPromptSubmit` が 30 秒、`SessionEnd` が 1.5 秒、ほかは 5 秒です (TUI:30-37,65-67)。

### F. 登録

| 項目                      | Cursor                                                                                                                            | Copilot                                                                                                                                                                      |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ファイル                  | `<project>/.cursor/hooks.json`、`~/.cursor/hooks.json`、Enterprise、Team、プラグイン (CU:684-698)                                 | `.github/hooks/*.json`、`~/.copilot/hooks/*.json`、`.github/copilot/settings{,.local}.json` と `~/.copilot/settings.json` の `hooks`、プラグイン、ポリシー (CP:17-26)        |
| 形                        | `{"version":1,"hooks":{"preToolUse":[{"command","matcher","timeout","failClosed","loop_limit","type"}]}}`                         | `{"version":1,"hooks":{"preToolUse":[{"type":"command","command"\|"bash"\|"powershell"\|"exec"+"args","matcher","cwd","env","timeoutSec"}]}}`                                |
| matcher                   | 正規表現。`""` と `"*"` は全部。例 `curl\|wget` は「含む」で一致 (CU:792)。シェルは**コマンド文字列**、`subagent*` は種別に当たる | `^(?:PATTERN)$` の**全体一致**。対象は `toolName`、`agentName`、`trigger`、`notification_type`。PascalCase の `PreToolUse`/`PermissionRequest` は Claude の規則 (CP:462-466) |
| 時間の単位                | 秒 (`timeout`)                                                                                                                    | 秒 (`timeoutSec`、別名 `timeout`)                                                                                                                                            |
| 作業ディレクトリ          | プロジェクト用はルート、ユーザー用は `~/.cursor/`                                                                                 | リポジトリルート。`cwd` で変更可                                                                                                                                             |
| 引数                      | **可**。例 `bun run .cursor/hooks/track-stop.ts --stop` (CU:426)                                                                  | **可**。コマンド文字列か `exec`+`args`（後者は CLI のみ）                                                                                                                    |
| env                       | エントリに `env` キーの記載なし。POSIX なら `X=1 cmd` と書けるはずだが**未確認**                                                  | `env` キーあり                                                                                                                                                               |
| 信頼                      | 食い違い: CU:43 は別の信頼手順なし、CU:692,824 は信頼済みワークスペースが必要                                                     | フォルダーの信頼が必要。`-p` では `--trust-folder` (REF:211)                                                                                                                 |
| 渡される環境変数          | `CURSOR_PROJECT_DIR`、`CURSOR_VERSION`、`CLAUDE_PROJECT_DIR` など (CU:1522-1530)                                                  | `COPILOT_CLI=1`、`COPILOT_PROJECT_DIR`、`CLAUDE_PROJECT_DIR`、`COPILOT_HOOK_DIR` (REF:99-102)                                                                                |
| **Claude の設定も読むか** | **読む（既定で有効）**: `.claude/settings.local.json`、`.claude/settings.json`、**`~/.claude/settings.json`** (C3:18-28)          | **リポジトリの 2 ファイルだけ読む** (CP:22)。`~/.claude/settings.json` は読まない (REF:41)                                                                                   |

- イベント名は、どちらのツールでもコマンドの引数で渡せます。Copilot の camelCase 登録ではこれが最も確実です。
- Copilot は Claude 形式の `command`+`args` の `args` を捨てます（1.0.120 で確認、`copilot-hooks/SKILL.md`「Claude Code のフック設定との関係」）。
- Cursor が Claude の設定から起動したフックに渡す `tool_name`（`Bash` か `Shell` か）と `hook_event_name` の表記は**未確認**です。

### 単純な共通抽象を壊す点

1. **Copilot の camelCase 登録ではイベント名が届かない。** 引数で渡すか、`payload.py` のように形から推定する必要があります。
2. **`ask` の意味が揃わない。** Cursor の `preToolUse` では強制されず、`subagentStart` では拒否になり、シェルと MCP の専用イベントでだけ効きます。Copilot でも cloud と autopilot では拒否です。
3. **不正 JSON の結果が逆。** Cursor の許可系は止め、Copilot と TUI は通します。余計な `print` 1 つで Cursor のツールが止まります。
4. **クラッシュの結果も逆。** Copilot の `preToolUse` は拒否し、Cursor は既定で通します。それでも Copilot のタイムアウトは通します。
5. **exit 2 を共通の「ブロック」にできない。** Copilot の `agentStop` では警告だけなので、JSON の `decision:"block"` が必要です。
6. **ツール前に文脈を足せない。** どちらの `preToolUse` にも欄がなく、足せるのはツール後です。
7. **プロンプト送信時の文脈追加は使えない。** Cursor には欄がなく、Copilot は出典が食い違います。
8. **Cursor の `sessionStart` は待たれない。** 最初の応答に文脈が間に合う保証は読み取れません。
9. **Cursor には許可要求と通知のイベントがない。**
10. **Cursor の cwd は一部のイベントにしかない。** 複数ルートでは `workspace_roots[0]` が正しいとは限りません。
11. **JSON 文字列の欄が混ざる。** Cursor の `tool_output`、`result_json`、MCP の `tool_input` と、Copilot の旧形式の `toolArgs` です。
12. **Copilot のサブエージェント内では `sessionId` が子の ID になる。** 親は `parentAgentId` です。ただし `subagentStart`/`subagentStop` の `sessionId` は親のままです（実測、REF:145）。
13. **編集ツールの名前とキーが違う。** Cursor は編集も `Write` とされ、Copilot は `path`、`file_text`、`old_str`、`new_str` です。`apply_patch` では単一パスの前提も崩れます。
14. **停止の上限と形が違う。** Cursor は `loop_count`（数値、既定 5 回）、Copilot は `stop_hook_active`（真偽値、8 回）です。
15. **matcher の一致方法が違う。** Copilot は全体一致、Cursor の例は部分一致です。
16. **二重に起動しうる。** 両ツールとも `.claude/settings.json` を読みます。既存の Claude 用の生成物には Copilot の判定（`COPILOT_CLI=1`）がありますが、AGENTS.md の「ビルド契約」に Cursor 用の判定の記載はありません。
17. **同じ `.cursor/hooks.json` が 2 つの契約で動く。** TUI では入力が camelCase になり、不正 JSON の扱いも逆です。
18. **Cursor の統合順が文書間で食い違う。** CU:674 は優先度の低い側が上書きするとし、C3:42 は高い側が優先するとします。

**実機での確認が要るもの**: Cursor の `Write`/`Grep` の引数キー、既定のタイムアウト、`cursor-agent` が従う契約、Copilot の `view`/`grep`/`apply_patch` の引数。

## Antigravity / Kilo フック契約表

**出典の略号**

- **AG**: https://antigravity.google/docs/hooks (取得版の行番号。`docs/ide/hooks` も本文は同一)
- **KD**: https://kilo.ai/docs/automate/extending/plugins
- **K:**`path:行` = `https://github.com/Kilo-Org/kilocode/blob/d196899fa11beb68db81af6a7cb909f3dee94d73/packages/` + path(`oc/` は `opencode/src/`)
- **AT:**`path:行` = `agent-compat/hooks/agent-tooling/agent_tooling/` + path

### Google Antigravity

#### A. イベント(AG:117-139)

| 共通概念                          | 名前                                                                                                     |
| --------------------------------- | -------------------------------------------------------------------------------------------------------- |
| session start                     | `SessionStart`(最初のモデル呼び出し前に1回)                                                              |
| session end                       | none。既存実装は `Stop` かつ `fullyIdle` で代用(AT:adapters/antigravity/agent_sessions.py:4-9)           |
| prompt submit                     | none。`PreInvocation` で代用。`invocationNum` が会話単位かターン単位かは未確認                           |
| pre-tool                          | `PreToolUse`                                                                                             |
| post-tool / 失敗                  | `PostToolUse`。失敗専用イベントはなく、`error` が空でなければ失敗(AG:375)                                |
| モデル呼び出し後                  | `PostInvocation`                                                                                         |
| response stop                     | `Stop`                                                                                                   |
| subagent start/stop               | none。`PreToolUse`/`PostToolUse` の `invoke_subagent` で近似できるが、Postが子の完了を意味するかは未確認 |
| permission request / notification | none(AT:hooks/AGENTS.md:129 も「許可待ちのイベントは無い」)                                              |

SDKの `@hooks.on_session_end` や `on_tool_error` は別系統のPython APIで、`hooks.json` では使えません(https://antigravity.google/docs/sdk/lifecycle )。

#### B. 入力キー(stdin JSON、camelCase)

| 項目                         | キー                                                                                                                                                                                                               | 出典       |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------- |
| session id                   | `conversationId`                                                                                                                                                                                                   | AG:250     |
| cwd                          | `cwd`(エージェントの既定cwd。フックプロセスのcwdではなく、workspaceなしなら空)、`workspacePaths: string[]`(絶対パス)                                                                                               | AG:251,257 |
| イベント名                   | `hookEventName`(あり)                                                                                                                                                                                              | AG:256     |
| ツール名 / 引数 / 呼び出しID | `toolCall.name` / `toolCall.args` / `toolCall.id`                                                                                                                                                                  | AG:314-317 |
| ツール結果 / 失敗            | `result`(string) / `error`(string)                                                                                                                                                                                 | AG:374-375 |
| ステップ番号                 | `stepIdx`(Pre/Postとも)                                                                                                                                                                                            | AG:318,373 |
| subagent判定                 | `conversationId != rootConversationId`                                                                                                                                                                             | AG:258     |
| transcript                   | `transcriptPath`(絶対パスと説明されるが、例は `~/...`)                                                                                                                                                             | AG:252,287 |
| prompt本文                   | `lastUserInput`(全イベント共通)                                                                                                                                                                                    | AG:255     |
| Invocation系                 | `invocationNum`(0始まり)、`initialNumSteps`                                                                                                                                                                        | AG:427-428 |
| 停止理由                     | `terminationReason`: `NO_TOOL_CALL` / `MAX_INVOCATIONS` / `MAX_FORCED_INVOCATIONS` / `MAX_TOKEN_BUDGET_EXCEEDED` / `ERROR` / `USER_CANCELED` / `TERMINAL_STEP_TYPE` / `TERMINAL_CUSTOM_HOOK` / `INJECTED_RESPONSE` | AG:522     |
| ループ判定ほか               | `continuationActive`、`executionNum`、`fullyIdle`、`error`                                                                                                                                                         | AG:521-525 |
| その他共通                   | `artifactDirectoryPath`、`modelName`                                                                                                                                                                               | AG:253-254 |

#### C. ツール名と引数

| 操作               | 現行名(AG:157-183)                                   | 引数                                                                                                            |
| ------------------ | ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| 読む               | `read_file`                                          | `Path`, `StartLine?`, `EndLine?`, `ByteOffset?`                                                                 |
| 作成・上書き・追記 | `write_file`                                         | `Path`, `Content`, `Overwrite?`, `Append?`, `ArtifactMetadata?`                                                 |
| 編集               | `edit_file`                                          | `Path`, `Target`, `Replacement`, `ArtifactMetadata?`                                                            |
| shell              | `run_command`                                        | `CommandLine`, `WaitMsBeforeAsync`, `IsDaemon?`, `BypassSandbox?`, `NotificationTimeoutSeconds?`, `toolSummary` |
| Web検索            | `search_web`                                         | `query`, `domain?`                                                                                              |
| ファイル検索       | 専用ツールの記載なし(未確認)                         | —                                                                                                               |
| MCP                | `call_mcp_tool`、eager設定時は `mcp_<server>_<tool>` | `ServerName`, `ToolName`, `Arguments`                                                                           |

- **型**: 引数ごとの型は表に記載がなく未確認です。例では `CommandLine` が文字列、`WaitMsBeforeAsync` が数値です(AG:340-341)。
- **`Path` の絶対/相対**: 未確認です。相対なら `cwd` 基準で解決する防御が要ります。
- **旧ツール名(食い違い)**: 既存matcherは `view_file|write_to_file|replace_file_content|multi_replace_file_content` も含みます(AT:hooks/scenarios/scoped_rules/hook.yaml:25)。SDK文書も `view_file` の `AbsolutePath` と `TargetFile` に触れています。AGのツール一覧にはありません。
- **`Cwd`(食い違い)**: 既存実装は `run_command` の `args.Cwd` を読みますが(agent_sessions.py:43)、AG:183 の引数一覧にありません。

#### D. イベント別の応答(すべて exit 0 + stdout JSON)

| 動作             | PreToolUse                                                                              | PostToolUse                                              | SessionStart               | PreInvocation                                                              | PostInvocation                             | Stop                                                             |
| ---------------- | --------------------------------------------------------------------------------------- | -------------------------------------------------------- | -------------------------- | -------------------------------------------------------------------------- | ------------------------------------------ | ---------------------------------------------------------------- |
| allow            | `{"decision":"allow"}` または `{}`。通常の権限確認は残る。確認の省略は `"auto_approve"` | `{}`                                                     | `{}`                       | `{}`                                                                       | `{}`                                       | `continue` 以外                                                  |
| deny / 停止      | `{"decision":"deny","reason":"…"}`。`"deny_unless_prior_grant"` もある                  | なし                                                     | 記載なし                   | `{"terminationBehavior":"terminate"}`                                      | 同左                                       | なし                                                             |
| ask              | `"ask"` / 常に確認は `"force_ask"`                                                      | なし                                                     | なし                       | なし                                                                       | なし                                       | なし                                                             |
| モデルへの文脈   | 専用欄なし。`reason` は「agentまたはユーザー」に表示                                    | `{"overwriteResult":"<元のresult>+文脈"}` で代用可(下記) | `injectSteps`              | `injectSteps`、直後のモデル呼び出し前                                      | `injectSteps`、呼び出し完了後              | `continue` 時の `reason` のみ                                    |
| 入力の書き換え   | `{"overwrite":{…}}`(トップレベルの浅いマージ。変更キーの通知が結果の先頭に付く)         | 出力の置換のみ                                           | なし                       | なし                                                                       | なし                                       | なし                                                             |
| 継続の強制       | —                                                                                       | —                                                        | —                          | —                                                                          | `{"terminationBehavior":"force_continue"}` | `{"decision":"continue","reason":"…"}`(system messageとして注入) |
| ユーザーへの表示 | `reason`                                                                                | なし                                                     | `errorMessage`(同じschema) | `{"errorMessage":{"userMessage":"…"}}`。モデルに届かず、ターンはエラー扱い | 同左                                       | なし                                                             |

出典: AG:275, 325-328, 382, 435-443, 501-502, 532-533。

- **注入の形**: `{"injectSteps":[{"systemMessage":{"systemMessage":"…","metadata":{}}}]}`。`userMessage` は文字列です。
- **`ephemeralMessage` は非推奨**です(AG:442)。既存の `scoped_rules.py:82` と `nested_agents_md.py:126` はまだ使っています。
- **追加の許可**: `permissionOverrides: ["command(npm test)"]`(AG:328)。
- **`overwriteResult` による文脈追加**は、仕様から導いた案で未検証です。複数フックでは最後に設定したものが勝ちますが、後続は更新後の `result` を受け取ります。
- 表にない応答キーを返したときの扱い(無視かエラーか)は未確認です。

#### E. 失敗時(全イベント共通、AG:232-236)

| 状況                          | 結果                                                                       |
| ----------------------------- | -------------------------------------------------------------------------- |
| exit 0 + 空出力               | open。空文字を正常とみなすか不正JSONとみなすかは未確認だが、どちらでも続行 |
| exit 0 + 不正JSON             | ログに残して続行(open)                                                     |
| exit 2                        | **非0の一種としてopen。denyにならない**                                    |
| その他の非0 / バイナリなし    | open                                                                       |
| timeout                       | open。既定30、単位は秒                                                     |
| PreToolUseの未知の `decision` | open                                                                       |

fail openと明記されているのは「userとworkspaceの `hooks.json`」です。plugin同梱フックの扱いは未確認です。

**食い違い**

- 既存コードは「`decision` は必須で、空出力はゲートを止めうる」とします(`nested_agents_md.py:4,11-12`)。現行AGでは任意で、既定はallowです。
- AT:hooks/AGENTS.md:129 は「キャンセルではStopが来ない」とします。AG:522 には `USER_CANCELED` があります。

#### F. 登録

- **ファイル**: `.agents/hooks.json`(workspace、信頼が必要)、`~/.gemini/config/hooks.json`(global)、plugin内の `hooks.json`(AG:16-18,35-37)。
- **形**: 最上位は任意のフック名です。ツール系だけmatcherの入れ子があり、他はhandlerを直接並べます(AG:65-110)。

```json
{
  "kit": {
    "PreToolUse": [
      {
        "matcher": "run_command|read_file",
        "hooks": [{ "type": "command", "command": "…", "timeout": 10 }]
      }
    ],
    "PreInvocation": [{ "type": "command", "command": "…", "timeout": 10 }]
  }
}
```

- **matcher**: 正規表現で、`""` と `"*"` は全件です。`"run_command"` は「完全一致」と説明されています(AG:144-150)。
- **command**: `sh`、Windowsは `cmd.exe` 経由の文字列です(AG:227)。`args` 配列や `async` は記載がありません。フックプロセスの起動cwdは未確認です。
- **「pre-tool + 文脈追加」に必要な登録**: `PreToolUse`(記録)と `PreInvocation`(注入)の2件に、`conversationId` ごとの永続状態が要ります。`PostToolUse` + `overwriteResult` なら1件で済む可能性があります(未検証)。

### Kilo Code

#### A. イベント

| 共通概念             | 名前                                                                                         | 出典                                                                     |
| -------------------- | -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| session start        | `event`: `session.created`。文脈を足すなら `chat.message` の初回                             | KD、AT:adapters/kilo/agent_mailbox.ts:85-89                              |
| session end          | `event`: `session.deleted`(削除時。CLI終了ではない)。plugin破棄時は `dispose`                | K:plugin/src/index.ts:225                                                |
| prompt submit        | `chat.message`                                                                               | K:oc/session/prompt.ts:1434                                              |
| pre-tool / post-tool | `tool.execute.before` / `tool.execute.after`(成功時のみ)                                     | K:oc/session/tools.ts:232-256                                            |
| ツール失敗           | 専用フックなし。`message.part.updated` で `status:"error"` を拾う案は未検証                  | K:oc/session/processor.ts:300-313                                        |
| response stop        | `event`: `session.status`(`status.type=="idle"`)、直後に `session.idle`(deprecated)          | K:oc/session/status.ts:93-94、K:schema/src/session-status-event.ts:58-64 |
| subagent start       | `session.created` の `info.parentID`、または親側の `tool.execute.before` で `tool=="task"`   | K:oc/tool/task.ts:226-227                                                |
| subagent stop        | 専用なし。子セッションのidle、または `task` のafter(`background` 時は完了を意味しない可能性) | 同:70,429                                                                |
| permission request   | `event`: `permission.asked` / `permission.replied`                                           | K:oc/permission/index.ts:388,449                                         |
| notification         | none。質問は `question.asked` / `replied` / `rejected`                                       | K:schema/src/v1/question.ts:85-87                                        |

**`permission.ask` フックは呼ばれない可能性が高い**: 型(K:plugin/src/index.ts:263)とKDにはありますが、`plugin.trigger` を使うソースを検索して確認した範囲に、このフックの呼び出しはありませんでした。

#### B. フック引数

| 項目                  | 場所                                                                                                                                      |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| session id            | `input.sessionID`。eventは `event.properties.sessionID`                                                                                   |
| cwd                   | フック引数にない。plugin初期化時の `directory` / `worktree`、または `client.session.get({path:{id}})` の `data.directory`                 |
| イベント名            | tool/chat系はなし(フックのキー名で決まる)。eventは `event.type`                                                                           |
| ツール名 / 呼び出しID | `input.tool` / `input.callID`                                                                                                             |
| 引数                  | **beforeは `output.args`、afterは `input.args`**                                                                                          |
| 結果                  | afterの `output.output`(string)、`output.title`、`output.metadata`。MCPツールは `output.content[]`                                        |
| subagent              | 引数にない。`session.get` の `parentID` で判定                                                                                            |
| transcript            | パスはない。`client.session.messages({path:{id}})` で取得                                                                                 |
| prompt本文            | `chat.message` の `output.parts[]` のうち `type:"text"` の `text`                                                                         |
| 停止理由 / ループ判定 | idleにはない。`session.turn.close` に `reason: completed\|error\|interrupted\|superseded` と `parentID?` があるが、pluginへ届くかは未確認 |

出典: K:plugin/src/index.ts:56-66,236-283、K:oc/kilocode/session/event.ts:8-24、AT:adapters/kilo/notify.ts:108,130。

`event` の実体は `{id, type, properties}` です。`directory` が異なるイベントは届きません(K:oc/plugin/index.ts:267-271)。

#### C. ツール名と引数

| 操作        | 名前                                | 引数(型)                                                                        | パス                                        |
| ----------- | ----------------------------------- | ------------------------------------------------------------------------------- | ------------------------------------------- |
| 読む        | `read`                              | `filePath:string`, `offset?:int`, `limit?:int`                                  | 説明は絶対。相対なら `directory` 基準で解決 |
| 作成        | `write`                             | `filePath:string`, `content:string`                                             | 相対も解決                                  |
| 編集        | `edit`                              | `filePath`, `oldString`, `newString`:string, `replaceAll?:bool`                 | 説明は絶対。相対も解決                      |
| 編集(GPT系) | `apply_patch`                       | `patchText:string`                                                              | patch内のパスを `directory` 基準で解決      |
| shell       | `bash`(PowerShell/cmdでも同名)      | `command:string`, `timeout?:int`(ms), `workdir?`, `description?`                | `workdir` は相対可                          |
| 内容検索    | `grep`                              | `pattern`, `path?`, `include?`, `context?`, `limit?`, `literal?`, `ignoreCase?` | 相対可                                      |
| 名前検索    | `glob`                              | `pattern`, `path?`                                                              | 相対可                                      |
| 意味検索    | `semantic_search`(ツールIDは未確認) | `query`, `path?` など                                                           | 相対に正規化                                |
| subagent    | `task`                              | `description`, `prompt`, `subagent_type`, `task_id?`, `command?`, `background?` | —                                           |

出典: K:oc/tool/ の `read.ts:39-46,204-205`、`write.ts:24-47`、`edit.ts:74-109`、`apply_patch.ts:22-23,78`、`grep.ts:11-20,56-58`、`glob.ts:32-37,64`、`shell/id.ts`、`shell/prompt.ts:23-31`、`task.ts:55-70`、K:oc/kilocode/tool/grep-signal-controls.ts:6-18。

`apply_patch` と `edit` は排他です。モデル名に `gpt-` を含むと(gpt-4とossを除く)`apply_patch` になります(K:oc/kilocode/tool/registry.ts:74-83、K:oc/tool/registry.ts:439-441)。

#### D. 応答

| 動作                 | 方法                                                                                            | 注意                                                                                                                                    |
| -------------------- | ----------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| allow                | beforeで何もせずreturn                                                                          | 通常の権限確認はこの後に走る                                                                                                            |
| deny                 | **`tool.execute.before` で `throw new Error(理由)`**                                            | ツールはerrorになり、メッセージが `errorText` としてモデルに届く(K:oc/session/processor.ts:300-313、message-v2.ts:484-489)              |
| ask                  | 不可                                                                                            | `permission.ask` は上記のとおり頼れない                                                                                                 |
| 入力の書き換え       | beforeで **`output.args.key = …`** とその場で変更                                               | `output.args = {…}` の再代入は無視される。実行側は元の `args` を使う(K:oc/session/tools.ts:232-239)。変更後にschema検証と権限確認が走る |
| 文脈(組み込みツール) | afterで `output.output += …`                                                                    | そのツール結果として次のモデル呼び出しで届く。切り詰めの後なので削られない(K:oc/tool/tool.ts:142-156)                                   |
| 文脈(MCPツール)      | afterで `output.content.push({type:"text",text})`                                               | `output.output` への追記は捨てられる(K:oc/session/tools.ts:570-633)                                                                     |
| 文脈(prompt時)       | `chat.message` で `output.parts.push({id,sessionID,messageID,type:"text",text,synthetic:true})` | そのターンから届く。`id` は `prt_` で始まる順序付きID(agent_mailbox.ts:72-76,104)                                                       |
| 文脈(system)         | `experimental.chat.system.transform` で `output.system.push()`                                  | LLM要求ごと。K:oc/session/llm/request.ts:87-91                                                                                          |
| promptの拒否         | `chat.message` でのthrow                                                                        | 専用の応答はなく、見え方は未確認                                                                                                        |
| 継続の強制           | 応答としては不可                                                                                | `event` に戻り値がない。`client` から新しいpromptを送る案は未検証                                                                       |
| ユーザーへの表示     | フック応答としてはなし                                                                          | TUIトースト等は未確認。`client.app.log` はログ                                                                                          |

#### E. 失敗時

Kiloにexit codeの概念はなく、意味はTS側が決めます。

| 状況                     | 結果                                                                                 |
| ------------------------ | ------------------------------------------------------------------------------------ |
| beforeでthrow            | **closed**。ツールは実行されない                                                     |
| afterでthrow             | ツールは**実行済み**だが、結果はエラー扱い(K:oc/session/tools.ts:239-257)            |
| `chat.message` でthrow   | 捕捉処理がなく、prompt処理が失敗する(K:oc/plugin/index.ts:306、prompt.ts:1434)       |
| `event` でthrow / reject | `void` で呼び捨て。awaitも捕捉もない(K:oc/plugin/index.ts:271)。rejectの影響は未確認 |
| pluginの読み込み失敗     | 記録してそのpluginだけ飛ばす(同:236-253)                                             |
| timeout                  | **本体側にない**(同:303-307)。TS側で必須                                             |
| 既存TSでのPython失敗     | 非0・timeout・不正JSONはすべて無視(open)                                             |

#### F. 登録

- **置き場所**: `.kilo/plugin/`、旧 `.kilocode/plugin/`、`~/.config/kilo/plugin/`。`plugins/` も可で、`kilo.json` の `plugin` 配列でも登録できます(KD)。
- **探索**: `{plugin,plugins}/*.{ts,js}` の直下だけです(K:oc/config/plugin.ts:21)。`.py` は対象外なので隣に置けます。
- **単一ファイル**: Kiloの制約ではなく、このリポジトリの約束です(AT:hooks/AGENTS.md:109)。ただし共有の `.ts` を直下に置くと、それ自体がpluginとして読まれます。共通部品はビルド時に埋め込むか、サブフォルダへ置きます。
- **export**: `export default { id, server }`。ローカルファイルは `id` が必須です(K:oc/plugin/shared.ts:324-326)。
- **matcher / command / timeout**: なし。TS内で判定します。`KILO_PURE=1` で外部pluginは全停止します。
- **「pre-tool + 文脈追加」に必要なフック**: 文脈だけなら `tool.execute.after` 1つ。denyや書き換えも要るなら `before` を足します。

##### 既存TSの重複(AT:adapters/kilo/)

| 処理               | nested_agents_md | scoped_rules    | agent_sessions  | agent_mailbox | stop_alert            | notify                    |
| ------------------ | ---------------- | --------------- | --------------- | ------------- | --------------------- | ------------------------- |
| `pluginDir()`      | 17-23            | 17-23           | 7-13            | 17-23         | 7-13                  | 34-40                     |
| `.py` の探索       | 25-33(2名)       | 25-28           | 15-18           | 25-28         | 15-18                 | 42-45                     |
| python3/pythonの順 | 36-37            | 31-32           | 21-22           | 56            | 73-74                 | 47-49                     |
| 起動               | spawnSync 35-50  | spawnSync 30-45 | spawnSync 20-35 | spawn 31-53   | spawn・待たない 22-38 | spawn・直列 53-93,124-127 |
| timeout            | 15秒 :42         | 15秒 :37        | 15秒 :27        | 15秒 :15      | なし                  | 15秒 :25                  |
| stdin JSON         | 70-75            | 65-70           | 92              | 58            | 96                    | 88                        |
| stdoutの解析       | 80-93            | 75-88           | なし            | 60-61         | なし                  | なし                      |
| 結果への追記       | 94-99            | 89-94           | —               | parts :104    | —                     | —                         |
| 対象ツール集合     | 7-15             | 7-15            | —               | —             | —                     | —                         |
| cwdの代替          | 53               | 48              | 79              | 98            | 71                    | 96                        |
| session取得        | —                | —               | —               | 92-96         | 54-68                 | 104-119                   |

### Antigravity・Kilo: 素朴な共通抽象を壊す点

1. **exit 2の意味が違う**: Antigravityではfail openで、denyになりません。denyは必ず exit 0 + `decision:"deny"` です。
2. **Kiloのdenyは例外**: 既存の `spawnSync` 版は、非0終了やtimeoutで次のPythonを試します。exit 2をdenyに使うと二重実行のうえ捨てられ、待ち時間は最大約30秒です。denyはexit 0のJSONで返し、TSがtry/catchの**外**でthrowする必要があります。
3. **Antigravityのpre-toolには文脈欄がない**: 2件の登録とディスク上の状態が要ります。同じ会話の並行ツール呼び出しでは、状態ファイルの競合にも注意が要ります。
4. **Kiloのafterは成功時だけ**: Antigravityの `PostToolUse` は `error` で失敗も表せます。
5. **Kiloの引数の位置がbeforeとafterで違う**: 書き換えはその場の変更だけが有効で、Pythonの戻り値は `Object.assign(output.args, …)` で反映します。キーの削除は別途必要です。
6. **KiloのMCPツールは結果の形が違う**: 既存の `output.output` 追記方式を広げると、文脈が黙って消えます。
7. **「ask」は移植できない**: Kiloでは表現できません。未対応として明示するか、denyに落とすかの方針が要ります。
8. **「allow」の強さが違う**: Antigravityの `allow` もKiloの無応答も、権限確認を省略しません。省略は `auto_approve` だけです。
9. **`Stop` は会話の終わりとは限らない**: Antigravityは `fullyIdle:false` でも発火します。Kiloのidleは中断やエラーの後にも来うえ、理由がなく、子セッションでも発火します。
10. **継続の強制はAntigravityだけ**: ループ判定は `continuationActive` です。
11. **session endが両方とも代用**: Antigravityにはなく、Kiloは「削除」です。
12. **ツール名が版やモデルで変わる**: Antigravityは新旧の名前とキー、KiloはGPT系で `edit` が `apply_patch` に変わり、パスは `patchText` の中です。
13. **timeoutの単位と有無**: Antigravityは秒で既定30。Kiloは本体側になく、Node側のミリ秒です。
14. **Kiloの `spawnSync` はサーバー全体を止める**(agent_mailbox.ts:4-5)。共通shimは非同期 `spawn` を既定にすべきです。
15. **同じキー名で型が違う**: Antigravityの `systemMessage` は入れ子のobjectで、モデル向けです。Claude Codeのユーザー向け `systemMessage` と逆の意味になります。

**補足**: リポジトリの `docs/differences/antigravity.md:54` は、フックの仕様を「未確認」のままにしています。`plugin-reference.md:319` は `config` フックをread-onlyとしますが、現行KDは変更可能です。
