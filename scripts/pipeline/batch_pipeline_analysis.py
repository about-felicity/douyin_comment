"""批量分析 pipeline_output 下多个品类，输出单品分析 Excel + 综合对比 Excel。"""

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

from analyze_ranfaji_likes import (
    aggregate_accounts,
    aggregate_tag_count,
    aggregate_tags,
    aggregate_title_length,
    analyze,
    build_rows,
    build_summary,
    extract_tags,
    fmt_likes,
    pearson,
    style_header,
    write_sheet,
)
from relevance import filter_note, is_brand_keyword, split_by_relevance

MASTER_OUT = PIPELINE_OUTPUT_DIR / "四品类综合分析_已过滤.xlsx"

KEYWORDS = [
    "梵玢祛痘精华液",
    "祛痘精华液",
    "科熙本蓬松洗发水",
    "蓬松洗发水",
]

PAIRS = [
    ("祛痘精华液", "梵玢祛痘精华液", "祛痘精华液"),
    ("蓬松洗发水", "科熙本蓬松洗发水", "蓬松洗发水"),
]

CONTENT_ANGLES = {
    "测评/评测": r"测评|评测|实测|对比|红黑榜|避雷",
    "推荐/排行": r"推荐|排行|top|TOP|第一名|好用|宝藏",
    "效果/功效": r"控油|祛痘|蓬松|高颅顶|收缩毛孔|防脱|温和|急救",
    "肤质/发质": r"敏感肌|油痘肌|油头|扁塌|细软塌|发质",
    "品牌直提": r"梵玢|科熙本|敷尔佳|蜂花|NEXXUS",
    "好物分享": r"好物|分享|种草",
}


def autosize(ws, max_width: int = 50) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = max((min(len(str(c.value or "")), max_width) + 2 for c in col), default=10)
        ws.column_dimensions[letter].width = width


def load_items(keyword: str, *, filtered: bool = True) -> list[dict]:
    path = PIPELINE_OUTPUT_DIR / keyword / "01_metadata.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    if filtered:
        items, _ = split_by_relevance(keyword, raw)
        return items
    return raw


def summarize_keyword(keyword: str) -> dict:
    raw_items = load_items(keyword, filtered=False)
    items, removed = split_by_relevance(keyword, raw_items)
    rows = build_rows(items)
    removed_rows = build_rows(removed) if removed else []
    likes = [r["likes"] for r in rows]
    title_lens = [r["title_len"] for r in rows]
    tag_counts = [r["tag_count"] for r in rows]
    all_tags: list[str] = []
    for r in rows:
        all_tags.extend(r["tags"])
    zero = sum(1 for x in likes if x == 0)
    tag_stats = aggregate_tags(rows)
    acc_stats = aggregate_accounts(rows)
    summary = build_summary(rows, tag_stats, acc_stats)
    if removed:
        summary = [
            ("数据过滤说明", filter_note(keyword, len(raw_items), len(items), len(removed))),
            *summary,
        ]
    return {
        "keyword": keyword,
        "raw_count": len(raw_items),
        "removed_count": len(removed),
        "removed_rows": removed_rows,
        "filter_note": filter_note(keyword, len(raw_items), len(items), len(removed)),
        "rows": rows,
        "tag_stats": tag_stats,
        "acc_stats": acc_stats,
        "len_stats": aggregate_title_length(rows),
        "tc_stats": aggregate_tag_count(rows),
        "summary": summary,
        "metrics": {
            "video_count": len(rows),
            "total_likes": sum(likes),
            "avg_likes": round(sum(likes) / len(likes)) if likes else 0,
            "median_likes": int(statistics.median(likes)) if likes else 0,
            "max_likes": max(likes) if likes else 0,
            "zero_rate": round(100 * zero / len(likes), 1) if likes else 0,
            "avg_title_len": round(sum(title_lens) / len(title_lens)) if title_lens else 0,
            "avg_tag_count": round(sum(tag_counts) / len(tag_counts), 1) if tag_counts else 0,
            "unique_tags": len(set(all_tags)),
            "unique_accounts": len({r["account"] for r in rows}),
            "top_tags": Counter(all_tags).most_common(10),
            "corr_title": pearson(title_lens, likes),
            "corr_tags": pearson(tag_counts, likes),
        },
    }


def angle_rows(items: list[dict]) -> list[list]:
    n = len(items)
    rows = []
    for name, pattern in CONTENT_ANGLES.items():
        cnt = sum(1 for x in items if re.search(pattern, x.get("title", ""), re.I))
        rows.append([name, cnt, round(100 * cnt / n, 1) if n else 0])
    rows.sort(key=lambda x: -x[2])
    return rows


def ratio_str(a: int | float, b: int | float) -> str:
    if not b:
        return "-"
    return f"{round(100 * a / b, 1)}%"


def add_compare_sheet(wb: Workbook, sheet_name: str, product_kw: str, market_kw: str, data: dict) -> None:
    p = data[product_kw]["metrics"]
    m = data[market_kw]["metrics"]
    ws = wb.create_sheet(sheet_name)
    write_sheet(
        ws,
        ["指标", product_kw, market_kw, "自家/市场倍率"],
        [
            ["视频样本数", p["video_count"], m["video_count"], p["video_count"] - m["video_count"]],
            ["总点赞数", p["total_likes"], m["total_likes"], ratio_str(p["total_likes"], m["total_likes"])],
            ["平均点赞", p["avg_likes"], m["avg_likes"], ratio_str(p["avg_likes"], m["avg_likes"])],
            ["中位点赞", p["median_likes"], m["median_likes"], "-"],
            ["最高单条点赞", p["max_likes"], m["max_likes"], ratio_str(p["max_likes"], m["max_likes"])],
            ["0赞视频占比", f'{p["zero_rate"]}%', f'{m["zero_rate"]}%', f'+{p["zero_rate"] - m["zero_rate"]:.1f}pp'],
            ["平均标题长度", p["avg_title_len"], m["avg_title_len"], p["avg_title_len"] - m["avg_title_len"]],
            ["平均#词数", p["avg_tag_count"], m["avg_tag_count"], round(p["avg_tag_count"] - m["avg_tag_count"], 1)],
            ["独立标签数", p["unique_tags"], m["unique_tags"], p["unique_tags"] - m["unique_tags"]],
            ["独立账号数", p["unique_accounts"], m["unique_accounts"], p["unique_accounts"] - m["unique_accounts"]],
            ["标题长度相关系数", p["corr_title"], m["corr_title"], "-"],
            ["#词数相关系数", p["corr_tags"], m["corr_tags"], "-"],
        ],
    )

    ws2 = wb.create_sheet(f"{sheet_name}-内容角度")
    p_items = load_items(product_kw)
    m_items = load_items(market_kw)
    p_map = {r[0]: r for r in angle_rows(p_items)}
    rows = []
    for name, _, _ in angle_rows(p_items):
        pr = p_map[name]
        mr = next(r for r in angle_rows(m_items) if r[0] == name)
        rows.append([name, pr[1], f"{pr[2]}%", mr[1], f"{mr[2]}%", round(pr[2] - mr[2], 1)])
    write_sheet(
        ws2,
        ["内容角度", f"{product_kw}-条数", f"{product_kw}-占比", f"{market_kw}-条数", f"{market_kw}-占比", "占比差"],
        rows,
    )

    ws3 = wb.create_sheet(f"{sheet_name}-标签Top15")
    p_tags = [t for t in data[product_kw]["tag_stats"] if t["video_count"] >= 2][:15]
    m_tags = [t for t in data[market_kw]["tag_stats"] if t["video_count"] >= 2][:15]
    max_len = max(len(p_tags), len(m_tags))
    tag_rows = []
    for i in range(max_len):
        pl = p_tags[i] if i < len(p_tags) else None
        mr = m_tags[i] if i < len(m_tags) else None
        tag_rows.append(
            [
                f"#{pl['tag']}" if pl else "",
                pl["video_count"] if pl else "",
                pl["median_likes"] if pl else "",
                f"#{mr['tag']}" if mr else "",
                mr["video_count"] if mr else "",
                mr["median_likes"] if mr else "",
            ]
        )
    write_sheet(
        ws3,
        [f"{product_kw}-标签", "次数", "中位赞", f"{market_kw}-标签", "次数", "中位赞"],
        tag_rows,
    )

    ws4 = wb.create_sheet(f"{sheet_name}-账号Top12")
    p_acc = data[product_kw]["acc_stats"][:12]
    m_acc = data[market_kw]["acc_stats"][:12]
    max_len = max(len(p_acc), len(m_acc))
    acc_rows = []
    for i in range(max_len):
        pl = p_acc[i] if i < len(p_acc) else None
        mr = m_acc[i] if i < len(m_acc) else None
        acc_rows.append(
            [
                pl["account"] if pl else "",
                pl["video_count"] if pl else "",
                pl["median_likes"] if pl else "",
                mr["account"] if mr else "",
                mr["video_count"] if mr else "",
                mr["median_likes"] if mr else "",
            ]
        )
    write_sheet(ws4, [f"{product_kw}-账号", "视频数", "中位赞", f"{market_kw}-账号", "视频数", "中位赞"], acc_rows)


def add_keyword_detail_sheet(wb: Workbook, info: dict) -> None:
    kw = info["keyword"]
    safe = kw[:20]
    ws = wb.create_sheet(f"{safe}-摘要")
    write_sheet(ws, ["指标", "结果"], info["summary"])

    ws2 = wb.create_sheet(f"{safe}-标签Top30")
    tags = [t for t in info["tag_stats"] if t["video_count"] >= 2][:30]
    write_sheet(
        ws2,
        ["标签", "出现次数", "平均点赞", "中位点赞", "最高点赞"],
        [
            [f"#{t['tag']}", t["video_count"], t["avg_likes"], t["median_likes"], t["max_likes"]]
            for t in tags
        ],
    )


def build_data_notes(data: dict) -> list[list[str]]:
    notes = [
        [
            "问题说明",
            "抖音品牌词搜索结果会混入无关推荐视频（如明星护肤、其他品牌），"
            "直接统计会导致总点赞/最高点赞严重失真。",
        ],
        [
            "修正规则",
            "品牌词（梵玢*/科熙本*）：仅保留标题含品牌名的视频；"
            "品类词（祛痘精华液/蓬松洗发水）：保留全部。",
        ],
        ["", ""],
    ]
    for kw in KEYWORDS:
        info = data[kw]
        notes.append([kw, info["filter_note"]])
        if info["removed_count"]:
            top_rm = sorted(info["removed_rows"], key=lambda x: -x["likes"])[:3]
            for r in top_rm:
                if r["likes"] > 0:
                    notes.append(
                        [
                            f"  剔除高赞",
                            f"{r['likes']}赞 | {r['account']} | {r['title'][:60]}",
                        ]
                    )
        notes.append(["", ""])
    return notes


def build_insights(data: dict) -> list[list[str]]:
    rows = [
        ["重要", "以下数据均已应用品牌相关性过滤，剔除标题未提及品牌的无关视频"],
        ["", ""],
    ]
    for label, product_kw, market_kw in PAIRS:
        p = data[product_kw]["metrics"]
        m = data[market_kw]["metrics"]
        p_top = data[product_kw]["tag_stats"][:3]
        m_top = data[market_kw]["tag_stats"][:3]
        rows.append([f"【{label}】流量差距", f"自家总赞 {p['total_likes']} vs 市场 {m['total_likes']}（{ratio_str(p['total_likes'], m['total_likes'])}）；中位 {p['median_likes']} vs {m['median_likes']}"])
        rows.append([f"【{label}】0赞占比", f"自家 {p['zero_rate']}% vs 市场 {m['zero_rate']}%"])
        rows.append(
            [f"【{label}】标签", f"自家高频: {', '.join('#' + t['tag'] for t in p_top)} | 市场高频: {', '.join('#' + t['tag'] for t in m_top)}"]
        )
        rows.append(
            [f"【{label}】建议", "挂靠品类大词+缩短标题+少堆品牌词+中腰部达人；#后加空格避免标签粘连"]
        )
        rows.append(["", ""])
    return rows


def main() -> None:
    print("=== 单品分析 ===")
    all_data: dict[str, dict] = {}
    for kw in KEYWORDS:
        print(f"分析: {kw}")
        analyze(kw)
        all_data[kw] = summarize_keyword(kw)

    wb = Workbook()
    ws_note = wb.active
    ws_note.title = "数据说明"
    write_sheet(ws_note, ["项目", "说明"], build_data_notes(all_data))

    ws = wb.create_sheet("四品类总览")
    headers = [
        "指标",
        "梵玢祛痘精华液",
        "祛痘精华液",
        "科熙本蓬松洗发水",
        "蓬松洗发水",
    ]
    metrics_keys = [
        ("有效视频数(过滤后)", "video_count"),
        ("总点赞数", "total_likes"),
        ("平均点赞", "avg_likes"),
        ("中位点赞", "median_likes"),
        ("最高单条点赞", "max_likes"),
        ("0赞视频占比(%)", "zero_rate"),
        ("平均标题长度", "avg_title_len"),
        ("平均#词数", "avg_tag_count"),
        ("独立标签数", "unique_tags"),
        ("独立账号数", "unique_accounts"),
        ("标题长度相关系数", "corr_title"),
        ("#词数相关系数", "corr_tags"),
    ]
    overview_rows = [
        ["原始抓取数"] + [all_data[kw]["raw_count"] for kw in KEYWORDS],
        ["剔除无关数"] + [all_data[kw]["removed_count"] for kw in KEYWORDS],
    ]
    for label, key in metrics_keys:
        overview_rows.append([label] + [all_data[kw]["metrics"][key] for kw in KEYWORDS])
    write_sheet(ws, headers, overview_rows)

    for label, product_kw, market_kw in PAIRS:
        add_compare_sheet(wb, f"对比-{label}", product_kw, market_kw, all_data)

    for kw in KEYWORDS:
        add_keyword_detail_sheet(wb, all_data[kw])

    ws_ins = wb.create_sheet("策略建议")
    write_sheet(ws_ins, ["维度", "结论与建议"], build_insights(all_data))

    wb.save(MASTER_OUT)
    print(f"\n综合 Excel: {MASTER_OUT}")
    for kw in KEYWORDS:
        print(f"  单品: outputs/pipeline/{kw}/{kw}_点赞分析.xlsx")


if __name__ == "__main__":
    main()
