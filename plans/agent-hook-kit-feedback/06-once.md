---
type: Plan Step
---

# Step 6: 「1 回だけ」を記録する `Once`

## やること

`agent_hook_kit.state` に `Once` を足す。`claim(key)` は初めてのときだけ `True` を返し、`reset()` は記録を消す。

## 読むべきファイル・実行推奨Grep

**今の自作の記録と、その弱点を知るため（優先度: 高）**

- 読む: `TOOLING/agent_tooling/hooks/common/cache.py`、`scenarios/scoped_rules/{cache,discovery}.py`、`scenarios/nested_agents_md/discovery.py`、`scenarios/notify/marks.py`、フィードバック `041903`

**1 ファイル化の制約を知るため（優先度: 高）**

- 読む: `KIT/AGENTS.md` の「守ること」、`KIT/tests/test_source_rules.py`

## 触るファイル

### 新規

- `KIT/agent_hook_kit/state.py`・`folders.py`、`KIT/tests/test_state.py`

### 変更

- `KIT/agent_hook_kit/testing/tester.py`（置き場所をテストごとの一時フォルダにする）、`KIT/agent_hook_kit/antigravity/relay.py`、`KIT/tests/test_source_rules.py`、`KIT/tests/typing/{right,wrong}.py`、`KIT/README.md`

## 決定事項・注意点／落とし穴

| 決定                                                                             | 理由                                                                                                         |
| -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| 作るときに、フックの ID・イベント・`scope`（`session` か `agent`）を渡す         | フックの間で記録が混ざらないようにする。フィードバックの例には ID が無いが、イベントは自分のフックを知らない |
| 1 件を 1 ファイルとし、排他的に作れたら「初めて」とする                          | ツールの並列の呼び出しでは、フックも同時に動く。1 つの JSON の読み書きでは記録が消える                       |
| `scope="agent"` のキーには `session_id` と `subagent_id` の両方を入れる          | Codex のサブエージェントは、`session_id` が親と同じ。親の ID が分かれば `session_id` の代わりに使う          |
| `reset()` は、作ったときの `scope` の分だけを消す                                | サブエージェントの圧縮で、親の記録を消さない                                                                 |
| 記録できないとき（`session_id` が無い、書き込めない）は `claim` が `True` を返す | 二度渡すほうが、一度も渡らないよりよい                                                                       |
| 置き場所は一時フォルダの下。環境変数で変えられ、`HookTester` は自動で分ける      | 今の `cache.py` と同じ場所の考え方。テストどうしが影響しない                                                 |
| 古い記録は、新しいセッションの記録を作るときに日数で消す                         | 1 件 1 ファイルなので、放っておくと増え続ける                                                                |
| `__init__.py` からは出さず、`agent_hook_kit.state` から import する              | 使わないフックの成果物に入れない                                                                             |

- 落とし穴: キーにはパスや文が入る。ファイル名にはハッシュを使い、長さと使えない文字の問題を避ける。
- 落とし穴: `reset()` と `claim()` が同時に動いても例外にしない。Windows では、開いているファイルを消せない。
- 落とし穴: `claim` した後に渡せなかった文（文字数の上限で切った分など）は、もう渡らない。実際に渡すものだけを `claim` するよう、例と説明に書く。
- 落とし穴: 数を数える、値を覚えるといった状態（`skill_enquete_state.py`・`long_run_state.py`）は対象にしない。`Once` では表せない。

## ルール更新ポイント

- `KIT/AGENTS.md` の「どこに何があるか」に `state.py`。「守ること」の公開 API の定義（`__init__.py` から出す名前）に、`agent_hook_kit.state` から直接 import する名前を足す

## 作業単位

- [x] `Once` と、テスト補助の置き場所の切り替え。複数のプロセスから同時に `claim` して、`True` が 1 つだけになるテストを含む

## 進め方

- **実行主体**: メインのエージェント。

## 実行中に判明した変更

- Copilot の `session_id` は、サブエージェントの開始・終了では親、ツールの呼び出しでは子の ID になる。そのままキーにすると同じサブエージェントの記録が割れるので、`scope="agent"` では `parent_session_id` を優先する。
- どのサブエージェントか分からないとき（`subagent` が `yes` で `subagent_id` が無い）も、記録せずに `True` を返す。メインの記録と混ざるため。
- ほかのユーザーが書けない一時フォルダを作る関数を、`antigravity/relay.py` から `folders.py` に移して共用した。
- 日数は 14 日、置き場所の環境変数は `AGENT_HOOK_KIT_STATE`。同時の `claim` のテストは `test_state.py` に置いた。
