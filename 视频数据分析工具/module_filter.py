"""
模块2：相关性过滤。
独立运行: python module_filter.py 梵玢祛痘精华液 [--raw FILE] [--out DIR]
输入: 00_raw.json  输出: 01_metadata.json + 00_filtered_out.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from config import FILTERED_OUT_FILE, METADATA_FILE, RAW_FILE, job_dir
from relevance import filter_note, split_items


def run_filter(keyword: str, raw_file: Path | None = None, out_dir: Path | None = None) -> dict:
    keyword = keyword.strip()
    work = out_dir or job_dir(keyword)
    raw_path = raw_file or (work / RAW_FILE)
    if not raw_path.exists():
        raise FileNotFoundError(f"未找到原始数据: {raw_path}，请先运行 module_search.py")

    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    kept, removed = split_items(keyword, raw)

    meta_path = work / METADATA_FILE
    meta_path.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")

    filt_path = work / FILTERED_OUT_FILE
    if removed:
        filt_path.write_text(json.dumps(removed, ensure_ascii=False, indent=2), encoding="utf-8")

    note = filter_note(keyword, len(raw), len(kept), len(removed))
    print(f"[filter] {note}")
    return {
        "status": "ok",
        "keyword": keyword,
        "raw_count": len(raw),
        "kept_count": len(kept),
        "removed_count": len(removed),
        "metadata_file": str(meta_path),
        "filtered_out_file": str(filt_path) if removed else None,
        "note": note,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="模块2-相关性过滤")
    parser.add_argument("keyword", help="搜索关键词（须与搜索时一致）")
    parser.add_argument("--raw", type=Path, default=None, help="00_raw.json 路径")
    parser.add_argument("--out", type=Path, default=None, help="输出目录")
    args = parser.parse_args()
    result = run_filter(args.keyword, args.raw, args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
