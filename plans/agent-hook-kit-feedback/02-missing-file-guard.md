---
type: Plan Step
---

# Step 2: フックのファイルが無くてもツールを止めない

> [01-research-contracts.md](01-research-contracts.md) の A の結果を使う。

## やること

`on_error="pass"` のフックでは、登録のコマンドが起動に失敗しても操作を止めないようにする。`snippet` と `skill-tools hooks install` の両方に入れる。

## 読むべきファイル・実行推奨Grep

**今のコマンドの形を知るため（優先度: 高）**

- 読む: `KIT/agent_hook_kit/cli.py` の `_command`・`_document`、`tools/skill-tools/skill_tools/hooks/registrars.py` の `_entry_shape`・`_command_fields`・`_global_command_fields`
- 読む: `KIT/agent_hook_kit/build/kit_hooks.py` の `start_guard` — 起動した後の失敗は、すでにここが扱う

**契約と、入れ済みの登録への影響を知るため（優先度: 高）**

- 読む: `tools/skill-tools/skill_tools/hooks/catalog.py`・`install.py`・`registration_records.py`、`maintenance/docs/skill-tools-contract.md` の「5.」
- Grep: `"args"`・`commandWindows` を `tools/skill-tools/skill_tools/` に — 起動コマンドの形に頼る処理（`device_setup/checks.py` など）
- Grep: `CATALOG_SCHEMA_VERSION` を `agent-compat/`・`tools/`・`maintenance/` に

## 触るファイル

### 変更

- `tools/skill-tools/`: `skill_tools/hooks/{catalog,registrars}.py`、`skill_tools/models.py`、`docs/hooks.md`、`CHANGELOG.md` と版、`tests/test_hooks_catalog.py`・`test_hook_registrars.py`・`test_hooks_global.py`
- `KIT/agent_hook_kit/build/builder.py`（`catalog.json` に `onError`）、`KIT/agent_hook_kit/cli.py`、`KIT/tests/{test_build,test_cli}.py`
- `TOOLING/agent_tooling/hooks/generated/`（`catalog.json` とその `README.md`）、`TOOLING/tests/test_builder.py`、`TOOLING/agent_tooling/hooks/AGENTS.md`（GitHub Copilot の項にある、登録の形の説明）
- `KIT/README.md` の「起動前の失敗は防げない」、`KIT/AGENTS.md`、`SKILL/SKILL.md` の「うまくいかないとき」、`maintenance/docs/{skill-tools-contract,hook-distribution}.md`

## 登録コマンドの形

`onError: pass` のときの形。ガードの本文と実測は [progress/01-contracts.md](progress/01-contracts.md)。

| ツール      | macOS・Linux                                                 | Windows                                 |
| ----------- | ------------------------------------------------------------ | --------------------------------------- |
| Claude Code | `command: python3`、`args: [-c, ガード, パス]`（無ければ 1） | 同じ形で `python`                       |
| Codex       | 末尾に `\|\| exit 1`                                         | 変えない（`-Command` が 2 を 1 にする） |
| Cursor      | 末尾に `\|\| exit 1`                                         | `python -c "ガード" パス`（1）          |
| Copilot     | 末尾に `\|\| exit 0`                                         | `python -c "ガード" パス`（0）          |
| Antigravity | 変えない（非 0 はすべて通る）                                | 変えない                                |

- `uv-script`・`uv-project` は、Claude Code では uv 用のガード（ファイルを確かめてから uv を起動し、非 0 を 1 にする）を使う。ほかのツールは表と同じ。
- Claude Code 用の登録には、`onError` に関係なく `"bash": "exit 0"`・`"powershell": "exit 0"` を足す。Claude Code は無視し、Copilot だけが使う。版 1 のカタログでは足さない。

## 決定事項・注意点／落とし穴

| 決定                                                                                         | 理由                                                                                                     |
| -------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `catalog.json` のツールの欄に `onError`（`pass`・`deny`）を足し、`schemaVersion` を 2 にする | `skill-tools` は、フックが `deny` かどうかを今のカタログからは知れない。形を変えたら版を上げるのが決まり |
| `skill-tools` は 1 と 2 の両方を読む。1 では今のコマンドのまま変えない                       | 古いカタログを配る別のリポジトリでは、`deny` のフックを素通しに変えてしまうおそれがある                  |
| `skill-tools` を先に直して、この端末に入れてから、キットが版 2 を書く                        | 逆にすると、`skill-tools` のフックのコマンドが全部エラーになる                                           |
| 版 2 は `skill-tools` 1.0 より前に出す                                                       | `skill-tools-1-0` のプランが、1.x の間は source 側の形式の番号を上げないと決めている                     |
| `on_error="deny"` のフックには付けない                                                       | 止めるのが目的のフックを、ファイルが無いだけで素通しにしない                                             |
| 終わり方はツールごとに決め、全ツールを `exit 1` にそろえない                                 | Copilot の `preToolUse` は、非 0 をすべて拒否する                                                        |
| 起動できなかったことは、できるツールでは見える形で終わる                                     | 黙って成功にすると、フックが外れていることに誰も気づけない                                               |

- 落とし穴: `skill-tools` は GitHub の source では `main` のカタログを読む。版 2 を push すると、古い `skill-tools` を入れた端末では `hooks` のコマンドが止まる。push の前に、ほかの端末も上げるようユーザーに伝える。
- 落とし穴: `skill-tools` は入れた登録をハッシュで見分ける。コマンドの形が変わっても、`hooks update` で古い登録が残らず置き換わることをテストで確かめる。
- 落とし穴: キットのフックは終了コード 2 を使わないので、2 を置き換えても意味は変わらない。
- 落とし穴: Copilot は `.claude/settings.json` のフックも読む。Claude Code 用の登録を文字列の `command` に変えると、ファイルが無いときに Copilot で全ツールが止まる（実機で確認）。`args` を保つ。
- 落とし穴: `args` を保つだけでは足りない。Copilot は `python3` だけを起動し、引数に真偽値などを含むツールを拒否する。`bash`・`powershell` のキーで避ける（実機で確認）。`TOOLING/agent_tooling/hooks/AGENTS.md` の「失敗がログに残るだけ」は誤りなので直す。
- 落とし穴: Copilot で 0 にすると、失敗は debug のログにしか残らない。`doctor` などで気づけるかは Step 7 の `check-registrations` で補う。
- 落とし穴: キットと `skill-tools` は互いに import できない。同じ入力から同じコマンドができることを、両方のテストに同じ期待値を書いて確かめる。

## ルール更新ポイント

- `KIT/AGENTS.md` の「ビルドの契約」と「ツールを足す手順」: `onError` と、起動できないときの終わり方をツールごとに決めること
- `maintenance/docs/skill-tools-contract.md`・`hook-distribution.md`: 版 2 と `onError`

## 作業単位

- [x] `SKILL.md` の「うまくいかないとき」と `README.md` に、全部のツールが止まる症状と直し方を書く。ユーザーの了承を得られれば、このコミットだけ先に push し、公開版を使う人に届ける
- [x] `skill-tools`: 版 2 を読み、`onError: pass` の登録コマンドを変える。この端末の `skill-tools` を更新する
- [x] キット: `onError` を書き、`snippet` のコマンドも変える。`agent-tooling` の生成物を作り直す
- [x] アンブレラの文書

## 進め方

- **実行主体**: メインのエージェント。登録したコマンドを、ファイルを消した状態で実際に起動して終了コードを見るテストを書く。
- 入れ済みのフックは、ここでは入れ直さない（Step 8）。

## 実行中に判明した変更

- Step 1 の実機確認で、登録コマンドの形を決めた。Copilot が Claude Code 用の登録でツールを拒否する不具合が見つかり、その対策をこのステップに足した。
- uv 用のガードは、`subprocess` を読み込む前に `sys.path[0]` を消す形に変えた。Step 1 の形では、作業フォルダに `subprocess.py` があるとそれを読み込む。
- Windows の Cursor・Copilot の形は、この端末の `pwsh` でだけ確かめた。Windows の実機と Windows PowerShell 5.1 では確かめていない。
- `snippet` は今までどおり `runner: python` だけ。uv 用の形は `skill-tools` にだけあり、キットには Step 7 で足す。
- 最初の作業単位（症状と直し方の文書）は `6f81942`。先に push するかはユーザーの返事待ち。
