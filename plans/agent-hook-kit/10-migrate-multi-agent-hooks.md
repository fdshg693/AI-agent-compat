---
type: Plan Step
---

# Step 10: 複数ツール向けの 5 本を移す

> [09-kit-build-and-bridge.md](09-kit-build-and-bridge.md) の続き。

## やること

ツールごとに分かれた本体を、フックごとに `hooks/scenarios/<id>/body.py` の 1 つにまとめる。ツールの違いは、`nested_agents_md` の `SETTINGS` と同じく設定の値で表す。

| 順  | フック           | ツール                                         | 残るツールの違い                                         |
| --- | ---------------- | ---------------------------------------------- | -------------------------------------------------------- |
| 1   | `scoped_rules`   | Claude Code・Codex・Cursor・Antigravity・Kilo  | 前置きの文、文字数の上限                                 |
| 2   | `notify`         | Claude Code・Codex・Antigravity・Copilot・Kilo | 通知ヘルパーの名前、打ち切りの秒数、プラン確認の見分け方 |
| 3   | `agent_mailbox`  | Claude Code・Codex・Antigravity・Kilo          | 人に聞けない実行の見分け方、ユーザーへの表示の有無       |
| 4   | `agent_sessions` | 6 ツール                                       | PID の求め方、開始と cwd 変更に当たるイベント            |
| 5   | `stop_alert`     | Claude Code・Kilo                              | 設定と状態の置き場所                                     |

`scoped_rules` で移し方を固め、次に最も重い `notify` で型の不足を早く見つける。

## 読むべきファイル・実行推奨Grep

**まとめ方と確かめ方の手本にするため（優先度: 高）**

- 読む: `agent_tooling/hooks/scenarios/nested_agents_md/body.py`、`agent-compat/plans/agent-hook-kit/progress/05-dogfood-notes.md`（新旧の比較の方法と、見つかった違い）

**変えてはいけない振る舞いを知るため（優先度: 高）**

- 読む: 移すフックの `adapters/*/<id>.*` 全部と `hook.yaml`、`adapters/README.md`、`agent_tooling/hooks/AGENTS.md`、`agent_tooling/notify/AGENTS.md`
- 読む: `tests/` の `test_adapters.py`・`claude_hooks/test_claude_only_hooks.py`・`test_scoped_rules.py`・`test_notify_adapters.py`・`test_agent_mailbox.py`・`test_agent_session_adapters.py`・`tests/kilo/`

## 触るファイル

（`agent-compat/hooks/agent-tooling/` から）

### 新規

- `agent_tooling/hooks/scenarios/{scoped_rules,notify,agent_mailbox,agent_sessions,stop_alert}/body.py`
- `agent-compat/plans/agent-hook-kit/progress/10-migration-notes.md` — フックごとの行数、新旧の比較の結果、意図した違い、キットに戻した変更

### 変更

- 上の 5 本の `hook.yaml`（`module` を足す。登録はそのまま）
- `agent_tooling/hooks/common/` — `adapters/claude/common/` の `paths`・`dotenv`・`hook_log` を移す。残っている旧アダプタとテストの import も直す
- 上のテスト、`tests/test_builder.py`、生成物
- 不足が見つかったら `agent-compat/hooks/agent-hook-kit/`

### 削除

- 上の 5 本の `agent_tooling/adapters/*/<id>.py`・`.ts`
- `core/bash.py`・`hooks/common/bash.py` と、`core/scoped.py` の `extract_patch_paths`・`tool_input_paths`（`scoped_rules` の移行と同時。`test_discovery.py` の該当テストは、キットに同じ検証があることを確かめて消す）
- `adapters/common/`・`adapters/copilot/payload.py`（使うものが無くなった時点。`popup_args.py` は `stop_alert` の後）

## 決定事項・注意点／落とし穴

| 決定                                                                                                 | 理由                                                          |
| ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| `hook.yaml` の `registrations` は残し、`catalog.json` の登録が移行の前後で同じことをテストで確かめる | 関数から導くと、matcher や `async`・`timeout` が変わりうる    |
| 旧い成果物を比較用に控えてから書き換える。通知・音・ネットワークは差し替えて、呼び出しの引数を比べる | 5 本とも、効果の多くが標準出力に出ない                        |
| テストは、内部の関数を呼ぶものだけを `HookTester` に置き換え、期待する結果は変えない                 | 期待値まで書き直すと、振る舞いが変わったことに気づけない      |
| 本体の `if event.agent == "..."` は、設定の値で表せないときだけにする                                | 分岐が増えると、ツール別の本体を 1 ファイルに並べただけになる |

- 落とし穴: Antigravity の `scoped_rules` は、非推奨の `ephemeralMessage` で渡している。キットに移すと `systemMessage` になる。`nested_agents_md` と同じ、意図した違いとして記録する。
- 落とし穴: `scoped_rules` は、一度渡した規則をセッションの中で記録する。関数が実行の後に動くツールで、渡していないのに記録しないようにする。
- 落とし穴: `notify` の Antigravity・Copilot 版は、自分が出した通知の印をファイルに置き、消去の呼び出しを減らしている。印の場所と名前を変えない。
- 落とし穴: Claude Code の `SessionEnd` は既定で 1.5 秒しか待たない。キットの起動は約 15〜20 ms 増える（Step 5 の計測）。`agent_sessions` と `notify` の終了処理の時間を測る。
- 落とし穴: `notify` は、Claude Code では質問とプラン承認の `PermissionRequest` を無視している。同じ ID の通知を同時に出すと、macOS で互いに消し合うため。
- 落とし穴: Kilo では、`notify` の関数に `@kilo_needs("root_session")`、完了通知には `"last_message"` も付ける（`tests/typing/real_hooks.py` に骨格がある）。`last_message` は切り詰めずに届くので、旧 TS の 500 文字の上限は本体で掛ける。子の idle でも Python が起動する（旧 TS は起動しなかった）。
- 落とし穴: `stop_alert` の音の再生が Windows で 15 秒を超えると、次の idle はその分待つ。旧 TS は待たずに重ねて鳴らした。
- 落とし穴: `hooks/common/paths.py` の `resolve_project_dir(payload)` は、生の payload から `cwd` を読む。`cwd` を受け取る形に変える。
- 落とし穴: 旧アダプタのほうが、受け付ける入力が広い。次は意図した違いとして記録し、対応するテストの入力は実物の形に直す。
  - Copilot の PascalCase のペイロード（`test_copilot_resume_starts_and_pascal_case_is_accepted`）。登録は camelCase だけなので、実際には届かない。対応をやめてよいかは、ここで確かめて決める
  - Antigravity の、イベント名の無いペイロード（`test_antigravity_pseudo_lifecycle`）
  - `stop_alert` は、標準入力が壊れていても音を鳴らす
  - Claude Code 用の成果物は、Cursor から起動されると何もしなくなる

## ルール更新ポイント

- なし（`AGENTS.md` の書き方の統一は、旧来の形が無くなる Step 12 でまとめて行う）

## 作業単位

- [x] `scoped_rules`。重複するパスの取り出しも消す
- [x] `notify`。先に要る `paths`・`dotenv`・`hook_log` を `hooks/common/` へ移す
- [x] `agent_mailbox`
- [x] `agent_sessions`
- [x] `stop_alert`。`adapters/common/` を消す
- [ ] 実機での確認（Claude Code・Copilot CLI は済み。残りは Codex）

## 計画との差分

- キットに `KiloSessionDeleted` を足した。`KiloSessionChanged` では、`notify` が `session.updated` のたびに起動するため
- `notify` の本文の 500 文字の上限はやめた。`notify_post` が 120 文字に切るので、出る通知は同じ
- `core/paths.py` の `tokenize`・`split_subcommands` なども消した（`core/bash.py` だけが使っていた）
- 消えたファイルを指す文書（`adapters/README.md`・`hooks/AGENTS.md` など）は、ここで直した。書き方の統一は Step 12 のまま

## 中断メモ

- **済んだこと**: 5 本の移行（`51b6852`・`801078d`・`44698db`・`be6c2ce`・`f803485`）、新旧の比較、Claude Code と Copilot CLI の実機確認。Codex の信頼が中身の変更で外れないことの確認
- **残り**: Codex の実機確認（`scoped_rules`・`agent_sessions`・`notify`・`agent_mailbox`）
- **次にやること**: 信頼済みのリポジトリで Codex を動かし、`AGENT_HOOK_KIT_LOG` の記録とレジストリを見て、記録の表を埋める
- **再開条件**: ユーザーが Codex の `/hooks` でフックを信頼する。Step 11 は待たずに始められる

## 進め方

- **実行主体**: メインのエージェント。1 本ごとに、移行・新旧の比較・テスト・コミットまで終えてから次へ進む。
- Claude Code・Codex・Copilot CLI は、使い捨てのリポジトリに入れて実機でも確かめる。Codex の信頼はユーザーに頼み、成果物の中身だけを変えたときに外れるかも確かめる。端末に無いツールは「未確認」と記録する。
