"""梵玢染发剂（自家）vs 染发剂（市面头部）对比分析。"""

from __future__ import annotations

import json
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

OUT = PIPELINE_OUTPUT_DIR / "梵玢_vs_染发剂_对比分析.xlsx"

PRODUCT = {
    "name": "梵玢染发剂（自家产品）",
    "keyword": "梵玢染发剂",
}
BENCHMARK = {
    "name": "染发剂（市面头部品类）",
    "keyword": "染发剂",
}

CONTENT_ANGLES = {
    "测评/评测": r"测评|评测|实测|对比|红黑榜|避雷",
    "安全/成分": r"安全|成分|无毒|植物|纯天然|无氨|温和",
    "盖白/遮白": r"盖白|遮白|白发|盖白发",
    "推荐/排行": r"推荐|排行|top|TOP|第一名|好用",
    "发色/显白": r"发色|显白|免漂",
    "品牌直提": r"梵玢|PDPN|施华蔻|欧莱雅|科熙本",
    "教程/在家染": r"教程|在家|自己染|手残",
}


def load_items(keyword: str) -> list[dict]:
    path = PIPELINE_OUTPUT_DIR / keyword / "01_metadata.json"
    return json.loads(path.read_text(encoding="utf-8"))


def extract_tags(title: str) -> list[str]:
    return re.findall(r"#([^#\s]+)", title)


def style_header(ws) -> None:
    fill = PatternFill("solid", fgColor="1F4E79")
    font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def autosize(ws, max_width: int = 50) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = max((min(len(str(c.value or "")), max_width) + 2 for c in col), default=10)
        ws.column_dimensions[letter].width = width


def write_sheet(ws, headers: list, rows: list[list]) -> None:
    ws.append(headers)
    for row in rows:
        ws.append(row)
    style_header(ws)
    autosize(ws)


def summarize(items: list[dict]) -> dict:
    likes = [x["likes_count"] for x in items if x.get("likes_count") is not None]
    title_lens = [len(x.get("title", "")) for x in items]
    tag_counts = [len(extract_tags(x.get("title", ""))) for x in items]
    all_tags: list[str] = []
    for x in items:
        all_tags.extend(extract_tags(x.get("title", "")))
    zero = sum(1 for x in likes if x == 0)
    return {
        "video_count": len(items),
        "total_likes": sum(likes),
        "avg_likes": round(sum(likes) / len(likes)),
        "median_likes": int(statistics.median(likes)),
        "max_likes": max(likes),
        "zero_rate": round(100 * zero / len(likes), 1),
        "avg_title_len": round(sum(title_lens) / len(title_lens)),
        "avg_tag_count": round(sum(tag_counts) / len(tag_counts), 1),
        "unique_tags": len(set(all_tags)),
        "unique_accounts": len({x.get("account", "") for x in items}),
        "tag_counter": Counter(all_tags),
    }


def tag_table(items: list[dict], min_count: int = 3) -> list[dict]:
    tag_likes: dict[str, list[int]] = defaultdict(list)
    for item in items:
        title = item.get("title", "")
        likes = item.get("likes_count")
        if likes is None:
            continue
        for tag in extract_tags(title):
            tag_likes[tag].append(likes)
    rows = []
    for tag, vals in tag_likes.items():
        if len(vals) < min_count:
            continue
        rows.append(
            {
                "tag": tag,
                "count": len(vals),
                "avg": round(sum(vals) / len(vals)),
                "median": int(statistics.median(vals)),
                "max": max(vals),
            }
        )
    rows.sort(key=lambda x: (-x["median"], -x["avg"], -x["count"]))
    return rows


def account_table(items: list[dict]) -> list[dict]:
    acc: dict[str, list[int]] = defaultdict(list)
    for item in items:
        likes = item.get("likes_count")
        if likes is None:
            continue
        acc[item.get("account", "")].append(likes)
    rows = []
    for account, vals in acc.items():
        rows.append(
            {
                "account": account,
                "count": len(vals),
                "avg": round(sum(vals) / len(vals)),
                "median": int(statistics.median(vals)),
                "max": max(vals),
            }
        )
    rows.sort(key=lambda x: (-x["median"], -x["avg"]))
    return rows


def angle_table(items: list[dict]) -> list[tuple[str, int, float]]:
    n = len(items)
    rows = []
    for name, pattern in CONTENT_ANGLES.items():
        cnt = sum(1 for x in items if re.search(pattern, x.get("title", ""), re.I))
        rows.append((name, cnt, round(100 * cnt / n, 1)))
    rows.sort(key=lambda x: -x[2])
    return rows


def ratio(a: float | int, b: float | int) -> str:
    if not b:
        return "-"
    return f"{round(100 * a / b, 1)}%"


def main() -> None:
    product_items = load_items(PRODUCT["keyword"])
    bench_items = load_items(BENCHMARK["keyword"])
    p = summarize(product_items)
    b = summarize(bench_items)

    wb = Workbook()

    ws = wb.active
    ws.title = "总览对比"
    overview_rows = [
        ["视频样本数", p["video_count"], b["video_count"], p["video_count"] - b["video_count"]],
        ["总点赞数", p["total_likes"], b["total_likes"], ratio(p["total_likes"], b["total_likes"])],
        ["平均点赞", p["avg_likes"], b["avg_likes"], ratio(p["avg_likes"], b["avg_likes"])],
        ["中位点赞", p["median_likes"], b["median_likes"], "-"],
        ["最高单条点赞", p["max_likes"], b["max_likes"], ratio(p["max_likes"], b["max_likes"])],
        ["0赞视频占比", f'{p["zero_rate"]}%', f'{b["zero_rate"]}%', "-"],
        ["平均标题长度", p["avg_title_len"], b["avg_title_len"], p["avg_title_len"] - b["avg_title_len"]],
        ["平均#词数", p["avg_tag_count"], b["avg_tag_count"], round(p["avg_tag_count"] - b["avg_tag_count"], 1)],
        ["独立标签数", p["unique_tags"], b["unique_tags"], p["unique_tags"] - b["unique_tags"]],
        ["独立账号数", p["unique_accounts"], b["unique_accounts"], p["unique_accounts"] - b["unique_accounts"]],
    ]
    write_sheet(
        ws,
        ["指标", PRODUCT["name"], BENCHMARK["name"], "差距/倍率"],
        overview_rows,
    )

    ws2 = wb.create_sheet("内容角度对比")
    angle_rows = []
    for name, cnt_p, pct_p in angle_table(product_items):
        cnt_b = sum(1 for x in bench_items if re.search(CONTENT_ANGLES[name], x.get("title", ""), re.I))
        pct_b = round(100 * cnt_b / len(bench_items), 1)
        angle_rows.append([name, cnt_p, f"{pct_p}%", cnt_b, f"{pct_b}%", round(pct_p - pct_b, 1)])
    write_sheet(
        ws2,
        ["内容角度", "梵玢条数", "梵玢占比", "市场条数", "市场占比", "占比差(梵玢-市场)"],
        angle_rows,
    )

    ws3 = wb.create_sheet("标签策略对比")
    p_top = p["tag_counter"].most_common(15)
    b_top = b["tag_counter"].most_common(15)
    p_set = {t for t, _ in p_top}
    b_set = {t for t, _ in b_top}
    tag_rows = []
    tag_rows.append(["=== 梵玢 Top15 标签 ===", "", "", "", ""])
    p_med = {x["tag"]: x for x in tag_table(product_items)}
    for tag, cnt in p_top:
        med = p_med.get(tag, {}).get("median", "-")
        tag_rows.append([f"#{tag}", cnt, med, "自家高频", ""])
    tag_rows.append(["", "", "", "", ""])
    tag_rows.append(["=== 市场 Top15 标签 ===", "", "", "", ""])
    b_med = {x["tag"]: x for x in tag_table(bench_items)}
    for tag, cnt in b_top:
        med = b_med.get(tag, {}).get("median", "-")
        in_fanbin = "已有" if tag in p_set else "缺失"
        tag_rows.append([f"#{tag}", cnt, med, "头部高频", in_fanbin])
    write_sheet(ws3, ["标签", "出现次数", "中位点赞", "类型", "梵玢是否覆盖"], tag_rows)

    ws4 = wb.create_sheet("高赞标签对比")
    p_tags = tag_table(product_items)[:12]
    b_tags = tag_table(bench_items)[:12]
    max_len = max(len(p_tags), len(b_tags))
    rows = []
    for i in range(max_len):
        left = p_tags[i] if i < len(p_tags) else None
        right = b_tags[i] if i < len(b_tags) else None
        rows.append(
            [
                f"#{left['tag']}" if left else "",
                left["count"] if left else "",
                left["median"] if left else "",
                f"#{right['tag']}" if right else "",
                right["count"] if right else "",
                right["median"] if right else "",
            ]
        )
    write_sheet(
        ws4,
        ["梵玢标签", "次数", "中位赞", "市场标签", "次数", "中位赞"],
        rows,
    )

    ws5 = wb.create_sheet("账号生态对比")
    p_acc = account_table(product_items)[:12]
    b_acc = account_table(bench_items)[:12]
    rows = []
    for i in range(max(len(p_acc), len(b_acc))):
        pl = p_acc[i] if i < len(p_acc) else None
        br = b_acc[i] if i < len(b_acc) else None
        rows.append(
            [
                pl["account"] if pl else "",
                pl["count"] if pl else "",
                pl["median"] if pl else "",
                br["account"] if br else "",
                br["count"] if br else "",
                br["median"] if br else "",
            ]
        )
    write_sheet(ws5, ["梵玢账号", "视频数", "中位赞", "市场账号", "视频数", "中位赞"], rows)

    insights = [
        ["流量差距", f"市场中位赞 {b['median_likes']} vs 梵玢 {p['median_likes']}；梵玢 0赞占比 {p['zero_rate']}% vs 市场 {b['zero_rate']}%"],
        ["标签策略", "市场靠 #显白发色 #染发膏 #PDPN染发膏 等大流量词；梵玢标签碎片化（372个独立标签），且大量未加空格导致粘连"],
        ["标题结构", f"梵玢标题均长 {p['avg_title_len']} 字（市场 {b['avg_title_len']}），品牌直提率 94% vs 市场 44%，过于硬广"],
        ["内容角度", "市场 56.6% 打显白/发色、53% 打盖白；梵玢仅 8% 显白、20% 盖白，卖点与用户需求错位"],
        ["达人结构", "市场头部 @潘潘图图/@老爸评测/@盖得排行 单条万赞；梵玢最高 @李加叁 669，官方号仅 10 赞"],
        ["可借鉴动作1", "标题加入 #显白发色 #染发膏推荐 #盖白染发，控制 2-3 个精准标签、标题缩短至 40-50 字"],
        ["可借鉴动作2", "内容从「成分科普」转向「盖白效果+显白发色对比测评」，对标市场高赞叙事"],
        ["可借鉴动作3", "投放中腰部测评号（市场 @盖得排行/@养乐多 类），少依赖尾部带货号"],
        ["可借鉴动作4", "# 后加空格，避免标签粘连；统一用 #梵玢染发剂 而非多种变体"],
    ]
    ws6 = wb.create_sheet("策略建议")
    write_sheet(ws6, ["维度", "结论与建议"], insights)

    wb.save(OUT)
    print(f"对比分析: {OUT}")


if __name__ == "__main__":
    main()
