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

実測の表・生のペイロード・試したコマンドは [progress/01-contracts.md](progress/01-contracts.md)。

**A. 登録コマンド**

- Claude Code・Codex・Copilot CLI では、対策前はツールが止まることを実機で確かめた。ツールごとの形は [Step 2](02-missing-file-guard.md#登録コマンドの形) に書いた。Claude Code は `args` を保ったまま、`python3 -c` の短いガードを挟む。
- **今の登録にも不具合がある**: Copilot は Claude Code 用の登録の `args` を捨てて `python3` だけを起動し、ペイロードをコードとして読む。`PreToolUse` では、引数に `true`・`false`・`null` を含むツールが拒否される。登録に `bash`・`powershell` のキー（`exit 0`）を足すと避けられる。
- Codex の `commandWindows` は直さなくてよい。`powershell -Command` が 2 を 1 に変える。
- 実機は未確認: Cursor・Antigravity、Windows、対話画面での失敗の見え方。

**B. イベント**

| ツール      | サブエージェントの開始・終了                                         | 圧縮の完了                                                                  |
| ----------- | -------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| Claude Code | 両方あり。圧縮などの内部処理でも、`agent_type` が空の `SubagentStop` | メインもサブエージェントも、`SessionStart`（`compact`）の次に `PostCompact` |
| Codex       | 両方あり。`session_id` は親で、`agent_id` が付く                     | `PostCompact` は両方。`SessionStart`（`compact`）はメインだけ               |
| Copilot     | 両方あり。`agentId` も入る                                           | 無し（直前の `preCompact` だけ）                                            |
| Cursor      | 両方あり（文書）。終了に ID が無い                                   | 無し（直前だけ）                                                            |
| Antigravity | 無し                                                                 | 無し                                                                        |
| Kilo Code   | 専用は無し                                                           | `session.compacted`（ソース）                                               |

- Claude Code の `/clear` では `session_id` が変わる。圧縮では変わらない。Codex の `/clear` は未確認。
- Codex のサブエージェントの終わりに `SessionEnd` は届かない。`agent_sessions` が親の登録を消す心配は無い。
- Claude Code は `PostCompact` の `systemMessage` を捨てる。`TellUser` のために、Claude Code の `Compacted` は `SessionStart`（`compact`）から作る。

## 作業単位

- [x] A の実機確認と、ツールごとの登録コマンドの形の決定（Step 2 に反映）
- [x] B の実機確認と、共通の型にするイベントと応答の決定（Step 5 に反映）

## 進め方

- **実行主体**: メインのエージェント。使い捨ての git リポジトリをスクラッチに作り、そこだけに登録する。Codex の信頼はユーザーに頼む。頼めないときは、コマンドの終了コードまでを確かめて「実機は未確認」と書き、先へ進む。
- 文書の調査は `web-lookup` スキルを先に使う。
