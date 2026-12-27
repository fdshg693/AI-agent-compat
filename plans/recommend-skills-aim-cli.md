---
type: Plan
status: implementing-in-progress
steps: # 上から実行順
  use-cli: done # 実装・テスト・説明・生成物を 1 コミットで
  wrap-up: todo
---

# recommend_skills フックを aim コマンドで動かす 実装プラン

## やること

`recommend_skills` は、`tools/llm/aim` を Python のライブラリ（`aim_cli`）として import している。`aim` は Node 製に入れ替わり import できなくなるので、`summarize_read` などと同じく、`aim` コマンドを起動する形に変える。スキルの集め方と分け方は変えない。

全体の順序はアンブレラの親プラン `plans/aim-replace-rollout.md` にある。

**待つ条件**: tools の `plans/aim-replace.md` の `prepare`（`--no-expand` の追加）が終わっていること。

## 読むべきファイル・実行推奨Grep

**今の動きを保つため（優先度: 高）**

- 読む: `hooks/agent-tooling/agent_tooling/hooks/scenarios/recommend_skills/body.py`・`hook.yaml`
- 読む: `hooks/agent-tooling/agent_tooling/hooks/common/aim_client.py` と、それを使う `scenarios/summarize_read/`

**ビルドとテストの決まりを確かめるため（優先度: 高）**

- 読む: `hooks/agent-tooling/agent_tooling/hooks/AGENTS.md`
- Grep: `aim_cli|run_aim|recommend_skills`（`hooks/`。`generated/` を除く）

## 触るファイル

### 変更（`hooks/agent-tooling/`）

- `agent_tooling/hooks/scenarios/recommend_skills/body.py` — `aim_cli` をやめ、`run_aim` をまとまりごとに並列で呼ぶ
- `agent_tooling/hooks/scenarios/recommend_skills/hook.yaml` — `requires_tools: [aim]` を足し、`project_imports` を `[yaml]` にする。説明とコメントも直す
- `agent_tooling/hooks/common/aim_client.py` — `@path` を展開しない指定を、引数で渡せるようにする
- `tests/claude_hooks/test_recommend_skills.py` — `aim` の起動を差し替えて、成功・該当なし（`NONE`）・一部の失敗・時間切れ・コマンドが無いときを確かめる
- `tests/claude_hooks/test_claude_only_hooks.py` — `run_aim` に足した引数
- `agent_tooling/hooks/AGENTS.md` — `project_imports: [aim_cli]` の例
- `agent_tooling/hooks/generated/` — 生成し直す（手で直さない）

## 決定事項・注意点／落とし穴

| 決定                                                                        | 理由                                                                                                                                       |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| まとまりごとに `aim` を 1 回起動し、標準入力で渡す。`--parallel` は使わない | `--parallel` はプロンプトを引数で渡すので、スキルの説明が多いと、Windows の引数の長さの上限に当たる                                        |
| 該当するスキルが無いときは、`NONE` と答えさせる                             | 今は「何も出力しない」と指示しており、それが一番多い結果。新しい aim は空の応答を終了コード 1 にするので、本当の失敗と区別できなくなる     |
| `--no-expand` を付ける                                                      | ライブラリは文字列をそのまま送っていた。CLI は `@src/foo.py` を中身に置き換え、無いパスならエラーにする                                    |
| `summarize_*`・`translate_prompt` は今のまま（`--no-expand` を付けない）    | 今も CLI を使っており、動きは変わらない。要否は別の話として報告事項に置く                                                                  |
| `runner: uv-project` と `distributable: false` は変えない                   | `yaml` の import と、このリポジトリの構造に頼る点は残る                                                                                    |
| 一覧に無い略記を `AIM_SKILL_RECOMMEND_MODEL` に書いたら、何も提示しない     | 略記の一覧を CLI から取ると、プロンプトのたびに起動が 1 回増える。理由はフックのログに残す。未設定なら、これまでどおりその PC の既定を使う |

- 提示の文に出しているモデル名は、未設定のときは分からない。`aim` とだけ書く。
- 時間切れは、`asyncio.wait_for` から `subprocess` の `timeout` に変わる。同時に動かす数（既定 4）より多いまとまりは順番待ちになり、既定値のままでも最悪 135 秒（10 まとまり・4 並列・45 秒）になる。フック全体を 75 秒で打ち切り、登録の `timeout`（90 秒）に収める。
- フックは失敗しても、プロンプトを止めない。`aim` が無い・キーが無い・一部だけ失敗、のどれでも、ログに書いて終わる。
- `tools/llm/aim` の入れ替えが終わるまで、旧 `aim` は `--no-expand` を知らずエラーになる。この Mac にはフックも `aim` も入っていないので、影響は無い。
- `registry/device-setup.yaml` の `hook-aim-key` に `recommend_skills` を足すのは、親プランの `swap` で行う。配布しないフックは検査の対象外なので、先にコミットしても止まらない。

## 計画との差分

- フック全体の上限（75 秒）を足した。残りが 1 回の待ち時間より短ければ残りの秒数で打ち切り、残りが無いまとまりは呼ばずにログへ書く。応答しない `aim` を置いて実測し、75.1 秒で終わった。

## ルール更新ポイント

- `hooks/agent-tooling/agent_tooling/hooks/AGENTS.md`: `project_imports` の例を `[yaml]` にする。ほかは変えない。

## 進め方

- **実行主体**: メインエージェント。

## 報告事項

- [ ] `summarize_read`・`summarize_webfetch`・`translate_prompt` も、渡した本文の中の `@path` を展開しうる（プラン作成時）
- [ ] フックは `uv run` で動くので、PATH より先に `.venv/bin/aim` を見つける。旧 `aim` がそこに残っている間は、新しい `aim` を入れても旧版が呼ばれ、何も提示されない（use-cli）
- [ ] Windows では、pnpm で入れた `aim` は `aim.cmd` になり、`run_aim` の `subprocess.run(["aim"])` では起動できない見込み。`run_aim` を使う 4 本すべてに当たる。未確認で、直していない（use-cli）
- [ ] 新しい `aim` はプロンプトと応答をログに残すので、このフックを入れると、送信したプロンプト（先頭 4,000 字）が、まとまりの数だけ `aim` のログに溜まる（use-cli）

## 完了記録
