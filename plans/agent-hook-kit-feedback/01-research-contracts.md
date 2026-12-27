---
type: Plan Step
---

# Step 1: 起動の失敗と、イベントの契約を確かめる

## やること

Step 2 の登録コマンドと Step 5 のイベントの型を決めるために、文書だけでは決まらない点を確かめ、下の「調査結果」に書く。

## 調査観点

**A. 登録が指すファイルが無いときに、操作を止めない終わり方（Step 2）**

分かっていること（ツール実行の前。[前のプランの契約の表](progress/00-previous-contracts.md)から）:

| ツール      | 終了コード 2             | そのほかの非 0 |
| ----------- | ------------------------ | -------------- |
| Claude Code | 止める                   | 通す           |
| Codex       | 止める（標準エラー必須） | 通す           |
| Cursor      | 止める                   | 通す           |
| Copilot     | 止める                   | **止める**     |
| Antigravity | 通す                     | 通す           |

残る調査は、起動コマンドの形と実機での確認:

- `python3 <無いファイル>` と `uv run --script <無いファイル>` は、どちらも 2 で終わる（確認済み）。Claude Code・Codex・Copilot CLI で、対策の前後にツールが止まるか、失敗がユーザーに見えるか
- Claude Code の登録は `args` を使う exec form で、シェルを通らないので `||` を書けない。**`args` を保つ形を優先して探す**。空白を含むパス、`${CLAUDE_PROJECT_DIR}` の展開、Windows で壊れないこと
- Claude Code 用の登録を Copilot CLI と Cursor が読んだときの動き。Copilot は `.claude/settings.json` のフックも読み、`args` を捨てる。文字列の `command` に変えると Copilot でも走り、ファイルが無いときの 1 で全ツールが止まるおそれがある
- Codex の `commandWindows`（PowerShell）で、2 だけを置き換える書き方
- Cursor・Antigravity の CLI はこの端末に無い。上の表に従い、実機は「未確認」と書く

**B. サブエージェントと圧縮のイベント（Step 5）**

- Claude Code・Codex: `SubagentStart`・`SubagentStop`・`PostCompact` の実際のペイロード。返せる応答（文脈、続行、`systemMessage`）
- メインとサブエージェントのそれぞれの圧縮で、`PostCompact` と `SessionStart`（`source: compact`）のどちらが、どの ID で届くか。`/clear` の後に `session_id` が変わるか
- Codex: サブエージェントの終わりに `SessionEnd` が親の `session_id` で届くか。届くなら、`agent_sessions` が親の登録を消してしまう（前のプランからの引き継ぎ）
- Copilot: `subagentStart` に `agentId` が入るか。圧縮は `preCompact`（直前）しか無いか
- Cursor・Antigravity・Kilo Code: 対応するイベントの有無。Kilo の `session.compacted` と、親のある `session.created`・`session.idle` で代えられるか

## 読むべきファイル

- `skills/plugins/ai-tools-knowledge/skills/{codex-hooks,copilot-hooks}/references/hooks.md`、`kilo-plugin-writer/plugin-reference.md`、`skills/plugins/cc-knowledge/skills/writing-hooks/hooks.md`
- [progress/00-previous-contracts.md](progress/00-previous-contracts.md) — 前回の調べ方と結果

## 調査結果

（実行時に書く。生のペイロードは `progress/01-contracts.md` に置く）

## 作業単位

- [ ] A の実機確認と、ツールごとの登録コマンドの形の決定（Step 2 に反映）
- [ ] B の実機確認と、共通の型にするイベントと応答の決定（Step 5 に反映）

## 進め方

- **実行主体**: メインのエージェント。使い捨ての git リポジトリをスクラッチに作り、そこだけに登録する。Codex の信頼はユーザーに頼む。頼めないときは、コマンドの終了コードまでを確かめて「実機は未確認」と書き、先へ進む。
- 文書の調査は `web-lookup` スキルを先に使う。
