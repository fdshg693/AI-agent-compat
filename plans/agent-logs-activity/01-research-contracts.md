---
type: Plan Step
---

# Step 1: 数え方を左右する記録の意味を確かめる

## やること

下の「残る調査」を実ログと使い捨てのセッションで確かめ、結果を「調査結果」と知識スキルに書く。

## 調査観点

**分かっていること**（2026-12-27、この端末の実ログの構造を確認。Codex・Copilot・Kilo も実データあり）

| ツール      | スキル                                                                                                        | サブエージェント                                                                                                                             | フック                                                                                                                         |
| ----------- | ------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Claude Code | `Skill` の入力 `skill`。スラッシュは `user` の `<command-name>`。候補は `attachment` の `skill_listing.names` | `Agent` の入力 `subagent_type`。子の `.meta.json` の `toolUseId` が親の呼び出し ID と一致し、`agentType` もある                              | `attachment` の `hook_success`・`hook_blocking_error`・`hook_non_blocking_error` など。Stop は `system` の `stop_hook_summary` |
| Copilot     | `skill.invoked`・`skill.invoked_ref`（`name`・`trigger`）。同じ利用が `skill` ツールの呼び出しにも出る        | `subagent.started`・`completed`（`agentName`・`toolCallId`・`durationMs`・`totalTokens`）。子は同じファイル                                  | `hook.start` と `hook.end`（`hookType`・`success`）を `hookInvocationId` で対にできる。スクリプト名は無い                      |
| Codex       | 専用の記録はほぼ無い。`SKILL.md` を読むコマンドから推定する                                                   | `spawn_agent` の呼び出し。子の `session_meta` に `parent_thread_id`・`agent_path`・`agent_role`。`item_completed` の `SubAgentActivity` にも | 実行の記録は見つからない。まれに `HookPrompt`                                                                                  |
| Kilo        | `skill` ツールの入力 `name`                                                                                   | `task` ツールの入力 `subagent_type` と、`metadata.sessionId`（子）                                                                           | 記録は見つからない                                                                                                             |

- Claude Code の `hook_success` は、`toolUseID` とイベント名が同じ `hook_additional_context`・`hook_system_message` を伴う。記録を 1 行ずつ数えると二重・三重になる。
- Claude Code の `api-request*` の行は会話を重複して含む。今の読み取りは飛ばしているので、新しい処理も同じ入口を通す。

**残る調査**

- **Claude Code のフック**: 何も出力せず 0 で終わったフックは記録されるか。`PreToolUse` を登録しているのに、`Bash` の呼び出しより記録がずっと少ないので、記録されない見込み。そうなら「実行回数」や「止めた割合」は出せない。何も出さない・文脈を返す・JSON で拒否する・終了コード 2・そのほかの非 0・時間切れの 6 通りを、使い捨てのプロジェクトで 1 回ずつ起こして比べる
- フックが止めたときの文が、`tool_result` や `isMeta` の `user` にも写るか（今の `search`・`export` に出る範囲を知るため）
- 同じイベントに複数のフックがあるとき、`command` の無い記録がどのフックのものか分かるか
- `stop_hook_summary` と、`Stop` の `attachment` は同じ実行を二重に記録するか
- `assistant` の `attributionSkill`・`attributionAgent`・`attributionMcpServer` は、いつ付き、いつ外れるか。スキルごとのトークンに使ってよいか
- `skill_listing` は毎回全件か、差分のこともあるか。候補に出ないスキルや、`Skill` を通らない利用（サブエージェント定義での事前読み込みなど）は記録に残るか
- Workflow から起動した子（`subagents/workflows/`）は、親の `Agent` の呼び出しに結び付くか
- 同じサブエージェントを再開したとき、呼び出しと子の記録はどう残るか（Claude Code・Codex・Kilo）
- fork したセッションの `forkedFrom` 付きの記録、`forkedFrom` なしで呼び出し ID が重なる記録の、それぞれの原因
- **スラッシュコマンド**: `/clear` などの組み込みとスキルを、`skill_listing.names` との照合で分けられるか。同じ利用が `Skill` の呼び出しとしても残るか
- **Codex**: `SubAgentActivity` の `id` と `agent_thread_id` で、呼び出しと子が結び付くか（`task_name` と `agent_path` の末尾の照合だけでは、結び付かないものが多い）。子の無い呼び出しは失敗か、ログの削除か。revert の rollout に、元の履歴が写されるか
- **Cursor・Cline・Antigravity**: この端末のログと知識スキルで分かる範囲。実データが無いものは「未確認」とする。手がかりは、Cline の `logs/hooks.jsonl`（`sessionId` 付き）と、Cursor の `Task`・`Subagent` の `subagent_type`

## 調査結果

2026-12-28 に、実ログの構造と使い捨てのセッションで確かめた。記録の形は知識スキルが正本: [Claude Code](../../../skills/plugins/cc-knowledge/skills/claude-logs-investigate/log-format.md#スキルサブエージェントフックの記録)・[Codex](../../../skills/plugins/ai-tools-knowledge/skills/codex-logs/SKILL.md#スキルサブエージェントフックの記録)・[Copilot](../../../skills/plugins/ai-tools-knowledge/skills/copilot-logs/SKILL.md#スキルサブエージェントフックの記録)・[Kilo](../../../skills/plugins/ai-tools-knowledge/skills/kilo-logs/SKILL.md#スキルサブエージェントフックの記録)。

後のステップの決定に影響したこと:

- **Claude Code のフックの「実行回数」と「止めた割合」は出せない。** 無言で成功したフックは、`Stop` 以外では記録されない。Copilot は毎回記録するので出せる。
- **`PreToolUse` が止めた記録は `attachment` に無く、`tool_result` にしか無い。** JSON で拒否したときは、どのフックかも分からない。
- **写しは `forkedFrom` だけでは見分けられない。** `--fork-session` の写しには印が無い。Codex の fork とサブエージェントにも元の履歴が写る。どれも呼び出し ID は変わらない。
- `attributionSkill` は、スキルの後の同じターン全体に付く。スキル自体の費用ではない。
- スラッシュで使ったスキルと組み込みのコマンドは、先頭のタグで見分けられる。候補の一覧との照合では、`disable-model-invocation` のスキルを取りこぼす。
- 子の側からしか分からない利用がある: Workflow の子、`context: fork` のスキルをスラッシュで使ったとき、`spawn_agent` の無い Codex の子。
- Codex の明示的なスキル指定には、専用の記録（`<skill>` ブロック）がある。

未確認: Cursor・Cline・Antigravity のスキル・サブエージェント・フック（この端末のログに該当する記録が無い。Cline はセッションが 0 件）、Codex の revert の rollout。

## 作業単位

- [x] Claude Code の調査と、`claude-logs-investigate/log-format.md` の更新（`skills/` でコミット）
- [x] Codex・Copilot・Kilo の調査と、各 `*-logs` スキルの更新（`skills/` でコミット）。`codex-logs` の「実データで確かめていない」も、確かめた範囲に合わせて直す
- [x] Cursor・Cline・Antigravity の調査。新しく分かったことがあれば各 `*-logs` スキルを更新する（`skills/` でコミット）
- [x] 調査結果をこのファイルに書き、Step 2〜4 に反映する

## 進め方

- **実行主体**: メインのエージェント。集計スクリプトは scratchpad に置き、キー名と件数だけを出して本文は出さない。
- フックを起こす確認は、使い捨てのプロジェクトの設定だけで行う。ユーザーの設定は変えない。
