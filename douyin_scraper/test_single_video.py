"""单视频测试：登录检查 → 浏览器抓评论 → 规则分析 → 保存结果。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from project_paths import setup_sys_path

setup_sys_path()

VIDEO = "https://www.douyin.com/video/7639715910606327466"
KEYWORD = "祛痘精华液"


async def main() -> int:
    from douyin_scraper.browser_comments import scrape_video_comments_full
    from douyin_scraper.browser_session import open_browser_session
    from douyin_scraper.comment_agent import (
        analyze_comments,
        load_brand_profile,
        pick_reply_targets,
        save_analysis,
    )

    print("=== 单视频测试 ===")
    print(f"视频: {VIDEO}")
    print(f"品类: {KEYWORD}")

    session = await open_browser_session(headless=False)
    try:
        print("\n[1/3] 浏览器抓评论（已检查登录状态）...")
        comments = await scrape_video_comments_full(session.page, VIDEO)
    finally:
        await session.close()

    if not comments:
        print("未抓到评论，测试失败")
        return 1

    top = [c for c in comments if not c.get("is_reply")]
    print(f"抓到 {len(comments)} 条（一级 {len(top)}）")

    print("\n[2/3] 规则分析（无 LLM）...")
    profile = load_brand_profile(KEYWORD)
    analyses = analyze_comments(
        comments,
        KEYWORD,
        profile=profile,
        use_llm=False,
        semantic_rescue=False,
    )
    targets = pick_reply_targets(
        analyses, min_score=0.45, max_per_video=50, limit=10
    )
    should = [a for a in analyses if a.get("should_reply")]
    print(f"分析完成: 候选 {len(should)} 条, 筛选目标 {len(targets)} 条")

    print("\n[3/3] 预览前 5 条可回复:")
    for i, t in enumerate(targets[:5], 1):
        nick = t.get("nickname", "")
        text = (t.get("text") or "")[:40]
        intent = t.get("intent_type", "")
        reply = t.get("reply_text", "")
        print(f"  {i}. [{intent}] {nick}: {text}")
        print(f"     -> {reply}")

    data = {
        "keyword": KEYWORD,
        "video": {"work_url": VIDEO, "work_id": VIDEO.split("/")[-1]},
        "comments": comments,
        "targets": targets,
    }
    saved = save_analysis(data, analyses, keyword=KEYWORD, profile=profile)
    print(f"\n已保存分析: {saved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
