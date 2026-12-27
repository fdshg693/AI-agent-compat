---
type: Plan Step
---

# Step 6: 文書・使い方スキルと配布

> [05-dogfood-this-repo.md](05-dogfood-this-repo.md) の続き。着手前に概要の確認事項 1・2・4（名前・配布方法・サブパッケージの形）を確定させる。

## やること

このリポジトリを知らない人とエージェントが、別のリポジトリでキットを使える状態にする。

## 読むべきファイル・実行推奨Grep

**スキルと登録の作法を合わせるため（優先度: 高）**

- 読む: `maintenance/docs/tool-companion-skills.md`、`agent-compat/_plugin/agent-compat-tools/skills/agent-logs-cli/SKILL.md`
- 読む: `registry/repo-tools.yaml` の `agent-logs`、`maintenance/docs/tool-conventions.md`

**既存の案内と役割を分けるため（優先度: 中）**

- 読む: `skills/plugins/cc-knowledge/skills/writing-hooks/SKILL.md`、`skills/plugins/ai-tools-knowledge/skills/` の `codex-hooks`・`copilot-hooks` — 仕様の知識はこちらが正本
- 読む: `tools/.github/workflows/tool-release.yml` — `tools/` だけが対象で、`agent-compat` には使えないことの確認

## 触るファイル

### 新規

- `agent-compat/_plugin/agent-compat-tools/skills/writing-agent-hooks/`（`SKILL.md`・`README.md`）

### 変更

- `agent-compat/hooks/agent-hook-kit/README.md` — 導入、最初の 1 本、ツール別の対応表、テスト、配布、できないこと
- `agent-compat/_plugin/agent-compat-tools/README.md`・`.claude-plugin/plugin.json`、`registry/repo-tools.yaml`・`registry/device-setup.yaml`、`maintenance/docs/hook-distribution.md`

## 決定事項・注意点／落とし穴

| 決定                                                                                                              | 理由                                                                                                                    |
| ----------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| 版は 0.x で始め、試用が終わるまで互換性を約束しない                                                               | Step 7 の結果で API を変えるため                                                                                        |
| 別のリポジトリでは、キットを開発用の依存（または `uvx`）として版を固定して使い、生成した 1 ファイルをコミットする | フックを受け取る側にはキットが要らない。版を固定すれば、ビルドの結果が勝手に変わらない                                  |
| スキルには使い方と判断だけを書き、各ツールの仕様は知識スキルへリンクする                                          | `agent-compat/AGENTS.md` の決まり                                                                                       |
| 自動リリースは作らず、タグは手で打つ。タグ名は `agent-hook-kit-v<pyproject の版>`                                 | 試用が目的の段階では、頻度が低い。`repo-tools.yaml` に載せると patch は自動で上がるので、版ごとにタグがあるとは限らない |

- 落とし穴: サブモジュールのパッケージなので、git から入れる URL は `AI-agent-compat` の `hooks/agent-hook-kit`（subdirectory）になる。アンブレラの workspace に頼らず、まっさらな環境で入ることを確かめる。

## ルール更新ポイント

- `maintenance/docs/hook-distribution.md`: 別のリポジトリでフックを作るときの入口と、配布フックを入れるだけの場合との使い分け

## 作業単位

- [x] README と使い方スキル、登録（`repo-tools.yaml`・`device-setup.yaml`）
- [x] 手元のコミットから、まっさらな環境に入れて最初の 1 本を作れることを確かめる
- [x] ユーザーの了承を得て push・タグを行い、公開した URL から入れ直して確かめる（`agent-hook-kit-v0.1.0` = agent-compat の `a8e493b`。`uvx` と開発用の依存の両方で、`init`・`build`・テストまで通った）

## 進め方

- **実行主体**: メインのエージェント。push とタグはユーザーの了承を得てから。
