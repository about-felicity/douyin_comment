"""
模块3：单关键词 Excel 报告。
独立运行: python module_report.py 梵玢祛痘精华液 [--out DIR]
输入: 01_metadata.json + 00_filtered_out.json  输出: {关键词}_数据报告.xlsx
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from classify_content import summarize_filtered, summarize_reasons
from config import FILTERED_OUT_FILE, METADATA_FILE, REPORT_FILE_SUFFIX, job_dir
from excel_utils import save_workbook, write_sheet
from openpyxl import Workbook
from relevance import filter_note
from stats_agg import (
    aggregate_accounts,
    aggregate_tag_count,
    aggregate_tags,
    aggregate_title_length,
    feature_correlations,
)
from stats_core import enrich_item, likes_stats


def _overview(keyword: str, kept: list, removed: list) -> list[list]:
    ks, fs = likes_stats(kept), likes_stats(removed)
    rows = [
        ["关键词", keyword],
        ["原始抓取", str(ks["count"] + fs["count"])],
        ["保留相关", str(ks["count"])],
        ["剔除无关", str(fs["count"])],
        ["过滤说明", filter_note(keyword, ks["count"] + fs["count"], ks["count"], fs["count"])],
        ["", ""],
        ["保留-总点赞", str(ks["total"])],
        ["保留-中位点赞", str(ks["median"])],
        ["保留-0赞占比", f'{ks["zero_rate"]}%'],
        ["剔除-总点赞", str(fs["total"])],
        ["剔除-中位点赞", str(fs["median"])],
    ]
    if kept:
        corr = feature_correlations(kept)
        rows += [
            ["标题长度相关系数", str(corr["title_len_vs_likes"])],
            ["#词数相关系数", str(corr["tag_count_vs_likes"])],
        ]
    if fs["total"] > ks["total"] * 5 and fs["count"]:
        rows.append(["数据质量提示", "剔除侧点赞远高于保留侧，过滤前曾被无关爆款污染"])
    return rows


def run_report(keyword: str, out_dir: Path | None = None) -> dict:
    keyword = keyword.strip()
    work = out_dir or job_dir(keyword)
    meta_path = work / METADATA_FILE
    if not meta_path.exists():
        raise FileNotFoundError(f"未找到 {meta_path}，请先运行 module_filter.py")

    kept = json.loads(meta_path.read_text(encoding="utf-8"))
    filt_path = work / FILTERED_OUT_FILE
    removed = json.loads(filt_path.read_text(encoding="utf-8")) if filt_path.exists() else []

    wb = Workbook()
    write_sheet(wb, "总览", ["指标", "结果"], _overview(keyword, kept, removed))

    if removed:
        write_sheet(
            wb, "剔除原因",
            ["原因", "条数", "总点赞", "中位点赞"],
            [[r["reason"], r["count"], r["total_likes"], r["median_likes"]] for r in summarize_reasons(removed)],
        )
        write_sheet(
            wb, "剔除分类",
            ["分类", "条数", "总点赞", "中位点赞"],
            [[r["content_type"], r["count"], r["total_likes"], r["median_likes"]] for r in summarize_filtered(removed)],
        )

    if kept:
        tags = aggregate_tags(kept)
        accs = aggregate_accounts(kept)
        write_sheet(
            wb, "标签映射",
            ["标签", "次数", "中位赞", "平均赞", "最高赞"],
            [[f"#{t['tag']}", t["video_count"], t["median_likes"], t["avg_likes"], t["max_likes"]] for t in tags[:50]],
        )
        write_sheet(
            wb, "账号映射",
            ["账号", "视频数", "中位赞", "平均赞", "最高赞"],
            [[a["account"], a["video_count"], a["median_likes"], a["avg_likes"], a["max_likes"]] for a in accs[:30]],
        )
        write_sheet(
            wb, "保留明细",
            ["视频ID", "标题", "账号", "点赞", "标题长度", "#词数", "标签"],
            [
                [r["video_id"], r["title"], r["account"], r["likes_display"],
                 r["title_len"], r["tag_count"], r["tags_joined"]]
                for r in [enrich_item(x) for x in kept]
            ],
        )
        write_sheet(
            wb, "标题长度",
            ["区间", "视频数", "中位赞", "平均赞"],
            [[s["title_len_range"], s["video_count"], s["median_likes"], s["avg_likes"]] for s in aggregate_title_length(kept)],
        )
        write_sheet(
            wb, "标签数",
            ["#词数", "视频数", "中位赞", "平均赞"],
            [[s["tag_count"], s["video_count"], s["median_likes"], s["avg_likes"]] for s in aggregate_tag_count(kept)],
        )

    out = work / f"{keyword}{REPORT_FILE_SUFFIX}"
    save_workbook(wb, out)
    print(f"[report] Excel: {out}")
    return {"status": "ok", "keyword": keyword, "report_file": str(out), "kept_count": len(kept)}


def main() -> None:
    parser = argparse.ArgumentParser(description="模块3-单关键词报告")
    parser.add_argument("keyword")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    print(json.dumps(run_report(args.keyword, args.out), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
