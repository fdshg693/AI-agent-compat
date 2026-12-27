---
type: Plan Step
---

# Step 2: 共通の型・実行部と Claude Code・Codex の変換

> [01-research-contracts-and-design.md](01-research-contracts-and-design.md) の続き。型と実行部の決定の根拠は [progress/01-contracts.md](progress/01-contracts.md)、書き方の例は [progress/01-prototype.md](progress/01-prototype.md)。

## やること

`agent-hook-kit` を新設し、フックの本体を共通の型だけで書いて、Claude Code と Codex で動かせるようにする。形が近い 2 つから始め、違いの大きいツールは Step 4 で足す。

## 読むべきファイル・実行推奨Grep

**今の共通処理と差分を知るため（優先度: 高）**

- 読む: `agent-compat/hooks/agent-tooling/agent_tooling/adapters/claude/nested_agents_md.py` と `adapters/codex/nested_agents_md.py` — 共通の骨格と、ツール固有の部分の境目
- 読む: 同 `adapters/claude/common/runtime.py`・`hook_log.py` — UTF-8 の標準入出力（Windows の cp932 対策）、終了処理、デバッグログ
- 読む: `adapters/claude/block_large_read.py` — 拒否（終了コード 2 と標準エラー）の使い方
- Grep: `hookSpecificOutput|permissionDecision|systemMessage` を `adapters/` に — 実際に使っている応答の種類

**パッケージの作法を合わせるため（優先度: 中）**

- 読む: `maintenance/docs/uv-workspace.md`、`maintenance/docs/tool-conventions.md`、`agent-compat/logs/agent-logs/pyproject.toml`
- 読む: `agent-compat/hooks/agent-tooling/tests/test_adapters.py`・`test_codex_parity.py` — ペイロードの実例

## 触るファイル

### 新規

- `agent-compat/hooks/agent-hook-kit/pyproject.toml`・`justfile`・`README.md`・`AGENTS.md`・`CLAUDE.md`・`CHANGELOG.md`
- `agent-compat/hooks/agent-hook-kit/agent_hook_kit/` — 共通のイベントと応答の型、実行部（読み取り・分岐・出力・例外時の扱い）、`py.typed`
- 同 `agent_hook_kit/claude/`・`agent_hook_kit/codex/` — 生ペイロードの型と、共通の型との変換、対応する応答の一覧
- 同 `agent_hook_kit/testing/` — ツールとイベントを選んで生ペイロードを作り、フックを流して応答を確かめる補助
- 同 `tests/`

### 変更

- `pyproject.toml`（アンブレラ） — `[tool.uv.workspace]` の `exclude` に追加（`members` には入れない）。`agent-tooling` からの参照は Step 3 で足す
- `maintenance/docs/uv-workspace.md` — `path` で参照するパッケージを `exclude` に入れる理由
- `maintenance/docs/repo-layout.md` — `agent-compat/` の中身の一覧
- `agent-compat/AGENTS.md`・`agent-compat/README.md`・`agent-compat/hooks/README.md` — 責務と中身の一覧にキットを足す

## 決定事項・注意点／落とし穴

| 決定                                                                                                                                                                                                 | 理由                                                                                                                                   |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| 共通のイベントは `SessionStart`・`SessionEnd`・`PromptSubmit`・`BeforeTool`・`AfterTool`・`Stop`、応答は `None`（判断しない）・`AddContext`・`Deny`・`Ask`・`Continue`                               | 意味が揃うものだけにする。許可の明示・入力の書き換え・ユーザーへの表示・許可要求・通知は、ツール固有のイベントとして生ペイロードで扱う |
| フックは、イベントごとのデコレータ（`@hook.before_tool(tools=("write",))`）で登録する。戻り値の注釈（`-> Deny \| None`）を「返しうる応答」の宣言とし、ビルドがそれを読む。注釈が無ければビルドエラー | 注釈と本体のずれは型検査が見つけるので、宣言を別に書かせなくてよい。1 関数の形では、イベントに合わない応答を型検査が見逃した           |
| 実行部は常に終了コード 0 で、イベントごとに許されたキーだけの JSON を 1 つ出す。処理中の標準出力は標準エラーへ逃がす。拒否の理由が空なら既定の文を入れる                                             | 終了コードと余計な出力の意味がツールごとに逆で、拒否が消えたり全操作が止まったりする                                                   |
| 「失敗したら止める」（`on_error="deny"`）は、フックの例外と読めない入力に効く。時間切れと起動前の失敗には効かないと README に書く                                                                    | フックの中では防げない                                                                                                                 |
| フックに入る部分は Python 3.9 で動くように書く（`match`・`dataclass(slots=)`・実行時の `X \| Y` を使わない）。パッケージの `requires-python` は 3.11 以上                                            | 登録は `python3` で起動し、macOS では 3.9.6 になりうる。ビルドと CLI は 3.11 以上でよい                                                |
| サブエージェントかどうかは「はい・いいえ・不明」の 3 値、セッション ID とは別にサブエージェントの ID を持つ                                                                                          | Cursor は判別できない。Codex のセッション ID は親、Copilot は子の ID になる                                                            |
| 共通の型は変更できない dataclass、生ペイロードは `TypedDict` にする                                                                                                                                  | 標準ライブラリだけで型が付く。生 JSON の未知のキーは捨てずに残す                                                                       |
| 想定外の入力（キーの欠落・型違い・未知のイベント）は例外にせず、素通しにする                                                                                                                         | ツール側の更新で利用者の作業を止めない。デバッグログには残す                                                                           |
| 「ファイルに触る操作」は、触るパスの一覧として共通化する。シェルからの推定は、確実なものと区別できる印を付ける                                                                                       | 構造化された編集と違い、シェルのコマンド文字列の解析は推定で漏れがある。拒否の根拠に使うと抜け穴になる                                 |
| ツールごとの対応可否をデータで持ち、実行部・ビルド・文書が同じものを使う                                                                                                                             | 可否の表が 3 か所でずれるのを防ぐ                                                                                                      |
| 型検査をテストに含め、「誤った書き方が型エラーになる」例も検査する                                                                                                                                   | 型安全が目的なので、型が緩んだら気づけるようにする。型検査ツールは開発用の依存に留める                                                 |

- 落とし穴: Copilot CLI は、リポジトリの `.claude/settings.json` のフックも実行する。今はビルダーが Claude 用の成果物に判定を入れている（`COPILOT_GUARD`）。Step 3 で引き継ぐまで、キットの Claude 用フックを実環境に置かない。
- 落とし穴: キットのモジュール名とトップレベルの名前は、1 ファイル化で利用者の名前と同じ名前空間に入る。公開 API 以外は `_ahk_` で始め、標準ライブラリは `import json` の形だけで import する（`from dataclasses import field` は、利用者の `field` と衝突する）。テストで検査する。
- 落とし穴: Claude の `PostToolUseFailure` は別のイベント、Codex は失敗したシェルも `PostToolUse` で届く。`AfterTool` の成否は「成功・失敗・不明」にする。
- 落とし穴: Codex の編集は `apply_patch` 1 回に複数のファイルと移動が入る。`Read` に当たるツールは無く、読み取りはシェルからの推定だけになる。

## 実行中に判明した変更

- 「想定外の入力は素通し」と「読めない入力でも止める」が両立しないので、分けた。判断に要る項目（ツール名・引数・パス・プロンプト）の欠落は `on_error` に従い、知らないイベントとそのほかの欠落は常に素通しにする。
- 共通の型に入れないイベントのために、`@hook.native("claude", "Notification")` と `NativeOutput` を足した。Codex では、許されたキーだけかを実行時に検査する。
- Codex の `SessionStart`・`Stop` にはサブエージェントかどうかの欄が無いので「不明」にする。ツール系の「不明」は使わない。
- キットのテストは `uv run --no-project` で動かす（`exclude` のフォルダで `uv run` を使うと、`uv.lock` と `.venv` ができる）。型検査は mypy。
- 今のインライナーで、キットを含む Codex 用のフックを 1 ファイル（965 行）にでき、3.9.6 で拒否を返した（スクラッチで確認）。

## ルール更新ポイント

- `agent-compat/hooks/agent-hook-kit/AGENTS.md`（新規）: 依存の向き、共通の型に足してよい条件、変換の書き方、標準ライブラリだけにする決まり
- `agent-compat/AGENTS.md`「このフォルダの責務」: 置くものにフック開発キット（`hooks/agent-hook-kit/`）を足す

## 作業単位

- [x] パッケージの骨組みと、workspace・責務の記述
- [x] 共通の型と実行部
- [x] Claude Code の変換とテスト補助
- [x] Codex の変換と、同じフックを両方で動かすテスト
- [x] 型検査（正しい例・誤りの例）をテストに組み込む

## 進め方

- **実行主体**: メインのエージェント。
