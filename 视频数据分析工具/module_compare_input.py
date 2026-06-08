"""
模块4：生成 Agent 对比分析输入 JSON。
独立运行: python module_compare_input.py 关键词A 关键词B [--out DIR]
输入: 两个关键词目录下的 metadata  输出: compare_input.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from config import COMPARE_INPUT_FILE, METADATA_FILE, REPORT_FILE_SUFFIX, pair_job_dir
from stats_agg import aggregate_tags, aggregate_accounts
from stats_core import likes_stats


def _keyword_summary(keyword: str, work: Path) -> dict:
    meta_path = work / METADATA_FILE
    if not meta_path.exists():
        raise FileNotFoundError(f"未找到 {meta_path}")
    kept = json.loads(meta_path.read_text(encoding="utf-8"))
    stats = likes_stats(kept)
    tags = aggregate_tags(kept)[:15]
    accs = aggregate_accounts(kept)[:10]
    report = work / f"{keyword}{REPORT_FILE_SUFFIX}"
    return {
        "keyword": keyword,
        "work_dir": str(work),
        "report_file": str(report) if report.exists() else None,
        "stats": stats,
        "top_tags": [{"tag": t["tag"], "count": t["video_count"], "median": t["median_likes"]} for t in tags],
        "top_accounts": [{"account": a["account"], "count": a["video_count"], "median": a["median_likes"]} for a in accs],
    }


def run_compare_input(keyword_a: str, keyword_b: str, out_dir: Path | None = None) -> dict:
    from config import job_dir

    kw_a, kw_b = keyword_a.strip(), keyword_b.strip()
    root = out_dir or pair_job_dir(kw_a, kw_b)
    root.mkdir(parents=True, exist_ok=True)

    summary_a = _keyword_summary(kw_a, job_dir(kw_a) if out_dir is None else out_dir / kw_a)
    summary_b = _keyword_summary(kw_b, job_dir(kw_b) if out_dir is None else out_dir / kw_b)

    sa, sb = summary_a["stats"], summary_b["stats"]
    payload = {
        "keyword_a": kw_a,
        "keyword_b": kw_b,
        "summary_a": summary_a,
        "summary_b": summary_b,
        "quick_compare": {
            "video_count": [sa["count"], sb["count"]],
            "total_likes": [sa["total"], sb["total"]],
            "median_likes": [sa["median"], sb["median"]],
            "zero_rate": [sa["zero_rate"], sb["zero_rate"]],
            "ratio_total_likes_pct": round(100 * sa["total"] / sb["total"], 2) if sb["total"] else None,
        },
        "agent_task": (
            f"对比分析「{kw_a}」与「{kw_b}」的抖音搜索视频数据，"
            "从流量、标签策略、账号生态、内容方向给出结论与建议。"
        ),
    }
    out_path = root / COMPARE_INPUT_FILE
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[compare_input] → {out_path}")
    return {"status": "ok", "compare_input_file": str(out_path), "payload": payload}


def main() -> None:
    parser = argparse.ArgumentParser(description="模块4-对比输入JSON")
    parser.add_argument("keyword_a")
    parser.add_argument("keyword_b")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    result = run_compare_input(args.keyword_a, args.keyword_b, args.out)
    del result["payload"]
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
