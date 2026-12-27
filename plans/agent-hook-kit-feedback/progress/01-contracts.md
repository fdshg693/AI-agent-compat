# Step 1 の生データ（2026-12-27）

使い捨ての git リポジトリで、`claude -p`（haiku、`--setting-sources project`）・`codex exec`（ユーザーが信頼済み）・`copilot -p --trust-folder` を動かして採った。パスは置き換えてある。対話画面での見え方は確かめていない。

## A. ファイルが無いときの実測

どれも `PreToolUse`（Copilot は `preToolUse`）。

| ツール      | 登録                                             | 結果                                                             |
| ----------- | ------------------------------------------------ | ---------------------------------------------------------------- |
| Claude Code | `python3` + `args: [無いファイル]`               | 2 で終わり、Bash が止まる                                        |
| Claude Code | `uv` + `args: [run, --script, 無いファイル]`     | 2 で終わり、Bash が止まる                                        |
| Claude Code | `python3` + `args: [-c, ガード, 無いファイル]`   | 1 で終わり、Bash は動く。`hook_response` に標準エラーが残る      |
| Claude Code | 同じガードで、拒否を返すフック（空白を含むパス） | 拒否が効く。`sys.argv[0]`・`__file__` はフックのパス             |
| Codex       | `python3 "<root>/無いファイル"`                  | `Command blocked by PreToolUse hook` で止まる                    |
| Codex       | 末尾に `\|\| exit 1`                             | 動く。`codex exec --json` には何も出ない                         |
| Copilot     | `python3 無いファイル`、末尾に `\|\| exit 1`     | どちらも拒否                                                     |
| Copilot     | 末尾に `\|\| exit 0`                             | 動く。標準エラーは `--log-level debug` のログにだけ残る          |
| Copilot     | `.claude/settings.json` の文字列の `command`     | `\|\| exit 1` でも拒否                                           |
| Copilot     | `.claude/settings.json` の `python3` + `args`    | `bash`（引数が文字列だけ）は動く。`grep`（`-n: true`）は**拒否** |
| Copilot     | 同上に `bash`・`powershell`: `exit 0` を足す     | `grep` も動く。Claude Code では、足しても拒否のフックが効く      |

`grep` の拒否は、Copilot が `args` を捨てて `python3` だけを起動し、標準入力のペイロードを Python のコードとして読むため（`NameError: name 'true' is not defined`、終了コード 1）。ガードの有無に関係なく、今の登録でも起きる。`osx`・`linux`・`windows` のキーでも避けられた。

PowerShell 7（この端末の `pwsh`）で、`-Command` は外部コマンドの 2・3 を 1 に変える。Windows PowerShell 5.1 も文書では同じ（about_PowerShell_exe）。

### 試したガード

Python（3.9 と 3.14、`sh` と `pwsh` で確認。生成済みの `protect_generated.py` も同じ出力で、時間の差は見えない）:

```text
import os,sys;p=sys.argv[1];del sys.argv[0];sys.path[0]=os.path.dirname(p);os.path.isfile(p) or sys.exit('hook file not found: '+p);import runpy;runpy.run_path(p,run_name='__main__')
```

uv（`args` は `[-c, ガード, uv, run, --script, パス]`）:

```text
import os,subprocess,sys;p=sys.argv[-1];os.path.isfile(p) or sys.exit('hook file not found: '+p);sys.exit(subprocess.call(sys.argv[1:]) and 1)
```

`sys.path[0]` を直すのは、`-c` では作業フォルダが検索パスの先頭に入り、リポジトリの `json.py` などを読み込みうるため。

## B. 応答の実測

| ツール      | 応答                                       | 結果                                                                        |
| ----------- | ------------------------------------------ | --------------------------------------------------------------------------- |
| Claude Code | `SubagentStart` の `additionalContext`     | サブエージェントに届く                                                      |
| Claude Code | `SubagentStop` の `decision: block`        | 続く。2 回目は `stop_hook_active: true`                                     |
| Claude Code | `PostCompact` の `systemMessage`           | 文書に「捨てる」とある。`/compact` の結果の文にフックの出力がそのまま混ざる |
| Codex       | `SubagentStart` の文脈と `systemMessage`   | 文脈が届く                                                                  |
| Codex       | `SubagentStop` の `block`・`systemMessage` | 続く。無出力で 0 も受け付ける（`stop.rs` でも確認）                         |
| Codex       | `PostCompact` の `systemMessage`           | 0.179.0 のソースで受け付ける。`exec` では表示を確かめられない               |
| Copilot     | `subagentStart` の `additionalContext`     | サブエージェントに届く                                                      |
| Copilot     | `subagentStop` の `decision: block`        | 続く。2 回目は `stop_hook_active: true`                                     |

## B. 文書とソースだけで確かめたもの

- Claude Code: 内部のエージェント（プロンプトの提案、`/btw` など）の終わりにも `SubagentStop` が来る。`agent_type` は空か、`--agent`・`agent` 設定の名前になる。組み込みの `web-fetch` では、管理設定以外の `SubagentStop` は動かない
- Codex: `SessionEnd` はサブエージェントでは動かない（実測でも、親の終わりに 1 回だけ）
- Cursor: `subagentStart`（`subagent_id`・`subagent_type`・`parent_conversation_id`）は許可と拒否だけを返せる。`subagentStop`（`subagent_type`・`status`・`summary`・`loop_count`。`subagent_id` は無い）は `followup_message` を返せる。圧縮は `preCompact`（直前）だけ
- Antigravity: サブエージェントと圧縮のイベントは無い
- Kilo Code（`main` のソース）: 圧縮の成功後に `session.compacted`（`sessionID` だけ）。サブエージェントは、`parentID` のある `session.created` と `session.status` の idle で代える形になる

## ペイロード

### Claude Code 2.1.358

`SubagentStart`

```json
{
  "session_id": "bf369f24-04c1-4a1b-876b-eda98d784df8",
  "transcript_path": "/Users/me/.claude/projects/-work-repo/bf369f24-04c1-4a1b-876b-eda98d784df8.jsonl",
  "cwd": "/work/repo",
  "scratchpad_dir": "/tmp/scratchpad",
  "prompt_id": "22f89388-9d2c-456d-a87b-7d1e4bb391bc",
  "agent_id": "ac4c3f2c65a88331a",
  "agent_type": "general-purpose",
  "hook_event_name": "SubagentStart"
}
```

`SubagentStop`

```json
{
  "session_id": "bf369f24-04c1-4a1b-876b-eda98d784df8",
  "transcript_path": "/Users/me/.claude/projects/-work-repo/bf369f24-04c1-4a1b-876b-eda98d784df8.jsonl",
  "cwd": "/work/repo",
  "scratchpad_dir": "/tmp/scratchpad",
  "prompt_id": "22f89388-9d2c-456d-a87b-7d1e4bb391bc",
  "permission_mode": "default",
  "agent_id": "ac4c3f2c65a88331a",
  "agent_type": "general-purpose",
  "effort": { "level": "medium" },
  "model": "claude-haiku-5-5",
  "context_window": { "context_window_size": 1000000 },
  "hook_event_name": "SubagentStop",
  "stop_hook_active": false,
  "agent_transcript_path": "/Users/me/.claude/projects/-work-repo/bf369f24-04c1-4a1b-876b-eda98d784df8/subagents/agent-ac4c3f2c65a88331a.jsonl",
  "last_assistant_message": "NONE",
  "background_tasks": [
    {
      "id": "ac4c3f2c65a88331a",
      "type": "subagent",
      "status": "running",
      "description": "Find MARK- lines in context",
      "agent_type": "general-purpose"
    }
  ],
  "session_crons": []
}
```

`SubagentStop`

```json
{
  "session_id": "02a592b2-b49b-43cc-8e07-4d38dfea92f2",
  "transcript_path": "/Users/me/.claude/projects/-work-repo/02a592b2-b49b-43cc-8e07-4d38dfea92f2.jsonl",
  "cwd": "/work/repo",
  "scratchpad_dir": "/tmp/scratchpad",
  "prompt_id": "6f89bed9-158f-411f-aa79-f5f9ed9705e8",
  "permission_mode": "default",
  "agent_id": "aa15de5a515ace0f8",
  "agent_type": "",
  "effort": { "level": "medium" },
  "model": "claude-haiku-5-5",
  "context_window": { "context_window_size": 1000000 },
  "hook_event_name": "SubagentStop",
  "stop_hook_active": false,
  "agent_transcript_path": "/Users/me/.claude/projects/-work-repo/02a592b2-b49b-43cc-8e07-4d38dfea92f2/subagents/agent-aa15de5a515ace0f8.jsonl",
  "last_assistant_message": "<summary>\n1. Primary Request and Intent:\n   The user asked for a simple greeting…",
  "background_tasks": [],
  "session_crons": []
}
```

`SessionStart`

```json
{
  "session_id": "02a592b2-b49b-43cc-8e07-4d38dfea92f2",
  "transcript_path": "/Users/me/.claude/projects/-work-repo/02a592b2-b49b-43cc-8e07-4d38dfea92f2.jsonl",
  "cwd": "/work/repo",
  "scratchpad_dir": "/tmp/scratchpad",
  "prompt_id": "6f89bed9-158f-411f-aa79-f5f9ed9705e8",
  "hook_event_name": "SessionStart",
  "source": "compact",
  "model": "claude-haiku-5-5"
}
```

`PostCompact`

```json
{
  "session_id": "02a592b2-b49b-43cc-8e07-4d38dfea92f2",
  "transcript_path": "/Users/me/.claude/projects/-work-repo/02a592b2-b49b-43cc-8e07-4d38dfea92f2.jsonl",
  "cwd": "/work/repo",
  "scratchpad_dir": "/tmp/scratchpad",
  "prompt_id": "6f89bed9-158f-411f-aa79-f5f9ed9705e8",
  "hook_event_name": "PostCompact",
  "trigger": "manual",
  "compact_summary": "<summary>\n1. Primary Request and Intent:\n   The user asked for a simple greeting…"
}
```

`SessionStart`

```json
{
  "session_id": "2d07f4d1-6395-4e61-966a-b827e5a0572e",
  "transcript_path": "/Users/me/.claude/projects/-work-repo/2d07f4d1-6395-4e61-966a-b827e5a0572e.jsonl",
  "cwd": "/work/repo",
  "scratchpad_dir": "/tmp/scratchpad",
  "prompt_id": "8f1fd40f-983f-4aad-aa75-d75b78a75157",
  "agent_id": "af51b890d5f5d6e74",
  "agent_type": "general-purpose",
  "hook_event_name": "SessionStart",
  "source": "compact",
  "model": "claude-haiku-5-5"
}
```

`PostCompact`

```json
{
  "session_id": "2d07f4d1-6395-4e61-966a-b827e5a0572e",
  "transcript_path": "/Users/me/.claude/projects/-work-repo/2d07f4d1-6395-4e61-966a-b827e5a0572e.jsonl",
  "cwd": "/work/repo",
  "scratchpad_dir": "/tmp/scratchpad",
  "prompt_id": "8f1fd40f-983f-4aad-aa75-d75b78a75157",
  "agent_id": "af51b890d5f5d6e74",
  "agent_type": "general-purpose",
  "hook_event_name": "PostCompact",
  "trigger": "auto",
  "compact_summary": "<summary>\n1. Primary Request and Intent:\n   The user asked me to read six files …"
}
```

### Codex 0.179.0

`SubagentStart`

```json
{
  "session_id": "01a2b69d-bb44-72a3-a7b6-9c6f379b85e4",
  "turn_id": "01a2b69d-d40b-7cf3-9235-b815265229eb",
  "transcript_path": "/Users/me/.codex/sessions/2026/12/27/rollout-2026-12-27T17-28-46-01a2b69d-d3db-7ee1-acc1-13267951818a.jsonl",
  "cwd": "/work/repo",
  "hook_event_name": "SubagentStart",
  "model": "gpt-6-luna",
  "permission_mode": "default",
  "agent_id": "01a2b69d-d3db-7ee1-acc1-13267951818a",
  "agent_type": "default"
}
```

`SubagentStop`

```json
{
  "session_id": "01a2b69d-bb44-72a3-a7b6-9c6f379b85e4",
  "turn_id": "01a2b69d-d40b-7cf3-9235-b815265229eb",
  "transcript_path": "/Users/me/.codex/sessions/2026/12/27/rollout-2026-12-27T17-28-40-01a2b69d-bb44-72a3-a7b6-9c6f379b85e4.jsonl",
  "agent_transcript_path": "/Users/me/.codex/sessions/2026/12/27/rollout-2026-12-27T17-28-46-01a2b69d-d3db-7ee1-acc1-13267951818a.jsonl",
  "cwd": "/work/repo",
  "hook_event_name": "SubagentStop",
  "model": "gpt-6-luna",
  "permission_mode": "default",
  "stop_hook_active": false,
  "agent_id": "01a2b69d-d3db-7ee1-acc1-13267951818a",
  "agent_type": "default",
  "last_assistant_message": "MARK-CX-3"
}
```

`PostCompact`

```json
{
  "session_id": "01a2b69d-bb44-7412-9d7f-f2e0e858db0c",
  "turn_id": "01a2b69d-c772-7a53-9386-fd1e7d43bd9d",
  "transcript_path": "/Users/me/.codex/sessions/2026/12/27/rollout-2026-12-27T17-28-40-01a2b69d-bb44-7412-9d7f-f2e0e858db0c.jsonl",
  "cwd": "/work/repo",
  "hook_event_name": "PostCompact",
  "model": "gpt-6-luna",
  "trigger": "auto"
}
```

`PostCompact`

```json
{
  "session_id": "01a2b69d-bb40-79d3-9cc5-a4b951a57ea7",
  "turn_id": "01a2b69d-d527-75b0-914e-430431e506aa",
  "agent_id": "01a2b69d-d514-7df2-aaf0-2880b6da9888",
  "agent_type": "default",
  "transcript_path": "/Users/me/.codex/sessions/2026/12/27/rollout-2026-12-27T17-28-46-01a2b69d-d514-7df2-aaf0-2880b6da9888.jsonl",
  "cwd": "/work/repo",
  "hook_event_name": "PostCompact",
  "model": "gpt-6-luna",
  "trigger": "auto"
}
```

`SessionStart`

```json
{
  "session_id": "01a2b69d-bb44-7412-9d7f-f2e0e858db0c",
  "transcript_path": "/Users/me/.codex/sessions/2026/12/27/rollout-2026-12-27T17-28-40-01a2b69d-bb44-7412-9d7f-f2e0e858db0c.jsonl",
  "cwd": "/work/repo",
  "hook_event_name": "SessionStart",
  "model": "gpt-6-luna",
  "permission_mode": "default",
  "source": "compact"
}
```

`SessionEnd`

```json
{
  "session_id": "01a2b69d-93dc-7760-b28e-61c417ce518d",
  "transcript_path": "/Users/me/.codex/sessions/2026/12/27/rollout-2026-12-27T17-28-31-01a2b69d-93dc-7760-b28e-61c417ce518d.jsonl",
  "cwd": "/work/repo",
  "hook_event_name": "SessionEnd",
  "reason": "other"
}
```

### Copilot CLI 1.0.129（camelCase 登録）

`subagentStart`

```json
{
  "sessionId": "19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a",
  "timestamp": 1798359876431,
  "cwd": "/work/repo",
  "transcriptPath": "/Users/me/.copilot/session-state/19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a/events.jsonl",
  "agentName": "explore",
  "agentId": "dec73fb1-624f-4262-a8bb-969e6c4bceb8",
  "agentType": "explore",
  "parentAgentId": "19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a"
}
```

`subagentStop`

```json
{
  "sessionId": "19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a",
  "timestamp": 1798359879293,
  "cwd": "/work/repo",
  "transcriptPath": "/Users/me/.copilot/session-state/19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a/events.jsonl",
  "agentId": "dec73fb1-624f-4262-a8bb-969e6c4bceb8",
  "agentType": "explore",
  "agentName": "explore",
  "response": "hi",
  "stopReason": "end_turn",
  "stop_hook_active": false,
  "parentAgentId": "19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a"
}
```

`agentStop`

```json
{
  "sessionId": "dec73fb1-624f-4262-a8bb-969e6c4bceb8",
  "timestamp": 1798359879264,
  "cwd": "/work/repo",
  "transcriptPath": "/Users/me/.copilot/session-state/19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a/events.jsonl",
  "stopReason": "end_turn",
  "stop_hook_active": false,
  "agentId": "dec73fb1-624f-4262-a8bb-969e6c4bceb8",
  "agentType": "explore",
  "parentAgentId": "19e5ea85-881d-4ff1-b4c7-bf3df43bcf8a"
}
```
