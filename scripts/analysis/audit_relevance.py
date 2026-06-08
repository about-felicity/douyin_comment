"""审计品牌词搜索结果中的无关视频。"""
import json
import re
import statistics
from pathlib import Path

from project_paths import PIPELINE_OUTPUT_DIR, setup_sys_path

setup_sys_path()

BASE = PIPELINE_OUTPUT_DIR

BRAND_RULES = {
    "梵玢祛痘精华液": re.compile(r"梵玢|FBCY", re.I),
    "科熙本蓬松洗发水": re.compile(r"科熙本", re.I),
    "梵玢染发剂": re.compile(r"梵玢|FBCY", re.I),
}


def audit(keyword: str) -> None:
    items = json.loads((BASE / keyword / "01_metadata.json").read_text(encoding="utf-8"))
    likes = [x.get("likes_count") or 0 for x in items]
    print(f"=== {keyword} ===")
    print(f"  全部: {len(items)}条 总赞{sum(likes)} 中位{int(statistics.median(likes))}")
    pat = BRAND_RULES.get(keyword)
    if not pat:
        return
    rel = [x for x in items if pat.search(x.get("title", ""))]
    irr = [x for x in items if not pat.search(x.get("title", ""))]
    rel_likes = [x.get("likes_count") or 0 for x in rel]
    irr_likes = [x.get("likes_count") or 0 for x in irr]
    print(f"  标题含品牌: {len(rel)}条 总赞{sum(rel_likes)} 中位{int(statistics.median(rel_likes)) if rel_likes else 0}")
    print(f"  标题无品牌: {len(irr)}条 总赞{sum(irr_likes)} 中位{int(statistics.median(irr_likes)) if irr_likes else 0}")
    for t in sorted(irr, key=lambda x: -(x.get("likes_count") or 0))[:5]:
        lk = t.get("likes_count") or 0
        if lk:
            print(f"    无关高赞 {lk} | {t.get('account')} | {t.get('title','')[:80]}")


if __name__ == "__main__":
    for kw in ["梵玢祛痘精华液", "祛痘精华液", "科熙本蓬松洗发水", "蓬松洗发水", "梵玢染发剂", "染发剂"]:
        audit(kw)
