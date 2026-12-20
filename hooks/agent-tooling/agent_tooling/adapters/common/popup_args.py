"""`--popup` で起動された子プロセスの引数の解釈（claude・kilo の `stop_alert`）。"""

from collections.abc import Callable
from pathlib import Path


def parse_popup_args(
    argv: list[str], default_text: str, default_seconds: float, default_project: Callable[[], str]
) -> tuple[str, float, str, str, Path | None]:
    """`[text, seconds, project, session_id, state_dir]` を読む。`default_project` は project が無いときだけ呼ぶ。"""
    text = argv[0] if len(argv) > 0 else default_text
    seconds = float(argv[1]) if len(argv) > 1 else default_seconds
    project = argv[2] if len(argv) > 2 else default_project()
    session_id = argv[3] if len(argv) > 3 else ""
    state_dir = Path(argv[4]) if len(argv) > 4 and argv[4] else None
    return text, seconds, project, session_id, state_dir
