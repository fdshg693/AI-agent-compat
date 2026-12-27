---
type: Plan
status: implementing-done
steps: # 上から実行順
  add-guard: done # 判定・テスト・説明・生成物を 1 コミットで
  reinstall: done # この Mac の 5 か所に入っているフックを新しい成果物にする
  wrap-up: done
---

# Claude Code 用のフックを `grok` で動かさない 実装プラン

## やること

端末版の `grok`（Grok Build。旧 Cursor の CLI の後継）は、`.claude/settings.json` と `~/.claude/settings.json` のフックも読んで実行する。そのままだと、通知やセッションの記録が Claude Code のものとして残る。Claude Code 用の成果物の先頭に、`grok` から起動されたら何もせずに終わる判定を足す。

`grok` 用のフックは作らない（2026-12-28 ユーザー決定。`grok` を使う予定が無いため）。全体の経緯はアンブレラの親プラン `plans/cline-cursor-transition/` にある。待つ条件は無い。

## 読むべきファイル・実行推奨Grep

**判定の入れ方を確かめるため（優先度: 高）**

- 読む: `hooks/agent-hook-kit/agent_hook_kit/build/builder.py` の `COPILOT_GUARD`・`CURSOR_GUARD` と、それを使う `_entry`
- 読む: `hooks/agent-hook-kit/AGENTS.md` の「ビルドの契約」

**テストが環境変数に左右されないようにするため（優先度: 高）**

- Grep: `COPILOT_CLI|CURSOR_VERSION`（`hooks/`。`generated/` を除く） — テストが環境から外している変数の一覧が、複数の場所にある
- 読む: `hooks/agent-tooling/agent_tooling/hooks/AGENTS.md` のテストの節

**入れ直しの手順を確かめるため（優先度: 中）**

- 読む: アンブレラの `maintenance/docs/hook-distribution.md` の「自己インストール」と「グローバルインストール」

## 触るファイル

### 変更（`hooks/agent-hook-kit/`）

- `agent_hook_kit/build/builder.py` — 判定を足す
- `tests/test_kit_hooks.py` — 判定の例を足し、外す変数の一覧（2 か所）に加える
- `tests/test_commands.py`・`tests/test_registration.py`・`tests/test_build.py`（`test_copilot_guard`）・`tests/test_cli.py`（`test_init_build_install_run`） — 外す変数の一覧に加える
- `README.md`（「ツールごとの違い」の Cursor の行の近くと、`Hook.command` の節の「Copilot CLI や Cursor の中から起動すると、コマンドでも何もしない」）・`AGENTS.md`（成果物の先頭の順）・`CHANGELOG.md`

### 変更（`hooks/agent-tooling/`）

- `agent_tooling/hooks/generated/` — 生成し直す（手で直さない）。`README.md` だけは手で直す
- `tests/conftest.py`・`tests/claude_hooks/conftest.py`・`tests/claude_hooks/test_copilot_guard.py` — 外す変数と、配布する成果物での確認
- `agent_tooling/hooks/AGENTS.md` — テストで外す変数の説明

### 入れ直す場所（git の管理外）

`~/.claude/hooks/` と、アンブレラの直下・`tools/`・`skills/`・`site/` の `.claude/hooks/`。

## 決定事項・注意点／落とし穴

| 決定                                                                        | 理由                                                                                                                                                                         |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GROK_HOOK_EVENT` が空でなければ終わる                                      | `grok` 2.0.25 の同梱の文書では、すべてのフックのプロセスに渡る。`CURSOR_VERSION` は Cursor 形式のフックにしか渡らないので、今の判定は働かない見込み                          |
| `CLAUDECODE` は条件に入れない（Copilot・Cursor の判定と違う）               | Claude Code の Bash から `grok` を起動すると `CLAUDECODE` が引き継がれ、判定をすり抜ける                                                                                     |
| `GROK_AGENT` では判定しない                                                 | `grok` が自分のシェルのコマンドに渡す変数。`grok` のシェルから起動した Claude Code のフックまで止まる                                                                        |
| 判定は Claude Code 用の成果物だけに入れ、Cursor 用には入れない              | `.cursor/hooks.json` の Cursor 形式のフックは、`grok` の既定では動かない（`[features] cursor_hook_entries` が切れている）。`grok` 用のフックも置かないので、二重にもならない |
| 利用者の `~/.grok/config.toml`（`[compat.claude] hooks = false`）に頼らない | 端末ごとの設定が要り、忘れると黙って元に戻る                                                                                                                                 |
| `on_error="deny"` のフックも、`grok` では何もせずに終わる                   | 入力の形が違うので、正しく判断できない。その代わり、下の説明を必ず書く                                                                                                       |

- **保護も外れる**: `protect_generated` などの止めるフックも `grok` では動かなくなる。README と CHANGELOG に「`grok` ではこのフックは 1 つも動かない。保護も効かない」と、はっきり書く。
- 上の事実は、文書と `grok inspect` で確かめたもので、ログインして実際に動かした結果ではない。`GROK_HOOK_EVENT` がフックのプロセスに届くことは、まだ見ていない。実機で見られなければ、完了記録に「未確認」と書く。README にも「`grok` 2.0.25 の文書に基づく。実機では未確認」と書く（完了記録はプランと一緒に消える）。確かめるためだけにログインを求めない。
- 判定は `grok` のフックから起動した Claude Code にも引き継がれ、その中のフックも止まる。フックから Claude Code を起動する使い方はここには無いので、対処しない。
- `grok` のシェルから手で起動したコマンド（`Hook.command`）は、止まらずに動く見込み。シェルには `GROK_HOOK_EVENT` が渡らないため。Copilot CLI・Cursor と違うので README に書く。
- 判定は、起動の判定（古い Python の拒否）より前に置く。後に置くと、古い Python の端末で `grok` の操作を拒否する。
- `agent-hook-kit` の版: pre-commit が patch を自動で上げる。`CHANGELOG.md` の見出しは `pyproject.toml` の版と同じ値にする決まりなので、コミットの前にそろえる。
- 生成物の全フックが変わる。ほかの作業（`agent-mailbox-hook-places`）も `generated/` を作り直すので、ぶつかったら手で直さず、生成し直す。
- **入れ直しは `just hooks-update`・`just sub-agent-hooks-update` では済まない**: どちらも `.claude/skill-tools.hooks.yaml` を使うが、この Mac には直下にも `tools`・`skills`・`site` にも無い。後者は黙って飛ばす。上の 5 か所のそれぞれに、`skill-tools hooks update --source local --repo <アンブレラ>` を `--global` か `--project-dir` 付きで実行する。`--all-projects` は、ほかのプロジェクトまで変えるので使わない。
- 入れ直しは、動いているほかの Claude Code のセッションにもすぐに効く。先に `generated/` に未コミットの差分が無いこと（ほかの作業の途中の変更が入るのを防ぐ）と、`--dry-run` で変わるのが成果物だけなことを確かめる。
- 入れ直しの完了の条件: 5 か所の `.claude/hooks/*.py` のすべてに `GROK_HOOK_EVENT` があることを Grep で確かめる。ほかの端末は、それぞれで入れ直す。

## ルール更新ポイント

- `hooks/agent-hook-kit/AGENTS.md` の「ビルドの契約」: 先頭の判定の順と、`grok` だけ `CLAUDECODE` を見ない理由。
- `hooks/agent-tooling/agent_tooling/hooks/AGENTS.md`: テストで外す変数。
- アンブレラの `maintenance/docs/hook-distribution.md` は、親プランの Step 4 で直す。

## 進め方

- **実行主体**: メインエージェント。`agent-hook-kit` と `agent-tooling` のテスト、`generate-check` を通してからコミットする。

## 報告事項

- [x] `grok` では、保護を含めてフックが 1 つも動かなくなる（プラン作成時） → README と CHANGELOG に書いた
- [x] ほかの端末でも、フックの入れ直しが要る（プラン作成時） → アンブレラの `cline-cursor-transition` の `99-wrap-up` に移した

## 完了記録

- 2026-12-28 判定を足し（`834abfe`、agent-hook-kit 0.4.1）、この Mac の 5 か所を入れ直した。すべての Claude Code 用の成果物に判定があることを確かめた。
- `GROK_HOOK_EVENT` が実機の `grok` のフックに届くことは未確認。
