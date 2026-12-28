# agent-compat-tools

[`agent-compat/`](../../) 配下の CLI とライブラリを、会話の中から判断付きで使うためのスキルを集めた Claude Code プラグイン。[`tools/_plugin/my-tools`](../../../tools/_plugin/my-tools/) と同じ形で、ツール本体は同梱しない。CLI のスキルは、その CLI が別途インストール済みであることを前提にする。

## 収録スキル

| スキル                                                     | 対象                                                                                                                | インストール                                                                        |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| [agent-logs-cli](skills/agent-logs-cli/SKILL.md)           | [`agent-logs`](../../logs/agent-logs/README.md)（ログの検索・集計と、スキル・サブエージェント・フックの利用の分析） | `uv tool install --editable agent-compat/logs/agent-logs`（アンブレラのルートから） |
| [agent-live-cli](skills/agent-live-cli/SKILL.md)           | [`agent-live`](../../sessions/agent-live/README.md)（いま開いているセッションの一覧・停止・送信）                   | `uv tool install --editable agent-compat/sessions/agent-live`（同上）               |
| [writing-agent-hooks](skills/writing-agent-hooks/SKILL.md) | [`agent-hook-kit`](../../hooks/agent-hook-kit/README.md)（フックを書くための Python ライブラリ）                    | 対象プロジェクトの開発用の依存に入れる（スキルの手順 1）                            |

一覧は生成カタログ [skills/CATALOG.md](skills/CATALOG.md) も見る。各スキルの設計意図は同階層の `README.md`、実行時の手順は `SKILL.md`。

## 役割分担

- スキルは使い方と判断だけを扱い、インストールは行わない（[tool-companion-skills](../../../maintenance/docs/tool-companion-skills.md)）。例外は `writing-agent-hooks` で、ライブラリを対象プロジェクトの依存に足すところから扱う。
- 各ツールのログ形式・実行中セッションの記録・フックの仕様の正本は知識スキル（`skills/plugins/ai-tools-knowledge/`・`skills/plugins/cc-knowledge/`）にあり、ここには重複させない。
- agent-compat に CLI が増えたら、別プラグインを作らずこのプラグインにスキルを足す。
