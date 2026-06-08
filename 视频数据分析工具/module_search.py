"""
模块1：抖音搜索抓取（不过滤）。
独立运行: python module_search.py 梵玢祛痘精华液 [--out DIR]
输出: 00_raw.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from config import RAW_FILE, ensure_in_path, job_dir


def run_search(keyword: str, out_dir: Path | None = None) -> dict:
    ensure_in_path()
    from douyin_keyword_pipeline import search_and_collect_raw  # noqa: WPS433

    keyword = keyword.strip()
    work = out_dir or job_dir(keyword)
    work.mkdir(parents=True, exist_ok=True)

    print(f"[search] 关键词: {keyword}")
    items = asyncio.run(search_and_collect_raw(keyword))
    raw_path = work / RAW_FILE
    raw_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    result = {
        "status": "ok",
        "keyword": keyword,
        "count": len(items),
        "raw_file": str(raw_path),
    }
    print(f"[search] 完成: {len(items)} 条 → {raw_path}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="模块1-搜索抓取")
    parser.add_argument("keyword", help="搜索关键词")
    parser.add_argument("--out", type=Path, default=None, help="输出目录")
    args = parser.parse_args()
    result = run_search(args.keyword, args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
