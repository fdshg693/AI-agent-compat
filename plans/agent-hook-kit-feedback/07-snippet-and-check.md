---
type: Plan Step
---

# Step 7: `snippet` の拡張と `check-registrations`

> [02-missing-file-guard.md](02-missing-file-guard.md) の登録コマンドと、[03-registrations.md](03-registrations.md) の登録の値を使う。

## やること

- `snippet` を `uv-script` と `uv-project` に対応させる。
- `snippet --in-place` で、コピー先でなく `generated/<ツール>/` を直接指す JSON を出す。
- `agent-hook-kit check-registrations` で、設定ファイルの登録が今のビルドと合い、指すファイルがあるかを確かめる。

## 読むべきファイル・実行推奨Grep

**登録の形をそろえるため（優先度: 高）**

- 読む: `KIT/agent_hook_kit/cli.py` の `REGISTRATION`・`_command`・`_document`・`_snippet`、`tools/skill-tools/skill_tools/hooks/registrars.py`（`uv` の起動の形と、設定ファイルの入れ子）
- 読む: `KIT/tests/test_cli.py`、フィードバック `041856`

## 触るファイル

### 新規

- `KIT/agent_hook_kit/registration.py` — `cli.py` から移す登録コマンドの組み立てと、設定ファイルの読み取り・照合
- `KIT/tests/test_registration.py`

### 変更

- `KIT/agent_hook_kit/cli.py`、`KIT/tests/{test_cli,test_source_rules}.py`、`KIT/README.md`

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                                                                                             | 理由                                                                                              |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `--in-place` は、`seed_files` のあるフックと Kilo Code ではエラーにする                                                                                                                                          | どちらも、置き場所が `generated/` の中と違うと動かない                                            |
| `check-registrations` は、フックの配置先か `generated/` の中を指す登録を見る。カタログに無いフックでも、指すファイルが無ければ誤りにする。ファイルがあってカタログに無いものは、利用者のフックとみなして触れない | フックを消したり改名したりして登録だけが残った状態が、`041847` の「全部のツールが止まる」そのもの |
| カタログにあるフックでは、イベント・matcher・設定の値・起動の種類（`python3` か `uv` か）の一致、コピーした場合は中身の一致、起動に失敗したときの守り（Step 2）の有無を見る                                      | フィードバックの「登録が今のビルドと一致し、指すファイルがあるか」に、`041847` の再発の検査を足す |
| 起動コマンドの文字列の全体は比べない                                                                                                                                                                             | `skill-tools` が入れた登録は、パスの書き方が違うことがある                                        |
| どのツールにも登録が無いフックは、既定では問題にしない。`--require <フック ID>` で必須にできる                                                                                                                   | 配るだけのリポジトリでは、登録が無いのが普通。CI で「外れた」ことに気づく手段は要る               |
| ずれがあれば終了コード 1。直すための `snippet` のコマンドを一緒に出す                                                                                                                                            | CI で使えるようにする                                                                             |

- 落とし穴: Claude Code の登録は `settings.json` と `settings.local.json` の両方にありうる。両方を読む。
- 落とし穴: `generated/` は、リポジトリの根から見た位置がプロジェクトによって違う。`agent-hook-kit.toml` の場所でなく、git の根からの相対で書く。

## ルール更新ポイント

- `KIT/AGENTS.md`: `registration.py` の役割と、「ツールを足す手順」の 3 の参照先

## 作業単位

- [x] 登録の組み立てを `registration.py` へ移す（出力は変えない）
- [x] `uv-script`・`uv-project` と `--in-place`
- [x] `check-registrations`

## 進め方

- **実行主体**: メインのエージェント。`snippet` の出力を設定ファイルに書いたら `check-registrations` が通ることを、ツールごとにテストする。

## 実行中に判明した変更

- Claude Code の登録では、`bash`・`powershell` のキー（Step 2 で足した Copilot 対策）の有無も見る。無いと Copilot がツールを拒否するため。
- `on_error="deny"` のフックに、止めない終わり方のコマンドが付いているときも誤りにする。
- `generated/` を直接指す登録は、ファイルがあっても、今のビルドが作らないものなら誤りにする。次のビルドで消えるため。
- 設定ファイルは、`check-registrations` を動かした git リポジトリのものだけを読む。アンブレラの登録を同じ関数で照合すると 26 件出た。どれもファイルが古いか、Step 2 より前の登録で、Step 8 の入れ直しで消えるはず。入れ直した後にもう一度照合する。
- `uv-project` のプロジェクトは、`skill-tools` に合わせて git リポジトリの直下とした。
