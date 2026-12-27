---
type: Plan Step
---

# Step 6: Cursor・Cline・Antigravity の記録を CLI で確かめる

番号は追加した順。実行順は概要の `steps` のとおりで、Step 3 の前に行う。

## やること

3 つの CLI を実際に入れて使い捨てのセッションを動かし、スキル・サブエージェント・フックがローカルのログにどう残るかを確かめる。結果を各 `*-logs` スキルと「調査結果」に書き、Step 3 の実装の範囲を決める。

## 調査観点

**分かっていること**（2026-12-28、この端末）

| ツール      | CLI                                 | いまのログ                                                                                                                                      |
| ----------- | ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| Cursor      | 未導入                              | IDE の transcript はあるが、`Task`・`Subagent` の呼び出しも `SKILL.md` の読み取りも無い。CLI の `~/.cursor/chats/` は無い                       |
| Cline       | 未導入（`~/.cline/data/` だけある） | セッションが 0 件。`logs/hooks.jsonl` も無い                                                                                                    |
| Antigravity | `agy` 1.6.4 を導入済み              | transcript はあるが、ツールの呼び出しは `read_file` だけ。知識スキルの表には `INVOKE_SUBAGENT`・`BROWSER_SUBAGENT` の種別がある（実例は未確認） |

**ツールごとに確かめること**

- **スキル**: モデルが選んだとき・人が明示して使ったときの記録。専用の記録が無ければ、`SKILL.md` の読み取りから推定できるか。候補の一覧が残るか
- **サブエージェント**: 種類・成否・時間・トークンの記録。呼び出しと子が ID で結び付くか。再開したとき・子が孫を起動したときの記録
- **フック**: Step 1 の Claude Code と同じ 6 通り（出力なし・文脈を返す・JSON で拒否・終了コード 2・そのほかの非 0・時間切れ）を 1 回ずつ起こす。何も出さずに成功した実行が残るか、どのスクリプトか分かるか。その CLI のフックに無い終わり方は「無い」と書く
- **ツールの成否**: 失敗と拒否を見分けられるか（Step 4 で使う）
- **写し**: fork・再開の機能があれば、元の履歴が写されるか。写しでも呼び出し ID が変わらないか
- **今の読み取り**: CLI が書いたログを、今のアダプタが警告なしに読めるか（`sources`・`sessions`・`show`）

**手がかり**: Cline の `logs/hooks.jsonl`（`sessionId` 付き）と `sessions.db` の `parent_session_id`、Cursor の `subagentInfo.toolCallId`、Antigravity の種別の表。導入とヘッドレス実行の方法は `cursor-cli-use`・`cline-cli-use`・`agy-cli-docs` スキル。

## 調査結果

2026-12-28 に Antigravity と Cline を確かめた。Cursor は CLI のログイン待ち。記録の形は知識スキルが正本: [Antigravity](../../../skills/plugins/ai-tools-knowledge/skills/antigravity-logs/SKILL.md#スキルサブエージェントフックの記録)・[Cline](../../../skills/plugins/ai-tools-knowledge/skills/cline-logs/SKILL.md#スキルサブエージェントフックの記録)。

| ツール      | 版と入れ方                                                         | 確かめ方                                                                                                              |
| ----------- | ------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| Antigravity | `agy` 1.6.4（導入済み）                                            | 使い捨てのプロジェクトで実際のモデルを動かした                                                                        |
| Cline       | 3.0.77、`pnpm add -g cline`（`~/Library/pnpm/bin` は PATH に無い） | ClinePass の再認証が要ったので、`--data-dir` で隔離し、手元の模擬サーバーを相手に動かした。モデルの選び方は見ていない |
| Cursor      | 2026.12.23、公式の `https://cursor.com/install`                    | 未ログインのため未確認                                                                                                |

後のステップの決定に影響したこと:

- **どちらにも、フックの実行の記録は無い。** Antigravity は `deny` と `Stop` の `continue`、文脈の注入だけ、Cline は文脈の注入だけが会話に残る。スクリプト名と時間はどちらにも無い。
- **Cline の `logs/hooks.jsonl` はフックの記録ではなく**、フックが無くても書かれるイベントの監査ログだった。
- Antigravity のスキルは `SKILL.md` の読み取りから推定する。人が `/名前` で使ったときと、Cline の `skills` ツールは記録そのもの。
- Antigravity の `invoke_subagent` の結果は起動の成否だけで、子は非同期に動く。Cline の結果には子の ID が無い。
- 今のアダプタは、Cline のサブエージェントを索引の行とファイルの 2 件に重複して数える。
- 写しの心配はどちらにも無い（Antigravity の fork の transcript には写しが無く、Cline に fork は無い）。

## 作業単位

- [x] Antigravity（導入済みなので先に行う）の調査と、`antigravity-logs` スキルの更新（`skills/` でコミット）
- [ ] Cursor CLI の導入・調査と、`cursor-logs` スキルの更新（`skills/` でコミット）
- [x] Cline CLI の導入・調査と、`cline-logs` スキルの更新（`skills/` でコミット）
- [ ] 調査結果をこのファイルに書き、Step 3・4 に反映する

## 中断メモ

- **済んだこと**: Antigravity と Cline の調査・知識スキルの更新・Step 3 と 4 への反映（`skills/` の `ba7a47a`）。Cursor CLI の導入
- **残り**: Cursor の調査と `cursor-logs` の更新、Step 3・4 への反映
- **次にやること**: 使い捨てのプロジェクトに `.cursor/hooks.json`（`version: 1`）・`.cursor/skills/`・`.cursor/agents/` を置き、`agent -p --trust --model composer-2.5` で「調査観点」を確かめる。`~/.cursor/chats/` と `projects/*/agent-transcripts/` を前後で比べる
- **再開条件**: ユーザーが `agent login` を済ませる

## 進め方

- **実行主体**: メインのエージェント。ログインと、課金やプランの選択は、ユーザーが行う。必要になったら、ツール名と実行するコマンドを示して頼む。待つ間は、ほかのツールの調査か Step 2 を進める。
- 導入方法は、入れる直前に公式の手順で確かめる。npm のパッケージなら `pnpm` で入れる。入れた版と方法を調査結果に書く。
- フックとスキルは、使い捨てのプロジェクトの設定にだけ置く。ユーザーの設定は変えない。プロジェクト単位で置けないものは、先にユーザーに確認する。
- セッションは安いモデルと短い指示で動かす。互いに関係しない確認は並列で流し、1 回のコマンドを 1 分ほどに収める。
- 認証情報のファイル（Cline の `secrets.json` など）は開かない。集計はキー名と件数だけを出す。
- 終わったら、自分が作った使い捨てのセッションのログだけを消す。元からあるログは消さない。
