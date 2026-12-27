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

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                               | 理由                                                                                                                                             |
| -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `SubagentStart` は `agent_type` を持ち、`AddContext`・`TellUser` を返せる                                                                          | フィードバックの要望。Claude Code と Codex の両方が受け取れる                                                                                    |
| `SubagentStop` は `agent_type`・`continued`・`last_message` を持ち、`TellUser` を返せる。`Continue` も返せるかは Step 1 で決める                   | `Stop` と同じ形にそろえる                                                                                                                        |
| `Compacted` は `TellUser` だけを返せる                                                                                                             | フィードバックの要望（Codex の `systemMessage` を手で書いていた）。`PostCompact` に文脈を足す欄は、Claude Code の型定義にも Codex の説明にも無い |
| `Compacted` は「圧縮が終わった」だけを表す。直前のイベントしか無いツールは対応なしにする                                                           | 直前に記録を消すと、圧縮が取りやめになったときに同じ文をもう一度渡してしまう。意味の違うものを共通の型に混ぜない                                 |
| 圧縮が `SessionStart` でしか分からない経路があれば、キットが `Compacted` としても届ける（`_ahk_Parsed.also`）                                      | 「メインでもサブエージェントでも同じように届く」がフィードバックの要点。ツールの違いを本体に書かせない                                           |
| 同じ圧縮で 2 つのイベントが届くツールでは、片方だけを `Compacted` にする                                                                           | 関数が 2 回呼ばれないようにする                                                                                                                  |
| Kilo Code の `Stop` は、サブエージェントの終わりにも動く今の挙動を変えない。`SubagentStop` に対応するなら、`Stop` と両方が動くことを README に書く | `notify` などが今の挙動を前提にしている                                                                                                          |

- 落とし穴: `Agent.matchers` は、共通のイベント 1 つに matcher を 1 組しか持てない。`Compacted` を `SessionStart`（`compact`）と `PostCompact`（`manual`・`auto`）の両方から作ると、片方の登録が当たらない。ツールのイベント名ごとに持てるように直す。
- 落とし穴: Codex は知らないキーが 1 つでもあると出力ごと捨てる。`PostCompact` の許されるキーを `output_keys` に足す。
- 落とし穴: Codex の `SubagentStop` は、終了コード 0 で JSON が要る。何も返さないときに `silence` が要るかを Step 1 で確かめる。
- 落とし穴: Copilot のペイロードにはイベント名が無く、項目の有無で見分けている。新しいイベントが既存の判定に紛れないことをテストする。
- 落とし穴: Codex のサブエージェントでは `session_id` が親と同じ。`subagent_id` が入ることを確かめる（Step 6 のキーになる）。

## ルール更新ポイント

- `KIT/AGENTS.md`: `Compacted` に含めるものの基準

## 作業単位

- [ ] `SubagentStart`・`SubagentStop`（対応する全ツール）
- [ ] `Compacted`（対応する全ツール）

## 進め方

- **実行主体**: メインのエージェント。Step 1 で採った実物のペイロードをテストの見本にする。
