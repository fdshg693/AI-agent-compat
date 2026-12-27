---
type: Plan Step
---

# Step 8: 16 本に要る型をそろえる

> [00-overview.md](00-overview.md) の「現状」から続く。

## やること

残り 16 本が `event.raw` と `NativeOutput` なしで書けるように、キットのイベントと応答の型を足す。型は想像で決めず、16 本の本体の骨格（関数の型と返す応答だけ）を書いて、型検査に通してから確定する。

### 今のキットに無いもの

| 要るもの                                         | 使うフック                                                                               | 置き場所の既定案                                                                                                                                    |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| ユーザーへの表示（モデルには渡らない）           | `agent_mailbox`・`inject_env_vars`・`skill_enquete_stop`                                 | 共通の応答（Claude Code・Codex で揃う）                                                                                                             |
| 許可待ち                                         | `notify`（Claude Code・Codex・Copilot・Kilo）                                            | 共通のイベント。Copilot は `notification` の `permission_prompt` から                                                                               |
| ユーザーへの質問                                 | `notify`（5 ツール）                                                                     | 共通のイベント。元は、ツールの実行前（Claude Code・Codex・Antigravity）、`elicitation_dialog` の通知（Copilot）、`question.asked`（Kilo）と分かれる |
| 開いているフォルダ                               | `nested_agents_md`・`scoped_rules`・`agent_sessions`（Cursor・Antigravity）              | 共通の項目                                                                                                                                          |
| 最後の応答（Antigravity・Copilot・Kilo）         | `notify`                                                                                 | `Stop.last_message` を埋める。前の 2 つは transcript の末尾から読む                                                                                 |
| 止まった理由（完了・エラー・上限・中断）         | `notify`（Antigravity）                                                                  | Antigravity 固有の型。`fullyIdle` も持つ                                                                                                            |
| モデル呼び出しの直前                             | `notify`・`agent_sessions`（Antigravity の `PreInvocation`）                             | Antigravity 固有の型。`invocationNum` も持つ                                                                                                        |
| 通知のダイアログ                                 | `notify`（Claude Code・Copilot の `Notification`）                                       | 揃えば共通、揃わなければ各ツール固有の型                                                                                                            |
| cwd の変更、コマンドの展開                       | `agent_sessions`・`task_tracker_session`（Claude Code）                                  | Claude Code 固有の型。展開には `AddContext` も返せる                                                                                                |
| 中断                                             | `notify`（Codex の `Interrupt`）                                                         | Codex 固有の型                                                                                                                                      |
| セッションの作成・更新・削除、質問と許可への返答 | `agent_sessions`・`notify`（Kilo のバスのイベント）                                      | Kilo 固有の型                                                                                                                                       |
| ツールの引数の書き換えと、それに伴う許可         | `inject_env_vars`                                                                        | Claude Code 固有の応答                                                                                                                              |
| ツールの結果の差し替え                           | `summarize_read`・`summarize_webfetch`                                                   | Claude Code 固有の応答                                                                                                                              |
| 実行後の差し戻し（`decision: "block"`）          | `long_run_collector`                                                                     | Claude Code 固有の応答                                                                                                                              |
| transcript のパス                                | `long_run_statement_collector`、`agent_mailbox`（Codex）                                 | 共通の項目（無いツールでは `None`）                                                                                                                 |
| 親セッションの ID                                | `notify`（Copilot の `parentAgentId`、Kilo のルート）                                    | 共通の項目（分からなければ `None`）                                                                                                                 |
| ツールの引数と結果の中身                         | `block_large_read`・`summarize_*`・`skill_usage_tracker`・`long_run_collector`・`notify` | 使うツール（`Read`・`WebFetch`・`Skill`・質問）の分だけ、型付きで読む関数                                                                           |
| 関数の対象ツールの絞り込み                       | `notify`・`agent_sessions`・`agent_mailbox`                                              | 登録のデコレータの引数（下の決定）                                                                                                                  |
| 1 回に 2 種類の応答                              | `agent_mailbox`・`inject_env_vars`・`summarize_read`・`summarize_webfetch`               | 応答の組を返せるようにする（下の決定）                                                                                                              |

## 読むべきファイル・実行推奨Grep

**足す型の意味がツールの間で揃うかを確かめるため（優先度: 高）**

- 読む: `agent-compat/plans/agent-hook-kit/progress/01-contracts.md`（前半の表と、後半のツール別の応答）
- 読む: `agent-compat/hooks/agent-tooling/agent_tooling/adapters/*/notify.py` — 5 ツール分の「何を待っているか」の読み取り

**今の型の仕組みに合わせるため（優先度: 高）**

- 読む: `agent-compat/hooks/agent-hook-kit/AGENTS.md`、`agent_hook_kit/{events,responses,hook,agent,runtime,declared}.py`、`tests/typing/`
- Grep: `NativeOutput|NativeEvent|output_keys` を `agent-compat/hooks/agent-hook-kit/` に — 型付きの固有イベントを通す場所

## 触るファイル

### 新規

- `agent-compat/hooks/agent-hook-kit/tests/typing/` に、16 本の骨格
- `agent-compat/plans/agent-hook-kit/progress/08-coverage.md` — 16 本 × 使うイベント・応答・項目の対応表（登録ごとに 1 行）

### 変更

- 同 `agent_hook_kit/` の `events.py`・`responses.py`・`hook.py`・`agent.py`・`runtime.py`・`declared.py`・`tools.py`
- 同 6 ツールの `adapter.py`・`payloads.py`・`__init__.py`
- 同 `agent_hook_kit/build/kit_hooks.py`（応答の検査と登録の導出）、`testing/`、`tests/`、`README.md` と `agent-compat/_plugin/agent-compat-tools/skills/writing-agent-hooks/references/api.md`（対応表は `test_readme.py` が両方を照合する）、`AGENTS.md`、`CHANGELOG.md`

## 決定事項・注意点／落とし穴

| 決定                                                                                                               | 理由                                                                                                                                                                                                                                            |
| ------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ツール固有のイベントは、`hook.native` に型付きのイベントを渡す形にし、関数の引数の型から誤りが分かるようにする     | 今の `native` は `NativeEvent` の `raw` を読み、`NativeOutput` の `dict` を返すので、旧来の自作と変わらない                                                                                                                                     |
| ツール固有の応答も、共通のイベントの関数から返せるようにする。対象外のツールではビルド時エラー                     | `inject_env_vars` などは、受けるイベントは共通で、返すものだけが固有                                                                                                                                                                            |
| `NativeEvent` と `NativeOutput` はキットには残し、`agent-tooling` では使わない                                     | キットの知らない新しいイベントを、外の利用者が急いで扱う逃げ道は要る                                                                                                                                                                            |
| 共通のイベントの関数にも `agents=(...)` を付けられるようにする。対象外のツールでは、登録も応答の検査も警告もしない | 今絞れるのは `native` だけ。`Stop` で終了処理を書くと Kilo の idle でも動き、Copilot 用の `after_tool` が Kilo の全ツールの後に Python を起動する。ユーザーへの表示を出せない Antigravity・Kilo と、出せるツールを 1 つの本体に書くためにも要る |
| 1 つの関数が、応答の組（例: `AddContext` と、ユーザーへの表示）を返せるようにし、組の中身も注釈から検査する        | 関数を分けると、問い合わせや要約が 2 回走る                                                                                                                                                                                                     |
| 質問と許可待ちは、必ず答えの前に動くイベントにする                                                                 | `before_tool` で何も返さない関数は、Copilot・Kilo では実行の後に回され、通知が回答の後になる                                                                                                                                                    |
| ツール固有の型は、変換（`adapter.py`）と別のモジュールに置く                                                       | 1 つの本体が複数ツールの型を import しても、使わない変換が成果物に入らず、`SessionEnd` の 1.5 秒を圧迫しない                                                                                                                                    |
| `last_message` は、参照したときに読む形に変える                                                                    | 今は値が決まった項目なので、transcript を使わないフックでも読むことになる                                                                                                                                                                       |
| 上の表の置き場所は既定案。骨格を書いて合わなければ変え、理由をこのファイルに残す                                   | 意味が揃うかは、契約の表と実物の読み取りを突き合わせて決まる                                                                                                                                                                                    |

- 落とし穴: `systemMessage` は、Claude Code ではユーザー向け、Antigravity ではモデル向け。共通の応答にするとき、Antigravity では出さずにエラーにする（`agent_mailbox` の Antigravity 版はモデルだけに渡している）。
- 落とし穴: 引数の書き換えは `permissionDecision: "allow"` と組になっていて、確認を省く効果がある。応答の名前と説明でそれが分かるようにする。
- 落とし穴: Codex は、許されていないキーが 1 つあると出力全体を捨てる。足す応答ごとに `output_keys` を確かめる。
- 落とし穴: transcript は数 MB になる。`last_message` は末尾だけを読む。`long_run_statement_collector` は前回の行から先を読むので、パスを使う。
- 落とし穴: 今は、引数にパスが無いなど読めない項目が 1 つあると、共通の関数が 1 つも呼ばれない。全呼び出しを数える `long_run_collector` と通知の消去が取りこぼすので、その項目を使わない関数は呼ばれるようにする。
- `writing-agent-hooks` スキルの変更はコミットした（`agent-compat` の `1b61317`）。応答の表は `test_readme.py` が `references/api.md` とも照合する。

## ルール更新ポイント

- `agent-compat/hooks/agent-hook-kit/AGENTS.md`「共通の型に足してよいもの」: ツール固有の型の置き場所と、共通へ上げる基準

## 計画との差分

- 質問と許可待ちは共通のイベント（`Question`・`PermissionRequest`）にした。Claude Code・Codex・Antigravity の質問はツールの呼び出しでもあるので、`before_tool` の関数にも届く
- 止まった理由・モデル呼び出し・cwd の変更・コマンドの展開・中断・Kilo のバスのイベントは、ツール固有の型にした（`hook.on(<型>)`。複数の型を 1 つの関数で受けられる）。通知のダイアログは、Copilot の分が質問と許可待ちに分かれたので、Claude Code 固有にした
- 骨格はキットの `tests/typing/real_hooks.py` に置き、型検査のテストに入れた。`notify` の「消す」処理を書いて、`on` を重ねられない不具合が見つかった
- 1 ファイル化が、キットの `__init__.py` の再 export を定義元までたどるようにした。固有の型を 1 つ import しただけで、使わないツールの変換が成果物に入っていた
- Kilo の親は、まだ直接の親の ID。ルートまでたどるのと、`last_message`・PID・人に聞けない実行かどうかは Step 9
- 使い方スキルへの新しい型の反映は Step 12（公開中の 0.1.0 には無いため）

## 作業単位

各項目に、変換・ビルドの検査・テスト補助・README と `api.md` の表・当てはまる骨格を含める（表だけ後にすると、間のコミットでテストが落ちる）。

- [x] 対応表を書き、足す型を確定する（骨格は下書きのまま、テストには入れない）
- [x] `agents` の絞り込みと、応答の組
- [x] 共通のイベント・応答・項目。`nested_agents_md` の `event.raw` を共通の項目に置き換える
- [x] ツール固有のイベントと応答
- [x] ツールの引数と結果を型付きで読む関数。16 本の骨格すべてが型検査に通ることを確かめる

## 進め方

- **実行主体**: メインのエージェント。対応表の下書きは 1 本ずつ実物を読む作業なので、サブエージェントに任せてよい。型の採否はメインが決める。
