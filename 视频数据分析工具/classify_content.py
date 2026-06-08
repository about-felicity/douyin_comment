"""剔除视频的内容细分类。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("眉毛增长", re.compile(r"眉毛|养眉|眉形|眉尾|纹绣", re.I)),
    ("睫毛增长", re.compile(r"睫毛|美睫|电眼", re.I)),
    ("护发育发", re.compile(r"护发|育发|防脱|生发|头皮|掉发|养发|洗发", re.I)),
    ("染发盖白", re.compile(r"染发|盖白|遮白|发色", re.I)),
    ("沐浴身体", re.compile(r"沐浴|身体护理", re.I)),
    ("祛痘相关", re.compile(r"祛痘|痘痘|痘肌|闭口|粉刺|痘印", re.I)),
]


def classify(title: str, filter_reason: str = "") -> str:
    hits = [n for n, p in PATTERNS if p.search(title)]
    if filter_reason == "标题未含品牌名":
        return "竞品/泛品类(无品牌)" if "祛痘相关" in hits else "完全无关(无品牌)"
    if filter_reason == "标题未含品类关键词":
        return "有品牌无品类词"
    if filter_reason == "属于其他产品线":
        for name in ["眉毛增长", "睫毛增长", "护发育发", "染发盖白", "沐浴身体"]:
            if name in hits:
                return f"同品牌其他线-{name}"
        return "同品牌其他线-其他"
    return "相关-已保留" if not filter_reason else filter_reason


def summarize_filtered(items: list[dict]) -> list[dict]:
    groups: dict[str, list[int]] = defaultdict(list)
    for item in items:
        ct = classify(item.get("title", ""), item.get("filter_reason", ""))
        groups[ct].append(item.get("likes_count") or 0)
    out = []
    for ct, vals in groups.items():
        out.append({
            "content_type": ct,
            "count": len(vals),
            "total_likes": sum(vals),
            "median_likes": int(__import__("statistics").median(vals)) if vals else 0,
        })
    out.sort(key=lambda x: -x["count"])
    return out


def summarize_reasons(items: list[dict]) -> list[dict]:
    groups: dict[str, list[int]] = defaultdict(list)
    for item in items:
        reason = item.get("filter_reason", "未知")
        groups[reason].append(item.get("likes_count") or 0)
    out = []
    for reason, vals in groups.items():
        out.append({
            "reason": reason,
            "count": len(vals),
            "total_likes": sum(vals),
            "median_likes": int(__import__("statistics").median(vals)) if vals else 0,
        })
    out.sort(key=lambda x: -x["count"])
    return out
