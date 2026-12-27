---
type: Plan Step
---

# Step 5: このリポジトリでのドッグフード（改修と追加）

> [04-more-agents.md](04-more-agents.md) の続き。

## やること

キットで、既存のフックを 1 本書き直し、新しいフックを 1 本足す。書きにくかった点はキットに戻して直す。

- **改修**: `nested_agents_md`（5 ツール）。文脈を足すフックの代表で、重複が最も多い
- **追加**: `protect_generated`（既定の案。概要の確認事項 3）。設定に書いたパスの生成物への直接の編集を拒否し、直すべきソースと再生成のコマンドを案内する。拒否に対応するツールだけを対象にする

## 読むべきファイル・実行推奨Grep

**今の振る舞いを保つため（優先度: 高）**

- 読む: `agent-compat/hooks/agent-tooling/tests/test_adapters.py`・`test_codex_parity.py`・`tests/kilo/` — 変えてはいけない入出力
- 読む: `agent_tooling/core/nested_context.py`、`hooks/scenarios/nested_agents_md/discovery.py` — すでに共通化されている部分

**守る生成物の一覧を作るため（優先度: 高）**

- Grep: `AUTO-GENERATED|DO NOT EDIT|generatedBy|手編集しない` をリポジトリ全体に — ファイル全体が生成物のものと、一部だけが生成のもの（対象にしない）を分ける

**足すときの手順（優先度: 中）**

- 読む: `maintenance/docs/hook-distribution.md`「フックを足す・変えるとき」

## 触るファイル

### 新規

- `agent-compat/hooks/agent-tooling/agent_tooling/hooks/scenarios/protect_generated/`（`hook.yaml`・本体）とテスト
- `agent-compat/plans/agent-hook-kit/progress/05-dogfood-notes.md` — 書いた行数、詰まった点、キットへ戻した変更

### 変更

- 同 `agent_tooling/adapters/*/nested_agents_md.py`（Kilo は `.ts` も）→ 共通の本体とツール別の設定にまとめる
- 同 `tests/` — `test_adapters.py`・`test_codex_parity.py`（アダプタを直接 import している）、`test_builder.py`（フックの一覧と TS のコピー元を固定している）、`tests/kilo/`
- 同 `agent_tooling/hooks/scenarios/nested_agents_md/hook.yaml`（本体のモジュールを指す）、生成物、`AGENTS.md`、`adapters/README.md`
- `.claude/skill-tools.hooks.example.yaml`、`registry/device-setup.yaml`（新しいフック id の宣言）
- `agent-compat/hooks/agent-hook-kit/` — 見つかった問題の修正

## 決定事項・注意点／落とし穴

| 決定                                                                                                                    | 理由                                                                                                                                                   |
| ----------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `nested_agents_md` は既存のテストを変えずに通す。内部の関数を直接呼ぶテストだけは、同じ入出力の検証に置き換える         | 書き直しで振る舞いが変わっていないことを示す                                                                                                           |
| ツールごとの違い（既定で読まれる範囲・候補のファイル名・文字数の上限・前置きの文）は設定として残す                      | 各ツールの仕様に由来する違いで、揃えると二重の注入や漏れになる                                                                                         |
| Kilo の `nested_agents_md.ts` は、書き直す前に動作のテストを足す                                                        | 今のテストは TS の文字列を調べているだけで、書き直しの確認にならない                                                                                   |
| `protect_generated` の対象は、設定ファイル（JSON）に書いたパスの glob と案内文だけで決める。中身の印は見ない            | 印は docstring の後ろ（4〜40 行目）にあり、Kilo の TS と `catalog.json` には無い。全文を探すと、`README.md` のように一部だけが生成のファイルまで止める |
| 拒否するのは構造化された編集だけにする                                                                                  | シェル経由の書き込みは推定になる（すり抜けることを説明に書く）                                                                                         |
| 実機で確かめるのは、手元で使えるツールだけ（この Mac では Claude Code・Codex・Copilot CLI）。残りは「未確認」と記録する | 単体テストだけでは、ツールが応答を受け入れるかは分からない                                                                                             |

- 落とし穴: 正当な再生成（`just ... generate`）やフックの自動更新はシェル経由なので止まらない。エージェントが競合の解消などで生成物を直接編集したい場面の逃げ道（環境変数など）を用意する。
- 落とし穴: 拒否フックの不具合は、この端末で動くほかのエージェントの作業も止める。最初はこのリポジトリだけに入れ、グローバルには入れない。
- 落とし穴: Codex は登録を変えたら `/hooks` で信頼し直すまで動かない。

## 計画との差分

詳細は [progress/05-dogfood-notes.md](progress/05-dogfood-notes.md)。

- `protect_generated` の設定は、配置先ごとの seed ではなく、リポジトリにコミットする `.agents/protect-generated.json` にした。seed だとツールの数だけコピーができ、git に載らない
- 既存のテストのペイロードに、実物が必ず持つイベント名とツール名を足した。キットはこれが無い入力を読めないものとして扱う
- Codex の実機確認は、ユーザーが `/hooks` で信頼しないとできないので、Step 7 に移した
- 導入は `just hooks-install` ではなく `skill-tools hooks install` で、`protect_generated` だけを入れた。この端末には `.claude/skill-tools.hooks.yaml` が無く、サンプルのまま同期すると、グローバルに入っている Codex の `nested_agents_md` と二重になる

## ルール更新ポイント

- `agent-compat/hooks/agent-tooling/AGENTS.md`・`agent_tooling/hooks/AGENTS.md`・`adapters/README.md`: キットを使った書き方を標準にし、旧来の書き方のフックが残っていることを書く

## 作業単位

- [x] Kilo の `nested_agents_md.ts` に動作のテストを足す
- [x] `nested_agents_md` を書き直す
- [x] `protect_generated` を足す
- [x] このリポジトリに入れて、Claude Code と Copilot CLI の実機で確かめる（Codex は Step 7 へ）
- [x] 詰まった点をキットに反映する

## 進め方

- **実行主体**: メインのエージェント。`protect_generated` は、キットの README だけを渡したサブエージェントに書かせ、説明の足りない所を洗い出す。
