"""浏览器滚动抓取视频全部评论（含展开子回复）。"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import AsyncIterator, Callable
from typing import Any

from playwright.async_api import Page

from autodouyin import random_delay

from .browser_comment_index import _FIND_COMMENT_SCROLLER_JS, _wait_comment_panel_ready
from .browser_reply import (
    _click_load_more_comments,
    _expand_all_reply_threads,
    _normalize_comment_text,
    _normalize_nickname,
    _scroll_comment_panel,
    _scroll_to_comments,
    _split_merged_comment_text,
    _strip_comment_meta,
)

_MAX_SCROLL_ROUNDS = 100
_STABLE_ROUNDS = 4
_MIN_SCROLL_ROUNDS = 18

_EXTRACT_ALL_COMMENTS_JS = """
() => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const actionRe = /^(回复|分享|点赞|收藏|转发)$/;
    const expandRe = /展开.*回复|查看.*条回复|^\\d+条回复$|^——$/;
    const timeRe = /^(\\d+秒前|\\d+分钟前|\\d+小时前|\\d+天前|昨天|前天|\\d+月前|\\d{4}-\\d{2}-\\d{2})/;
    const countRe = /^\\d+(\\.\\d+)?万?$/;
    const regionRe = /^\\d+月前.*|^\\d+天前.*|^(北京|上海|广东|江苏|浙江|四川|山东|河南|河北|湖南|湖北|福建|安徽|辽宁|陕西|重庆|天津|云南|广西|山西|贵州|江西|黑龙江|吉林|内蒙古|新疆|甘肃|海南|宁夏|青海|西藏|香港|澳门|台湾)/;

    const parseRow = (el, isReply) => {
        const full = norm(el.innerText || '');
        if (!full || full.length < 2) return null;

        const lines = full.split('\\n').map(norm).filter(Boolean);
        const useful = [];
        for (const t of lines) {
            if (!t || actionRe.test(t) || expandRe.test(t) || timeRe.test(t)) continue;
            if (countRe.test(t) && t.length <= 8) continue;
            if (regionRe.test(t)) continue;
            if (t === '作者' || t === '置顶' || t === '∨' || t === '﹀') continue;
            useful.push(t);
        }
        if (!useful.length) return null;

        let nickname = useful[0] || '';
        let text = useful.slice(1).join(' ').replace(/^回复\\s*/, '').trim();
        text = text.replace(/\\s*(回复|分享)\\s*\\d*\\s*$/, '').trim();
        if (!text) {
            if (nickname.length > 40) {
                text = nickname;
                nickname = '';
            } else if (isReply && nickname) {
                text = nickname;
                nickname = '';
            } else {
                return null;
            }
        }
        return {
            nickname: nickname.slice(0, 80),
            text: text.slice(0, 500),
            isReply: !!isReply,
        };
    };

    const pushRow = (out, seen, row, domIndex) => {
        const key = `${row.nickname}|||${row.text}|||${row.isReply ? '1' : '0'}`;
        if (seen.has(key)) return domIndex;
        seen.add(key);
        out.push({ ...row, domIndex });
        return domIndex + 1;
    };

    const topSel = '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]';
    const subSel = '[class*="reply-item"], [class*="ReplyItem"], [class*="sub-comment"], [class*="SubComment"]';

    const isTopLevel = (el) => {
        let p = el.parentElement;
        while (p) {
            if (p !== el && p.matches(topSel)) return false;
            p = p.parentElement;
        }
        return true;
    };

    const out = [];
    const seen = new Set();
    let domIndex = 0;
    const tops = [...document.querySelectorAll(topSel)].filter(isTopLevel);
    for (const top of tops) {
        if (!top.offsetParent) continue;
        const row = parseRow(top, false);
        if (row) domIndex = pushRow(out, seen, row, domIndex);

        for (const sub of top.querySelectorAll(subSel)) {
            if (!sub.offsetParent || sub === top) continue;
            const subRow = parseRow(sub, true);
            if (subRow) domIndex = pushRow(out, seen, subRow, domIndex);
        }
    }
    return out;
}
"""

_COUNT_DOM_COMMENTS_JS = """
() => {
    const topSel = '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]';
    const isTopLevel = (el) => {
        let p = el.parentElement;
        while (p) {
            if (p !== el && p.matches(topSel)) return false;
            p = p.parentElement;
        }
        return true;
    };
    const tops = [...document.querySelectorAll(topSel)].filter(isTopLevel);
    const subs = document.querySelectorAll(
        '[class*="reply-item"], [class*="ReplyItem"], [class*="sub-comment"], [class*="SubComment"]'
    );
    const expandBtns = [...document.querySelectorAll('span, div, button, p')].filter((el) => {
        if (!el.offsetParent) return false;
        const t = (el.innerText || '').replace(/\\s+/g, '');
        return /展开\\d+条回复/.test(t) && !t.includes('收起') && t.length <= 22;
    });
    let visibleTops = 0;
    for (const el of tops) if (el.offsetParent) visibleTops += 1;
    return {
        tops: tops.length,
        visibleTops,
        subs: subs.length,
        expandPending: expandBtns.length,
    };
}
"""


def _make_dom_cid(work_id: str, nickname: str, text: str, is_reply: bool) -> str:
    raw = f"{work_id}:{nickname}:{text}:{'reply' if is_reply else 'top'}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:18]


def _split_scraped_nick_text(nick: str, text: str) -> tuple[str, str]:
    """抓取时 DOM 常把昵称和正文合并，拆开后便于回复定位。"""
    nick = _normalize_nickname(nick)
    text = _strip_comment_meta((text or "").strip())
    if not nick and text:
        infer_nick, infer_text = _split_merged_comment_text(text)
        if infer_nick:
            return infer_nick, infer_text
    if not text and nick:
        infer_nick, infer_text = _split_merged_comment_text(nick)
        if infer_text:
            return infer_nick or nick, infer_text
        if len(nick) > 40:
            return "", nick
    if nick and text.startswith(f"{nick}..."):
        text = text.split("...", 1)[-1].strip()
    return nick, text


def _row_to_comment(
    row: dict,
    *,
    work_id: str,
    list_index: int,
    scroll_top: int = 0,
) -> dict | None:
    nick, text = _split_scraped_nick_text(
        row.get("nickname", ""), row.get("text") or ""
    )
    if not text:
        return None
    is_reply = bool(row.get("isReply"))
    dom_index = int(row.get("domIndex", list_index))
    return {
        "cid": _make_dom_cid(work_id, nick, text, is_reply),
        "parent_cid": "" if is_reply else "0",
        "is_reply": is_reply,
        "text": text,
        "digg_count": 0,
        "reply_count": 0,
        "create_time": 0,
        "create_time_str": "",
        "nickname": nick,
        "uid": "",
        "sec_uid": "",
        "user_id": "",
        "avatar": "",
        "ip_label": "",
        "reply_to_username": "",
        "is_hot": False,
        "list_index": list_index,
        "dom_index": dom_index,
        "scroll_top": scroll_top,
        "source": "browser_dom",
    }


def _rows_to_comments(rows: list[dict], *, work_id: str, scroll_top: int = 0) -> list[dict]:
    comments: list[dict] = []
    for i, row in enumerate(rows):
        c = _row_to_comment(row, work_id=work_id, list_index=i, scroll_top=scroll_top)
        if c:
            comments.append(c)
    return comments


async def prepare_video_comment_page(
    page: Page, video_url: str, *, hydrate: bool = True
) -> bool:
    url = video_url.strip()
    if not url:
        return False
    await page.goto(url, wait_until="domcontentloaded")
    await _scroll_to_comments(page)
    if not await _wait_comment_panel_ready(page, timeout_ms=15000):
        print("  评论区未加载")
        return False
    if hydrate:
        from douyin_scraper.browser_comment_index import hydrate_comment_list

        await hydrate_comment_list(page, min_top_level=20)
    return True


async def extract_comments_from_current_page(
    page: Page, *, work_id: str = ""
) -> list[dict]:
    """从当前视频页 DOM 提取评论（API 失败时的兜底）。"""
    from douyin_scraper.browser_comment_index import hydrate_comment_list

    await hydrate_comment_list(page, min_top_level=25)
    scroller = await page.evaluate(_FIND_COMMENT_SCROLLER_JS)
    scroll_top = int((scroller or {}).get("scrollTop") or 0)
    rows = await page.evaluate(_EXTRACT_ALL_COMMENTS_JS)
    comments: list[dict] = []
    seen: set[str] = set()
    for i, row in enumerate(rows):
        key = (
            f"{row.get('nickname', '')}|||{row.get('text', '')}|||"
            f"{'1' if row.get('isReply') else '0'}"
        )
        if key in seen:
            continue
        seen.add(key)
        c = _row_to_comment(row, work_id=work_id, list_index=i, scroll_top=scroll_top)
        if c:
            comments.append(c)
    top = sum(1 for c in comments if not c.get("is_reply"))
    print(f"  浏览器兜底: {len(comments)} 条（一级 {top}）", flush=True)
    return comments


async def iter_video_comments(
    page: Page,
    video_url: str,
    *,
    work_id: str = "",
    max_scroll_rounds: int = _MAX_SCROLL_ROUNDS,
    should_stop: Callable[[], bool] | None = None,
) -> AsyncIterator[dict]:
    """滚动评论区，每发现一条新评论立即 yield（含 dom_index / scroll_top）。"""
    url = video_url.strip()
    if not url:
        return
    if not work_id:
        m = re.search(r"/video/(\d+)", url)
        work_id = m.group(1) if m else ""

    if not await prepare_video_comment_page(page, url):
        return

    seen_keys: set[str] = set()
    seen_cids: set[str] = set()
    list_index = 0
    prev_count = 0
    stable = 0

    for rnd in range(max_scroll_rounds):
        if should_stop and should_stop():
            return

        expanded = 0
        if rnd == 0 or rnd % 2 == 0:
            expanded = await _expand_all_reply_threads(
                page, near_only=False, max_rounds=3, max_per_round=50
            )
            if expanded > 0:
                stable = 0
                await asyncio.sleep(0.7)
        elif rnd % 10 == 3:
            print(f"  滚动第 {rnd + 1} 轮，已发现 {len(seen_keys)} 条…", flush=True)
        clicked_more = await _click_load_more_comments(page)
        await _scroll_comment_panel(page, delta=1100)
        await asyncio.sleep(0.55 if clicked_more else 0.4)

        scroller = await page.evaluate(_FIND_COMMENT_SCROLLER_JS)
        scroll_top = int((scroller or {}).get("scrollTop") or 0)
        rows = await page.evaluate(_EXTRACT_ALL_COMMENTS_JS)
        new_in_round = 0
        for row in rows:
            key = (
                f"{row.get('nickname', '')}|||{row.get('text', '')}|||"
                f"{'1' if row.get('isReply') else '0'}"
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            comment = _row_to_comment(
                row, work_id=work_id, list_index=list_index, scroll_top=scroll_top
            )
            if not comment:
                continue
            cid = str(comment.get("cid", ""))
            if cid and cid in seen_cids:
                continue
            if cid:
                seen_cids.add(cid)
            list_index += 1
            new_in_round += 1
            yield comment
            if should_stop and should_stop():
                return

        count = len(seen_keys)
        if rnd % 8 == 7 or (count <= 12 and rnd % 4 == 3):
            dom_stats = await page.evaluate(_COUNT_DOM_COMMENTS_JS)
            print(
                f"  逐条抓取… {rnd + 1}/{max_scroll_rounds}，已发现 {count} 条"
                f" | DOM一级={dom_stats.get('visibleTops', 0)}/{dom_stats.get('tops', 0)}"
                f" 子回复={dom_stats.get('subs', 0)}"
                f" 待展开={dom_stats.get('expandPending', 0)}",
                flush=True,
            )
        if new_in_round == 0:
            stable += 1
        else:
            stable = 0
        if stable >= _STABLE_ROUNDS and rnd + 1 >= _MIN_SCROLL_ROUNDS:
            print(
                f"  评论增长已稳定 {stable} 轮（已滚 {rnd + 1} 轮），进入收尾扫描…",
                flush=True,
            )
            break

    if should_stop and should_stop():
        return
    print("  阶段1收尾：最终展开子回复并补扫…", flush=True)
    await _expand_all_reply_threads(page, near_only=False, max_rounds=3, max_per_round=60)
    scroller = await page.evaluate(_FIND_COMMENT_SCROLLER_JS)
    scroll_top = int((scroller or {}).get("scrollTop") or 0)
    rows = await page.evaluate(_EXTRACT_ALL_COMMENTS_JS)
    for row in rows:
        key = (
            f"{row.get('nickname', '')}|||{row.get('text', '')}|||"
            f"{'1' if row.get('isReply') else '0'}"
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        comment = _row_to_comment(
            row, work_id=work_id, list_index=list_index, scroll_top=scroll_top
        )
        if not comment:
            continue
        cid = str(comment.get("cid", ""))
        if cid and cid in seen_cids:
            continue
        if cid:
            seen_cids.add(cid)
        list_index += 1
        yield comment
        if should_stop and should_stop():
            return


async def scrape_video_comments_full(
    page: Page,
    video_url: str,
    *,
    work_id: str = "",
    max_scroll_rounds: int = _MAX_SCROLL_ROUNDS,
) -> list[dict]:
    """打开视频页，滚动+展开，尽量抓全评论区可见评论。"""
    comments: list[dict] = []
    async for comment in iter_video_comments(
        page, video_url, work_id=work_id, max_scroll_rounds=max_scroll_rounds
    ):
        comments.append(comment)
    top = sum(1 for c in comments if not c.get("is_reply"))
    replies = len(comments) - top
    print(f"  浏览器抓全: {len(comments)} 条（一级 {top} + 子回复 {replies}）")
    return comments


async def scrape_videos_comments_full(
    page: Page,
    videos: list[dict],
    *,
    on_progress: Any | None = None,
    video_sleep_range: tuple[float, float] = (2.0, 3.5),
) -> tuple[list[dict], list[dict]]:
    """批量用浏览器抓全多个视频的评论。"""
    items: list[dict] = []
    all_comments: list[dict] = []

    for index, video in enumerate(videos, 1):
        if on_progress:
            on_progress(index, len(videos), video)

        work_id = str(video.get("work_id", ""))
        url = video.get("work_url") or f"https://www.douyin.com/video/{work_id}"
        item: dict[str, Any] = {
            "video": video,
            "comments": [],
            "fetched_comment_count": 0,
            "scrape_mode": "browser_full",
        }
        try:
            comments = await scrape_video_comments_full(
                page, url, work_id=work_id
            )
            item["comments"] = comments
            item["fetched_comment_count"] = len(comments)
            for comment in comments:
                all_comments.append(
                    {
                        **comment,
                        "work_id": work_id,
                        "video_title": video.get("title", ""),
                        "video_nickname": video.get("nickname", ""),
                        "video_url": url,
                    }
                )
        except Exception as exc:
            item["error"] = str(exc)
            print(f"  ✗ 浏览器抓全失败: {exc}")

        items.append(item)
        if index < len(videos):
            await random_delay(*video_sleep_range)

    return items, all_comments
