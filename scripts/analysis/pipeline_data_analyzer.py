"""
抖音 pipeline 数据详细分析工具。

分析 pipeline_output/{关键词}/ 下的：
  - 01_metadata.json      保留的相关视频
  - 00_filtered_out.json  抓取时剔除的无关视频（如有）

输出 Excel 多 sheet 报告 + 可选 JSON 摘要。

用法:
  python pipeline_data_analyzer.py 梵玢祛痘精华液
  python pipeline_data_analyzer.py 梵玢祛痘精华液 祛痘精华液   # 顺带做品类对比
  python pipeline_data_analyzer.py --all                    # 分析 output 下全部目录
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from project_paths import PIPELINE_OUTPUT_DIR, setup_sys_path

setup_sys_path()

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from analyze_ranfaji_likes import (
    aggregate_accounts,
    aggregate_tag_count,
    aggregate_tags,
    aggregate_title_length,
    build_rows,
    build_summary,
    extract_tags,
    fmt_likes,
    pearson,
    style_header,
    write_sheet,
)
from relevance import check_relevance, filter_note, is_brand_keyword

OUTPUT_ROOT = PIPELINE_OUTPUT_DIR

# 剔除视频的内容细分类
CONTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("眉毛增长", re.compile(r"眉毛|养眉|眉形|眉尾|纹绣|野生眉", re.I)),
    ("睫毛增长", re.compile(r"睫毛|美睫|电眼", re.I)),
    ("护发育发", re.compile(r"护发|育发|防脱|生发|头皮|掉发|养发|洗发", re.I)),
    ("染发盖白", re.compile(r"染发|盖白|遮白|发色", re.I)),
    ("沐浴身体", re.compile(r"沐浴|身体护理", re.I)),
    ("祛痘相关", re.compile(r"祛痘|痘痘|痘肌|闭口|粉刺|痘印|水杨酸", re.I)),
    ("梵玢品牌", re.compile(r"梵玢|FBCY", re.I)),
    ("科熙本品牌", re.compile(r"科熙本", re.I)),
]


def autosize(ws, max_width: int = 52) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = max((min(len(str(c.value or "")), max_width) + 2 for c in col), default=10)
        ws.column_dimensions[letter].width = width


def load_keyword_data(keyword: str) -> dict:
    folder = OUTPUT_ROOT / keyword
    meta_path = folder / "01_metadata.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"未找到: {meta_path}")

    kept = json.loads(meta_path.read_text(encoding="utf-8"))
    filtered_path = folder / "00_filtered_out.json"
    filtered = (
        json.loads(filtered_path.read_text(encoding="utf-8"))
        if filtered_path.exists()
        else []
    )
    return {
        "keyword": keyword,
        "folder": folder,
        "kept": kept,
        "filtered": filtered,
        "has_filter_file": filtered_path.exists(),
    }


def classify_content(title: str, filter_reason: str = "") -> str:
    hits = [name for name, pat in CONTENT_PATTERNS if pat.search(title)]
    if filter_reason == "标题未含品牌名":
        if "祛痘相关" in hits:
            return "竞品/泛品类(无品牌)"
        return "完全无关(无品牌)"
    if filter_reason == "标题未含品类关键词":
        return "有品牌无品类词"
    if filter_reason == "属于其他产品线":
        for name in ["眉毛增长", "睫毛增长", "护发育发", "染发盖白", "沐浴身体"]:
            if name in hits:
                return f"同品牌其他线-{name}"
        return "同品牌其他线-其他"
    if filter_reason:
        return filter_reason
    # 保留视频
    return "相关-已保留"


def enrich_rows(items: list[dict], *, is_filtered: bool = False) -> list[dict]:
    rows = build_rows(items)
    for row, item in zip(rows, items):
        row["filter_reason"] = item.get("filter_reason", "")
        row["content_type"] = classify_content(
            row["title"],
            row["filter_reason"] if is_filtered else "",
        )
    return rows


def likes_stats(items: list[dict]) -> dict:
    likes = [x.get("likes_count") or 0 for x in items]
    if not likes:
        return {
            "count": 0,
            "total": 0,
            "avg": 0,
            "median": 0,
            "max": 0,
            "zero_rate": 0,
        }
    zero = sum(1 for x in likes if x == 0)
    return {
        "count": len(likes),
        "total": sum(likes),
        "avg": round(sum(likes) / len(likes)),
        "median": int(statistics.median(likes)),
        "max": max(likes),
        "zero_rate": round(100 * zero / len(likes), 1),
    }


def aggregate_content_types(items: list[dict], *, is_filtered: bool) -> list[dict]:
    groups: dict[str, list[int]] = defaultdict(list)
    for item in items:
        title = item.get("title", "")
        reason = item.get("filter_reason", "") if is_filtered else ""
        ct = classify_content(title, reason)
        groups[ct].append(item.get("likes_count") or 0)
    stats = []
    for ct, vals in groups.items():
        stats.append(
            {
                "content_type": ct,
                "count": len(vals),
                "total_likes": sum(vals),
                "avg_likes": round(sum(vals) / len(vals)),
                "median_likes": int(statistics.median(vals)),
                "max_likes": max(vals),
            }
        )
    stats.sort(key=lambda x: (-x["count"], -x["total_likes"]))
    return stats


def aggregate_filter_reasons(filtered: list[dict]) -> list[dict]:
    groups: dict[str, list[int]] = defaultdict(list)
    for item in filtered:
        reason = item.get("filter_reason", "未知")
        groups[reason].append(item.get("likes_count") or 0)
    stats = []
    for reason, vals in groups.items():
        stats.append(
            {
                "reason": reason,
                "count": len(vals),
                "total_likes": sum(vals),
                "avg_likes": round(sum(vals) / len(vals)),
                "median_likes": int(statistics.median(vals)),
                "max_likes": max(vals),
            }
        )
    stats.sort(key=lambda x: -x["count"])
    return stats


def top_videos(items: list[dict], n: int = 15) -> list[dict]:
    return sorted(items, key=lambda x: -(x.get("likes_count") or 0))[:n]


def build_overview(data: dict) -> list[tuple[str, str]]:
    kept = data["kept"]
    filtered = data["filtered"]
    kw = data["keyword"]
    ks = likes_stats(kept)
    fs = likes_stats(filtered)
    total_raw = ks["count"] + fs["count"]
    rows = build_rows(kept) if kept else []
    tag_stats = aggregate_tags(rows) if rows else []
    acc_stats = aggregate_accounts(rows) if rows else []

    lines = [
        ("关键词", kw),
        ("是否品牌词", "是" if is_brand_keyword(kw) else "否"),
        ("原始抓取数", str(total_raw)),
        ("保留相关视频", str(ks["count"])),
        ("剔除无关视频", str(fs["count"])),
        ("过滤说明", filter_note(kw, total_raw, ks["count"], fs["count"])),
        ("", ""),
        ("--- 保留视频点赞 ---", ""),
        ("总点赞", fmt_likes(ks["total"])),
        ("平均点赞", fmt_likes(ks["avg"])),
        ("中位点赞", fmt_likes(ks["median"])),
        ("最高单条", fmt_likes(ks["max"])),
        ("0赞占比", f'{ks["zero_rate"]}%'),
        ("", ""),
        ("--- 剔除视频点赞 ---", ""),
        ("总点赞", fmt_likes(fs["total"])),
        ("平均点赞", fmt_likes(fs["avg"])),
        ("中位点赞", fmt_likes(fs["median"])),
        ("最高单条", fmt_likes(fs["max"])),
        ("0赞占比", f'{fs["zero_rate"]}%'),
    ]
    if rows:
        title_lens = [r["title_len"] for r in rows]
        tag_counts = [r["tag_count"] for r in rows]
        likes = [r["likes"] for r in rows]
        lines += [
            ("", ""),
            ("--- 保留视频特征 ---", ""),
            ("平均标题长度", str(round(sum(title_lens) / len(title_lens)))),
            ("平均#词数", str(round(sum(tag_counts) / len(tag_counts), 1))),
            ("标题长度相关系数", str(pearson(title_lens, likes))),
            ("#词数相关系数", str(pearson(tag_counts, likes))),
        ]
    if tag_stats:
        reliable = [t for t in tag_stats if t["video_count"] >= 2]
        reliable.sort(key=lambda x: -x["median_likes"])
        top = reliable[0] if reliable else tag_stats[0]
        lines.append(
            (
                "保留侧高赞标签(≥2次,按中位)",
                f"#{top['tag']} 中位{top['median_likes']} / {top['video_count']}条",
            )
        )
    if acc_stats:
        lines.append(
            (
                "保留侧头部账号(按中位)",
                f"{acc_stats[0]['account']} 中位{acc_stats[0]['median_likes']} / {acc_stats[0]['video_count']}条",
            )
        )
    if fs["total"] > ks["total"] * 10 and fs["count"] > 0:
        lines += [
            ("", ""),
            (
                "数据质量提示",
                "剔除侧总点赞远高于保留侧，说明过滤前数据曾被无关爆款严重污染",
            ),
        ]
    return lines


def write_video_sheet(ws, items: list[dict], *, is_filtered: bool) -> None:
    rows = enrich_rows(items, is_filtered=is_filtered)
    headers = [
        "视频ID", "视频链接", "视频标题", "账号名", "点赞数",
        "标题长度", "#词数量", "标签列表",
    ]
    if is_filtered:
        headers += ["剔除原因", "内容分类"]
    data = []
    for r in rows:
        row = [
            r["video_id"], r["link"], r["title"], r["account"],
            r["likes_display"], r["title_len"], r["tag_count"], r["tags_joined"],
        ]
        if is_filtered:
            row += [r["filter_reason"], r["content_type"]]
        data.append(row)
    write_sheet(ws, headers, data)


def export_excel(data: dict, compare_data: dict | None = None) -> Path:
    kw = data["keyword"]
    out = data["folder"] / f"{kw}_详细分析.xlsx"
    kept = data["kept"]
    filtered = data["filtered"]
    kept_rows = enrich_rows(kept)

    wb = Workbook()

    ws = wb.active
    ws.title = "总览"
    write_sheet(ws, ["指标", "结果"], build_overview(data))

    if filtered:
        ws2 = wb.create_sheet("剔除原因统计")
        write_sheet(
            ws2,
            ["剔除原因", "条数", "总点赞", "平均点赞", "中位点赞", "最高点赞"],
            [
                [
                    s["reason"], s["count"], s["total_likes"],
                    s["avg_likes"], s["median_likes"], s["max_likes"],
                ]
                for s in aggregate_filter_reasons(filtered)
            ],
        )

        ws3 = wb.create_sheet("剔除内容分类")
        write_sheet(
            ws3,
            ["内容分类", "条数", "总点赞", "平均点赞", "中位点赞", "最高点赞"],
            [
                [
                    s["content_type"], s["count"], s["total_likes"],
                    s["avg_likes"], s["median_likes"], s["max_likes"],
                ]
                for s in aggregate_content_types(filtered, is_filtered=True)
            ],
        )

        ws4 = wb.create_sheet("剔除视频明细")
        write_video_sheet(ws4, filtered, is_filtered=True)

        ws5 = wb.create_sheet("剔除高赞Top15")
        write_sheet(
            ws5,
            ["排名", "点赞数", "剔除原因", "内容分类", "账号", "标题"],
            [
                [
                    i,
                    item.get("likes_count") or 0,
                    item.get("filter_reason", ""),
                    classify_content(item.get("title", ""), item.get("filter_reason", "")),
                    item.get("account", ""),
                    item.get("title", ""),
                ]
                for i, item in enumerate(top_videos(filtered, 15), 1)
            ],
        )

    ws6 = wb.create_sheet("保留视频明细")
    write_video_sheet(ws6, kept, is_filtered=False)

    if kept_rows:
        tag_stats = aggregate_tags(kept_rows)
        acc_stats = aggregate_accounts(kept_rows)
        len_stats = aggregate_title_length(kept_rows)
        tc_stats = aggregate_tag_count(kept_rows)

        ws7 = wb.create_sheet("保留-标签映射")
        write_sheet(
            ws7,
            ["标签", "出现次数", "平均点赞", "中位点赞", "最高点赞", "最低点赞", "合计"],
            [
                [
                    f"#{t['tag']}", t["video_count"], t["avg_likes"],
                    t["median_likes"], t["max_likes"], t["min_likes"], t["total_likes"],
                ]
                for t in tag_stats
            ],
        )

        ws8 = wb.create_sheet("保留-账号映射")
        write_sheet(
            ws8,
            ["账号", "视频数", "平均点赞", "中位点赞", "最高点赞", "最低点赞", "合计"],
            [
                [
                    a["account"], a["video_count"], a["avg_likes"],
                    a["median_likes"], a["max_likes"], a["min_likes"], a["total_likes"],
                ]
                for a in acc_stats
            ],
        )

        ws9 = wb.create_sheet("保留-标题长度")
        write_sheet(
            ws9,
            ["字数区间", "视频数", "平均点赞", "中位点赞", "最高点赞"],
            [
                [
                    s["title_len_range"], s["video_count"],
                    s["avg_likes"], s["median_likes"], s["max_likes"],
                ]
                for s in len_stats
            ],
        )

        ws10 = wb.create_sheet("保留-标签数")
        write_sheet(
            ws10,
            ["#词数量", "视频数", "平均点赞", "中位点赞", "最高点赞"],
            [
                [
                    s["tag_count"], s["video_count"],
                    s["avg_likes"], s["median_likes"], s["max_likes"],
                ]
                for s in tc_stats
            ],
        )

        ws11 = wb.create_sheet("保留-分析摘要")
        write_sheet(ws11, ["指标", "结果"], build_summary(kept_rows, tag_stats, acc_stats))

    if compare_data:
        ws12 = wb.create_sheet(f"对比-{compare_data['keyword']}")
        ks = likes_stats(data["kept"])
        cs = likes_stats(compare_data["kept"])
        write_sheet(
            ws12,
            ["指标", data["keyword"], compare_data["keyword"], "倍率"],
            [
                ["视频数", ks["count"], cs["count"],
                 f"{round(100*ks['count']/cs['count'],1)}%" if cs["count"] else "-"],
                ["总点赞", ks["total"], cs["total"],
                 f"{round(100*ks['total']/cs['total'],1)}%" if cs["total"] else "-"],
                ["中位点赞", ks["median"], cs["median"], "-"],
                ["0赞占比", f'{ks["zero_rate"]}%', f'{cs["zero_rate"]}%', "-"],
            ],
        )

    wb.save(out)
    return out


def export_json_summary(data: dict) -> Path:
    kw = data["keyword"]
    kept = data["kept"]
    filtered = data["filtered"]
    kept_rows = enrich_rows(kept)

    summary = {
        "keyword": kw,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "overview": dict(build_overview(data)),
        "kept_stats": likes_stats(kept),
        "filtered_stats": likes_stats(filtered),
        "filter_reasons": aggregate_filter_reasons(filtered),
        "filtered_content_types": aggregate_content_types(filtered, is_filtered=True),
        "kept_content_types": aggregate_content_types(kept, is_filtered=False),
        "filtered_top_likes": [
            {
                "likes": x.get("likes_count"),
                "account": x.get("account"),
                "filter_reason": x.get("filter_reason"),
                "content_type": classify_content(x.get("title", ""), x.get("filter_reason", "")),
                "title": x.get("title"),
            }
            for x in top_videos(filtered, 10)
        ],
    }
    if kept_rows:
        summary["kept_tag_stats"] = aggregate_tags(kept_rows)[:20]
        summary["kept_account_stats"] = aggregate_accounts(kept_rows)[:15]

    out = data["folder"] / f"{kw}_详细分析.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def print_console_report(data: dict) -> None:
    kw = data["keyword"]
    kept = data["kept"]
    filtered = data["filtered"]
    ks = likes_stats(kept)
    fs = likes_stats(filtered)

    print("=" * 60)
    print(f"  详细分析: {kw}")
    print("=" * 60)
    print(f"  保留 {ks['count']} 条 | 剔除 {fs['count']} 条")
    print(f"  保留总赞 {ks['total']} (中位 {ks['median']}) | 剔除总赞 {fs['total']} (中位 {fs['median']})")

    if filtered:
        print("\n  [剔除原因]")
        for s in aggregate_filter_reasons(filtered):
            print(f"    {s['reason']}: {s['count']}条, 总赞{s['total_likes']}")

        print("\n  [剔除内容分类]")
        for s in aggregate_content_types(filtered, is_filtered=True)[:8]:
            print(f"    {s['content_type']}: {s['count']}条, 总赞{s['total_likes']}")

        print("\n  [剔除高赞 Top5]")
        for item in top_videos(filtered, 5):
            lk = item.get("likes_count") or 0
            if not lk:
                continue
            print(f"    {lk}赞 | {item.get('filter_reason')} | {item.get('account')}")
            print(f"      {(item.get('title') or '')[:70]}")

    if kept:
        rows = enrich_rows(kept)
        tag_stats = aggregate_tags(rows)
        print("\n  [保留侧标签 Top5]")
        for t in tag_stats[:5]:
            print(f"    #{t['tag']}: {t['video_count']}次, 中位{t['median_likes']}赞")
    print("=" * 60)


def analyze_keyword(keyword: str, compare: str | None = None) -> Path:
    data = load_keyword_data(keyword)
    compare_data = load_keyword_data(compare) if compare else None

    print_console_report(data)
    export_json_summary(data)
    xlsx = export_excel(data, compare_data)
    print(f"Excel: {xlsx}")
    print(f"JSON:  {data['folder'] / f'{keyword}_详细分析.json'}")
    return xlsx


def discover_keywords() -> list[str]:
    if not OUTPUT_ROOT.exists():
        return []
    return sorted(
        p.name
        for p in OUTPUT_ROOT.iterdir()
        if p.is_dir() and (p / "01_metadata.json").exists()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="pipeline 数据详细分析")
    parser.add_argument(
        "keywords",
        nargs="*",
        help="关键词目录名，如 梵玢祛痘精华液。可与 --compare 搭配",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="分析 outputs/pipeline 下所有含 01_metadata.json 的目录",
    )
    parser.add_argument(
        "--compare",
        help="对比品类词，如 祛痘精华液（仅对第一个关键词生效）",
    )
    args = parser.parse_args()

    keywords = discover_keywords() if args.all else args.keywords
    if not keywords:
        parser.error("请指定关键词，或使用 --all")

    compare = args.compare
    for i, kw in enumerate(keywords):
        analyze_keyword(kw, compare if i == 0 and compare else None)
        if i < len(keywords) - 1:
            print()


if __name__ == "__main__":
    main()
