"""从 douyin_links.txt 批量下载视频到 videos_test/。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from project_paths import DOUYIN_LINKS_TXT, VIDEOS_DIR, setup_sys_path

setup_sys_path()

from douyin_core import download_from_share, extract_fst_url

TXT_FILE = DOUYIN_LINKS_TXT
OUTPUT_DIR = VIDEOS_DIR
SHARE_URL_RE = re.compile(r"https?://v\.douyin\.com/[A-Za-z0-9_-]+/?")


def load_lines(txt_path: Path) -> list[str]:
    lines: list[str] = []
    for raw in txt_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if SHARE_URL_RE.search(line) or extract_fst_url(line):
            lines.append(line)
    return lines


def main():
    txt_path = Path(sys.argv[1]) if len(sys.argv) > 1 else TXT_FILE
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else OUTPUT_DIR

    if not txt_path.exists():
        print(f"文件不存在: {txt_path}")
        sys.exit(1)

    lines = load_lines(txt_path)
    if not lines:
        print(f"{txt_path} 里没有有效链接")
        sys.exit(1)

    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"共 {len(lines)} 条，保存到 {out_dir.resolve()}\n")

    ok, fail = 0, 0
    for i, line in enumerate(lines, 1):
        print(f"[{i}/{len(lines)}] 下载中...")
        try:
            path = download_from_share(line, out_dir)
            print(f"  成功: {path}\n")
            ok += 1
        except Exception as exc:
            print(f"  失败: {exc}\n")
            fail += 1

    print(f"完成: 成功 {ok}，失败 {fail}")


if __name__ == "__main__":
    main()
