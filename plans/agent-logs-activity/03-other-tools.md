---
type: Plan Step
---

# Step 3: ほかのツールの対応

## やること

Copilot・Codex・Kilo で `iter_activities` を実装する。Cursor・Cline・Antigravity は、[Step 6](06-research-remaining-clis.md) で形が分かった種類を実装し、記録の無い種類は「対応していない」と分かるようにする。

## 読むべきファイル

- 最優先: [Step 1 の調査結果](01-research-contracts.md#調査結果)、Step 2 で書いた `activity.py` と `claude.py` の実装
- 各ツールの読み取りの入口: `LOGS/agent_logs/adapters/copilot.py` の `_HIDDEN`・`_walk`、`codex.py` の `_parent_of`・`_response_item` にあたる処理、`kilo.py` の `part` の処理
- Cursor・Cline・Antigravity: [Step 6 の調査結果](06-research-remaining-clis.md#調査結果)と `skills/plugins/ai-tools-knowledge/skills/{cursor,cline,antigravity}-logs/`

## 触るファイル

- 変更: `LOGS/agent_logs/adapters/{copilot,codex,kilo,cursor,antigravity}.py`・`adapters/cline/`、各 `LOGS/tests/test_*.py` と `fixtures/`、`LOGS/tests/test_activity.py`・`LOGS/AGENTS.md`

## 決定事項・注意点／落とし穴

- 対応の宣言（Step 2 で作る）は、実装したツールから順に足す。
- **Copilot**: スキルは `skill.invoked` 系を正とし、対になる `skill` ツールの呼び出しは数えない。フックは `hook.start` と `hook.end` を対にし、`input` は読み込んでも保持しない。対象のツール名だけは取り出してよい。サブエージェントは別セッションにならないので、`child_id` は `null`、時間は記録の値、トークンは記録の合計を `tokens_total` に入れる。フックは記録にスクリプト名が無いので、`name` は `null`。`success: true` でも拒否のことがあるので、`output` に `Denied by preToolUse hook` で始まる値か `decision: "block"` があれば `blocked` とする。フックの異常終了による拒否は `error` とする。`preToolUse` の対象のツールは `toolCalls[]` から取る。
- **Codex のスキル**: `<skill>` で始まる `user` の `message` は、人の明示的な指定として `recorded`・`trigger: user` で数える。ほかは推定。`SKILL.md` を読むコマンド（`cat`・`sed -n`・`head`・`nl` など）だけを `inferred` で数える。検索・一覧・編集のコマンドは除く。読むコマンドの多くは `exec` の JavaScript の中にあり、1 回に複数のコマンドが混ざるので、`SKILL.md` のパスを引数に取るコマンドごとに判定する。名前は `SKILL.md` の親フォルダ名。同じセッションで同じスキルを何度読んでも 1 回とする（分割して読むため）。
- Codex の `spawn_agent` には種類の指定が無いものが多い。種類が無ければ `name` は `null` にし、`task_name` を種類として扱わない（作業ごとに違う名前なので、集計が割れる）。子との結び付けは `SubAgentActivity` の `started`、次に結果の `agent_id` を使う。`spawn_agent` の無い子は、子の側から 1 件作る。子は `thread_spawn` の親で判定し、`parent_id` だけでは判定しない（今の `parent_id` には fork の元も入る）。
- Codex の fork とサブエージェントの rollout には、元の履歴が写る。`forked_from_id` のあるファイルでは、元の rollout にある `call_id` を数えない。元のファイルが無いときは数える。`<skill>` ブロックには `call_id` が無いので、写しの範囲（時刻が作成と同じ秒のもの）で除く。
- **Kilo**: `task` で同じ子を再開すると、複数の呼び出しが同じ `child_id` を持ちうる。呼び出しはそれぞれ残し、合計の重複は Step 4 で防ぐ。
- Kilo の background の `task` は、子が終わる前に `completed` になる。`duration_ms` は `null` にし、時間は子のセッションから求める。
- Cursor・Cline・Antigravity は、Step 6 で実データの記録を確かめた種類だけを実装する。確かめられなかった種類は推測で実装せず、「対応していない」とする。
- **Cursor**:
  - 記録に時刻が無く、直前のユーザーの行の時刻（分単位）を使う。`--since` の境目では正確でない。
  - スキル: `<manually_attached_skills>` の `Skill Name:` は `recorded`・`trigger: user`。`Read` の `input.path` が `SKILL.md` で終わるものは `inferred`。同じセッションの同じスキルは 1 回とする。
  - サブエージェント: `Task`・`Subagent` に加えて、`CallDynamicTool` の `namespace: cursor`・`toolName: Task` を数える。`GetDynamicTools` は数えない。`name` は `subagent_type`。`child_id` と `duration_ms` は `store.db` の結果の `agentId`・`durationMs` から取る。IDE のセッションは `store.db` が無いので、どちらも `null`。
  - フック: `store.db` の結果のうち、`Hook blocked with message:` で始まる `rejected.reason` を `blocked` とする。ほかの `reason` 付きの拒否も `blocked` とし、`evidence` は `inferred` にする（決まった文が無い）。`<hooks_context>` は `sessionStart` の成功とする。`name` と時間は `null`、理由は出さない。対応していると示すときの注意は Antigravity と同じ。IDE は「対応していない」とする。
  - `store.db` は読み取り専用で開き、`latestRootBlobId` から辿ったメッセージだけを読む。`*EncryptionKey` は保持しない。
- **Antigravity**:
  - スキル: `USER_INPUT` の `<SKILL>The user has explicitly invoked the (<名前>) skill.` は `recorded`・`trigger: user`。`read_file` の `args.Path` が `SKILL.md` で終わるものは `inferred`。Codex と同じく、同じセッションの同じスキルは 1 回とする。
  - サブエージェント: `invoke_subagent` の `TypeName` を `name`、結果の `conversationId` を `child_id` にする。結果の `DONE` は起動の成功だけなので、`duration_ms` は `null`（時間は子のセッションから求める）。`ERROR` は失敗とする。`args.Subagents`（配列）の形も受け付ける。
  - フック: `error` が `tool call denied by pre-tool hook:` で始まる結果と、`Stop hook blocked termination:` の `SYSTEM_MESSAGE` を `blocked`、`injected by a <イベント名> hook:` を成功とする。`name` と時間は `null`、理由と本文は出さない。残るのは一部の実行だけなので、「対応している」と示すときに、回数が実行回数ではないことを `AGENTS.md` に書く。
- **Cline**:
  - スキル: `skills` ツールの `input.skill`。結果が `Skill "…" not found.` で始まれば失敗とする（`is_error` は付かない）。
  - サブエージェント: `spawn_agent`（`name` は `null`）と `subagent_<名前>`。`child_id` は、依頼文が子の最初の本文と一致し、候補が 1 つに決まるときだけ入れる。決まらなければ `null`。トークンは結果の `usage` を使える。
  - **先に、子の重複を直す。** `sessions.db` の `<親>__agent_<uuid>` と `agent_<uuid>.messages.json` が別のセッションとして 2 件になる。ファイルの `sessionId` を正とし、孫の親は `parent_agent_id` から求める（`parent_session_id` は孫でも一番上の親）。
  - フック: `<hook_context source="…">` の注入しか残らず、止めた記録も無い。「対応していない」とする。`logs/hooks.jsonl` は監査ログなので使わない。
- Codex の圧縮済みログ（`.jsonl.zst`）は、今と同じ条件で読めるものだけを対象にする。

## 実行中に判明した変更

- Step 1 の結果で、Codex の写しの除き方と明示的なスキル指定、Copilot の拒否の判定を加えた。
- Cursor・Cline・Antigravity は、Step 6 で CLI を使って確かめてから実装することにした。
- Step 6 の結果で、Antigravity と Cline の決定事項を書いた。Cline の子の重複の修正を加えた。
- 一部しか残らない種類（Cursor・Antigravity のフック、Cline の旧タスク形式）を示すため、`activity_gaps` を `base.py` に足し、`activity` が標準エラーに 1 行ずつ出すようにした。`activity.py`・`cli.py` も変わった。
- Copilot の `preToolUse` は 1 回の実行が複数の呼び出しを見る。ツールが 1 種類に決まらないときは、`trigger` をイベント名だけにする。止めた呼び出しが 1 つなら、それを指す。
- Cursor は A と B に共通の ID が無いので、呼び出しをツール名と入力の一致で結ぶ。フックのイベント名は残らないので `preToolUse` とし、ほかの実行前のフックと区別しない。
- Codex の `spawn_agent` に種類が無くても、子の `agent_role` があればそれを `name` にする。明示した後に `SKILL.md` を読んだ分は、同じ利用として数えない。

実機での確認（2026-12-28）: 警告は 0 件。Copilot・Kilo は記録の件数と、Codex の子は rollout の数と一致した。Antigravity はフックの 4 つの形をすべて読めた。Cursor と Cline は対象のログがこの端末に無く（Cursor の IDE に該当する記録が無い、Cline は 0 件）、フィクスチャと、Step 6 で見た記録の形との照合だけで確かめた。

## ルール更新ポイント

- `LOGS/AGENTS.md` の「アダプタを足す・直す手順」に、スキル・サブエージェント・フックの記録の確認と、対応する `kind` の宣言を足す

## 作業単位

- [x] Copilot
- [x] Codex
- [x] Kilo
- [x] Cursor・Cline・Antigravity（記録の無い種類は「対応していない」の表示）

## 進め方

- **実行主体**: メインのエージェント。ツールごとに独立しているが、`AGENTS.md` と共通部分を同時に触るので並行させない。
- ツールごとに実機で `activity --tool <tool>` を流し、件数と警告を確かめる。
