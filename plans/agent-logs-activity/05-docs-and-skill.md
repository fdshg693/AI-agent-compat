---
type: Plan Step
---

# Step 5: README と使い方スキル

## やること

新しいコマンドの使い方と、数字の読み方の注意を書く。

## 読むべきファイル

- 最優先: `LOGS/README.md`、`agent-compat/_plugin/agent-compat-tools/skills/agent-logs-cli/SKILL.md`
- 書き方の決まり: `maintenance/docs/tool-companion-skills.md`（オプション表を写さない、形式の説明は知識スキルに置く）
- スキルを変えたときの版と生成物: `agent-compat/_plugin/agent-compat-tools/README.md`、`committing` スキル

## 触るファイル

- 変更: `LOGS/README.md`、`agent-logs-cli` の `SKILL.md`・`README.md`、同プラグインの `README.md`、`agent-compat/docs/differences/`（ログに関する記述が変わる場合だけ）

## 決定事項・注意点／落とし穴

- 使い方スキルの「どのサブコマンドで何が分かるか」に 5 つの問いを足し、`description` にも、スキル・フック・サブエージェントの利用の分析を足す。今の `description` では、この用途でスキルが選ばれない。
- 「欠けている値の読み方」に、ツールごとの対応表、フックの件数の意味、`inferred` の意味を書く。
- `stats` の `FAILED` は記録で失敗と分かった数、`KNOWN` は成否が分かる数。`FAILED` の空欄は「分からない」で、0 ではない。Codex の `exec` は、中のコマンドの失敗を含まない。サブエージェントの時間は、記録が無いツール（Codex・Antigravity）では子セッションの長さで、待ち時間を含む。
- README とスキルにある「Codex は実データで未検証」を、Step 1 で確かめた範囲に合わせて直す。
- `LOGS/pyproject.toml` の版はフック任せにする。使い方スキルは `meta.version` を上げる（上げないとコミットが止まる）。`skills/CATALOG.md` はフックが作り直す。
- フックの本文を出さない保証の範囲（`activity`・`stats` だけ）を、README の「注意」に書く。

## 実行中に判明した変更

- ツールごとの対応表は使い方スキルの「利用の記録の読み方」節に 1 つだけ置き、README からはリンクする。`agent-compat/docs/differences/` は、変わる記述が無いので触っていない。
- Codex で実データを確かめたのはスキル・サブエージェントの記録だけなので、「トークンの数え方などは未検証」を残した。

## ルール更新ポイント

- なし

## 作業単位

- [x] README と使い方スキル

## 進め方

- **実行主体**: メインのエージェント。
- 書いたあと、README とスキルの例をすべて実行し、そのまま動くことを確かめる。
