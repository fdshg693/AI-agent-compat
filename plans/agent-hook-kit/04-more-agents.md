---
type: Plan Step
---

# Step 4: Cursor・Antigravity・Copilot・Kilo の変換

> [03-bundler-and-cli.md](03-bundler-and-cli.md) の続き。

## やること

契約の違いが大きい残り 4 ツールの変換を足し、共通の型が 6 ツールで成り立つことを確かめる。

## 読むべきファイル・実行推奨Grep

**ツールごとの癖を移すため（優先度: 高）**

- 読む: `agent-compat/hooks/agent-tooling/agent_tooling/adapters/` の `cursor/nested_agents_md.py`、`antigravity/nested_agents_md.py`、`copilot/payload.py`・`copilot/notify.py`、`kilo/nested_agents_md.py`・`.ts`
- 読む: `agent_tooling/hooks/AGENTS.md`「各ツール固有の注意」
- 読む: Step 1 の対応表（`progress/01-contracts.md`）

**Kilo の橋渡しをまとめるため（優先度: 中）**

- 読む: `adapters/kilo/*.ts` と `tests/kilo/` — TS の間で繰り返している部分（Python の探索・起動・時間切れ）

## 触るファイル

### 新規

- `agent-compat/hooks/agent-hook-kit/agent_hook_kit/cursor/`・`antigravity/`・`copilot/`・`kilo/`（Kilo は TS のひな形を含む）と、それぞれのテスト

### 変更

- 同 `agent_hook_kit/` の共通の型（必要な場合だけ）、`agent_hook_kit/testing/`、`agent_hook_kit/build/`（Kilo の 2 ファイル出力）、`README.md` の対応表
- `agent-compat/hooks/agent-tooling/agent_tooling/hooks/generated/README.md` — Kilo の TS をひな形から作る場合の説明

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                                                                                              | 理由                                                                                                                                              |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Antigravity で「ツール実行の前に文脈を足す」は、変換側が `PreToolUse` で貯めて `PreInvocation` で出す形に吸収する。必要な登録も変換側が導く（Step 1・3 の形）                                                     | `PreToolUse` には文脈の欄が無い。フックの作者に 2 イベントの連携を書かせると、共通化の意味が薄れる                                                |
| Cursor・Copilot の「ツール実行の前に文脈を足す」は、`postToolUse` に登録して結果の後ろに付ける。1 つの関数が `Deny` と `AddContext` の両方を返す場合は、この 2 つではビルドエラーにして、関数を分けるよう案内する | どちらも `preToolUse` に文脈の欄が無い。Claude の文脈もツール結果の横で届くので、モデルから見た時点はほぼ同じ。拒否・失敗した呼び出しには付かない |
| `Ask` は Claude・Copilot・Antigravity だけ。Codex・Cursor・Kilo ではビルドエラー                                                                                                                                  | Codex と Cursor では、確認されずに実行される                                                                                                      |
| Antigravity の文脈は `systemMessage` の形で注入する                                                                                                                                                               | 今のフックが使う `ephemeralMessage` は非推奨になった                                                                                              |
| Antigravity の matcher と引数は、新旧両方の名前（`read_file` と `view_file` など）を受ける                                                                                                                        | 公式の一覧は新しい名前だけだが、既存のフックは古い名前も受けている                                                                                |
| Cursor は `.cursor/hooks.json`（公式文書では Agents Window）だけを対象にする                                                                                                                                      | 端末版（TUI）は同じファイルを読むが、入力のキーと失敗時の扱いが違う。知らない形の入力は素通しになる                                               |
| 文脈が届くタイミングの違いは隠さず、対応表に書く                                                                                                                                                                  | 「実行の前に届く」と「次のモデル呼び出しで届く」は同じではない                                                                                    |
| Kilo の TS は、キットのひな形からフックごとに 1 ファイルで生成する                                                                                                                                                | `.kilo/plugin/` は単一ファイルが前提で、共通モジュールを import できない                                                                          |
| Copilot の `preToolUse` は、拒否を使うフックだけが明示して選べるようにする                                                                                                                                        | 失敗が拒否になるので、不具合がすべての操作を止める                                                                                                |

- 落とし穴: Copilot の camelCase 登録にはイベント名が入らない。既存の判別は推定なので、登録側でイベント名を渡せるなら（引数など）そちらを優先する。`skill-tools` の登録コマンドを変えないとできない場合は、推定のままにする。
- 落とし穴: Antigravity の `decision` は、今の公式文書では任意（省略は `allow`）。古い版に備えて `PreToolUse` では常に返す。非 0 の終了は拒否にならない。
- 落とし穴: Kilo の拒否は、Python が返した JSON を見て TS が `tool.execute.before` で throw する。今の TS は非 0 の終了と時間切れで次の Python を試すので、終了コードを拒否に使わない。throw は try の外で行う。
- 落とし穴: Kilo の MCP ツールは、`output.output` への追記が捨てられるので `output.content` に足す。`spawnSync` は Kilo 全体を止めるので、ひな形は非同期の `spawn` にする。
- 落とし穴: Cursor は `.claude/settings.json` と `~/.claude/settings.json` のフックも既定で実行する。Claude 用の成果物にある判定は Copilot 用だけなので、同じフックを両方に入れると二重に動きうる。Cursor が渡す環境変数（`CURSOR_VERSION` など）で見分けられるかを確かめ、キットの Claude 用の成果物に判定を足す。
- 落とし穴: 共通の型を変えたくなったら、Claude Code・Codex の側も同じコミットで直す。
- 落とし穴: ビルドと CLI にもツールごとの対応が要る。`build/kit_hooks.py` の `KIT_AGENTS` と `version_guard`（ペイロードの `hook_event_name` を読む。Copilot には無い）、`cli.py` の `REGISTRATION` と `_command`、`testing/samples.py`。Kilo は、`module` のフックで `.ts` を作る所も要る。

## ルール更新ポイント

- `agent-compat/hooks/agent-hook-kit/AGENTS.md`: ツールを足す手順、ツール固有の癖の置き場所

## 作業単位

- [x] Cursor
- [x] Copilot
- [x] Antigravity
- [x] Kilo（TS のひな形と 2 ファイルのビルド）
- [x] 1 つのフックを 6 ツール分ビルドして流すテストと、README の対応表

## 進め方

- **実行主体**: Cursor をメインのエージェントが先に作って型を決める。残りは互いに独立なので、サブエージェントへ分けてよい。共通の型の変更はメインだけが行う。
