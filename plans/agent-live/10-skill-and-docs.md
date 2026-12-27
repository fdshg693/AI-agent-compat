---
type: Plan Step
---

# Step 10: 使い方スキルと文書

> [09-send.md](09-send.md) の続き。

## やること

AI が会話の中から `agent-live` を安全に使えるスキルを作り、調べて分かった形式を知識スキルに移す。

## 読むべきファイル・実行推奨Grep

**スキルの形を合わせるため（優先度: 高）**

- `agent-compat/_plugin/agent-compat-tools/`（`README.md`・`skills/agent-logs-cli/`）
- `maintenance/docs/tool-companion-skills.md`、`maintenance/plugin/skills/changing-skills-and-tools/SKILL.md`

**知識の置き場所を決めるため（優先度: 中）**

- `skills/plugins/cc-knowledge/skills/claude-logs-investigate/`、`skills/plugins/ai-tools-knowledge/skills/{codex,copilot,kilo,cline}-logs/`
- `skills/plugins/ai-tools-knowledge/skills/codex-cli-use/`・`skills/plugins/cc-knowledge/skills/claude-cli-use/`（再開・送信の説明の有無）

## 触るファイル

### 新規

- `agent-compat/_plugin/agent-compat-tools/skills/agent-live-cli/`（`SKILL.md`・`README.md`）

### 変更

- `agent-compat/_plugin/agent-compat-tools/`: `README.md`・`.claude-plugin/plugin.json`（説明文）・`skills/agent-logs-cli/SKILL.md`（使い分けの 1 行）、`agent-compat/logs/README.md`
- アンブレラの `registry/ai-tools.yaml`（プラグインの説明文と、必要ならスキルの登録）、`maintenance/docs/tool-companion-skills.md`・`maintenance/plugin/skills/exploring-this-repo/SKILL.md`（`agent-logs` を例に挙げている箇所）
- 上の知識スキル（`skills` サブモジュール）

## 決定事項・注意点／落とし穴

| 決定                                                                                         | 理由                                                                                        |
| -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| スキルでは、一覧は自由に使ってよく、停止と送信はユーザーが対象を指定して頼んだときだけとする | 動いているセッションは、ユーザーが別の画面で使っている作業である                            |
| `--yes` は、ユーザーがその対象の停止を頼んだときだけ付けると書く                             | AI からの実行は端末でないので、`--yes` が無いと断られる。習慣で付けると確認の意味が無くなる |
| 使い分けを書く: 過去は `agent-logs`、いまは `agent-live`、別の端末への依頼は `agent-mailbox` | 「セッション」を扱う道具が 3 つになる                                                       |
| 形式の説明は知識スキルに置き、`agent-live` の文書からはリンクする                            | `agent-logs` と同じ分担にする                                                               |

- 落とし穴: 公開リポジトリなので、実際のセッション名・パス・ID を例に使わない。

## ルール更新ポイント

- `agent-compat/_plugin/agent-compat-tools/README.md`: 収録スキルの表
- `maintenance/docs/tool-companion-skills.md`: `agent-compat/` の CLI の例

## 計画との差分

- 知識スキルには、一覧に使う形式に加えて、再開と送信で会話が分かれる・文が失われる条件も書いた（`claude-cli-use`・`codex-cli-use`・`kilo-logs`）。
- Claude Code の受信ソケットに投稿する本文の形式は、知識スキルに書かなかった。公開されておらず、版で変わりうるため。正本は `agent_live/providers/claude.py`。
- `sessions/README.md`、`agent-live` の `README.md`・`AGENTS.md`、アンブレラの `README_EN.md` も直した。

## 作業単位

- [x] 使い方スキルを書き、使い分けを `agent-logs` の文書とスキルに足す（`agent-compat`）
- [x] 知識スキルに、実行中セッションの台帳と状態の見分け方を書く（`skills`）
- [x] 登録と文書を直す（アンブレラ。ポインタの更新と同じコミット）

## 進め方

- **実行主体**: メインのエージェント。`skills/CATALOG.md` と `.claude-plugin/marketplace.json` は生成物なので手で直さない。
