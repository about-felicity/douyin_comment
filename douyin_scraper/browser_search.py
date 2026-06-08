"""通过浏览器搜索抖音视频（API 搜索失效时的备选方案）。"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from project_paths import setup_sys_path

setup_sys_path()

from autodouyin import (  # noqa: E402
    CLIPBOARD_HOOK_SCRIPT,
    VIDEO_ID_RE,
    ensure_logged_in,
    load_cookies,
    prepare_browser_session,
    random_delay,
    save_cookies,
    search_keyword_with_retry,
)
from playwright.async_api import Page, async_playwright  # noqa: E402

from douyin_scraper.browser_session import BrowserSession  # noqa: E402

BASE_URL = "https://www.douyin.com"


def _parse_likes_count(raw: str) -> int | None:
    if not raw:
        return None
    text = raw.strip().replace(",", "")
    try:
        if "万" in text:
            return int(float(text.replace("万", "")) * 10000)
        if "w" in text.lower():
            return int(float(text.lower().replace("w", "")) * 10000)
        return int(text)
    except ValueError:
        return None


def _looks_like_like_count(text: str) -> bool:
    return bool(re.fullmatch(r"[\d.,]+[万wW]?", (text or "").strip()))


def _to_video_info(row: dict) -> dict:
    vid = row["video_id"]
    title = (row.get("title") or "").strip()
    likes_display = (row.get("likes") or "").strip()
    if title and _looks_like_like_count(title):
        title = ""
    return {
        "work_id": vid,
        "work_url": f"{BASE_URL}/video/{vid}",
        "work_type": "视频",
        "title": title,
        "desc": title,
        "likes_display": likes_display,
        "topics": [],
        "digg_count": row.get("likes_count") or 0,
        "comment_count": 0,
        "collect_count": 0,
        "share_count": 0,
        "play_count": 0,
        "nickname": (row.get("account") or "").lstrip("@"),
        "user_id": "",
        "search_source": "browser",
    }


async def _collect_search_videos(page: Page, *, num: int) -> list[dict]:
    seen: dict[str, dict] = {}
    stable_rounds = 0

    while len(seen) < num and stable_rounds < 8:
            raw = await page.evaluate(
                """
                () => {
                    const seenVideo = new Set();
                    const items = [];
                    const pickCard = (el) => {
                        let node = el;
                        for (let i = 0; i < 8 && node; i++) {
                            if (node.matches?.('[data-e2e="search-video-item"], [data-e2e="search-card-video"], li, div')) return node;
                            node = node.parentElement;
                        }
                        return el.parentElement || el;
                    };
                    const isLikeCount = (t) => /^[\\d.,]+[万wW]?$/.test((t || '').trim());
                    const parseLikes = (card) => {
                        const l = card.querySelector('[data-e2e="video-like-count"], .like, .count');
                        return (l?.textContent || '').trim();
                    };
                    const parseName = (card) => {
                        const n = card.querySelector('[data-e2e="search-card-user-name"], .author, .name');
                        return (n?.textContent || '').trim();
                    };
                    const parseTitle = (card) => {
                        const preferred = card.querySelector('[data-e2e="search-card-title"]');
                        if (preferred) {
                            const t = (preferred.textContent || '').trim();
                            if (t && !isLikeCount(t)) return t;
                        }
                        const likes = parseLikes(card);
                        const name = parseName(card);
                        let best = '';
                        for (const el of card.querySelectorAll('span, p, div')) {
                            const t = (el.textContent || '').trim();
                            if (!t || t.length < 4) continue;
                            if (t === likes || t === name) continue;
                            if (isLikeCount(t)) continue;
                            if (t === '合集' || t === '直播中') continue;
                            if (t.length > best.length) best = t.slice(0, 120);
                        }
                        return best;
                    };
                    const root = document.querySelector('[data-e2e="search-result"]') || document.querySelector('main') || document.body;
                    const push = (card, vhref) => {
                        if (!vhref || seenVideo.has(vhref)) return;
                        seenVideo.add(vhref);
                        items.push({
                            videoHref: vhref,
                            accountName: parseName(card),
                            title: parseTitle(card),
                            likes: parseLikes(card),
                        });
                    };
                    root.querySelectorAll('[data-e2e="search-video-item"], [data-e2e="search-card-video"]').forEach((card) => {
                        const videoA = card.querySelector('a[href*="/video/"]');
                        if (videoA) push(card, videoA.href || videoA.getAttribute('href'));
                    });
                    root.querySelectorAll('a[href*="/video/"]').forEach((videoA) => {
                        push(pickCard(videoA), videoA.href || videoA.getAttribute('href'));
                    });
                    return { items, count: seenVideo.size };
                }
                """
            )

            before = len(seen)
            for row in raw.get("items", []):
                if len(seen) >= num:
                    break
                href = row.get("videoHref", "")
                match = VIDEO_ID_RE.search(href)
                if not match:
                    continue
                vid = match.group(1)
                if vid in seen:
                    continue
                account = (row.get("accountName") or "").strip()
                if account and not account.startswith("@"):
                    account = "@" + account
                likes_raw = (row.get("likes") or "").strip()
                seen[vid] = {
                    "video_id": vid,
                    "link": f"{BASE_URL}/video/{vid}",
                    "title": (row.get("title") or "").strip(),
                    "account": account,
                    "likes": likes_raw,
                    "likes_count": _parse_likes_count(likes_raw),
                }

            print(f"  已收集 {len(seen)}/{num} 个视频")
            if len(seen) >= num:
                break
            if len(seen) == before:
                stable_rounds += 1
            else:
                stable_rounds = 0

            await page.mouse.wheel(0, 1600)
            await asyncio.sleep(0.5)

    return [_to_video_info(seen[vid]) for vid in list(seen.keys())[:num]]


async def browser_search(
    keyword: str,
    *,
    num: int = 10,
    headless: bool = False,
    session: BrowserSession | None = None,
    keep_open: bool = False,
) -> list[dict]:
    """用 Playwright 搜索并返回限定数量的视频列表。可传入已有 session 并保持浏览器不关闭。"""
    keyword = keyword.strip()
    if not keyword:
        return []

    owns_session = session is None
    if owns_session:
        from douyin_scraper.browser_session import open_browser_session

        session = await open_browser_session(headless=headless)

    page = session.page
    print(f"浏览器搜索: {keyword}")
    await search_keyword_with_retry(page, keyword)

    videos = await _collect_search_videos(page, num=num)

    if keep_open:
        return videos

    if owns_session:
        await session.close()
    else:
        await save_cookies(session.context)

    return videos


def browser_search_sync(
    keyword: str,
    *,
    num: int = 10,
    headless: bool = False,
    session: BrowserSession | None = None,
    keep_open: bool = False,
) -> list[dict]:
    import asyncio

    try:
        asyncio.get_running_loop()
        raise RuntimeError(
            "browser_search_sync 不能在异步流程中调用，请改用 await browser_search(...)"
        )
    except RuntimeError as exc:
        if "browser_search_sync" in str(exc):
            raise

    return asyncio.run(
        browser_search(
            keyword,
            num=num,
            headless=headless,
            session=session,
            keep_open=keep_open,
        )
    )
