---
type: Plan Step
---

# Step 3: 登録の警告と、導いた登録への上書き

## やること

- `registrations` を手で書いたフックで、どの登録からも呼ばれない関数をビルドが警告する。
- 関数から導いた登録を使ったまま、`timeout` などの値だけを足せるようにする。

## 読むべきファイル・実行推奨Grep

**登録の決め方を知るため（優先度: 高）**

- 読む: `KIT/agent_hook_kit/build/kit_hooks.py` の `_derive_events`・`wanted_events`・`registrations`、`KIT/agent_hook_kit/declared.py` の `event_names`、`KIT/agent_hook_kit/build/hook_specs.py`

**既存の登録で、警告が誤って出ないか見るため（優先度: 中）**

- 読む: `TOOLING/agent_tooling/hooks/scenarios/*/hook.yaml` の `registrations`

## 触るファイル

### 変更

- `KIT/agent_hook_kit/build/{hook_specs,kit_hooks,builder}.py`、`KIT/tests/{test_kit_hooks,test_build}.py`
- `KIT/README.md` の `hook.yaml` の説明

## 決定事項・注意点／落とし穴

| 決定                                                                                                             | 理由                                                                                                                      |
| ---------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| 警告は関数ごとに判定する。その関数が受けるイベントが 1 つも登録に無いときだけ出す                                | `AfterTool` は Claude Code で 2 つのイベントになる。片方だけの登録は、わざとのことがある                                  |
| 逆向き（登録したイベントを受ける関数が無い）は、今のエラーのままにする                                           | フィードバックは警告を求めたが、いまの `registrations()` はすでにエラーで止める。既存のテストの有無を確かめ、無ければ足す |
| `registration_defaults`（全部の登録に足す値）と `registration_overrides`（イベント名ごとの値）を足す。後者が勝つ | フィードバックの案のとおり                                                                                                |
| 上書きには `matcher` も書ける。`event` は書けない。`registration_defaults` には `matcher` も書けない             | 絞り込みはイベントごとに意味が違う                                                                                        |
| 2 つのキーと `registrations` を一緒に書くとエラー。導いた登録に無いイベントへの上書きもエラー                    | どちらが効くか分からない設定と、綴りの誤りを黙って通さない                                                                |

- 落とし穴: 後のイベントに回る関数（`late_events`）と、文脈を別のイベントで渡すツール（`relay_events`）では、関数の型とイベント名が一致しない。判定には `_derive_events` と同じ名前を使う。
- 落とし穴: `matcher` の中身までは比べない。登録の matcher が狭くて呼ばれない関数は見つからないことを README に書く。
- 落とし穴: Kilo Code は登録を持たない。2 つのキーを書いたらエラーにする。

## ルール更新ポイント

- なし（`hook.yaml` のキーの正本は `KIT/README.md`）

## 作業単位

- [x] 呼ばれない関数の警告
- [x] `registration_defaults`・`registration_overrides`

## 進め方

- **実行主体**: メインのエージェント。`agent-tooling` をビルドして警告が 0 件であることを確かめる。出たら、誤検出か本物の書き忘れかを見分ける。
