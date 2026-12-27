---
type: Plan Step
---

# Step 2: `Activity` と `activity` コマンド、Claude Code の対応

## やること

スキル・サブエージェント・フックの「1 回の利用」を表す型と、それを一覧する `agent-logs activity` を作り、Claude Code で動かす。

- `Activity` の項目: `session_id`・`tool`・`ts`・`kind`（`skill`・`subagent`・`hook`）・`name`・`trigger`・`status`（`ok`・`error`・`blocked`・`null`）・`duration_ms`・`call_id`・`child_id`・`tokens_total`（ツールが合計だけを記録しているとき。内訳には分けない）・`evidence`
- `trigger` の値: スキルは `model`・`user`（スラッシュ）・`file-read`。フックはイベント名と対象のツール（例 `PreToolUse:Bash`）
- 対応の宣言: アダプタが、対応している `kind` を宣言する。`sources` に出し、`activity` では、選んだ種類に対応していないツールを標準エラーに 1 行で示す
- コマンド: 既存の共通フィルタに加え、`--kind`・`--name`（部分一致）・`--status`・`--session <id>`・`--json`・`--limit`

## 読むべきファイル

- 最優先: `LOGS/AGENTS.md`（規約）、`LOGS/agent_logs/adapters/claude.py` の `_walk`・`_IGNORED`・`iter_sessions`、[Step 1 の調査結果](01-research-contracts.md#調査結果)
- 型と出力の合わせ方: `LOGS/agent_logs/model.py`、`cli.py` の `cmd_sessions`・`cmd_search`、`query.py` の `iter_events`（警告にして続ける作り）
- テストの作り方: `LOGS/tests/conftest.py`・`test_claude.py`・`test_export.py`

## 触るファイル

- 新規: `LOGS/agent_logs/activity.py`、`LOGS/tests/test_activity.py`
- 変更: `LOGS/agent_logs/model.py`・`adapters/base.py`・`adapters/claude.py`・`cli.py`、`LOGS/tests/test_claude.py`・`test_export.py`・`fixtures/claude/`、`LOGS/AGENTS.md`

## 決定事項・注意点／落とし穴

- **フックは実行ごとに 1 件へまとめる。** まとめる鍵は Step 1 で決める。止めた記録があれば `blocked`、失敗の記録があれば `error`、それ以外は `ok`。
- 静かに成功したフックが記録されないと分かったら、件数を「実行回数」と呼ばず「記録された回数」とし、列名と説明にもそう書く。
- フックの `name` はスクリプトのファイル名。`python3`・`uv run`・`node` などの起動部分と引数は落とす。先頭の環境変数の代入（`TOKEN=... python3 hook.py`）と `bash -c '...'` は値が混ざりやすいので、フィクスチャに入れる。取り出せなければ `null` にし、コマンド全体を代わりに出さない。
- **フィクスチャのフック出力に偽の秘密の値を入れ**、`activity`（`--json` を含む）に出ないことと、`attachment` の値が `show --json --raw`・`search`・`export` に出ないことをテストする。`stop_hook_summary` の `raw` と、会話に写った文は今も出る。これは変えず、保証の範囲に含めない。
- `attachment` を `_IGNORED` から外さない。`iter_events` の結果が変わると、`show`・`search`・`export` に影響する。`Activity` は記録の側から組み立てる。
- fork で写された記録は数えない。元のセッションと二重になるため。ただし、元のファイルが無いときは数える（どこにも出なくなるため）。元が残っていて `--project` などの範囲外のときは数えない。`Event` の数え方は、このプランでは変えない。
- サブエージェントの `child_id` は `.meta.json` の `toolUseId` で結ぶ。子のファイルが消えていれば `null` にして、呼び出しは残す。孫（子が起動したもの）も同じ方法で結ぶ。親の呼び出しに結び付かない子（Workflow など）は、子の側から `trigger` を `workflow` として 1 件作り、黙って抜けないようにする。
- 子を探すときは、`--project`・`--until` をかける前の一覧を使う。別の worktree で動いた子や、後から始まった子を見失わないため。
- `--since` は `Activity` の時刻で切る。長いセッションの古い利用を混ぜないため。時刻が `null` のものは、今の `iter_events` と同じく残す。
- `Bash` で `SKILL.md` を読んだだけの記録は、Claude Code では数えない。スキルの編集や調査と区別できず、`Skill` の記録で足りるため。

## ルール更新ポイント

- `LOGS/AGENTS.md`: 表に `activity.py`、規約に `iter_activities` の契約・対応する `kind` の宣言・フックの本文を出さない決まり

## 作業単位

- [ ] `Activity`、`iter_activities` の既定の実装、対応の宣言と `sources` の表示、`activity` コマンド、Claude Code のスキルとサブエージェント（テスト・`AGENTS.md` を含む）
- [ ] Claude Code のフック（秘密の値が出ないことのテストを含む）

## 進め方

- **実行主体**: メインのエージェント。後のステップの前提になるので委任しない。
- 終わったら実機で `activity --since 7d` を流し、件数・警告・所要時間を確かめる。`Skill` と `Agent` の件数が `stats --by tool-name` と合うか、違えば理由を説明できること。
