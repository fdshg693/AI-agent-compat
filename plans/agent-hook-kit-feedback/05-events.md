---
type: Plan Step
---

# Step 5: サブエージェントと圧縮のイベント

> [01-research-contracts.md](01-research-contracts.md) の B の結果を使う。

## やること

共通のイベント `SubagentStart`・`SubagentStop`・`Compacted` と、デコレータ `subagent_start`・`subagent_stop`・`compacted` を足す。

## 読むべきファイル・実行推奨Grep

**共通のイベントを足したときの手順を知るため（優先度: 高）**

- 読む: `KIT/AGENTS.md` の「共通の型に足してよいもの」
- Grep: `PermissionRequest` を `KIT/` に — 前に足した共通のイベントが触った場所の一覧になる

**今の不足を知るため（優先度: 中）**

- 読む: `KIT/agent_hook_kit/codex/adapter.py` の `output_keys`（`SubagentStart`・`SubagentStop` はあり、`PostCompact` は無い）、`KIT/agent_hook_kit/copilot/adapter.py` のイベントの見分け方、フィードバック `041905`

## 触るファイル

### 変更

- `KIT/agent_hook_kit/`: `agent.py`・`build/kit_hooks.py`（イベント名ごとの matcher）、`events.py`・`hook.py`・`__init__.py`・`payload.py`・`declared.py`、対応するツールの `adapter.py`・`payloads.py`、Kilo Code に対応するなら `kilo/bridge.ts`、`testing/{samples,tester}.py`、`cli.py` の `run`
- `KIT/tests/`: `test_agents.py`・`test_more_agents.py`・`test_shared_hook.py`・`test_typing.py`・`typing/`
- `KIT/README.md` と `SKILL/references/api.md` の対応表

## 対応するツールと応答

根拠は [Step 1 の調査結果](01-research-contracts.md#調査結果)。

| 共通の型        | Claude Code                                 | Codex                          | Cursor（実機は未確認）           | Copilot      | Kilo Code                          |
| --------------- | ------------------------------------------- | ------------------------------ | -------------------------------- | ------------ | ---------------------------------- |
| `SubagentStart` | `AddContext`・`TellUser`                    | 同左                           | 受け取るだけ                     | `AddContext` | 対応なし                           |
| `SubagentStop`  | `Continue`・`TellUser`                      | 同左                           | `Continue`（`subagent_id` 無し） | `Continue`   | 対応なし                           |
| `Compacted`     | `SessionStart`（`compact`）から。`TellUser` | `PostCompact` から。`TellUser` | 対応なし                         | 対応なし     | `session.compacted` から。応答なし |

Antigravity はどれも対応なし。

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                         | 理由                                                                                                                                            |
| -------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `SubagentStart` は `agent_type` を持ち、`AddContext`・`TellUser` を返せる                                                                    | フィードバックの要望。Claude Code と Codex の両方が受け取れる                                                                                   |
| `SubagentStop` は `agent_type`・`continued`・`last_message` を持ち、`TellUser` を返せる。`Continue` も返せる                                 | `Stop` と同じ形にそろえる                                                                                                                       |
| `Compacted` は `TellUser` だけを返せる                                                                                                       | フィードバックの要望（Codex の `systemMessage` を手で書いていた）。`PostCompact` に文脈を足す欄は、どちらのツールにも無い                       |
| `Compacted` は「圧縮が終わった」だけを表す。直前のイベントしか無いツールは対応なしにする                                                     | 直前に記録を消すと、圧縮が取りやめになったときに同じ文をもう一度渡してしまう。意味の違うものを共通の型に混ぜない                                |
| 圧縮が `SessionStart` でしか分からない経路があれば、キットが `Compacted` としても届ける（`_ahk_Parsed.also`）                                | 「メインでもサブエージェントでも同じように届く」がフィードバックの要点。ツールの違いを本体に書かせない                                          |
| 同じ圧縮で 2 つのイベントが届くツールでは、片方だけを `Compacted` にする。Claude Code は `SessionStart`（`compact`）、Codex は `PostCompact` | 関数が 2 回呼ばれないようにする。Claude Code は `PostCompact` の `systemMessage` を捨て、Codex のサブエージェントでは `SessionStart` が届かない |
| Claude Code の `agent_type` が空の `SubagentStop` は、関数に渡さない                                                                         | 圧縮などの内部処理で、対応する開始なしに届く。数えるフックがずれる                                                                              |
| Kilo Code の `Stop` は、サブエージェントの終わりにも動く今の挙動を変えない。`SubagentStart`・`SubagentStop` は対応なしにする                 | `notify` などが今の挙動を前提にしている。専用のイベントが無く、文脈も渡せない                                                                   |

- 落とし穴: Claude Code の `Compacted` と `SessionStart` は、同じツールのイベントから作る。1 つのフックが両方を持つときの matcher（`compact` を足す）と、片方だけのときに余計な関数を呼ばないことを確かめる。`Agent.matchers` は共通のイベント 1 つに 1 組で足りる。
- 落とし穴: Codex は知らないキーが 1 つでもあると出力ごと捨てる。`PostCompact` の許されるキーを `output_keys` に足す。
- Codex の `SubagentStop` は、無出力の 0 を受け付ける（実機で確認）。`silence` は要らない。
- 落とし穴: Claude Code の内部のエージェントは、`--agent` で起動したセッションでは `agent_type` が空にならず、見分けられない。README に書く。
- 落とし穴: Copilot のペイロードにはイベント名が無く、項目の有無で見分けている。新しいイベントが既存の判定に紛れないことをテストする。
- 落とし穴: Codex のサブエージェントでは `session_id` が親と同じ。`agent_id` が入ることは、開始・終了・圧縮のどれでも確かめた（Step 6 のキーになる）。Copilot の開始・終了も `sessionId` は親で、`agentId` が付く。

## ルール更新ポイント

- `KIT/AGENTS.md`: `Compacted` に含めるものの基準

## 作業単位

- [x] `SubagentStart`・`SubagentStop`（対応する全ツール）
- [x] `Compacted`（対応する全ツール）

## 進め方

- **実行主体**: メインのエージェント。Step 1 で採った実物のペイロードをテストの見本にする。

## 実行中に判明した変更

- Step 1 の結果で、対応するツールと応答、Claude Code の `Compacted` の作り方、空の `agent_type` の扱いを決めた。
- `agent.py`・`build/kit_hooks.py`・`kilo/bridge.ts` は変えずに済んだ。matcher は今の仕組みで足り、橋渡しはバスのイベントをもともと名前だけで通す。テストは `test_subagents.py`・`test_compacted.py` に分けた。
- README の「サブエージェントの中で親の `session_id` になるのは Codex だけ」は誤りだった。Step 1 の実測では Claude Code も親の ID なので直した。
