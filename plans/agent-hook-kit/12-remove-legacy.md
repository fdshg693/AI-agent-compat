---
type: Plan Step
---

# Step 12: 旧来の道を消し、逆戻りを止める

> [11-migrate-claude-hooks.md](11-migrate-claude-hooks.md) の続き。

## やること

`adapters/` と、キットの型を使わずにビルドする機能を消す。概要の完了条件をテストで検査し、文書の書き方を 1 通りにして、`v0.2.0` を出す。

## 読むべきファイル・実行推奨Grep

**消し残しを見つけるため（優先度: 高）**

- Grep: `adapters` を `agent-compat/`・`maintenance/`・`registry/`・`workflow/agentflow-workflows/src/agentflow_workflows/auto_refactor/`・`skills/plugins/cc-knowledge/`・`tools/_plugin/my-tools/` に
- 読む: `agent-compat/hooks/agent-hook-kit/agent_hook_kit/build/{project,hook_specs,builder,inliner}.py` の、`module` が無いときの分岐

**公開の手順を合わせるため（優先度: 中）**

- 読む: [06-docs-and-release.md](06-docs-and-release.md)、`agent-compat/hooks/agent-hook-kit/CHANGELOG.md`

## 触るファイル

### 新規

- `agent-compat/hooks/agent-tooling/tests/test_hook_rules.py`

### 変更

- `agent-compat/hooks/agent-hook-kit/`: `build/`（`adapters` の設定を廃止し、`module` を必須にする）、`tests/`、`README.md`・`AGENTS.md`・`CHANGELOG.md`、`pyproject.toml`（版）
- `agent-compat/hooks/agent-tooling/`: `agent-hook-kit.toml`、`README.md`・`AGENTS.md`、`agent_tooling/hooks/AGENTS.md`、`tests/test_builder.py`
- `agent-compat/_plugin/agent-compat-tools/skills/writing-agent-hooks/` — 新しい型と、廃止した設定
- `agent-compat/.agents/protect-generated.json`（案内文）、`agent_tooling/notify/`（`AGENTS.md`・`__init__.py`）、`agent_tooling/hooks/`（`REFERENCES.md`・`justfile`・`scenarios/README.md`・各 `hook.yaml` のコメント）
- `tools/_plugin/my-tools/skills/task-tracker/`（`SKILL.md`・`PLAN.md`。`tools` サブモジュール）
- `maintenance/docs/hook-distribution.md`、`maintenance/lefthook/submodule.yml`、`maintenance/scripts/analysis/collectors/jscpd.py` と `maintenance/scripts/tests/test_analysis_collectors_jscpd.py`

### 削除

- `agent-compat/hooks/agent-tooling/agent_tooling/adapters/`（残りの全部）

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                                                                                                                     | 理由                                                                                 |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| 検査は構文木で行う。対象は `generated/` を除く `agent_tooling/` 全体。禁じるもの: `sys.stdin`、イベントの `raw`・`tool_input`・`result`、`<agent>_payload`・`NativeEvent`・`NativeOutput` の import、`hookSpecificOutput` などの出力キー | 文字列の検索では、説明文に当たる一方で、別名を見逃す                                 |
| 対象を本体だけにしない                                                                                                                                                                                                                   | 自作の読み取りを `core/` や `scenarios/<id>/` の別のモジュールへ移せば、通ってしまう |
| 設定ファイルや状態の `json.loads` は許す                                                                                                                                                                                                 | 禁じたいのは、ツールとの入出力の自作だけ                                             |
| `adapters` の廃止は互換性を壊す変更として `CHANGELOG.md` に書き、版を 0.2.0 にする                                                                                                                                                       | 0.x では互換性を約束していない。設定に残っていれば、黙って無視せずエラーで案内する   |

- 落とし穴: `writing-agent-hooks` スキルには、2026-12-26 の時点でコミットしていない変更がある。中身を確かめてから足し、上書きしない。
- 落とし穴: `catalog.json` と `sourcemap.json` の形は `skill-tools` との契約なので変えない。

## ルール更新ポイント

- `agent-compat/hooks/agent-hook-kit/AGENTS.md`・`agent-tooling/AGENTS.md`・`agent_tooling/hooks/AGENTS.md`: 旧来の書き方の説明を消し、`test_hook_rules.py` が検査することを書く
- `agent_tooling/notify/AGENTS.md`・`maintenance/docs/hook-distribution.md`: フックの本体の置き場所

## 作業単位

- [x] 逆戻りの検査を足し、18 本すべてで通す
- [x] `adapters/` とキットの旧来の道を消し、参照している設定・スクリプトを直す
- [x] 文書と使い方スキルを直す
- [x] アンブレラと各サブモジュールに入れたフックを更新する
- [x] ユーザーの了承を得て、グローバルのフック（`~/.claude/hooks`・`~/.codex/hooks`・`~/.config/kilo/plugin`）を更新し、`agent-compat`・`skills`・`tools` を push して `agent-hook-kit-v0.2.0` のタグを打つ（公開した URL から、`uvx` と開発用の依存の両方で入れ直して確かめた）
- [ ] アンブレラのコミットと push

## 計画との差分

- 空になった `agent_tooling/hooks/agents/` も消した
- キットの `inliner.py` から、PEP 723 のブロックの読み取りも消した。ブロックはビルドだけが書く。`sourcemap.json` の `kind` は `inlined`・`seed` と、ビルドが書いた行の 3 種類だけになった（形は変えていない）
- 検査は、計画の項目に加えて `hook.native`・`shlex`・`input()`・`open(0)`・`getattr(event, "raw")` も止める
- `maintenance/docs/static-analysis.md` と `writing-hooks` スキルの古い案内も直した
- 生成物の変化は、`notify`・`stop_alert` に入る説明文 1 行だけ。`catalog.json` は変わっていない
- この端末には `.claude/skill-tools.hooks.yaml` が無く、`just` の 2 つのレシピは何もできない。同じ更新を `skill-tools hooks update --source local` で行った。Claude Code の登録の起動コマンドは、`skill-tools` の今の決まりで `python` から `python3` に変わった
- アンブレラの Codex 用の `nested_agents_md`・`scoped_rules`・`agent_sessions` は、ユーザーが意図して外した（グローバルに入れてあるため）。戻さない。`skill-tools` の管理の記録に残っていた分も消した

## 中断メモ

- **済んだこと**: コードと文書（`eac97d8`・`8643d8c`・`4fa4918`）、入れ済みのフックの更新（グローバルも。登録は変わっていない）、サブモジュールの push、タグ `agent-hook-kit-v0.2.0`（`8643d8c`）と公開版の確認
- **残り**: アンブレラの push（コミットは `5d48b1f`。`auto-refactor-improvements` の分とまとめた）
- **次にやること**: アンブレラを push し、このステップを `done` にする
- **再開条件**: ユーザーが push を了承する

## 進め方

- **実行主体**: メインのエージェント。
