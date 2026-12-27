---
type: Plan Step
---

# Step 3: ほかのツールの対応

## やること

Copilot・Codex・Kilo で `iter_activities` を実装する。Cursor・Cline・Antigravity は、Step 1 で形が分かったものだけを実装し、残りは「対応していない」と分かるようにする。

## 読むべきファイル

- 最優先: [Step 1 の調査結果](01-research-contracts.md#調査結果)、Step 2 で書いた `activity.py` と `claude.py` の実装
- 各ツールの読み取りの入口: `LOGS/agent_logs/adapters/copilot.py` の `_HIDDEN`・`_walk`、`codex.py` の `_parent_of`・`_response_item` にあたる処理、`kilo.py` の `part` の処理
- 実データが無いツール: `skills/plugins/ai-tools-knowledge/skills/{cursor,cline,antigravity}-logs/`

## 触るファイル

- 変更: `LOGS/agent_logs/adapters/{copilot,codex,kilo,cursor,antigravity}.py`・`adapters/cline/`、各 `LOGS/tests/test_*.py` と `fixtures/`、`LOGS/tests/test_activity.py`・`LOGS/AGENTS.md`

## 決定事項・注意点／落とし穴

- 対応の宣言（Step 2 で作る）は、実装したツールから順に足す。
- **Copilot**: スキルは `skill.invoked` 系を正とし、対になる `skill` ツールの呼び出しは数えない。フックは `hook.start` と `hook.end` を対にし、`input` は読み込んでも保持しない。対象のツール名だけは取り出してよい。サブエージェントは別セッションにならないので、`child_id` は `null`、時間は記録の値、トークンは記録の合計を `tokens_total` に入れる。フックは記録にスクリプト名が無いので、`name` は `null`。
- **Codex のスキル**: `SKILL.md` を読むコマンド（`cat`・`sed -n`・`head`・`nl` など）だけを `inferred` で数える。検索・一覧・編集のコマンドは除く。名前は `SKILL.md` の親フォルダ名。同じセッションで同じスキルを何度読んでも 1 回とする（分割して読むため）。
- Codex の `spawn_agent` には種類の指定が無いものが多い。種類が無ければ `name` は `null` にし、`task_name` を種類として扱わない（作業ごとに違う名前なので、集計が割れる）。子は `thread_spawn` の親で判定し、`parent_id` だけでは判定しない（今の `parent_id` には fork の元も入る）。
- **Kilo**: `task` で同じ子を再開すると、複数の呼び出しが同じ `child_id` を持ちうる。呼び出しはそれぞれ残し、合計の重複は Step 4 で防ぐ。
- **Cursor**: 記録に時刻が無く、直前のユーザーの行の時刻（分単位）を使う。`--since` の境目では正確でない。
- **Cline**: フックの記録はセッションの外のファイルにある。実装するなら `sessionId` で引き、`reason` は出さない。
- Codex の圧縮済みログ（`.jsonl.zst`）は、今と同じ条件で読めるものだけを対象にする。

## ルール更新ポイント

- `LOGS/AGENTS.md` の「アダプタを足す・直す手順」に、スキル・サブエージェント・フックの記録の確認と、対応する `kind` の宣言を足す

## 作業単位

- [ ] Copilot
- [ ] Codex
- [ ] Kilo と、形が分かった残りのツール

## 進め方

- **実行主体**: メインのエージェント。ツールごとに独立しているが、`AGENTS.md` と共通部分を同時に触るので並行させない。
- ツールごとに実機で `activity --tool <tool>` を流し、件数と警告を確かめる。
