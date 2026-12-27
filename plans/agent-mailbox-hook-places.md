---
type: Plan
status: implementing-done
steps: # 上から実行順
  send-place: done # 作業フォルダと git のルートを送り、新しい宛先を表示する
  hiding-texts: done # 後回しの期限の表示と、案内文
  wrap-up: done
---

# agent_mailbox フックのフォルダ・後回しへの対応 実装プラン

## やること

受信フック `agent_mailbox` が、今いるフォルダをサーバーに送り、フォルダ宛の依頼を正しく絞れるようにする。後回し（`snooze`）の期限が来た依頼の表示と、「関係ない」「後で」の案内も足す。

全体の目的は tools のプラン [agent-mailbox-usability](../../tools/plans/agent-mailbox-usability/00-overview.md)、リポジトリ間の順序はアンブレラの親プラン [agent-mailbox-usability-rollout](../../plans/agent-mailbox-usability-rollout.md) にある。着手の条件: infra のプラン `agent-mailbox-places-and-hiding` の `05-deploy` が終わっていること。

## 読むべきファイル・実行推奨Grep

- 優先: `hooks/agent-tooling/agent_tooling/hooks/scenarios/agent_mailbox/` の `place.py`・`check.py`・`text.py`
- 優先: `hooks/agent-tooling/agent_tooling/hooks/AGENTS.md` の `agent_mailbox` の節と、生成物の作り方
- 優先: `../tools/agent-mailbox/README.md` の「フックとそろえている規則」
- `hooks/agent-tooling/tests/test_agent_mailbox.py` — CLI のテストと対になっている入力と期待値

## 触るファイル

### 変更

- `hooks/agent-tooling/agent_tooling/hooks/scenarios/agent_mailbox/place.py`・`check.py`・`text.py`
- `hooks/agent-tooling/tests/test_agent_mailbox.py`
- `hooks/agent-tooling/agent_tooling/hooks/AGENTS.md`
- `hooks/agent-tooling/agent_tooling/hooks/generated/` — 生成し直す（手で直さない）

## 決定事項・注意点／落とし穴

- `cwd` と `root` は実パスにして送る。フォルダは、イベントが渡すもの（Antigravity は `folders[0]`）を使い、フックのプロセスの現在地に頼らない。git の外では `root` を `null` にする。
- git の呼び出しが 1 回増える。今の `rev-parse --git-dir` に `--show-toplevel` を足すと、bare リポジトリや `.git` の中では失敗する。別の呼び出しにするか、失敗を「ルート不明」として扱い、今の判定を壊さない。
- 宛先の表示にフォルダ名とパスを足す。囲みの外に出すので、1 行にして長さを切る（今の規則のまま）。
- 後回しの期限が来た着手中の依頼は、見出しを「後回しにした依頼（期限が来ました）」にする。無人の着手（`claude-dispatch`）は、今の着手者の表示にそのまま出る。
- 案内文は、増やすのを 1 行までにする。関係なければ `dismiss`、後でなら `snooze` を、ユーザーに確かめてから使うと書く。文面は 4,000 文字までなので、依頼が押し出されないかを見る。
- `claude -p` では知らせない判定は変えない。tools の Step 3 で当たらないと分かったら、このプランに足す。
- CLI より先に入れてよい。サーバーは、知らない項目の無い応答も今までどおり返す。古いサーバーは、セッションの知らない項目を無視する。

## ルール更新ポイント

- `hooks/agent-tooling/agent_tooling/hooks/AGENTS.md` の `agent_mailbox` の節に、送る場所の情報と後回しの表示。

## 進め方

- **実行主体**: メインエージェント。生成物まで作り、この Mac の全体のフックを入れ直して実機で確かめる。ほかの端末の入れ直しは親プランで扱う。

## 報告事項

- [x] 案内文の `dismiss`・`snooze` は、CLI にまだ無い → アンブレラの親プランの `cli` に書いた

## 完了記録

- 2026-12-28 実装し（`89db798`）、この Mac のグローバルのフック（Claude Code・Codex・Kilo）を入れ直した。
- 本物のサーバーで、フォルダ宛・パス宛の依頼が合うフォルダにだけ出ること、`snooze` の間は隠れ、期限の後に見出しが変わることを確かめた（依頼は取り消した）。
- イベントがフォルダを渡さないときは、`cwd`・`root` を項目ごと送らないことにした。`null` で送ると、フォルダ宛の依頼が黙って届かなくなるため。
