"""分析抖音 metadata：标签/账号/标题长度/#词数量 与点赞数关系。"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from project_paths import PIPELINE_OUTPUT_DIR, setup_sys_path

setup_sys_path()

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from relevance import filter_note, split_by_relevance

def extract_tags(title: str) -> list[str]:
    return re.findall(r"#([^#\s]+)", title)


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return round(num / den, 3) if den else None


def fmt_likes(n: int | None) -> str:
    if n is None:
        return ""
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    return str(n)


def autosize_columns(ws, max_width: int = 48) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = 0
        for cell in col:
            if cell.value is None:
                continue
            width = max(width, min(len(str(cell.value)), max_width))
        ws.column_dimensions[letter].width = max(width + 2, 10)


def style_header(ws) -> None:
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def build_rows(data: list[dict]) -> list[dict]:
    rows: list[dict] = []
    for item in data:
        title = item.get("title", "")
        tags = extract_tags(title)
        likes = item.get("likes_count")
        if likes is None:
            continue
        rows.append(
            {
                "video_id": item.get("video_id", ""),
                "link": item.get("link", ""),
                "title": title,
                "account": item.get("account", ""),
                "likes": likes,
                "likes_display": item.get("likes", fmt_likes(likes)),
                "title_len": len(title),
                "tag_count": len(tags),
                "tags": tags,
                "tags_joined": " | ".join(tags),
            }
        )
    return rows


def aggregate_tags(rows: list[dict]) -> list[dict]:
    tag_likes: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        for tag in row["tags"]:
            tag_likes[tag].append(row["likes"])
    stats = []
    for tag, likes in tag_likes.items():
        stats.append(
            {
                "tag": tag,
                "video_count": len(likes),
                "avg_likes": round(sum(likes) / len(likes)),
                "median_likes": int(statistics.median(likes)),
                "max_likes": max(likes),
                "min_likes": min(likes),
                "total_likes": sum(likes),
            }
        )
    stats.sort(key=lambda x: (-x["avg_likes"], -x["video_count"], x["tag"]))
    return stats


def aggregate_accounts(rows: list[dict]) -> list[dict]:
    acc_likes: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        acc_likes[row["account"]].append(row["likes"])
    stats = []
    for account, likes in acc_likes.items():
        stats.append(
            {
                "account": account,
                "video_count": len(likes),
                "avg_likes": round(sum(likes) / len(likes)),
                "median_likes": int(statistics.median(likes)),
                "max_likes": max(likes),
                "min_likes": min(likes),
                "total_likes": sum(likes),
            }
        )
    stats.sort(key=lambda x: (-x["avg_likes"], -x["video_count"], x["account"]))
    return stats


def aggregate_title_length(rows: list[dict]) -> list[dict]:
    buckets: dict[int, list[int]] = defaultdict(list)
    for row in rows:
        bucket = (row["title_len"] // 20) * 20
        buckets[bucket].append(row["likes"])
    stats = []
    for start in sorted(buckets):
        likes = buckets[start]
        stats.append(
            {
                "title_len_range": f"{start}-{start + 19}字",
                "video_count": len(likes),
                "avg_likes": round(sum(likes) / len(likes)),
                "median_likes": int(statistics.median(likes)),
                "max_likes": max(likes),
            }
        )
    return stats


def aggregate_tag_count(rows: list[dict]) -> list[dict]:
    tc_likes: dict[int, list[int]] = defaultdict(list)
    for row in rows:
        tc_likes[row["tag_count"]].append(row["likes"])
    stats = []
    for tag_count in sorted(tc_likes):
        likes = tc_likes[tag_count]
        stats.append(
            {
                "tag_count": tag_count,
                "video_count": len(likes),
                "avg_likes": round(sum(likes) / len(likes)),
                "median_likes": int(statistics.median(likes)),
                "max_likes": max(likes),
            }
        )
    return stats


def build_summary(rows: list[dict], tag_stats: list[dict], acc_stats: list[dict]) -> list[tuple[str, str]]:
    title_lens = [r["title_len"] for r in rows]
    tag_counts = [r["tag_count"] for r in rows]
    likes = [r["likes"] for r in rows]
    reliable_tags = [t for t in tag_stats if t["video_count"] >= 3]
    reliable_tags.sort(key=lambda x: -x["avg_likes"])
    top_tag = reliable_tags[0] if reliable_tags else tag_stats[0]
    top_acc = acc_stats[0]
    best_tag_count = max(
        aggregate_tag_count(rows),
        key=lambda x: (x["median_likes"], x["avg_likes"]),
    )
    return [
        ("样本视频数", str(len(rows))),
        ("总点赞数", fmt_likes(sum(likes))),
        ("平均点赞", fmt_likes(round(sum(likes) / len(likes)))),
        ("中位点赞", fmt_likes(int(statistics.median(likes)))),
        ("标题长度 vs 点赞 相关系数", str(pearson(title_lens, likes))),
        ("#词数量 vs 点赞 相关系数", str(pearson(tag_counts, likes))),
        (
            "高赞标签(出现≥3次, 按均值)",
            f"#{top_tag['tag']} 均值{fmt_likes(top_tag['avg_likes'])} / {top_tag['video_count']}条",
        ),
        (
            "高赞账号(按均值)",
            f"{top_acc['account']} 均值{fmt_likes(top_acc['avg_likes'])} / {top_acc['video_count']}条",
        ),
        (
            "标签数与点赞",
            f"{best_tag_count['tag_count']}个#词时中位点赞最高({fmt_likes(best_tag_count['median_likes'])})",
        ),
        (
            "解读提示",
            "相关系数接近0表示弱相关；标签/账号均值受爆款视频影响大，建议同时看中位数",
        ),
    ]


def write_sheet(ws, headers: list[str], data_rows: list[list]) -> None:
    ws.append(headers)
    for row in data_rows:
        ws.append(row)
    style_header(ws)
    autosize_columns(ws)


def analyze(keyword: str) -> dict:
    src_json = PIPELINE_OUTPUT_DIR / keyword / "01_metadata.json"
    out_xlsx = PIPELINE_OUTPUT_DIR / keyword / f"{keyword}_点赞分析.xlsx"
    out_json = PIPELINE_OUTPUT_DIR / keyword / f"{keyword}_点赞分析.json"
    if not src_json.exists():
        raise FileNotFoundError(f"未找到: {src_json}")

    raw_data = json.loads(src_json.read_text(encoding="utf-8"))
    data, removed = split_by_relevance(keyword, raw_data)
    rows = build_rows(data)
    removed_rows = build_rows(removed) if removed else []
    tag_stats = aggregate_tags(rows)
    acc_stats = aggregate_accounts(rows)
    len_stats = aggregate_title_length(rows)
    tc_stats = aggregate_tag_count(rows)
    summary = build_summary(rows, tag_stats, acc_stats)
    if removed:
        summary = [
            ("数据过滤说明", filter_note(keyword, len(raw_data), len(data), len(removed))),
            *summary,
        ]

    wb = Workbook()
    ws_raw = wb.active
    ws_raw.title = "原始数据+特征"
    write_sheet(
        ws_raw,
        [
            "视频ID",
            "视频链接",
            "视频标题",
            "账号名",
            "点赞数",
            "标题长度",
            "#词数量",
            "标签列表",
        ],
        [
            [
                r["video_id"],
                r["link"],
                r["title"],
                r["account"],
                r["likes_display"],
                r["title_len"],
                r["tag_count"],
                r["tags_joined"],
            ]
            for r in rows
        ],
    )

    ws_tag = wb.create_sheet("标签-点赞映射")
    write_sheet(
        ws_tag,
        ["标签", "出现视频数", "平均点赞", "中位点赞", "最高点赞", "最低点赞", "点赞合计"],
        [
            [
                f"#{t['tag']}",
                t["video_count"],
                t["avg_likes"],
                t["median_likes"],
                t["max_likes"],
                t["min_likes"],
                t["total_likes"],
            ]
            for t in tag_stats
        ],
    )

    ws_acc = wb.create_sheet("账号-点赞映射")
    write_sheet(
        ws_acc,
        ["账号名", "视频数", "平均点赞", "中位点赞", "最高点赞", "最低点赞", "点赞合计"],
        [
            [
                a["account"],
                a["video_count"],
                a["avg_likes"],
                a["median_likes"],
                a["max_likes"],
                a["min_likes"],
                a["total_likes"],
            ]
            for a in acc_stats
        ],
    )

    ws_len = wb.create_sheet("标题长度-点赞")
    write_sheet(
        ws_len,
        ["标题长度区间", "视频数", "平均点赞", "中位点赞", "最高点赞"],
        [
            [
                s["title_len_range"],
                s["video_count"],
                s["avg_likes"],
                s["median_likes"],
                s["max_likes"],
            ]
            for s in len_stats
        ],
    )

    ws_tc = wb.create_sheet("#词数量-点赞")
    write_sheet(
        ws_tc,
        ["#词数量", "视频数", "平均点赞", "中位点赞", "最高点赞"],
        [
            [
                s["tag_count"],
                s["video_count"],
                s["avg_likes"],
                s["median_likes"],
                s["max_likes"],
            ]
            for s in tc_stats
        ],
    )

    ws_sum = wb.create_sheet("分析摘要")
    write_sheet(ws_sum, ["指标", "结果"], summary)

    if removed_rows:
        ws_rm = wb.create_sheet("剔除的无关视频")
        write_sheet(
            ws_rm,
            ["视频ID", "视频链接", "视频标题", "账号名", "点赞数", "剔除原因"],
            [
                [
                    r["video_id"],
                    r["link"],
                    r["title"],
                    r["account"],
                    r["likes_display"],
                    "标题未含品牌关键词",
                ]
                for r in sorted(removed_rows, key=lambda x: -x["likes"])
            ],
        )

    wb.save(out_xlsx)

    export = {
        "keyword": keyword,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": str(src_json),
        "raw_video_count": len(raw_data),
        "removed_count": len(removed),
        "filter_note": filter_note(keyword, len(raw_data), len(data), len(removed)),
        "video_count": len(rows),
        "correlations": {
            "title_len_vs_likes": pearson([r["title_len"] for r in rows], [r["likes"] for r in rows]),
            "tag_count_vs_likes": pearson([r["tag_count"] for r in rows], [r["likes"] for r in rows]),
        },
        "summary": dict(summary),
        "tag_stats": tag_stats[:20],
        "tag_stats_reliable": [t for t in tag_stats if t["video_count"] >= 3][:15],
        "account_stats": acc_stats[:20],
        "title_len_stats": len_stats,
        "tag_count_stats": tc_stats,
    }
    out_json.write_text(json.dumps(export, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Excel: {out_xlsx}")
    print(f"JSON:  {out_json}")
    return export


def main() -> None:
    parser = argparse.ArgumentParser(description="分析 metadata 点赞影响因素")
    parser.add_argument("keyword", help="outputs/pipeline 下的关键词目录名，如 染发剂、梵玢染发剂")
    args = parser.parse_args()
    analyze(args.keyword)


if __name__ == "__main__":
    main()
