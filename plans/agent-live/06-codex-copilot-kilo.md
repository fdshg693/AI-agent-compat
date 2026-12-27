---
type: Plan Step
---

# Step 6: Codex・Copilot・Kilo の一覧

> [05-core-and-claude.md](05-core-and-claude.md) の続き。

## やること

Step 1 で決めた判定方法で 3 ツールを足し、サブエージェントの表示（`--subagents`）を Claude Code も含めてそろえる。

判定方法は [Step 1 の調査結果](01-research-discovery.md#調査結果)の表に従う。

## 読むべきファイル・実行推奨Grep

**形式を確かめるため（優先度: 高）**

- 本プランの `progress/01-discovery.md`
- 知識スキル `codex-logs`・`copilot-logs`・`kilo-logs`（`skills/plugins/ai-tools-knowledge/skills/`）

**読み方をまねるため（優先度: 中）**

- `agent-compat/logs/agent-logs/agent_logs/readers.py` — 読み取り専用で SQLite を開く方法
- `agent-compat/logs/agent-logs/agent_logs/adapters/{codex,copilot,kilo}.py` — 親子関係とタイトルの取り方

## 触るファイル

### 新規

- `agent_live/providers/{codex,copilot,kilo}.py` と、それぞれのテスト・フィクスチャ

### 変更

- `agent_live/providers/{__init__,claude}.py`、`agent_live/query.py`、`README.md`

## 決定事項・注意点／落とし穴

| 決定                                                                               | 理由                                                                                        |
| ---------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| PID を複数のセッションで共有しているかを、情報源が必ず申告する                     | Step 8 が、プロセスを止めてよいかをこの値で決める。分からないときは「共有している」とみなす |
| サーバーへの問い合わせは短い時間で打ち切り、失敗したらファイルから分かる範囲を出す | `--watch` が 1 つのサーバーの不調で止まらないようにする                                     |
| 一覧のために、サーバーやデーモンを起動しない                                       | 見るだけの操作で、常駐プロセスを増やさない                                                  |

- 落とし穴: Codex のロックは、ファイルの有無ではなく保持を見る。調べるためにロックを取ると、Codex の書き込みを邪魔する。macOS では `F_GETLK` で問い合わせる。構造体の並びは OS ごとに違い、Linux では `F_GETLK` で `flock` を調べられないので、別の方法にする。
- 落とし穴: `lsof` は遅い（0.24 秒）。ロックの顔ぶれが変わったときだけ呼ぶ。
- 落とし穴: Copilot の `inuse.*.lock` は、強制終了の後ずっと残る。PID の生存に加え、プロセスの開始がロックの更新より後なら閉じたとみなす。
- 落とし穴: Copilot は CLI でも、1 つのプロセスが複数のセッションを持つことがある（`/fork`）。同じ PID の `inuse.<pid>.lock` を数えて、共有を申告する。
- 落とし穴: Codex・Copilot とも、まだ何も送っていない画面の分のロックがある（Codex は rollout が無く、Copilot は `events.jsonl` が無い）。セッションとして数えない。Copilot には 1 秒ほどで消えるロックもある。
- 落とし穴: Kilo の待機中のセッションは、`--all` でも出さない。閉じたものと見分けられない。出せないことの示し方は Step 4 に従う。
- 落とし穴: Kilo は、強制終了で未完了のメッセージが残る。今動いているどの Kilo のプロセスよりも古いメッセージなら、動作中とみなさない。
- 落とし穴: 実行中のサブエージェントは、Claude Code では `subagents/agent-*.json` に `finished` が無いもの。親が動作中のときだけ数える。更新時刻では判断しない。
- 落とし穴: Codex は、プロセスが生きていても、過去のスレッドを全部「開いている」とは言えない。`threads` 表の 300 件超を出さない。
- 落とし穴: 実行中の SQLite を通常モードで開くと `-wal`・`-shm` が増えることがある。読み取り専用で開く。
- 落とし穴: SQLite の表をコミットしない。`agent-logs` と同じく `.sql` から作る。

## ルール更新ポイント

- `sessions/agent-live/AGENTS.md`: PID の共有を申告する約束

## 作業単位

- [ ] Codex を足す
- [ ] Copilot を足す
- [ ] Kilo を足す
- [ ] サブエージェントの表示を 4 ツールでそろえる
- [ ] 実機で、開く・動かす・閉じるの変化が一覧に出ることを確かめる

## 進め方

- **実行主体**: メインのエージェント。3 つの情報源は独立しているので、サブエージェントに分けてもよい。
