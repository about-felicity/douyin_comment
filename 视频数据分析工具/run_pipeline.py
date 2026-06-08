"""
主编排器：一键运行完整流程。
  python run_pipeline.py 梵玢祛痘精华液
  python run_pipeline.py 梵玢祛痘精华液 祛痘精华液
  python run_pipeline.py 梵玢祛痘精华液 祛痘精华液 --skip-search  # 已有原始数据时
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path

from config import FILTERED_OUT_FILE, METADATA_FILE, RAW_FILE, job_dir, pair_job_dir
from module_compare_agent import run_compare_agent
from module_compare_input import run_compare_input
from module_filter import run_filter
from module_report import run_report
from module_search import run_search


def _seed_from_default(keyword: str, out: Path) -> None:
    """skip-search 时从默认 output/{keyword} 复制已有数据。"""
    src = job_dir(keyword)
    out.mkdir(parents=True, exist_ok=True)
    for name in (RAW_FILE, METADATA_FILE, FILTERED_OUT_FILE):
        s, d = src / name, out / name
        if s.exists() and not d.exists():
            shutil.copy2(s, d)


def run(keywords: list[str], *, skip_search: bool = False, job_id: str | None = None) -> dict:
    keywords = [k.strip() for k in keywords if k.strip()]
    if not keywords:
        raise ValueError("至少提供一个关键词")

    ts = job_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    pair_root = pair_job_dir(keywords[0], keywords[-1], job_id=ts) if len(keywords) == 2 else None

    reports = []
    for i, kw in enumerate(keywords):
        out = (pair_root / kw) if pair_root else job_dir(kw, job_id=ts)
        if not skip_search:
            run_search(kw, out)
        else:
            _seed_from_default(kw, out)
        meta = out / METADATA_FILE
        raw = out / RAW_FILE
        if meta.exists() and skip_search:
            print(f"[pipeline] 跳过过滤，使用已有 {meta.name}")
        elif raw.exists():
            run_filter(kw, out_dir=out)
        elif not meta.exists():
            raise FileNotFoundError(f"缺少 {RAW_FILE} 或 {METADATA_FILE}，请先搜索或放入数据")
        rep = run_report(kw, out_dir=out)
        reports.append(rep)

    result = {
        "status": "ok",
        "job_id": ts,
        "keywords": keywords,
        "reports": [r["report_file"] for r in reports],
    }

    if len(keywords) == 2:
        cmp_in = run_compare_input(keywords[0], keywords[1], out_dir=pair_root)
        cmp = run_compare_agent(Path(cmp_in["compare_input_file"]), pair_root)
        result["compare_input"] = cmp_in["compare_input_file"]
        result["compare_report"] = cmp["compare_report_file"]
        result["job_dir"] = str(pair_root)
    else:
        result["job_dir"] = str(job_dir(keywords[0], job_id=ts))

    print("\n[pipeline] 完成")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="视频数据分析-完整流程")
    parser.add_argument("keywords", nargs="+", help="1或2个关键词")
    parser.add_argument("--skip-search", action="store_true", help="跳过搜索，用已有00_raw.json")
    parser.add_argument("--job-id", default=None)
    args = parser.parse_args()
    if len(args.keywords) > 2:
        raise SystemExit("最多支持2个关键词对比")
    run(args.keywords, skip_search=args.skip_search, job_id=args.job_id)


if __name__ == "__main__":
    main()
