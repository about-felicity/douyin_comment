"""
模块5：Agent 对比分析（仅负责分析，不抓取数据）。
独立运行: python module_compare_agent.py [--input compare_input.json] [--out DIR]
输入: compare_input.json  输出: 对比分析报告.xlsx
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from config import COMPARE_INPUT_FILE, COMPARE_REPORT_FILE
from excel_utils import save_workbook, write_sheet
from openpyxl import Workbook


def _ratio(a: int | float, b: int | float) -> str:
    if not b:
        return "-"
    return f"{round(100 * a / b, 1)}%"


def _insights(data: dict) -> list[list[str]]:
    a, b = data["summary_a"], data["summary_b"]
    sa, sb = a["stats"], b["stats"]
    rows = [
        ["对比对象", f"{data['keyword_a']} vs {data['keyword_b']}"],
        ["", ""],
        ["流量差距", f"A总赞{sa['total']} vs B总赞{sb['total']}（A/B={_ratio(sa['total'], sb['total'])}）"],
        ["中位点赞", f"A {sa['median']} vs B {sb['median']}"],
        ["0赞占比", f"A {sa['zero_rate']}% vs B {sb['zero_rate']}%"],
        ["样本量", f"A {sa['count']}条 vs B {sb['count']}条"],
        ["", ""],
    ]
    tag_a = ", ".join(f"#{t['tag']}" for t in a["top_tags"][:5]) or "无"
    tag_b = ", ".join(f"#{t['tag']}" for t in b["top_tags"][:5]) or "无"
    rows += [
        ["A侧高频标签", tag_a],
        ["B侧高频标签", tag_b],
        ["", ""],
    ]
    if sa["median"] < sb["median"] / 10 and sb["median"] > 10:
        rows.append(["结论", f"「{data['keyword_a']}」流量明显弱于「{data['keyword_b']}」品类大盘"])
        rows.append(["建议", "挂靠B侧高流量标签；减少品牌孤岛铺量；升级中腰部达人"])
    elif sa["count"] < sb["count"] / 2:
        rows.append(["结论", f"「{data['keyword_a']}」内容池偏小，仅{sa['count']}条相关视频"])
        rows.append(["建议", "扩大品类词内容布局，标题挂靠大流量#词"])
    else:
        rows.append(["结论", "两侧流量差距需结合标签与账号进一步运营优化"])
        rows.append(["建议", "参考B侧高赞标签与账号类型优化A侧内容"])
    return rows


def run_compare_agent(compare_input: Path, out_dir: Path | None = None) -> dict:
    data = json.loads(compare_input.read_text(encoding="utf-8"))
    root = out_dir or compare_input.parent
    root.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    qc = data["quick_compare"]
    write_sheet(
        wb, "指标对比",
        ["指标", data["keyword_a"], data["keyword_b"], "A/B倍率"],
        [
            ["视频数", qc["video_count"][0], qc["video_count"][1], _ratio(qc["video_count"][0], qc["video_count"][1])],
            ["总点赞", qc["total_likes"][0], qc["total_likes"][1], _ratio(qc["total_likes"][0], qc["total_likes"][1])],
            ["中位点赞", qc["median_likes"][0], qc["median_likes"][1], "-"],
            ["0赞占比%", qc["zero_rate"][0], qc["zero_rate"][1], "-"],
        ],
    )
    write_sheet(
        wb, f"{data['keyword_a'][:10]}-标签",
        ["标签", "次数", "中位赞"],
        [[f"#{t['tag']}", t["count"], t["median"]] for t in data["summary_a"]["top_tags"]],
    )
    write_sheet(
        wb, f"{data['keyword_b'][:10]}-标签",
        ["标签", "次数", "中位赞"],
        [[f"#{t['tag']}", t["count"], t["median"]] for t in data["summary_b"]["top_tags"]],
    )
    write_sheet(wb, "分析结论", ["维度", "内容"], _insights(data))

    out = root / COMPARE_REPORT_FILE
    save_workbook(wb, out)
    print(f"[compare_agent] Excel: {out}")
    return {
        "status": "ok",
        "compare_report_file": str(out),
        "keyword_a": data["keyword_a"],
        "keyword_b": data["keyword_b"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="模块5-Agent对比分析")
    parser.add_argument("--input", type=Path, default=None, help="compare_input.json")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    inp = args.input
    if not inp:
        from config import pair_job_dir
        raise SystemExit("请指定 --input compare_input.json")
    print(json.dumps(run_compare_agent(inp, args.out), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
