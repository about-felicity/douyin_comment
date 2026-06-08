"""聚合统计：标签、账号、标题长度、标签数。"""

from __future__ import annotations

from collections import defaultdict

from stats_core import enrich_item, pearson


def aggregate_tags(items: list[dict]) -> list[dict]:
    tag_likes: dict[str, list[int]] = defaultdict(list)
    for item in items:
        row = enrich_item(item)
        for tag in row["tags"]:
            tag_likes[tag].append(row["likes_count"])
    out = []
    for tag, vals in tag_likes.items():
        out.append({
            "tag": tag,
            "video_count": len(vals),
            "avg_likes": round(sum(vals) / len(vals)),
            "median_likes": int(__import__("statistics").median(vals)),
            "max_likes": max(vals),
            "total_likes": sum(vals),
        })
    out.sort(key=lambda x: (-x["median_likes"], -x["video_count"]))
    return out


def aggregate_accounts(items: list[dict]) -> list[dict]:
    acc: dict[str, list[int]] = defaultdict(list)
    for item in items:
        row = enrich_item(item)
        acc[row.get("account", "")].append(row["likes_count"])
    out = []
    for account, vals in acc.items():
        out.append({
            "account": account,
            "video_count": len(vals),
            "avg_likes": round(sum(vals) / len(vals)),
            "median_likes": int(__import__("statistics").median(vals)),
            "max_likes": max(vals),
            "total_likes": sum(vals),
        })
    out.sort(key=lambda x: (-x["median_likes"], -x["video_count"]))
    return out


def aggregate_title_length(items: list[dict]) -> list[dict]:
    buckets: dict[int, list[int]] = defaultdict(list)
    for item in items:
        row = enrich_item(item)
        start = (row["title_len"] // 20) * 20
        buckets[start].append(row["likes_count"])
    out = []
    for start in sorted(buckets):
        vals = buckets[start]
        out.append({
            "title_len_range": f"{start}-{start + 19}字",
            "video_count": len(vals),
            "avg_likes": round(sum(vals) / len(vals)),
            "median_likes": int(__import__("statistics").median(vals)),
            "max_likes": max(vals),
        })
    return out


def aggregate_tag_count(items: list[dict]) -> list[dict]:
    groups: dict[int, list[int]] = defaultdict(list)
    for item in items:
        row = enrich_item(item)
        groups[row["tag_count"]].append(row["likes_count"])
    out = []
    for tc in sorted(groups):
        vals = groups[tc]
        out.append({
            "tag_count": tc,
            "video_count": len(vals),
            "avg_likes": round(sum(vals) / len(vals)),
            "median_likes": int(__import__("statistics").median(vals)),
            "max_likes": max(vals),
        })
    return out


def feature_correlations(items: list[dict]) -> dict:
    rows = [enrich_item(x) for x in items]
    if len(rows) < 2:
        return {"title_len_vs_likes": None, "tag_count_vs_likes": None}
    likes = [r["likes_count"] for r in rows]
    return {
        "title_len_vs_likes": pearson([r["title_len"] for r in rows], likes),
        "tag_count_vs_likes": pearson([r["tag_count"] for r in rows], likes),
    }
