# writing-agent-hooks スキルについて

[`agent-hook-kit`](../../../../hooks/agent-hook-kit/README.md) を Python ライブラリとして import し、別のリポジトリで自分のフックを作るためのスキル。このファイルは人間のメンテナ向けで、エージェントが読むのは [SKILL.md](SKILL.md) と `references/`。

## 方針

- **主役はライブラリで、CLI ではない。** CLI（`init`・`build`・`run`・`snippet`・`check-registrations`）は、書いたフックを届けるための補助として扱う。スキル名に `-cli` を付けないのもこのため。
- **このスキルだけで最初の 1 本を作り切れるようにする。** 読む側の手元にこのリポジトリは無い。README への案内だけで済ませず、動くコードを載せる。
- **ライブラリの入れ方も扱う。** 使い方スキルはインストールを扱わないのが原則（[tool-companion-skills](../../../../../maintenance/docs/tool-companion-skills.md)）だが、ここで入れるのは端末のツールではなく、対象プロジェクトの開発用の依存で、フックを書く作業の一部になる。`uv tool install` では import できず、案内として誤りになる。

## 保守

- 仕様の正本はキットの README。`references/api.md` の対応表は `hooks/agent-hook-kit/tests/test_readme.py` がコードと比べる。
- タグを打ったら、SKILL.md と `references/api.md` の版を新しいタグに合わせる。
- SKILL.md と `references/recipes.md` のフックの例は、`hooks/agent-hook-kit/tests/test_recipes.py` が取り出して、型検査・ビルドまで通す。`docs_for_files` は動きも確かめる。
- コード例は、公開したタグから入れたまっさらなリポジトリで、型検査・テスト・ビルドまで通してから載せる。
- 中身を変えたら `meta.version` を上げる。
