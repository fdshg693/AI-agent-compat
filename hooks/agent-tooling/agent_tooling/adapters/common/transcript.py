"""トランスクリプトの末尾を読み込む。"""

import os


def read_tail_lines(path: str, max_bytes: int) -> list[str]:
    """末尾 `max_bytes` に完全に入る行を返す。読めなければ空リスト。"""
    if not path:
        return []
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            start = max(0, size - max_bytes)
            handle.seek(start)
            data = handle.read()
    except OSError:
        return []
    lines = data.decode("utf-8", errors="replace").splitlines()
    if start > 0 and lines:
        lines = lines[1:]  # 途中から読んだ最初の行は欠けている
    return lines
