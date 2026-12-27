---
type: Plan Step
---

# Step 2: `Activity` と `activity` コマンド、Claude Code の対応

## やること

スキル・サブエージェント・フックの「1 回の利用」を表す型と、それを一覧する `agent-logs activity` を作り、Claude Code で動かす。

- `Activity` の項目: `session_id`・`tool`・`ts`・`kind`（`skill`・`subagent`・`hook`）・`name`・`trigger`・`status`（`ok`・`error`・`blocked`・`null`）・`duration_ms`・`call_id`・`child_id`・`tokens_total`（ツールが合計だけを記録しているとき。内訳には分けない）・`evidence`
- `trigger` の値: スキルは `model`・`user`（スラッシュ）・`preload`（サブエージェント定義）・`file-read`。フックはイベント名と対象のツール（例 `PreToolUse:Bash`）
- 対応の宣言: アダプタが、対応している `kind` を宣言する。`sources` に出し、`activity` では、選んだ種類に対応していないツールを標準エラーに 1 行で示す
- コマンド: 既存の共通フィルタに加え、`--kind`・`--name`（部分一致）・`--status`・`--session <id>`・`--json`・`--limit`

## 読むべきファイル

- 最優先: `LOGS/AGENTS.md`（規約）、`LOGS/agent_logs/adapters/claude.py` の `_walk`・`_IGNORED`・`iter_sessions`、[Step 1 の調査結果](01-research-contracts.md#調査結果)
- 型と出力の合わせ方: `LOGS/agent_logs/model.py`、`cli.py` の `cmd_sessions`・`cmd_search`、`query.py` の `iter_events`（警告にして続ける作り）
- テストの作り方: `LOGS/tests/conftest.py`・`test_claude.py`・`test_export.py`

## 触るファイル

- 新規: `LOGS/agent_logs/activity.py`、`LOGS/tests/test_activity.py`
- 変更: `LOGS/agent_logs/model.py`・`adapters/base.py`・`adapters/claude.py`・`cli.py`・`readers.py`、`LOGS/tests/fixtures/claude-activity/`（新規）、`LOGS/AGENTS.md`

## 決定事項・注意点／落とし穴

- **フックは実行ごとに 1 件へまとめる。** 鍵は `toolUseID`・`hookEvent`・`command`。`hook_success` は `ok`、`hook_blocking_error` は `blocked`、`hook_non_blocking_error` と `hook_cancelled`（時間切れ）は `error`。`hook_additional_context`・`hook_system_message` は `hook_success` の写しなので数えない。
- **`PreToolUse` が止めた分は `tool_result` から作る。** `is_error` で、本文が `PreToolUse:<ツール> hook error: ` で始まるもの。続く `[<コマンド>]: ` からスクリプト名を取り、無ければ（JSON での拒否）`name` は `null`。理由の文は保持しない。ツールの出力に同じ文字列が写ることがあるので、`is_error` と先頭一致の両方を条件にする。
- **`Stop` は `stop_hook_summary` から作る。** 同じ `toolUseID` の `attachment` は、成否を決めるためだけに使い、別の 1 件にしない。`SubagentStop` は `attachment` から作る。
- 静かに成功したフックは（`Stop` 以外）記録されない。件数を「実行回数」と呼ばず「記録された回数」とし、列名と説明にもそう書く。
- フックの `name` はスクリプトのファイル名。`python3`・`uv run`・`node` などの起動部分と引数は落とす。先頭の環境変数の代入（`TOKEN=... python3 hook.py`）と `bash -c '...'` は値が混ざりやすいので、フィクスチャに入れる。取り出せなければ `null` にし、コマンド全体を代わりに出さない。
- **フィクスチャのフック出力に偽の秘密の値を入れ**、`activity`（`--json` を含む）に出ないことと、`attachment` の値が `show --json --raw`・`search`・`export` に出ないことをテストする。`stop_hook_summary` の `raw` と、会話に写った文は今も出る。これは変えず、保証の範囲に含めない。
- `attachment` を `_IGNORED` から外さない。`iter_events` の結果が変わると、`show`・`search`・`export` に影響する。`Activity` は記録の側から組み立てる。
- fork で写された記録は数えない。元のセッションと二重になるため。
  - `forkedFrom` のあるもの: 元のファイルが無いときだけ数える（どこにも出なくなるため）。元が残っていて `--project` などの範囲外のときは数えない。
  - 印の無いもの（`--fork-session`、写された `subagents/`）: 読んだ範囲の中で、呼び出し ID（無ければ `uuid`）が同じものを 1 件にする。元が範囲外なら写しを数える。元を探すために全件を読まない。
  - `isFork` の子に入っている、自分を起動した `Agent` の呼び出しは数えない。
- `Event` の数え方は、このプランでは変えない。
- サブエージェントの `child_id` は `.meta.json` の `toolUseId` で結ぶ。子のファイルが消えていれば `null` にして、呼び出しは残す。孫（子が起動したもの）も同じ方法で結ぶ。親の呼び出しに結び付かない子（Workflow など）は、子の側から `trigger` を `workflow` として 1 件作り、黙って抜けないようにする。
- `context: fork` のスキルも子を作る。`toolUseId` が `Skill` の呼び出しを指す子と、`isWholeTurn` の子（スラッシュで使ったとき）は、サブエージェントではなくスキルとして 1 件だけ数え、`child_id` に子を入れる。後者の名前は子の `attributionSkill` から取る。
- `SendMessage` での再開は、新しい起動として数えない。
- スラッシュのスキルは、`user` の文字列が `<command-message>` で始まるものだけ。`<command-name>` で始まるものは組み込みなので数えない。サブエージェント定義での事前読み込み（`isMeta` で `<skill-format>`）は、`trigger` を `preload` として数える。
- 子を探すときは、`--project`・`--until` をかける前の一覧を使う。別の worktree で動いた子や、後から始まった子を見失わないため。
- `--since` は `Activity` の時刻で切る。長いセッションの古い利用を混ぜないため。時刻が `null` のものは、今の `iter_events` と同じく残す。
- `Bash` で `SKILL.md` を読んだだけの記録は、Claude Code では数えない。スキルの編集や調査と区別できず、`Skill` の記録で足りるため。

## 実行中に判明した変更

- Step 1 の結果で、フックの取り出し元（`PreToolUse` の拒否は `tool_result`、`Stop` は `stop_hook_summary`）、写しの除き方、`context: fork` のスキル、事前読み込みの扱いを決めた。
- background のサブエージェントは、`tool_result` ではなく終了の通知（`<task-notification>`）に成否・トークン・時間が残る。最初の通知を使う（以降は再開した分）。
- 人や権限ルールの拒否と `killed` は失敗ではないので、`status` を `null` にする（Step 4 の成否の決定と同じ）。
- `stop_hook_summary` の `command` に表示用の文が入ることがある。結び付かない `attachment` があればその名前を使い、無ければ `null` にする。
- どの呼び出しにも結び付かず Workflow でもない子は、`trigger` を `null` として 1 件作る。
- 既存のテストが `fixtures/claude/` の件数を固定しているので、フィクスチャは `fixtures/claude-activity/` に分けた。`readers.py` に、必要な行だけをパースする `only_if_contains` を足した。
- 秘密の値が `export` に出ないことのテストも `test_activity.py` に置いたので、`test_claude.py`・`test_export.py` は変えていない。

実機での確認（2026-12-28）: `Skill`・`Agent` の件数は `stats --by tool-name` より少し少ない。差はすべて fork で写された呼び出しで、取りこぼしは無い。警告は 0 件、所要時間は `--since 7d` で約 5 秒、全件で約 13 秒。

## ルール更新ポイント

- `LOGS/AGENTS.md`: 表に `activity.py`、規約に `iter_activities` の契約・対応する `kind` の宣言・フックの本文を出さない決まり

## 作業単位

- [x] `Activity`、`iter_activities` の既定の実装、対応の宣言と `sources` の表示、`activity` コマンド、Claude Code のスキルとサブエージェント（テスト・`AGENTS.md` を含む）
- [x] Claude Code のフック（秘密の値が出ないことのテストを含む）

## 進め方

- **実行主体**: メインのエージェント。後のステップの前提になるので委任しない。
- 終わったら実機で `activity --since 7d` を流し、件数・警告・所要時間を確かめる。`Skill` と `Agent` の件数が `stats --by tool-name` と合うか、違えば理由を説明できること。
