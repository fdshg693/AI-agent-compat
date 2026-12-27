---
type: Plan
status: implementing-in-progress
steps: # 上から実行順
  01-research-contracts-and-design: done
  02-core-claude-codex: done
  03-bundler-and-cli: done
  04-more-agents: done
  05-dogfood-this-repo: done
  06-docs-and-release: done
  08-kit-types: done
  09-kit-build-and-bridge: done
  10-migrate-multi-agent-hooks: paused
  11-migrate-claude-hooks: done
  12-remove-legacy: paused
  07-dogfood-external: todo
  99-wrap-up: todo
---

# フック開発キット（agent-hook-kit）実装プラン - 概要

移動元: アンブレラの `plans/agent-hook-kit/`（`d2fb98c` まで。それより前の履歴はアンブレラにある）

## 要件

**`agent-tooling` のフック 18 本すべてを、`agent-hook-kit` の共通の型で書く。** キットを切り出した目的はここにある。ビルドだけを共有しても、フックごとに生 JSON と型を自作していれば、切り出した意味がない。

- **道具と中身を分ける**: ツールごとの生 JSON の読み取り、型、出力の組み立て、失敗時の扱いは、キットだけが持つ。`agent-tooling` は、フックが何をするかだけを持つ。
- **型安全**: イベントと応答の誤りに、エディタと型検査で気づける。ツール固有のイベントと応答にも型を付ける。
- **DRY**: 複数ツール向けのフックは、本体を 1 つだけ書く。ツールの違いは設定の値で表す。
- **別のリポジトリでも使える**: パッケージを入れれば、一からフックを作れる。
- 対象外: フックの機能の追加や変更、TypeScript 版の SDK、Cline 対応、PyPI での公開、配置・登録の再実装（`skill-tools hooks` を使う）。

### 完了条件

1. フック 18 本すべてが `hook.yaml` の `module` でキットの `Hook` を指す
2. `agent_tooling/adapters/` が無い。標準入力の JSON の読み取りと、ツールへの出力 JSON の組み立てが `agent-tooling` に無い
3. `agent-tooling` のどのモジュールも、型の無い値からツールのキーを読まない（`event.raw`・`event.tool_input`・`event.result`・`<agent>_payload()`・`NativeEvent`・`NativeOutput`）。パッチやコマンドからのパスの取り出しも、キットの `event.paths` だけを使う
4. 2 と 3 をテストが検査し、破ると失敗する
5. 移行の前後で、登録と振る舞いが変わらない（意図した違いは記録する）

## 現状（2026-12-26）

キットは 6 ツール分の変換・ビルド・CLI・テスト補助まででき、`agent-hook-kit-v0.1.0` として公開した。しかし使っているのは 2 本だけで、残り 16 本は `adapters/` に入出力を自作し、キットをビルドにしか使っていない。

| フック                                  | 本数 | 状態                                                               |
| --------------------------------------- | ---- | ------------------------------------------------------------------ |
| `nested_agents_md`・`protect_generated` | 2    | キットの型で書いた（前者は `event.raw` を 1 か所で読む）           |
| 複数ツール向け（Step 10）               | 5    | ツールごとに別の本体。`notify` は 5 ツール分ある                   |
| Claude Code 専用（Step 11）             | 11   | `adapters/claude/common/runtime.py` に、キットと重なる入出力を自作 |

既存のフックは、今のキットにそのままでは載らない。足りないものは、Step 8（型）と Step 9（ビルドと Kilo の橋渡し）で埋める。

## 完成形

```text
agent-hook-kit（道具）
  共通のイベント・応答 ← claude / codex / cursor / antigravity / copilot / kilo
                          （生 JSON ⇄ 型。ツール固有のイベント・応答の型もここ）
  ビルド、テスト補助、CLI
        ▲ すべてのフックが型を使う              ▲
agent-tooling                                   別のリポジトリのフック
  hooks/scenarios/<id>/body.py（本体は 1 つ）
  hooks/common/・core/・notify/（JSON を知らない処理）
```

依存の向きは「フック → キット」の一方向。

## 実装ステップ

済んだステップ（1〜6）は、キットの土台を作った記録。

1. [01](01-research-contracts-and-design.md)・[02](02-core-claude-codex.md)・[03](03-bundler-and-cli.md)・[04](04-more-agents.md)・[05](05-dogfood-this-repo.md)・[06](06-docs-and-release.md) — 調査、キットの実装、2 本での試用、`v0.1.0` の公開（済み）
2. [08-kit-types.md](08-kit-types.md) — 16 本に要る型をそろえる
3. [09-kit-build-and-bridge.md](09-kit-build-and-bridge.md) — 16 本をビルドできるようにし、Kilo の橋渡しを補う
4. [10-migrate-multi-agent-hooks.md](10-migrate-multi-agent-hooks.md) — 複数ツール向けの 5 本を、本体 1 つずつにまとめる
5. [11-migrate-claude-hooks.md](11-migrate-claude-hooks.md) — Claude Code 専用の 11 本を移す
6. [12-remove-legacy.md](12-remove-legacy.md) — `adapters/` と旧来のビルドの道を消し、逆戻りをテストで止め、`v0.2.0` を出す
7. [07-dogfood-external.md](07-dogfood-external.md) — ユーザーが別のリポジトリで試す
8. [99-wrap-up.md](99-wrap-up.md) — 報告事項と完了記録

## 主要な決定事項

| 決定                                                                                                               | 理由                                                                                                                                                                                                                                      |
| ------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 既存フックの移行を、外部での試用より先に全部終える                                                                 | 切り出しの目的そのもの。16 本の実例に使えない API を、外で試してもらう意味は薄い                                                                                                                                                          |
| キットに足りないものは、フックの側で補わずキットに足す                                                             | フックの側に抜け道を作ると、自作の入出力が別の形で残る                                                                                                                                                                                    |
| 2 つ以上のツールで意味が揃うものは共通の型、揃わないものはツール別サブパッケージの型付きの値                       | 全ツールの和集合を共通の型にすると、どこで何が効くか分からなくなる。型の無い `dict` に落とすと、型安全にならない                                                                                                                          |
| フック ID・成果物のファイル名・登録（イベント、matcher、timeout、async）・設定と状態の置き場所は変えない           | 入れ済みの環境で、登録のし直しや状態の消失を起こさない。Codex の信頼は、登録を変えると外れ、成果物の中身だけの変更では外れない（Step 10 で確認）                                                                                          |
| 移行は、新旧の成果物に同じ入力を流した比較で確かめる                                                               | Step 5 の `nested_agents_md` で、テストに無い違いがこの方法で見つかった                                                                                                                                                                   |
| 旧来の書き方をビルドするキットの機能（`adapters` の設定）も消す                                                    | 残すと、キットをビルドにだけ使う書き方にいつでも戻れる                                                                                                                                                                                    |
| 言語は Python、フックに入る部分は標準ライブラリだけで 3.11 以上、成果物は 1 ファイル（2026-12-27 に 3.9 から変更） | 登録は `python3` で起動し、配布先にキットを入れさせない。外部ライブラリが要る 2 本だけは Step 9 の宣言で例外にする。3.9 は、この Mac の `/usr/bin/python3` の版を下限に採用したもので、版の方針（`registry/versions.yaml`）と合わなかった |
| 出せない応答はビルド時エラー、例外時は素通しが既定（継続）                                                         | 「止めたつもりで止まっていない」と、フックの不具合で作業が止まることの、両方を避ける                                                                                                                                                      |

## 組み替えの記録

- 2026-12-26 ユーザーの指摘で全面的に書き直した。前の版は、要件に「`agent-tooling` は中身だけを持つ」と書きながら、既存フックの移行を `nested_agents_md` 以外は対象外にし、その判断をユーザーに確認していなかった。移行を要件の中心に置き、Step 8〜12 を足し、外部での試用（Step 7）をその後ろへ移した。組み替え前: `5d105a8`

## 変更/新規ファイル一覧

### 新規

- `agent-compat/hooks/agent-tooling/agent_tooling/hooks/scenarios/<id>/body.py`（16 本）
- `agent-compat/hooks/agent-tooling/tests/test_hook_rules.py`（逆戻りの検査）
- `experiments/cases/<ケース名>/`（Step 7）

### 変更

- `agent-compat/hooks/agent-hook-kit/`（型・6 ツールの変換・ビルド・`kilo/bridge.ts`・テスト補助・文書）
- `agent-compat/hooks/agent-tooling/`（`hook.yaml`・`hooks/common/`・`tests/`・`agent-hook-kit.toml`・`README.md`・`AGENTS.md`・生成物）
- `agent-compat/_plugin/agent-compat-tools/skills/writing-agent-hooks/`
- `maintenance/docs/hook-distribution.md`、`maintenance/lefthook/submodule.yml`、`maintenance/scripts/analysis/collectors/jscpd.py` とそのテスト

### 削除

- `agent-compat/hooks/agent-tooling/agent_tooling/adapters/`、`core/bash.py`・`hooks/common/bash.py`（キットの `shell.py` と重複）

## ルール更新ポイント

- `agent-compat/hooks/agent-hook-kit/AGENTS.md`: 共通の型とツール固有の型の分け方（Step 8）、外部ライブラリの宣言と橋渡しの約束（Step 9）、`adapters` の廃止（Step 12）
- `agent-compat/hooks/agent-tooling/AGENTS.md`・`agent_tooling/hooks/AGENTS.md`: 旧来の書き方の説明を消し、フックの書き方を 1 通りにする（Step 12）
- `agent-compat/hooks/agent-tooling/agent_tooling/notify/AGENTS.md`・`maintenance/docs/hook-distribution.md`: `adapters/` への言及を直す（Step 12）

## 進め方

- **実行主体**: メインのエージェントが `steps` の順に進める。Step 7 の試用はユーザーが行う。
- 移行は作業単位ごとにコミットする（Step 10 は 1 本ずつ、Step 11 は似たものを 2〜3 本ずつ）。途中で止めても、移した分と旧来の分の両方がビルドできる状態を保つ（旧来の道を消すのは Step 12）。
- `agent-compat/` はサブモジュールなので、「サブモジュールでコミット → アンブレラでポインタを更新」の 2 段階でコミットする。ほかの作業の変更が作業ツリーにあるので、自分のファイルだけを対象にする。
- push・タグ・グローバルへの導入は、その都度ユーザーの了承を得る。
