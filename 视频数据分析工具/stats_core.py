"""基础统计：点赞、标签提取、相关系数。"""

from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict


def extract_tags(title: str) -> list[str]:
    return re.findall(r"#([^#\s]+)", title)


def parse_likes_count(raw: str | int | None) -> int:
    if raw is None:
        return 0
    if isinstance(raw, int):
        return raw
    text = str(raw).strip().replace(",", "")
    if text.endswith("万"):
        try:
            return int(float(text[:-1]) * 10000)
        except ValueError:
            return 0
    try:
        return int(text)
    except ValueError:
        return 0


def enrich_item(item: dict) -> dict:
    likes = item.get("likes_count")
    if likes is None:
        likes = parse_likes_count(item.get("likes", 0))
    title = item.get("title", "")
    tags = extract_tags(title)
    return {
        **item,
        "likes_count": likes,
        "likes_display": item.get("likes") or str(likes),
        "title_len": len(title),
        "tag_count": len(tags),
        "tags": tags,
        "tags_joined": " | ".join(tags),
    }


def likes_stats(items: list[dict]) -> dict:
    likes = [enrich_item(x)["likes_count"] for x in items]
    if not likes:
        return {"count": 0, "total": 0, "avg": 0, "median": 0, "max": 0, "zero_rate": 0}
    zero = sum(1 for x in likes if x == 0)
    return {
        "count": len(likes),
        "total": sum(likes),
        "avg": round(sum(likes) / len(likes)),
        "median": int(statistics.median(likes)),
        "max": max(likes),
        "zero_rate": round(100 * zero / len(likes), 1),
    }


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return round(num / den, 3) if den else None


def aggregate_group(
    items: list[dict],
    key_fn,
) -> list[dict]:
    groups: dict[str, list[int]] = defaultdict(list)
    for item in items:
        row = enrich_item(item)
        groups[key_fn(row)].append(row["likes_count"])
    stats = []
    for key, vals in groups.items():
        stats.append({
            "key": key,
            "count": len(vals),
            "avg_likes": round(sum(vals) / len(vals)),
            "median_likes": int(statistics.median(vals)),
            "max_likes": max(vals),
            "total_likes": sum(vals),
        })
    stats.sort(key=lambda x: (-x["median_likes"], -x["avg_likes"], -x["count"]))
    return stats
