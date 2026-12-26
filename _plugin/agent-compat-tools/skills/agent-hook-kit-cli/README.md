# agent-hook-kit-cli スキルについて

[`agent-compat/hooks/agent-hook-kit/`](../../../../hooks/agent-hook-kit/README.md) を使って、エージェントが別のリポジトリでもフックを書けるようにするためのスキル。このファイルは人間のメンテナ向けで、エージェントが実行時に読むのは [SKILL.md](SKILL.md)。

## なぜこのスキルがあるか

- 書き方と対応表は README にあり、フラグは `--help` で分かる。「そもそもキットを使うか」「`on_error` をどちらにするか」「空の出力をどう読むか」「どこまで試せば動いたと言えるか」はどちらにも書きにくいので、スキルが持つ。
- フックの失敗は表に出ない。止めたつもりで止まっていない状態に気づくための確認を、手順に入れてある。

## 情報源と保守

- 仕様の正本は `agent-compat/hooks/agent-hook-kit/README.md`。対応表と設定のキーを SKILL.md に複製しない。
- 各ツールのフックの仕様の正本は知識スキル（`writing-hooks`・`codex-hooks`・`copilot-hooks`）と公式文書。
- スキルは CLI と別に配られるので、README へは GitHub の URL でリンクする。README の見出し「入れ方」を変えたら、SKILL.md のリンクも直す。
- 対応するツールや応答、CLI の表示を変えたら、「使うかどうか」「迷うところ」「結果の読み方」を見直し、`meta.version` を上げる。
- インストールは扱わない（[tool-companion-skills](../../../../../maintenance/docs/tool-companion-skills.md)）。
