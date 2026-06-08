"""仅为待回复评论记录浏览器位置，供回复时快速定位。"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from playwright.async_api import Page

from autodouyin import random_delay

from .browser_reply import (
    _FIND_COMMENT_SCROLLER_JS,
    _click_load_more_comments,
    _normalize_comment_text,
    _normalize_nickname,
    _nickname_variants,
    _scroll_comment_panel,
    _scroll_to_comments,
    _video_url,
)

_EXTRACT_COMMENT_ROWS_JS = """
() => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const rows = [
        ...document.querySelectorAll(
            '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]'
        ),
    ];
    const out = [];
    for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        if (!row.offsetParent) continue;
        const fullText = norm(row.innerText || '');
        if (!fullText || fullText.length < 2) continue;
        const lines = fullText.split('\\n').map(norm).filter(Boolean);
        let nickname = '';
        let text = '';
        if (lines.length >= 2) {
            nickname = lines[0];
            text = lines.slice(1).join(' ').replace(/^回复\\s*/, '').trim();
        } else {
            text = fullText;
        }
        out.push({
            domIndex: i,
            nickname,
            text: text.slice(0, 100),
            fullText: fullText.slice(0, 240),
        });
    }
    return out;
}
"""

_SCROLL_TO_POSITION_JS = """
(targetTop) => {
    const isPageRoot = (el) => !el || el === document.body || el === document.documentElement;
    const hasCommentItems = (el) => !!el?.querySelector?.(
        '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]'
    );
    const inCommentArea = (el) => !!el?.closest?.(
        '[data-e2e="feed-comment-list"], [data-e2e="comment-list"], '
        + '[class*="comment-mainContent"], [class*="CommentList"], [class*="comment-list"]'
    );
    const visit = (el, bonus, best) => {
        if (!el || !el.offsetParent || isPageRoot(el)) return best;
        const room = el.scrollHeight - el.clientHeight;
        if (room < 40) return best;
        if (!inCommentArea(el) && !hasCommentItems(el)) return best;
        const score = room + bonus;
        if (score > best.score) return { el, score };
        return best;
    };
    let best = { el: null, score: 0 };
    const listRoots = [
        ...document.querySelectorAll(
            '[data-e2e="feed-comment-list"], [data-e2e="comment-list"], '
            + '[class*="comment-mainContent"], [class*="CommentList"]'
        ),
    ];
    for (const root of listRoots) {
        best = visit(root, 8000, best);
        let node = root;
        for (let i = 0; i < 10 && node; i++) {
            best = visit(node, 5000, best);
            node = node.parentElement;
        }
    }
    if (!best.el) return false;
    best.el.scrollTop = Math.max(0, targetTop - 60);
    best.el.dispatchEvent(new Event('scroll', { bubbles: true }));
    return true;
}
"""


def _compact(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _row_matches_comment(comment: dict, row: dict) -> bool:
    nick = _normalize_nickname(comment.get("nickname", ""))
    text = _normalize_comment_text(comment.get("text", "")) or (comment.get("text") or "")
    row_nick = _normalize_nickname(row.get("nickname", ""))
    row_text = _normalize_comment_text(row.get("text", "")) or row.get("text", "")
    full = row.get("fullText", "") or ""

    if nick:
        variants = _nickname_variants(nick) or [nick]
        hay_full = row_nick + full
        if not any(v and (v == row_nick or v in hay_full) for v in variants):
            return False

    if not text:
        return bool(nick)

    probes = []
    for size in (40, 28, 18, 12):
        if len(text) >= size:
            probes.append(_compact(text[:size]))
    if not probes:
        probes.append(_compact(text))

    hay = _compact(row_text) + _compact(full)
    return any(p and p in hay for p in probes)


_COUNT_VISIBLE_COMMENTS_JS = """
() => {
    const tops = [
        ...document.querySelectorAll(
            '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]'
        ),
    ].filter((el) => el.offsetParent);
    const body = (document.body?.innerText || '').replace(/\\s+/g, '');
    const noMore = /暂时没有更多评论/.test(body);
    return { count: tops.length, noMore };
}
"""


async def hydrate_comment_list(
    page: Page,
    *,
    min_top_level: int = 18,
    max_rounds: int = 45,
) -> int:
    """滚动评论区，让虚拟列表加载足够多一级评论（默认只显示 3~5 条）。"""
    await _scroll_to_comments(page)
    await _click_load_more_comments(page)
    await random_delay(0.3, 0.5)

    last_count = 0
    stable = 0
    for rnd in range(max_rounds):
        stats = await page.evaluate(_COUNT_VISIBLE_COMMENTS_JS)
        count = int((stats or {}).get("count") or 0)
        no_more = bool((stats or {}).get("noMore"))

        if count >= min_top_level:
            print(f"  评论区已加载 {count} 条（目标>={min_top_level}）", flush=True)
            return count

        if count == last_count:
            stable += 1
            if stable % 3 == 2:
                await _click_load_more_comments(page)
            if stable >= 8 and no_more and count >= 6:
                print(f"  评论区已到底，当前可见 {count} 条", flush=True)
                return count
            if stable >= 12:
                break
        else:
            stable = 0

        last_count = count
        await _scroll_comment_panel(page, delta=650)
        await random_delay(0.18, 0.32)

    print(f"  评论区加载结束，当前可见 {last_count} 条", flush=True)
    return last_count


async def _wait_comment_panel_ready(page: Page, *, timeout_ms: int = 12000) -> bool:
    """等待视频页评论区渲染完成。"""
    markers = (
        '[data-e2e="comment-item"]',
        '[data-e2e="feed-comment-list"]',
        '[data-e2e="comment-list"]',
        '[class*="CommentList"]',
        '[data-e2e="comment-input"]',
    )
    for sel in markers:
        try:
            await page.locator(sel).first.wait_for(state="visible", timeout=timeout_ms)
            return True
        except Exception:
            continue
    return False


async def index_video_comment_positions(
    page: Page,
    video_url: str,
    comments: list[dict],
    *,
    max_scrolls: int = 50,
    skip_navigation: bool = False,
) -> list[dict]:
    """打开视频页，仅为给定评论列表记录 dom_index / scroll_top。"""
    top_level = [c for c in comments if not c.get("is_reply")]
    if not top_level:
        return comments

    url = _video_url(video_url)
    if skip_navigation:
        print(f"  记录位置（当前页）: {len(top_level)} 条")
    else:
        print(f"  记录待回复评论位置: {url}（{len(top_level)} 条）")
        await page.goto(url, wait_until="domcontentloaded")
    if not await _wait_comment_panel_ready(page):
        print("  评论区未加载，跳过位置记录")
        return comments
    await hydrate_comment_list(page, min_top_level=max(12, min(len(top_level) + 4, 30)))

    pending = {str(c.get("cid", "")): c for c in top_level if c.get("cid")}
    positions: dict[str, dict[str, Any]] = {}

    for scroll_i in range(max_scrolls + 1):
        scroller = await page.evaluate(_FIND_COMMENT_SCROLLER_JS)
        scroll_top = int((scroller or {}).get("scrollTop") or 0)
        rows = await page.evaluate(_EXTRACT_COMMENT_ROWS_JS)

        for row in rows:
            for cid, comment in list(pending.items()):
                if _row_matches_comment(comment, row):
                    positions[cid] = {
                        "dom_index": int(row.get("domIndex", 0)),
                        "scroll_top": scroll_top,
                    }
                    pending.pop(cid, None)
                    break

        if not pending:
            break
        if scroll_i < max_scrolls:
            if scroll_i % 8 == 7:
                await _click_load_more_comments(page)
            await _scroll_comment_panel(page, delta=700)
            await random_delay(0.2, 0.35)

    matched = len(positions)
    total = len(top_level)
    print(f"  位置已记录 {matched}/{total} 条")

    enriched: list[dict] = []
    for comment in comments:
        cid = str(comment.get("cid", ""))
        pos = positions.get(cid, {})
        row = {**comment}
        if "dom_index" in pos:
            row["dom_index"] = pos["dom_index"]
        if "scroll_top" in pos:
            row["scroll_top"] = pos["scroll_top"]
        enriched.append(row)
    return enriched


async def enrich_reply_targets_with_positions(
    page: Page,
    targets: list[dict],
    *,
    max_scrolls: int = 50,
) -> list[dict]:
    """分析完成后，仅为待回复评论按视频分组记录位置。"""
    if not targets:
        return targets

    by_video: dict[str, list[dict]] = defaultdict(list)
    for target in targets:
        url = target.get("video_url") or ""
        if not url and target.get("work_id"):
            url = f"https://www.douyin.com/video/{target['work_id']}"
        if url:
            by_video[url].append(target)

    print(f"\n为 {len(targets)} 条待回复评论记录位置（{len(by_video)} 个视频）…")
    cid_to_pos: dict[str, dict[str, Any]] = {}

    for url, video_targets in by_video.items():
        enriched = await index_video_comment_positions(
            page, url, video_targets, max_scrolls=max_scrolls
        )
        for row in enriched:
            cid = str(row.get("cid", ""))
            if cid:
                cid_to_pos[cid] = row

    out: list[dict] = []
    for target in targets:
        cid = str(target.get("cid", ""))
        pos_row = cid_to_pos.get(cid, {})
        row = {**target}
        for key in ("dom_index", "scroll_top", "list_index"):
            if pos_row.get(key) is not None:
                row[key] = pos_row[key]
        out.append(row)
    return out


async def prescroll_to_comment_position(
    page: Page,
    *,
    list_index: int | None = None,
    dom_index: int | None = None,
    scroll_top: int | None = None,
    skip_load_more: bool = False,
) -> None:
    """回复前按已存位置预滚动，减少边滑边找时间。"""
    if not skip_load_more:
        await _click_load_more_comments(page)
        await random_delay(0.3, 0.5)

    target = dom_index if dom_index is not None else list_index
    if target is not None and target > 0:
        steps = max(1, min(int(target) // 2 + 1, 25))
        print(f"  预滚动约 {steps} 次（index={target}）")
        for _ in range(steps):
            await _scroll_comment_panel(page, delta=500)
        await random_delay(0.35, 0.5)

    if scroll_top is not None and scroll_top > 0:
        moved = await page.evaluate(_SCROLL_TO_POSITION_JS, int(scroll_top))
        if moved:
            print(f"  预滚动到 scroll_top={scroll_top}")
            await random_delay(0.4, 0.6)
