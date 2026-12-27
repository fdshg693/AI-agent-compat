---
type: Plan Step
---

# Step 9: 例と文書、公開、フィードバックの消し込み

## やること

`recipes.md` に「触ったファイルに合う文書を 1 回だけ渡す」例を足し、使い方スキルを新しい版に合わせる。`v0.4.0` を公開し、フィードバック 10 件を解決済みにする。

## 読むべきファイル・実行推奨Grep

**例に入れる点を漏らさないため（優先度: 高）**

- 読む: フィードバック `041907`・`041856`、Step 8 で移した `scoped_rules/body.py`

**公開の手順を合わせるため（優先度: 中）**

- 読む: `KIT/CHANGELOG.md`、`skill-tools feedback resolve --help`
- Grep: `agent-hook-kit-v0.2.0|0\.2\.0` を `agent-compat/`・`tools/`・`maintenance/` に

## 触るファイル

### 変更

- `SKILL/SKILL.md`（手順 5 に、配らないなら `generated/` を直接指してよいこと。`check-registrations`。版）、`SKILL/references/{api,recipes}.md`
- `KIT/README.md`・`CHANGELOG.md`・`pyproject.toml`、`agent-compat/_plugin/agent-compat-tools/` の版と `skills/CATALOG.md`（生成）

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                                                                                                                | 理由                                                                                |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| 例には次の 5 点を全部入れる: `tools=("read", "write", "shell")`、`BeforeTool` と `AfterTool` の選び方、長さの上限（Claude Code は約 10,000 字、Codex は約 2,500 トークンと `additionalContextLimit`）、圧縮後の再送、フォルダの除外 | フィードバック `041907` の要望                                                      |
| 配布フックの `scoped_rules` で足りる場合と、自分で書く場合の見分け方を 1 文で添える                                                                                                                                                 | 同じ要望の最後の点                                                                  |
| 例のコードはテストで動かす                                                                                                                                                                                                          | 新しい API を全部使う例なので、古くなると害が大きい。今の例のテストの有無を先に見る |
| フィードバックは、公開した版で確かめてから 1 件ずつ `resolve` する                                                                                                                                                                  | 書いた人が使うのは公開版                                                            |

- 落とし穴: `/clear` の後に `session_id` が変わるツールでは、記録を消す処理は要らない。例の説明は Step 1 の結果に合わせる。
- 公開の手順: 版は `KIT/pyproject.toml` に書き、タグ `agent-hook-kit-v<版>` を手で打つ（自動リリースは無い）。まっさらな環境で、公開した URL から `uvx` と開発用の依存の両方で入れ、`init`・`build`・テストまで通す。入れる URL は `AI-agent-compat` の `hooks/agent-hook-kit`（subdirectory）。
- 落とし穴: 使い方スキルの README へのリンクは `main` を指す。`agent-compat` の `mac` を `main` にマージするまで開けない。
- 落とし穴: 0.2.0 から上げる人は、Python の下限が 3.11 に変わる（0.3.0 の変更）。上げ方の案内に入れる。

## ルール更新ポイント

- なし

## 実行中に判明した変更

- 今の例にはテストが無かったので、`KIT/tests/test_recipes.py` が `SKILL.md` と `recipes.md` のフックを全部取り出して、型検査とビルドまで通す。`docs_for_files` は動きも確かめる。
- `api.md` から README へのリンクは `main` にした。タグの URL は、公開するまで URL の検査で止まる。
- キットの `pyproject.toml` の版は、コミットのたびにフックが上げる。タグは、版が 0.4.0 のコミット（`a65eb76`）に打つ。

## 中断メモ

- **済んだこと**: 例・文書・版（`a65eb76`）。このコミットを `git+file://` でまっさらなリポジトリに入れ、`uv add --dev` と `uvx` の両方で `init`・`build`・`run`・`snippet --in-place`・`check-registrations`・テストまで通した
- **残り**: 下の `[ ]` の 3 項目
- **次にやること**: `tools`、`agent-compat` の順に push し、`a65eb76` にタグ `agent-hook-kit-v0.4.0` を打つ。公開した URL から同じ確認をして、フィードバックを `resolve --as fixed --fixed-in 0.4.0` する
- **再開条件**: push・タグ・`main` へのマージについてのユーザーの了承。ほかの端末の `skill-tools` を 0.36.0 以降に上げること（`main` に載ると、古いものでは `hooks` のコマンドが止まる）

## 作業単位

- [x] `recipes.md` の例とそのテスト
- [x] `SKILL.md`・`api.md`・`README.md`・`CHANGELOG.md`、版を 0.4.0 にする。`SKILL.md` の「全部のツールが止まったとき」は 0.2.0 の動作で書いてあるので、`"pass"` では止まらないことと、登録し直しが要ることに直す（`README.md` は Step 2 で直した）
- [ ] ユーザーの了承を得て、push とタグ `agent-hook-kit-v0.4.0`。公開した URL から新しいプロジェクトに入れて、手順どおり動くか確かめる
- [ ] ユーザーの了承を得て、`agent-compat` の `mac` を `main` にマージし、アンブレラを push する（前のプランの `5d48b1f` から溜まっている）
- [ ] フィードバック 10 件を `resolve` する

## 進め方

- **実行主体**: メインのエージェント。push の前に、ほかの端末の `skill-tools` を上げる必要があること（Step 2）をユーザーに伝える。
