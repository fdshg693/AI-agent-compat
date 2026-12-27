---
type: Plan Step
---

# Step 8: 既存のフックを新しい部品へ移し、入れ直す

## やること

`agent-tooling` のフックが自作している記録とフォルダの判定を、キットの部品に置き換える。登録を見直し、入れ済みのフックを 1 回で更新する。

## 読むべきファイル・実行推奨Grep

**移す対象と、保つ振る舞いを知るため（優先度: 高）**

- 読む: `TOOLING/agent_tooling/hooks/scenarios/{scoped_rules,nested_agents_md,notify}/`、`hooks/common/{cache,scoped}.py`、`core/scoped.py`
- 読む: `TOOLING/tests/{test_scoped_rules,test_discovery,test_notify_adapters,test_builder,test_hook_rules}.py`
- Grep: `load_cache|save_cache|cache_path_for|normalize_touched_paths` を `agent-compat/` に

**入れ直しの手順を知るため（優先度: 高）**

- 読む: `maintenance/docs/hook-distribution.md`。この端末には `.claude/skill-tools.hooks.yaml` が無く、`just` の 2 つのレシピは何もしない。前回は `skill-tools hooks update --source local` で行った

## 触るファイル

### 変更

- `TOOLING/agent_tooling/hooks/scenarios/scoped_rules/`（`body.py`・`discovery.py`・`hook.yaml`）、`nested_agents_md/`（同じ）、`notify/`（`body.py`・`marks.py`。下の決定を参照）
- `TOOLING/agent_tooling/hooks/scenarios/*/hook.yaml`、`core/scoped.py`、生成物
- `TOOLING/tests/`、`TOOLING/agent_tooling/hooks/AGENTS.md`

### 削除

- `TOOLING/agent_tooling/hooks/common/cache.py`、`scenarios/{scoped_rules,nested_agents_md}/cache.py`

## 決定事項・注意点／落とし穴

| 決定                                                                                                                     | 理由                                                                                                         |
| ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------ |
| `scoped_rules` と `nested_agents_md` は `Once(scope="agent")` に移す                                                     | 今の記録は 1 つの JSON で、並列の呼び出しで消えうる。Codex では、親に渡した規則がサブエージェントに渡らない  |
| 2 本に、圧縮の後で記録を消す関数を足す                                                                                   | 圧縮で消えた規則が、今は二度と渡らない。フィードバック `041903` が挙げた注意点に、既存のフックも当たっている |
| `scoped_rules` のフォルダの除外は `event.files` に任せる。`nested_agents_md` は `event.paths` のまま                     | 後者は、検索したフォルダの `AGENTS.md` も渡すのが正しい                                                      |
| `notify` の印は移さない                                                                                                  | 印は付け外しを繰り返す合図で、「1 回だけ」ではない。前のプランで、印の場所と名前を変えないと決めている       |
| `hook.yaml` の `registrations` は、`catalog.json` の登録が変わらないものだけ、導いた登録と `registration_*` に書き換える | 登録の意味を変えずに、2 か所を直す手間だけを無くす。変わるものは理由があって手で書いてあるので残す           |

- 落とし穴: `scoped_rules` は、規則の中身が変わったらもう一度渡す。`Once` のキーに中身のハッシュを入れて保つ。
- 落とし穴: `nested_agents_md` は、調べたフォルダを記録している（ファイルが無くても記録する）。渡したファイルだけを記録する形に変えると、毎回フォルダを調べ直す。時間を測って決める。
- 落とし穴: `/clear` で `session_id` が変わらないツールでは、`/clear` でも記録を消す（Step 1 の結果に合わせる）。
- 落とし穴: 今の `scoped_rules` は、記録した後に文字数の上限で規則を切るので、切られた規則は二度と渡らない。上限に収まるものを決めてから、それだけを `claim` する。
- 落とし穴: `Compacted` の無いツールでは「呼ばれない関数」の警告が出る。関数に `agents=(...)` を付けて絞り、警告 0 件を保つ。
- 落とし穴: 圧縮のイベントを足すと、登録が増える。登録のコマンドの変更（Step 2）と合わせて 1 回で入れ直す。Codex では信頼が外れる。
- 入れ直した後に、アンブレラの登録を今のビルドと照合する。`check-registrations` は `agent-compat` の中の設定しか読まないので、`agent_hook_kit.registration.check_registrations(<アンブレラのルート>, <ルートから見た generated/>, build(<agent-tooling のプロジェクト>))` を呼び、`problems` が空になることを見る（入れ直す前は 26 件）。
- 落とし穴: アンブレラの Codex 用の `nested_agents_md`・`scoped_rules`・`agent_sessions` は、ユーザーが意図して外している。戻さない。

## ルール更新ポイント

- `TOOLING/agent_tooling/hooks/AGENTS.md`: 「1 回だけ」は `Once`、ファイルだけを見るなら `event.files`、`hook.yaml` の新しいキー

## 実行中に判明した変更

- 上限で切る処理を 2 本で共用する `core/new_texts.py` にまとめ、`core/{scoped,nested_context}.py` と `common/scoped.py` を消した。切られた分は次の呼び出しで渡る。1 つで上限を超えるものは、「省いた」という断り書きを 1 回だけ出し、後ろのものを止めない。
- `nested_agents_md` は、調べたフォルダでなく渡したファイルを記録する。毎回調べ直しても 100 フォルダで約 7 ms、普段は 0.1 ms。後からできた `AGENTS.md` も渡るようになった。
- Codex の `/clear` で `session_id` が変わるかは未確認なので、Codex だけ `SessionStart`（`clear`）でも記録を消す。
- 新旧の成果物に同じ入力を流した違いは、`scoped_rules` の上限で切られた規則が次に渡る点だけ。
- `registration_*` に書き換えたのは 12 フックの 16 件（`catalog.json` は同じ）。残りは、導くと対象のツール・並びが変わるので手書きのまま。

- 入れ直した後の照合は、アンブレラ・`tools`・`skills`・`site` のすべてで問題 0 件。
- Claude Code の実機（`claude -p`、haiku）で、2 本とも 1 回だけ渡ること、`/compact` の後にもう一度渡ること、フックのファイルが無くても警告だけで Read が通ることを確かめた。

## 中断メモ

- **済んだこと**: 2 本の移行（`3ceacbc`・`0129c96`）、`hook.yaml` の見直し（`2890ae7`）、アンブレラ・`tools`・`skills`・`site` のフックの更新、Claude Code の実機確認
- **残り**: 下の `[ ]` の項目。`agent-compat` のフックの更新、グローバルの更新、Codex の実機確認、アンブレラのポインタの更新
- **次にやること**: `agent-compat` は、12-27 16:33 ごろに `.claude/hooks/` と `.claude/settings.json` が消えていて（manifest には残る）、`hooks update` が止まる。外したのか消えたのかを聞き、外したなら `hooks remove --force`、消えたなら `hooks update --force`
- **再開条件**: ユーザーの返事（`agent-compat` のフックの扱い、グローバルの更新の了承、Codex の `/hooks` での信頼）。ポインタは、アンブレラでステージ中の別の作業（`text-urls-hook`）がコミットされてから

## 作業単位

- [x] `scoped_rules` を移す
- [x] `nested_agents_md` を移し、`cache.py` を消す
- [x] `hook.yaml` の見直し
- [x] アンブレラ・`tools`・`skills`・`site` のフックを更新する
- [ ] `agent-compat` のフックの扱いを決める。グローバルは、ユーザーの了承を得てから更新する
- [x] Claude Code の実機での確認: 規則が 1 回だけ渡ること、圧縮の後にもう一度渡ること、フックのファイルを消してもツールが止まらないこと
- [ ] Codex の実機で同じ 3 点を確認する
- [ ] 前のプランから残った Codex の確認: アンブレラで `protect_generated` を信頼してもらい、`repo-hooks.yaml` などの編集が拒否されること。対話の画面で `notify` の完了通知が出ることと、`agent_mailbox` の受信箱が表示されること

## 進め方

- **実行主体**: メインのエージェント。移す前の成果物を控え、同じ入力を新旧に流して違いを比べる（前のプランの Step 10 と同じ方法）。
- 前のプランでは、Codex 0.179.0 の `codex exec` で `notify` の `Stop`（`async`）の実行記録が残らなかった。原因は調べていない。`UserPromptSubmit`・`SessionEnd` の記録は残った。
- Codex の `/hooks` での信頼はユーザーに頼む。待つ間も Step 9 の文書は進められる。
