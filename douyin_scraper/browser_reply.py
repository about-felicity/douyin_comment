"""通过浏览器自动发表评论 / 回复评论。"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from project_paths import setup_sys_path

setup_sys_path()

from autodouyin import (  # noqa: E402
    CLIPBOARD_HOOK_SCRIPT,
    ensure_logged_in,
    load_cookies,
    on_page_navigated,
    prepare_browser_session,
    random_delay,
    save_cookies,
)
from douyin_scraper.parser import extract_aweme_id  # noqa: E402
from playwright.async_api import Error as PlaywrightError, Page, async_playwright  # noqa: E402

BASE_URL = "https://www.douyin.com"
PROGRESS_FILE = _ROOT / "outputs" / "douyin_scraper" / "replied_cids.txt"

COMMENT_INPUT_SELECTORS = [
    '[data-e2e="comment-input"] div[contenteditable="true"]',
    '[data-e2e="comment-input"] textarea',
    'div[contenteditable="true"][data-e2e="comment-input"]',
    '[data-e2e="reply-input"] div[contenteditable="true"]',
    '[class*="reply"] div[contenteditable="true"]',
    'div.public-DraftEditor-content',
    'div[contenteditable="true"]',
    'textarea[placeholder*="评论"]',
    'textarea[placeholder*="说点什么"]',
    'textarea[placeholder*="回复"]',
]

POST_BUTTON_SELECTORS = [
    '[data-e2e="comment-post"]',
    '[data-e2e="reply-post"]',
    '[data-e2e="comment-input"] [data-e2e="comment-post"]',
    'button:has-text("发布")',
    'button:has-text("发送")',
    '[class*="post"][class*="btn"]',
]

_FIND_INLINE_REPLY_EDITOR_JS = """
({ nickname, textMatch }) => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const nick = norm(nickname);
    const matchText = norm(textMatch);
    const scoreRow = (rowText) => {
        const row = norm(rowText);
        if (!row) return 0;
        let score = 0;
        if (nick) {
            if (!row.includes(nick)) return 0;
            score += 20;
        }
        if (matchText) {
            const short = matchText.slice(0, Math.min(40, matchText.length));
            if (nick && row.includes(nick) && row.includes(matchText)) score += 100;
            else if (matchText.length >= 12 && row.includes(matchText)) score += 100;
            else if (short.length >= 10 && row.includes(short)) score += 60;
            else if (matchText.length >= 2 && row.includes(matchText)) score += 40;
            else return 0;
        } else if (!nick) return 0;
        return score;
    };

    const main = document.querySelector('[data-e2e="comment-input"]');
    const isMain = (el) => main && main.contains(el);
    const active = document.activeElement;
    if (active?.getAttribute?.('contenteditable') === 'true' && !isMain(active)) {
        let node = active.parentElement;
        for (let i = 0; i < 10 && node; i++) {
            if (scoreRow(node.innerText || '') > 0) return active;
            node = node.parentElement;
        }
    }

    const rows = [
        ...document.querySelectorAll('[data-e2e="comment-item"], [class*="CommentItem"]'),
    ];
    let best = null;
    let bestScore = 0;
    for (const row of rows) {
        const s = scoreRow(row.innerText || '');
        if (s <= bestScore) continue;
        const eds = [...row.querySelectorAll('div[contenteditable="true"]')].filter(
            (el) => el.offsetParent && !isMain(el)
        );
        if (eds.length) {
            bestScore = s;
            best = eds[eds.length - 1];
        }
    }
    if (best) return best;

    const editors = [...document.querySelectorAll('div[contenteditable="true"]')].filter(
        (el) => el.offsetParent && !isMain(el)
    );
    return editors.length ? editors[editors.length - 1] : null;
}
"""

_PICK_INLINE_SEND_BTN_JS = """
(editor) => {
    if (!editor) return null;
    const editorRect = editor.getBoundingClientRect();
    const rowCenterY = (editorRect.top + editorRect.bottom) / 2;

    const isToolbarIcon = (el) => {
        if (!el?.offsetParent || el === editor || editor.contains(el)) return false;
        const rect = el.getBoundingClientRect();
        if (rect.width < 18 || rect.height < 18 || rect.width > 80 || rect.height > 80) return false;
        if (Math.abs((rect.top + rect.bottom) / 2 - rowCenterY) > 40) return false;
        if (rect.left < editorRect.left + editorRect.width * 0.15) return false;
        return !!(el.querySelector('svg') || el.querySelector('img') || el.tagName === 'BUTTON');
    };

    const scoreSend = (el) => {
        if (!isToolbarIcon(el)) return -1;
        const rect = el.getBoundingClientRect();
        let score = rect.right;
        const style = getComputedStyle(el);
        const bg = (style.backgroundColor || '') + (style.background || '');
        const radius = parseFloat(style.borderRadius) || 0;
        const cls = String(el.className || '').toLowerCase();
        const aria = String(el.getAttribute('aria-label') || '').toLowerCase();
        const e2e = String(el.getAttribute('data-e2e') || '').toLowerCase();
        const txt = (el.innerText || '').trim();
        const svg = el.querySelector('svg');
        const w = rect.width;
        const h = rect.height;
        const round = radius >= Math.min(w, h) * 0.28;

        if (e2e.includes('comment-post') || e2e.includes('reply-post')) score += 5000;
        if (/发送|发布/.test(txt) || /send|post/.test(aria)) score += 2000;
        if (round && w >= 30 && w <= 68 && h >= 28) score += 1200;
        if (/254|255,\\s*44|255,\\s*58|242,\\s*20|fe2c55|ff2c55|rgb\\(254,\\s*44/i.test(bg)) score += 1800;

        // 惩罚 @ / 表情（在发送钮左侧）
        if (/emoji|表情|mention|at-icon|@/i.test(aria + cls + e2e)) score -= 2500;
        if (svg && w <= 46 && h <= 46 && !round) score -= 1500;
        if (svg && w < 34 && h < 34) score -= 900;

        return score;
    };

    let best = null;
    let bestScore = -1;
    let rowIcons = [];
    let node = editor.parentElement;
    for (let depth = 0; depth < 12 && node; depth++) {
        const preferred = node.querySelector('[data-e2e="comment-post"], [data-e2e="reply-post"]');
        if (preferred?.offsetParent) {
            best = preferred;
            bestScore = 9999;
            break;
        }

        const icons = [...node.querySelectorAll('button, div, span, a')].filter(isToolbarIcon);
        if (icons.length >= 2) {
            rowIcons = icons;
        }
        for (const el of icons) {
            const s = scoreSend(el);
            if (s > bestScore) {
                bestScore = s;
                best = el;
            }
        }
        if (bestScore >= 4000) break;
        node = node.parentElement;
    }

    // 同一行有多个图标时，发送钮在最右侧（@ → 表情 → 红圈发送）
    if (rowIcons.length >= 2) {
        rowIcons.sort(
            (a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right
        );
        const rightmost = rowIcons[0];
        const rr = rightmost.getBoundingClientRect();
        const rs = scoreSend(rightmost);
        if (rs >= 0 && (!best || rr.right >= best.getBoundingClientRect().right - 4)) {
            best = rightmost;
            bestScore = Math.max(bestScore, rs + 800);
        }
    }

    if (!best || bestScore < 0) return null;
    const r = best.getBoundingClientRect();
    const looksLikeEmoji =
        bestScore < 3500 &&
        !!best.querySelector('svg') &&
        r.width <= 46 &&
        !/comment-post|reply-post/i.test(String(best.getAttribute('data-e2e') || ''));
    const clickX = looksLikeEmoji ? r.right + 26 : r.left + r.width / 2;
    return {
        el: best,
        x: clickX,
        y: r.top + r.height / 2,
        score: bestScore,
        right: r.right,
        looksLikeEmoji,
    };
}
"""

_FIND_RED_SEND_BTN_JS = """
(editor) => {
    if (!editor) return null;
    const editorRect = editor.getBoundingClientRect();
    const rowCenterY = (editorRect.top + editorRect.bottom) / 2;

    const isRedCircle = (el) => {
        if (!el?.offsetParent || el === editor || editor.contains(el)) return false;
        const rect = el.getBoundingClientRect();
        if (rect.width < 24 || rect.height < 24 || rect.width > 60 || rect.height > 60) return false;
        if (Math.abs((rect.top + rect.bottom) / 2 - rowCenterY) > 48) return false;
        if (rect.left < editorRect.left + 40) return false;

        const style = getComputedStyle(el);
        const bg = (style.backgroundColor || '') + (style.background || '');
        const radius = parseFloat(style.borderRadius) || 0;
        const round = radius >= Math.min(rect.width, rect.height) * 0.32;
        const red = /254,\\s*44|255,\\s*44|255,\\s*58|242,\\s*20|fe2c55|ff2c55|rgb\\(254,\\s*44/i.test(bg);
        const e2e = String(el.getAttribute('data-e2e') || '').toLowerCase();
        if (e2e.includes('comment-post') || e2e.includes('reply-post')) return true;
        return round && red;
    };

    let node = editor.parentElement;
    for (let depth = 0; depth < 10 && node; depth++) {
        const hits = [...node.querySelectorAll('button, div, span, a')].filter(isRedCircle);
        if (hits.length) {
            hits.sort((a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right);
            return hits[0];
        }
        node = node.parentElement;
    }
    return null;
}
"""

_REPLY_SEND_POSITION_JS = """
(editor) => {
    if (!editor) return null;
    const editorRect = editor.getBoundingClientRect();
    let node = editor.parentElement;
    for (let depth = 0; depth < 8 && node; depth++) {
        const rect = node.getBoundingClientRect();
        if (rect.width > editorRect.width * 1.1 && rect.height <= editorRect.height * 2.2) {
            return {
                x: rect.right - 22,
                y: rect.top + rect.height / 2,
                source: 'container-right',
            };
        }
        node = node.parentElement;
    }
    return {
        x: editorRect.right + 48,
        y: (editorRect.top + editorRect.bottom) / 2,
        source: 'editor-offset',
    };
}
"""

_FIND_MAIN_SEND_BTN_JS = """
() => {
    const box = document.querySelector('[data-e2e="comment-input"]');
    if (!box) return null;

    const preferred = box.querySelector('[data-e2e="comment-post"], [data-e2e="reply-post"]');
    if (preferred && preferred.offsetParent) return preferred;

    const candidates = [...box.querySelectorAll('button, div, span, a')].filter((el) => {
        if (!el.offsetParent) return false;
        const rect = el.getBoundingClientRect();
        const hasSvg = !!el.querySelector('svg');
        return hasSvg && rect.width > 0 && rect.width <= 72 && rect.height <= 72;
    });
    if (!candidates.length) return null;
    candidates.sort((a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right);
    return candidates[0];
}
"""

_INLINE_REPLY_JS = """
({ nickname, textMatch }) => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const nick = norm(nickname);
    const matchText = norm(textMatch);
    const scoreRow = (rowText) => {
        const row = norm(rowText);
        if (!row) return 0;
        let score = 0;
        if (nick) {
            if (!row.includes(nick)) return 0;
            score += 20;
        }
        if (matchText) {
            const short = matchText.slice(0, Math.min(40, matchText.length));
            if (nick && row.includes(nick) && row.includes(matchText)) score += 100;
            else if (matchText.length >= 12 && row.includes(matchText)) score += 100;
            else if (short.length >= 10 && row.includes(short)) score += 60;
            else if (matchText.length >= 2 && row.includes(matchText)) score += 40;
            else return 0;
        } else if (!nick) return 0;
        return score;
    };

    const main = document.querySelector('[data-e2e="comment-input"]');
    const inMain = (el) => !!(main && main.contains(el));

    const pickContainer = (editor) => {
        let best = editor.parentElement;
        let bestScore = 0;
        let node = editor.parentElement;
        for (let i = 0; i < 10 && node; i++) {
            const s = scoreRow(node.innerText || '');
            if (s > bestScore) {
                bestScore = s;
                best = node;
            }
            node = node.parentElement;
        }
        return bestScore > 0 ? best : (editor.parentElement?.parentElement || editor.parentElement);
    };

    const editors = [...document.querySelectorAll('div[contenteditable="true"], textarea')];
    const visible = editors.filter((el) => el.offsetParent && !inMain(el));
    if (!visible.length) return null;

    let editor = visible.find((el) => document.activeElement === el) || visible[visible.length - 1];
    let bestScore = 0;
    for (const el of visible) {
        const container = pickContainer(el);
        const s = scoreRow(container?.innerText || '');
        if (s > bestScore) {
            bestScore = s;
            editor = el;
        }
    }

    const container = pickContainer(editor);
    const findSend = (root) => {
        if (!root) return null;
        const items = [...root.querySelectorAll('button, div, span, a')];
        const scored = items.map((el) => {
            if (!el.offsetParent || !el.querySelector('svg')) return null;
            const rect = el.getBoundingClientRect();
            if (rect.width < 18 || rect.width > 72 || rect.height < 18) return null;
            const style = getComputedStyle(el);
            const bg = style.backgroundColor || '';
            const radius = parseFloat(style.borderRadius) || 0;
            let score = rect.right;
            if (radius >= rect.width / 4) score += 200;
            if (/254|255,\\s*44|255,\\s*58|242,\\s*20|fe2c/i.test(bg + (el.className || ''))) score += 500;
            if ((el.className || '').toLowerCase().includes('post')) score += 300;
            return { el, score };
        }).filter(Boolean);
        scored.sort((a, b) => b.score - a.score);
        return scored[0]?.el || null;
    };

    return { editor, sendBtn: findSend(container) || findSend(editor.parentElement) };
}
"""

BROWSER_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-sandbox",
    "--disable-save-password-bubble",
]


def _video_url(url_or_id: str) -> str:
    text = (url_or_id or "").strip()
    if text.startswith("http"):
        return text.split("?")[0]
    return f"{BASE_URL}/video/{text}"


def _load_progress() -> set[str]:
    if not PROGRESS_FILE.exists():
        return set()
    return {line.strip() for line in PROGRESS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}


def _save_progress(cid: str) -> None:
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with PROGRESS_FILE.open("a", encoding="utf-8") as f:
        f.write(f"{cid}\n")


def _normalize_comment_text(text: str) -> str:
    """去掉表情标签 [流泪] 等，便于 DOM 文本匹配。"""
    t = re.sub(r"\[[^\]]*\]", "", text or "")
    return re.sub(r"\s+", " ", t).strip()


def _normalize_nickname(nickname: str) -> str:
    return (nickname or "").strip().rstrip(".。")


def _nickname_variants(nickname: str) -> list[str]:
    """特殊符号昵称生成多种 DOM 匹配变体。"""
    nick = _normalize_nickname(nickname)
    if not nick:
        return []
    variants = [nick]
    stripped = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", "", nick)
    if stripped and stripped not in variants:
        variants.append(stripped)
    if len(nick) >= 3:
        variants.append(nick[:3])
    if len(stripped) >= 3 and stripped[:3] not in variants:
        variants.append(stripped[:3])
    return variants


def _best_match_snippet(text: str, *, max_len: int = 14) -> str:
    """取不易被截断歧义的正文片段用于定位。"""
    normalized = _normalize_comment_text(text) or (text or "").strip()
    if len(normalized) <= max_len:
        return normalized
    for size in (14, 12, 10, 8):
        seg = normalized[:size].rstrip("，。,. ")
        if len(seg) >= 6:
            return seg
    return normalized[:max_len]


def _compact_for_match(text: str) -> str:
    """匹配时忽略空白差异（DOM 换行 vs 抓取空格）。"""
    return re.sub(r"\s+", "", _normalize_comment_text(text))


def _strip_comment_meta(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"\s*\d+[天月小时分钟秒前旧]+·[^\s]*.*$", "", t)
    t = re.sub(r"\s*(分享|回复)\s*\d*\s*$", "", t)
    return t.strip()


def _split_merged_comment_text(raw: str) -> tuple[str, str]:
    """从「昵称 ... 正文」合并串拆出昵称与正文。"""
    blob = _strip_comment_meta(raw)
    m = re.match(r"^(.+?)\s*\.\.\.\s+(.+)$", blob, re.DOTALL)
    if m:
        return _normalize_nickname(m.group(1)), m.group(2).strip()
    return "", blob


def _comment_match_parts(comment: dict) -> tuple[str, str]:
    """提取昵称 + 用于定位评论的正文片段（越长越准）。"""
    nick = _normalize_nickname(str(comment.get("nickname") or ""))
    raw = _strip_comment_meta(str(comment.get("text") or "").strip())
    if not nick:
        infer_nick, infer_text = _split_merged_comment_text(raw)
        if infer_nick:
            nick, raw = infer_nick, infer_text
    if nick and raw.startswith(nick):
        raw = raw[len(nick) :].lstrip(" .…")
    normalized = _normalize_comment_text(raw) or raw
    return nick, _best_match_snippet(normalized)


def _build_locate_probes(nickname: str, text_match: str) -> list[str]:
    """生成多段探针，兼容 DOM 分行与抓取合并文本。"""
    probes: list[str] = []
    nick = _normalize_nickname(nickname)
    core = _strip_comment_meta(text_match)
    if not nick:
        nick, core = _split_merged_comment_text(core)
    if nick:
        probes.append(nick)
    if core.startswith(f"{nick}..."):
        core = core.split("...", 1)[-1].strip()
    core = _normalize_comment_text(core) or core
    for size in (40, 28, 20, 14, 10):
        if len(core) >= 8:
            seg = core[:size]
            if seg not in probes:
                probes.append(seg)
    return [p for p in probes if p and len(p) >= 4]


def _row_text_matches(txt: str, *, nickname: str = "", text_match: str = "") -> bool:
    hay = _compact_for_match(txt)
    if not hay:
        return False
    nick = _normalize_nickname(nickname)
    probes = _build_locate_probes(nick, text_match)
    if not probes:
        return False
    if nick:
        variants = _nickname_variants(nick) or [nick]
        if not any(_compact_for_match(v) in hay for v in variants if v):
            return False
    body_probes = [p for p in probes if p != nick]
    if body_probes:
        return any(_compact_for_match(p) in hay for p in body_probes)
    return bool(nick and _compact_for_match(nick) in hay)


def _render_template(template: str, comment: dict) -> str:
    safe = {
        "nickname": comment.get("nickname", ""),
        "text": comment.get("text", ""),
        "cid": comment.get("cid", ""),
        "work_id": comment.get("work_id", ""),
        "video_title": comment.get("video_title", ""),
    }
    try:
        return template.format(**safe)
    except KeyError:
        return template


async def _open_comment_panel(page: Page) -> None:
    """确保评论侧栏已展开。"""
    await page.evaluate(
        """
        () => {
            const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const icons = [
                document.querySelector('[data-e2e="feed-comment-icon"]'),
                document.querySelector('[data-e2e="video-comment-icon"]'),
                document.querySelector('[data-e2e="comment-icon"]'),
            ].filter(Boolean);
            for (const icon of icons) {
                icon.click();
                return true;
            }
            const tab = [...document.querySelectorAll('span, div, button')].find(
                (el) => norm(el.innerText) === '评论' && el.offsetParent
            );
            if (tab) {
                tab.click();
                return true;
            }
            return false;
        }
        """
    )
    await random_delay(0.8, 1.2)


async def _wait_for_comment_list(page: Page, timeout_ms: int = 15000) -> bool:
    selectors = (
        '[data-e2e="feed-comment-list"]',
        '[data-e2e="comment-list"]',
        '[class*="comment-mainContent"]',
        '[class*="CommentList"]',
        '[class*="comment-list"]',
    )
    for sel in selectors:
        try:
            await page.locator(sel).first.wait_for(state="visible", timeout=timeout_ms)
            return True
        except Exception:
            continue
    return False


async def _video_page_ready(page: Page, video_url: str) -> dict:
    """检查当前是否在目标视频评论区（避免 Agent 等待期间页面漂移到搜索页）。"""
    aweme_id = ""
    try:
        aweme_id = extract_aweme_id(_video_url(video_url))
    except ValueError:
        pass
    try:
        return await page.evaluate(_CHECK_VIDEO_COMMENT_PAGE_JS, aweme_id or "")
    except Exception:
        return {"ok": False}


_DISMISS_LOGIN_WALL_JS = """
() => {
    const body = (document.body?.innerText || '').replace(/\\s+/g, '');
    if (!/登录后.*畅享|扫码登录|验证码登录|密码登录/.test(body)) return false;
    const modals = [...document.querySelectorAll('div, section, dialog')].filter((el) => {
        if (!el.offsetParent) return false;
        const t = (el.innerText || '').replace(/\\s+/g, '');
        return t.length < 800 && /扫码登录|验证码登录|密码登录/.test(t);
    });
    const roots = modals.length ? modals : [document.body];
    for (const root of roots) {
        const nodes = [...root.querySelectorAll(
            '[aria-label="关闭"], [aria-label="close"], [class*="close"], button, span, svg'
        )];
        for (const el of nodes) {
            if (!el.offsetParent) continue;
            const r = el.getBoundingClientRect();
            if (r.width < 6 || r.height < 6) continue;
            const aria = (el.getAttribute('aria-label') || '').toLowerCase();
            const cls = String(el.className || '').toLowerCase();
            const topRight = r.right > window.innerWidth * 0.52 && r.top < window.innerHeight * 0.38;
            if (topRight || aria.includes('close') || aria.includes('关闭') || cls.includes('close')) {
                (el.closest('button, [role="button"]') || el).click();
                return true;
            }
        }
    }
    return false;
}
"""


async def _dismiss_blocking_overlays(page: Page) -> None:
    """关闭登录墙等遮挡评论操作的弹窗。"""
    from autodouyin import dismiss_page_overlays

    await dismiss_page_overlays(page, wait_seconds=2)
    for _ in range(3):
        try:
            if await page.evaluate(_DISMISS_LOGIN_WALL_JS):
                print("  已关闭登录弹窗", flush=True)
                await asyncio.sleep(0.45)
                return
        except Exception:
            pass
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        await asyncio.sleep(0.2)


async def ensure_video_comment_context(
    page: Page,
    video_url: str,
    *,
    min_top_level: int = 25,
) -> bool:
    """确保浏览器在目标视频页且评论区已展开。"""
    from douyin_scraper.browser_comments import prepare_video_comment_page
    from douyin_scraper.browser_comment_index import hydrate_comment_list

    async def _load_comment_area() -> int:
        await _dismiss_blocking_overlays(page)
        await _scroll_to_comments(page)
        expanded = await _expand_all_reply_threads(
            page, near_only=False, max_rounds=3, max_per_round=80
        )
        if expanded:
            print(f"  已展开 {expanded} 处「展开回复」", flush=True)
        return await hydrate_comment_list(page, min_top_level=min_top_level)

    await _dismiss_blocking_overlays(page)
    status = await _video_page_ready(page, video_url)
    if status.get("ok"):
        stats = await page.evaluate(
            '() => document.querySelectorAll(\'[data-e2e="comment-item"]\').length'
        )
        visible = int(stats or 0)
        if visible >= min_top_level:
            await _expand_all_reply_threads(
                page, near_only=False, max_rounds=2, max_per_round=40
            )
            return True
        print(
            f"  评论区仅 {visible} 条可见（目标≥{min_top_level}），继续滚动加载…",
            flush=True,
        )
        loaded = await _load_comment_area()
        print(f"  评论区加载后可见 {loaded} 条", flush=True)
        return loaded > 0
    if status.get("looksLikeSearchFeed") or status.get("searchBarText"):
        print(
            f"  页面已漂移（搜索栏={status.get('searchBarText') or '非视频页'}），重新打开视频…",
            flush=True,
        )
    elif not status.get("onVideoUrl"):
        print("  不在目标视频页，重新打开视频…", flush=True)
    else:
        print("  评论区未就绪，重新加载视频页…", flush=True)
    ok = await prepare_video_comment_page(
        page, _video_url(video_url), hydrate=True
    )
    if ok:
        loaded = await _load_comment_area()
        print(f"  重新加载后评论区可见 {loaded} 条", flush=True)
    return ok


async def _scroll_to_comments(page: Page) -> None:
    await _open_comment_panel(page)
    for _ in range(6):
        found = await page.evaluate(
            """
            () => {
                const targets = [
                    document.querySelector('[data-e2e="feed-comment-list"]'),
                    document.querySelector('[data-e2e="comment-list"]'),
                    document.querySelector('[class*="comment-mainContent"]'),
                    document.querySelector('[class*="CommentList"]'),
                ].filter(Boolean);
                if (targets.length) {
                    targets[0].scrollIntoView({ block: 'center' });
                    return true;
                }
                return false;
            }
            """
        )
        if found:
            break
        await page.mouse.wheel(0, 700)
        await random_delay(0.8, 1.2)


_PICK_COMMENT_SCROLLER_JS = """
() => {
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
        if (score > best.score) {
            return { el, score };
        }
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
    if (!best.el) {
        for (const item of document.querySelectorAll('[data-e2e="comment-item"], [class*="CommentItem"]')) {
            let node = item.parentElement;
            for (let i = 0; i < 12 && node; i++) {
                best = visit(node, 3000, best);
                node = node.parentElement;
            }
        }
    }
    return best.el;
}
"""

_FIND_COMMENT_SCROLLER_JS = """
() => {
    const best = (%s)();
    if (!best) return null;
    const rect = best.getBoundingClientRect();
    return {
        scrollTop: best.scrollTop,
        scrollHeight: best.scrollHeight,
        clientHeight: best.clientHeight,
        x: rect.x + rect.width / 2,
        y: rect.y + Math.min(rect.height * 0.6, rect.height - 20),
    };
}
""" % (
    _PICK_COMMENT_SCROLLER_JS.strip()
)

_SCROLL_COMMENT_PANEL_JS = """
(delta) => {
    const best = (%s)();
    if (!best) return { moved: false, before: 0, after: 0 };
    const before = best.scrollTop;
    best.scrollTop += delta;
    best.dispatchEvent(new Event('scroll', { bubbles: true }));
    return { moved: best.scrollTop > before, before, after: best.scrollTop, el: best };
}
""" % (
    _PICK_COMMENT_SCROLLER_JS.strip()
)

_CHECK_VIDEO_COMMENT_PAGE_JS = """
(awemeId) => {
    const href = location.href || '';
    const onVideoUrl = !!(awemeId && href.includes('/video/' + awemeId));
    const commentList = document.querySelector(
        '[data-e2e="feed-comment-list"], [data-e2e="comment-list"], [class*="CommentList"]'
    );
    const items = document.querySelectorAll(
        '[data-e2e="comment-item"], [class*="CommentItem"]'
    ).length;
    const searchInput = document.querySelector(
        'input[placeholder*="搜索"], [class*="search-input"] input'
    );
    const searchBarText = (searchInput?.value || '').trim();
    const looksLikeSearchFeed = href.includes('/search/') && !onVideoUrl;
    return {
        onVideoUrl,
        hasCommentList: !!commentList,
        commentItems: items,
        looksLikeSearchFeed,
        searchBarText,
        ok: onVideoUrl && !!commentList && items >= 1 && !looksLikeSearchFeed,
    };
}
"""


_EXPAND_REPLY_THREADS_JS = """
({ nickname, textMatch, nearOnly, maxClicks }) => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const compact = (s) => (s || '').replace(/\\s+/g, '');
    const isExpandReplies = (t) => {
        if (!t || t.includes('收起')) return false;
        const c = compact(t);
        if (c.length > 28) return false;
        return /展开\\d*条?回复/.test(c)
            || /查看\\d*条回复/.test(c)
            || /^展开\\d+条/.test(c)
            || (c.includes('条回复') && c.includes('展开'));
    };
    const inCommentArea = (el) => !!el.closest(
        '[data-e2e="feed-comment-list"], [data-e2e="comment-list"], '
        + '[class*="comment-mainContent"], [class*="CommentList"], [class*="comment-list"]'
    );
    const clickExpand = (el) => {
        const target = el.closest(
            'button, [role="button"], [class*="expand"], [class*="Expand"], [class*="more-reply"]'
        ) || el.parentElement || el;
        try {
            target.click();
            return true;
        } catch (e) {
            try {
                el.click();
                return true;
            } catch (e2) {
                return false;
            }
        }
    };
    const findExpandButtons = (root) => {
        const nodes = [...root.querySelectorAll('span, div, button, a, p, [role="button"]')];
        const picks = [];
        for (const el of nodes) {
            if (!el.offsetParent) continue;
            const t = norm(el.innerText || el.textContent || '');
            if (!isExpandReplies(t)) continue;
            picks.push({ el, len: compact(t).length });
        }
        picks.sort((a, b) => a.len - b.len);
        const used = new Set();
        const out = [];
        for (const pick of picks) {
            let node = pick.el;
            let dedupe = null;
            while (node && node !== root) {
                const t = norm(node.innerText || '');
                if (isExpandReplies(t) && t.length <= 28) {
                    dedupe = node;
                    break;
                }
                node = node.parentElement;
            }
            const key = dedupe || pick.el;
            if (used.has(key)) continue;
            used.add(key);
            out.push(key);
        }
        return out;
    };
    const rowSelectors = [
        '[data-e2e="comment-item"]',
        '[class*="CommentItem"]',
        '[class*="comment-item"]',
        'li[class*="comment"]',
    ];
    const collectRows = () => {
        const seen = new Set();
        const rows = [];
        for (const sel of rowSelectors) {
            for (const row of document.querySelectorAll(sel)) {
                if (seen.has(row)) continue;
                seen.add(row);
                if (row.offsetParent) rows.push(row);
            }
        }
        return rows;
    };

    const nick = norm(nickname);
    const match = norm(textMatch);
    let clicked = 0;
    const globalClicked = new Set();

    const expandTargets = (targets) => {
        let n = 0;
        for (const el of targets) {
            if (clicked >= maxClicks) break;
            if (!el?.offsetParent || globalClicked.has(el)) continue;
            if (!inCommentArea(el)) continue;
            if (clickExpand(el)) {
                globalClicked.add(el);
                n += 1;
                clicked += 1;
            }
        }
        return n;
    };

    if (nearOnly && (nick || match)) {
        for (const row of collectRows()) {
            const txt = norm(row.innerText || '');
            if (!txt) continue;
            const nickHit = nick && txt.includes(nick);
            const textHit = match && txt.includes(match);
            if (!nickHit && !textHit) continue;
            expandTargets(findExpandButtons(row));
            if (clicked >= maxClicks) break;
        }
    }

    if (!nearOnly || clicked === 0) {
        const area = document.querySelector(
            '[data-e2e="feed-comment-list"], [data-e2e="comment-list"], '
            + '[class*="comment-mainContent"], [class*="CommentList"]'
        ) || document.body;
        expandTargets(findExpandButtons(area));
    }
    return clicked;
}
"""


_EXPAND_REPLY_TEXT_RE = re.compile(r"展开\d+条回复")


_GET_EXPAND_CLICK_TARGETS_JS = """
() => {
    const compact = (s) => (s || '').replace(/\\s+/g, '');
    const seen = new Set();
    const out = [];
    const nodes = document.querySelectorAll('span, div, button, p, a, [role="button"]');
    for (const el of nodes) {
        if (!el.offsetParent) continue;
        const t = compact(el.innerText || el.textContent || '');
        if (!t || t.includes('收起')) continue;
        if (!/展开\\d+条回复/.test(t)) continue;
        if (t.length > 22) continue;
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height) continue;
        const key = `${Math.round(rect.y)}:${t}`;
        if (seen.has(key)) continue;
        seen.add(key);
        let clickEl = el;
        let node = el;
        for (let d = 0; d < 4 && node; d++) {
            const style = getComputedStyle(node);
            if (style.cursor === 'pointer' || node.tagName === 'BUTTON' || node.getAttribute('role') === 'button') {
                clickEl = node;
                break;
            }
            node = node.parentElement;
        }
        const cr = clickEl.getBoundingClientRect();
        out.push({
            x: cr.x + cr.width / 2,
            y: cr.y + cr.height / 2,
            text: t.slice(0, 16),
        });
    }
    return out;
}
"""

_COUNT_REPLY_SUBNODES_JS = """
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
    const nested = [...document.querySelectorAll(topSel)].filter((el) => !isTopLevel(el));
    if (nested.length) return nested.length;
    return document.querySelectorAll(
        '[class*="reply-item"], [class*="ReplyItem"], [class*="sub-comment"], [class*="SubComment"]'
    ).length;
}
"""


async def _expand_via_playwright_clicks(page: Page, *, max_clicks: int = 40) -> int:
    """用真实鼠标/Playwright 点击「展开X条回复」（抖音不响应 JS .click()）。"""
    clicked = 0
    seen_keys: set[str] = set()

    targets = await page.evaluate(_GET_EXPAND_CLICK_TARGETS_JS)
    for target in targets:
        if clicked >= max_clicks:
            break
        key = f"{int(target.get('y', 0))}:{target.get('text', '')}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        x, y = target.get("x"), target.get("y")
        if not x or not y:
            continue
        try:
            await page.mouse.click(x, y)
            clicked += 1
            await asyncio.sleep(0.18)
        except Exception:
            continue

    if clicked < max_clicks:
        loc = page.locator("span, div, button, p").filter(
            has_text=_EXPAND_REPLY_TEXT_RE
        )
        try:
            count = await loc.count()
        except Exception:
            count = 0
        for i in range(count):
            if clicked >= max_clicks:
                break
            btn = loc.nth(i)
            try:
                txt = (await btn.inner_text(timeout=800) or "").replace("\n", "")
                if "收起" in txt or not _EXPAND_REPLY_TEXT_RE.search(txt.replace(" ", "")):
                    continue
                await btn.scroll_into_view_if_needed(timeout=3000)
                for target in (
                    btn,
                    btn.locator("xpath=ancestor::*[self::button or @role='button'][1]"),
                    btn.locator("xpath=.."),
                    btn.locator("xpath=../.."),
                ):
                    try:
                        if await target.count() == 0:
                            continue
                        await target.click(timeout=2000, force=True)
                        clicked += 1
                        await asyncio.sleep(0.18)
                        break
                    except Exception:
                        continue
            except Exception:
                continue

    return clicked


async def _expand_collapsed_reply_threads(
    page: Page,
    *,
    nickname: str = "",
    text_match: str = "",
    near_only: bool = True,
    max_clicks: int = 12,
) -> int:
    """展开「展开X条回复」等折叠子评论，便于定位嵌套回复按钮。"""
    subs_before = await page.evaluate(_COUNT_REPLY_SUBNODES_JS)

    clicked = 0
    if not near_only or not (nickname or text_match):
        clicked = await _expand_via_playwright_clicks(page, max_clicks=max_clicks)

    if clicked == 0 or (near_only and (nickname or text_match)):
        clicked += await page.evaluate(
            _EXPAND_REPLY_THREADS_JS,
            {
                "nickname": nickname or "",
                "textMatch": text_match or "",
                "nearOnly": near_only,
                "maxClicks": max_clicks,
            },
        )

    if clicked:
        await asyncio.sleep(1.0)
        subs_after = await page.evaluate(_COUNT_REPLY_SUBNODES_JS)
        new_subs = max(0, int(subs_after or 0) - int(subs_before or 0))
        if new_subs > 0:
            print(f"  已展开 {clicked} 处，子回复 +{new_subs}（DOM 可见）")
        else:
            print(f"  已点击 {clicked} 处「展开回复」（等待子评论加载）")
    return int(clicked or 0)


async def _expand_all_reply_threads(
    page: Page,
    *,
    nickname: str = "",
    text_match: str = "",
    near_only: bool = False,
    max_rounds: int = 6,
    max_per_round: int = 80,
) -> int:
    """反复展开直到当前视口内没有新的「展开X条回复」。"""
    total = 0
    last_subs = await page.evaluate(_COUNT_REPLY_SUBNODES_JS)
    for round_i in range(max_rounds):
        subs_before = await page.evaluate(_COUNT_REPLY_SUBNODES_JS)
        n = await _expand_collapsed_reply_threads(
            page,
            nickname=nickname,
            text_match=text_match,
            near_only=near_only,
            max_clicks=max_per_round,
        )
        total += n
        subs_after = await page.evaluate(_COUNT_REPLY_SUBNODES_JS)
        if n == 0 and int(subs_after or 0) <= int(subs_before or 0):
            break
        if int(subs_after or 0) > int(last_subs or 0):
            last_subs = subs_after
        await asyncio.sleep(0.4)
    if total:
        print(f"  本轮累计点击展开 {total} 处 | 子回复节点={last_subs}")
    return total


async def _click_load_more_comments(page: Page) -> bool:
    """点击评论区内「查看更多评论」等加载按钮。"""
    clicked = await page.evaluate(
        """
        () => {
            const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const labels = ['查看更多评论', '加载更多', '点击加载更多', '展开更多评论'];
            const inCommentArea = (el) => !!el.closest(
                '[data-e2e="feed-comment-list"], [data-e2e="comment-list"], '
                + '[class*="comment-mainContent"], [class*="CommentList"], [class*="comment-list"]'
            );
            const nodes = [...document.querySelectorAll('span, div, button, a, p')];
            for (const el of nodes) {
                const t = norm(el.innerText || '');
                if (!t || !el.offsetParent || t.length > 40) continue;
                if (!inCommentArea(el)) continue;
                if (labels.some((lb) => t.includes(lb)) || /^查看.*评论/.test(t)) {
                    el.click();
                    return t;
                }
            }
            return null;
        }
        """
    )
    if clicked:
        preview = clicked if len(clicked) <= 40 else clicked[:40] + "…"
        print(f"  已点击: {preview}")
        return True
    return False


async def _scroll_comment_panel(page: Page, delta: int = 750) -> bool:
    """滚动右侧评论列表；scrollTop 无效时用鼠标滚轮兜底。"""
    scroller = await page.evaluate(_FIND_COMMENT_SCROLLER_JS)
    if scroller and scroller.get("x") and scroller.get("y"):
        try:
            await page.mouse.move(scroller["x"], scroller["y"])
        except Exception:
            pass

    before_top = scroller.get("scrollTop", 0) if scroller else 0
    result = await page.evaluate(_SCROLL_COMMENT_PANEL_JS, delta)
    moved = bool(result and result.get("moved"))

    if scroller and scroller.get("x") and scroller.get("y"):
        try:
            await page.mouse.move(scroller["x"], scroller["y"])
            await page.mouse.wheel(0, delta)
            await random_delay(0.4, 0.6)
            after = await page.evaluate(_FIND_COMMENT_SCROLLER_JS)
            if after and after.get("scrollTop", 0) > before_top:
                moved = True
        except Exception:
            pass

    if not moved:
        try:
            await page.keyboard.press("PageDown")
            moved = True
        except Exception:
            pass

    return moved


_COMMENT_ROW_SELECTOR = (
    '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"], '
    '[class*="reply-item"], [class*="ReplyItem"], [class*="sub-comment"]'
)
# 与 browser_comment_index._EXTRACT_COMMENT_ROWS_JS 保持一致，dom_index 才有效
_TOP_LEVEL_COMMENT_SELECTOR = (
    '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]'
)

_LOCATE_TARGET_ROW_JS = """
({ nickname, probes, domIndexHint, topLevelOnly }) => {
    const norm = (s) => (s || '').replace(/\\s+/g, '');
    const nick = norm(nickname);
    const nickVariants = () => {
        const out = [];
        if (nick) out.push(nick);
        const stripped = nick.replace(/[^\\u4e00-\\u9fa5a-zA-Z0-9]/g, '');
        if (stripped && stripped !== nick) out.push(stripped);
        if (nick.length >= 3) out.push(nick.slice(0, 3));
        if (stripped.length >= 3) out.push(stripped.slice(0, 3));
        return out.filter(Boolean);
    };
    const nickHit = (hay) => {
        if (!nick) return true;
        return nickVariants().some((v) => v && hay.includes(v));
    };
    const bodyProbes = (probes || []).map(norm).filter((p) => p.length >= 4);
    const topSel = '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]';
    const subSel = '[class*="reply-item"], [class*="ReplyItem"], [class*="sub-comment"]';
    const isTopLevel = (el) => {
        let p = el.parentElement;
        while (p) {
            if (p !== el && p.matches(topSel)) return false;
            p = p.parentElement;
        }
        return true;
    };
    const selector = topLevelOnly ? topSel : `${topSel}, ${subSel}`;
    const rows = [...document.querySelectorAll(selector)].filter((el) => {
        if (!el.offsetParent) return false;
        return topLevelOnly ? isTopLevel(el) : true;
    });

    const scoreAt = (i) => {
        const row = rows[i];
        if (!row?.offsetParent) return -1;
        const hay = norm(row.innerText || '');
        if (!hay) return -1;
        if (nick && !nickHit(hay)) return -1;
        let score = nick ? 30 : 0;
        let bodyHit = false;
        for (const p of bodyProbes) {
            if (p && hay.includes(p)) {
                bodyHit = true;
                score += p.length >= 24 ? 120 : p.length >= 14 ? 80 : 40;
            }
        }
        if (bodyProbes.length && !bodyHit) {
            const stripped = nick.replace(/[^\\u4e00-\\u9fa5a-zA-Z0-9]/g, '');
            if (stripped.length >= 4 && nickHit(hay)) {
                bodyHit = true;
                score += 45;
            } else {
                return -1;
            }
        }
        if (domIndexHint >= 0) {
            const dist = Math.abs(i - domIndexHint);
            if (dist <= 3) score += 90;
            else if (dist <= 8) score += 40;
        }
        const len = hay.length;
        score -= Math.min(len * 0.12, 100);
        return score;
    };

    const tryIndex = (idx) => {
        if (idx < 0 || idx >= rows.length) return null;
        const score = scoreAt(idx);
        return score >= 0 ? { index: idx, score } : null;
    };

    if (domIndexHint >= 0 && domIndexHint < rows.length) {
        for (let delta = 0; delta <= 12; delta++) {
            for (const idx of [domIndexHint - delta, domIndexHint + delta]) {
                const hit = tryIndex(idx);
                if (hit) return hit;
            }
        }
    }

    let best = -1;
    let bestScore = 0;
    for (let i = 0; i < rows.length; i++) {
        const score = scoreAt(i);
        if (score > bestScore) {
            bestScore = score;
            best = i;
        }
    }
    return best >= 0 ? { index: best, score: bestScore } : null;
}
"""


async def _locate_target_comment_row(
    page: Page,
    *,
    nickname: str = "",
    text_match: str = "",
    dom_index_hint: int | None = None,
    top_level_only: bool = True,
):
    """在已加载 DOM 中按昵称+正文定位评论行（浏览器内批量匹配，避免逐条 inner_text）。"""
    nick = _normalize_nickname(nickname)
    probes = _build_locate_probes(nick, text_match)
    hit = await page.evaluate(
        _LOCATE_TARGET_ROW_JS,
        {
            "nickname": nick,
            "probes": probes,
            "domIndexHint": dom_index_hint if dom_index_hint is not None else -1,
            "topLevelOnly": top_level_only,
        },
    )
    if not hit:
        return None
    selector = _TOP_LEVEL_COMMENT_SELECTOR if top_level_only else _COMMENT_ROW_SELECTOR
    row = page.locator(selector).nth(int(hit["index"]))
    try:
        if await row.is_visible():
            return row
    except Exception:
        pass
    return None


async def _try_locate_by_dom_index(
    page: Page,
    dom_index: int,
    *,
    nickname: str = "",
    text_match: str = "",
    top_level_only: bool = True,
) -> Any | None:
    """同页刚抓取时，优先用 dom_index 直接命中（索引与位置记录一致）。"""
    if dom_index < 0:
        return None
    return await _locate_target_comment_row(
        page,
        nickname=nickname,
        text_match=text_match,
        dom_index_hint=dom_index,
        top_level_only=top_level_only,
    )


async def _scroll_to_target_comment(
    page: Page,
    *,
    nickname: str = "",
    text_match: str = "",
    max_scrolls: int = 120,
    list_index: int | None = None,
    dom_index: int | None = None,
    scroll_top: int | None = None,
    same_page: bool = False,
    skip_expand: bool = False,
    top_level_only: bool = True,
):
    """边滑边找，直到目标评论进入可视区域。"""
    nick = _normalize_nickname(nickname)
    match_preview = (_normalize_comment_text(text_match) or text_match or "")[:30]
    pos_hint = ""
    if scroll_top is not None:
        pos_hint = f" | scroll_top={scroll_top}"
    elif dom_index is not None:
        pos_hint = f" | dom_index={dom_index}"
    elif list_index is not None:
        pos_hint = f" | list_index={list_index}"
    print(f"  查找目标评论: nick={nick} | text={match_preview}{pos_hint}")

    from douyin_scraper.browser_comment_index import hydrate_comment_list

    await _dismiss_blocking_overlays(page)
    visible = await page.evaluate(
        '() => document.querySelectorAll(\'[data-e2e="comment-item"], [class*="CommentItem"]\').length'
    )
    if int(visible or 0) < 10:
        await hydrate_comment_list(page, min_top_level=15)

    if same_page and dom_index is not None:
        row = await _try_locate_by_dom_index(
            page,
            dom_index,
            nickname=nick,
            text_match=text_match,
            top_level_only=top_level_only,
        )
        if row:
            print("  已通过 dom_index 直接定位（同页回复）")
            return row

    if list_index is not None or dom_index is not None or scroll_top is not None:
        from douyin_scraper.browser_comment_index import (
            _SCROLL_DOM_INDEX_JS,
            prescroll_to_comment_position,
        )

        await prescroll_to_comment_position(
            page,
            list_index=list_index,
            dom_index=dom_index,
            scroll_top=scroll_top,
            skip_load_more=same_page,
        )
        for attempt in range(3):
            row = await _locate_target_comment_row(
                page,
                nickname=nick,
                text_match=text_match,
                dom_index_hint=dom_index,
                top_level_only=top_level_only,
            )
            if row:
                hint = f"dom_index={dom_index}" if dom_index is not None else "预滚动后"
                print(f"  已定位目标评论（{hint}，无需边滑边找）", flush=True)
                try:
                    await row.scroll_into_view_if_needed(timeout=5000)
                except Exception:
                    pass
                return row
            if dom_index is not None and attempt < 2:
                await page.evaluate(_SCROLL_DOM_INDEX_JS, int(dom_index))
                await random_delay(0.25, 0.4)
    else:
        await _click_load_more_comments(page)

    if same_page:
        if scroll_top is not None and scroll_top > 0:
            max_scrolls = min(max_scrolls, 15)
        elif dom_index is not None:
            max_scrolls = min(max_scrolls, 18)
        else:
            max_scrolls = min(max_scrolls, 12)
    elif max_scrolls > 30:
        max_scrolls = 30
    scroll_delay = (0.12, 0.22) if same_page else (0.6, 1.0)
    for attempt in range(max_scrolls + 1):
        if attempt == 0:
            print("  正在匹配评论区…", flush=True)
        elif not skip_expand and attempt % 6 == 5:
            await _expand_collapsed_reply_threads(
                page,
                nickname=nick,
                text_match=text_match,
                near_only=True,
                max_clicks=4,
            )
        row = await _locate_target_comment_row(
            page,
            nickname=nick,
            text_match=text_match,
            dom_index_hint=dom_index,
            top_level_only=top_level_only,
        )
        if row:
            try:
                await row.scroll_into_view_if_needed(timeout=5000)
                await asyncio.sleep(0.08)
                row = await _locate_target_comment_row(
                    page,
                    nickname=nick,
                    text_match=text_match,
                    dom_index_hint=dom_index,
                    top_level_only=top_level_only,
                )
                if row and await row.is_visible():
                    print(f"  已定位目标评论 (滚动 {attempt} 次)")
                    return row
            except Exception:
                pass

        if attempt < max_scrolls:
            if attempt % 10 == 9:
                await _click_load_more_comments(page)
            await _scroll_comment_panel(page)
            if attempt % 3 == 2:
                print(f"  边滑边找… {attempt + 1}/{max_scrolls}", flush=True)
            await random_delay(*scroll_delay)

    return None


async def _click_reply_on_row(page: Page, row) -> bool:
    try:
        js_clicked = await row.evaluate(
            """
            (row) => {
                const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                const isExpand = (t) => t && !t.includes('收起')
                    && (/展开.*回复/.test(t) || /查看.*条回复/.test(t));
                const isReplyBtn = (el) => {
                    const t = norm(el.innerText);
                    return (t === '回复' || t.startsWith('回复')) && el.offsetParent;
                };
                for (const el of row.querySelectorAll('span, div, button, a, p')) {
                    if (!el.offsetParent) continue;
                    const t = norm(el.innerText);
                    if (isExpand(t)) el.click();
                }
                const preferred = row.querySelector('[data-e2e="comment-reply"]');
                if (preferred && isReplyBtn(preferred)) {
                    preferred.click();
                    return true;
                }
                const actionRoot = row.querySelector('[class*="action"], [class*="Action"]') || row;
                const replyBtn = [...actionRoot.querySelectorAll('span, div, button, a, p')].find(isReplyBtn);
                if (replyBtn) {
                    replyBtn.click();
                    return true;
                }
                return false;
            }
            """
        )
        if js_clicked:
            await asyncio.sleep(0.35)
            return True
    except Exception:
        pass
    for reply_sel in ('[data-e2e="comment-reply"]', "text=回复"):
        reply = row.locator(reply_sel).first
        try:
            await reply.scroll_into_view_if_needed(timeout=5000)
            await reply.click(timeout=4000, force=True)
            return True
        except Exception:
            continue
    return False


async def _wait_inline_reply_editor(
    page: Page, *, nickname: str = "", text_match: str = "", waits: int = 10
) -> bool:
    nick = _normalize_nickname(nickname)
    for _ in range(waits):
        if await _verify_reply_target(page, nickname=nick, text_match=text_match):
            return True
        if await _reply_input_ready(page, nick):
            return True
        await asyncio.sleep(0.25)
    return False


async def _find_editable_input(page: Page, *, reply_mode: bool = False):
    try:
        focused = page.locator('div[contenteditable="true"]:focus, textarea:focus')
        if await focused.count():
            return focused.first
    except Exception:
        pass

    prefer = COMMENT_INPUT_SELECTORS
    if reply_mode:
        prefer = [
            '[data-e2e="comment-input"] div[contenteditable="true"]',
            '[data-e2e="comment-input"]',
            *COMMENT_INPUT_SELECTORS,
        ]
    for sel in prefer:
        loc = page.locator(sel)
        count = await loc.count()
        if count:
            return loc.first if reply_mode else loc.nth(count - 1)
    return None


async def _activate_comment_input(page: Page) -> None:
    for sel in (
        '[data-e2e="comment-input"] div[contenteditable="true"]',
        '[data-e2e="comment-input"]',
        'div[contenteditable="true"]',
        'textarea[placeholder*="评论"]',
        'textarea[placeholder*="回复"]',
    ):
        loc = page.locator(sel).first
        try:
            if await loc.count():
                await loc.scroll_into_view_if_needed()
                await loc.click(timeout=3000)
                return
        except Exception:
            continue


def _match_payload(nickname: str = "", text_match: str = "") -> dict[str, str]:
    return {"nickname": nickname or "", "textMatch": text_match or ""}


async def _get_inline_reply_editor_element(
    page: Page, *, nickname: str = "", text_match: str = ""
):
    handle = await page.evaluate_handle(
        _FIND_INLINE_REPLY_EDITOR_JS, _match_payload(nickname, text_match)
    )
    return handle.as_element()


async def _get_inline_send_element(
    page: Page, *, nickname: str = "", text_match: str = ""
):
    editor = await _get_inline_reply_editor_element(page, nickname=nickname, text_match=text_match)
    if not editor:
        return None
    picked = await page.evaluate(_PICK_INLINE_SEND_BTN_JS, editor)
    if not picked:
        return None
    handle = await page.evaluate_handle(
        """
        ([editor, x, y]) => {
            const hits = document.elementsFromPoint(x, y);
            for (const el of hits) {
                if (!el || el === editor || editor.contains(el)) continue;
                return el;
            }
            return null;
        }
        """,
        [editor, picked["x"], picked["y"]],
    )
    return handle.as_element()


async def _find_inline_reply_editor(
    page: Page, *, nickname: str = "", text_match: str = ""
):
    editors = page.locator('div[contenteditable="true"], textarea')
    count = await editors.count()
    candidates = []
    for i in range(count):
        editor = editors.nth(i)
        try:
            in_main = await editor.evaluate(
                '(el) => !!el.closest(\'[data-e2e="comment-input"]\')'
            )
            if in_main:
                continue
            if not await editor.is_visible():
                continue
            candidates.append(editor)
        except Exception:
            continue
    if not candidates:
        return None
    if nickname or text_match:
        best_editor = None
        best_score = 0
        for editor in reversed(candidates):
            try:
                score = await editor.evaluate(
                    """
                    (el, nick, matchText) => {
                        const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                        const n = norm(nick);
                        const m = norm(matchText);
                        let node = el.parentElement;
                        let best = 0;
                        for (let i = 0; i < 10 && node; i++) {
                            const row = norm(node.innerText || '');
                            let s = 0;
                            if (n && !row.includes(n)) { node = node.parentElement; continue; }
                            if (n) s += 20;
                            if (m) {
                                const short = m.slice(0, Math.min(40, m.length));
                                if (n && row.includes(n) && row.includes(m)) s += 100;
                                else if (m.length >= 12 && row.includes(m)) s += 100;
                                else if (short.length >= 10 && row.includes(short)) s += 60;
                                else if (m.length >= 2 && row.includes(m)) s += 40;
                                else { node = node.parentElement; continue; }
                            } else if (!n) { node = node.parentElement; continue; }
                            if (s > best) best = s;
                            node = node.parentElement;
                        }
                        return best;
                    }
                    """,
                    nickname,
                    text_match,
                )
                if score > best_score:
                    best_score = score
                    best_editor = editor
            except Exception:
                continue
        if best_editor and best_score > 0:
            return best_editor
    return candidates[-1]


async def _type_reply_comment(
    page: Page, text: str, *, nickname: str = "", text_match: str = ""
) -> bool:
    """在评论下方的内联回复框输入（绝不使用顶部主输入框）。"""
    editor = await _find_inline_reply_editor(page, nickname=nickname, text_match=text_match)
    handle = await _get_inline_reply_editor_element(
        page, nickname=nickname, text_match=text_match
    )
    if not editor and not handle:
        return False

    if editor:
        try:
            await editor.scroll_into_view_if_needed()
            await editor.click(timeout=3000)
        except Exception:
            pass
        await random_delay(0.3, 0.6)
        try:
            await editor.fill(text)
        except Exception:
            await page.keyboard.type(text, delay=25)
        try:
            await editor.evaluate(
                '(el) => el.dispatchEvent(new Event("input", { bubbles: true }))'
            )
        except Exception:
            pass
        return True

    if handle:
        try:
            await handle.scroll_into_view_if_needed()
            await handle.click(timeout=3000)
        except Exception:
            pass
        await random_delay(0.3, 0.6)
        await handle.evaluate(
            """
            (el, value) => {
                el.focus();
                el.innerText = value;
                el.dispatchEvent(new Event('input', { bubbles: true }));
            }
            """,
            text,
        )
        return True

    return False


async def _type_comment(
    page: Page,
    text: str,
    *,
    reply_mode: bool = False,
    nickname: str = "",
    text_match: str = "",
) -> bool:
    if reply_mode:
        return await _type_reply_comment(page, text, nickname=nickname, text_match=text_match)

    await _activate_comment_input(page)
    await random_delay(0.4, 0.7)
    editor = await _find_editable_input(page, reply_mode=False)
    if not editor:
        return False
    try:
        await editor.scroll_into_view_if_needed()
        await editor.click(timeout=3000)
    except Exception:
        pass
    await random_delay(0.3, 0.6)
    try:
        await editor.fill(text)
    except Exception:
        await page.keyboard.press("Control+A")
        await page.keyboard.type(text, delay=30)
    await editor.evaluate('(el) => el.dispatchEvent(new Event("input", { bubbles: true }))')
    return True


async def _verify_reply_target(
    page: Page, *, nickname: str = "", text_match: str = ""
) -> bool:
    """确认当前内联回复框属于目标评论（昵称+正文同时命中）。"""
    if not nickname and not text_match:
        return False
    normalized = _normalize_comment_text(text_match) or text_match
    return bool(
        await page.evaluate(
            _VERIFY_REPLY_TARGET_JS,
            _match_payload(nickname, normalized),
        )
    )


async def _get_input_text(
    page: Page, *, nickname: str = "", text_match: str = "", inline: bool = False
) -> str:
    if inline:
        editor = await _get_inline_reply_editor_element(
            page, nickname=nickname, text_match=text_match
        )
        if editor:
            return (
                await page.evaluate("(el) => (el.innerText || el.value || '').trim()", editor)
                or ""
            )
    return (
        await page.evaluate(
            """
            ({ nickname }) => {
                const main = document.querySelector('[data-e2e="comment-input"]');
                const inMain = (el) => !!(main && main.contains(el));
                const editors = [...document.querySelectorAll('div[contenteditable="true"], textarea')];
                const visible = editors.filter((el) => el.offsetParent);
                const inline = visible.filter((el) => !inMain(el));
                const pick = (el) => (el?.innerText || el?.value || '').trim();
                if (inline.length) return pick(inline[inline.length - 1]);
                return pick(visible[visible.length - 1]);
            }
            """,
            {"nickname": nickname or ""},
        )
        or ""
    )


def _compact_text(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


_INPUT_PLACEHOLDER_RE = re.compile(
    r"说点|留下|精彩|友善|回复\s*@|发表"
)


async def _verify_reply_visible_in_dom(
    page: Page,
    reply_text: str,
    *,
    nickname: str = "",
) -> bool:
    """在评论区 DOM 中确认回复文案已出现。"""
    snippet = _compact_for_match(reply_text)
    if len(snippet) < 4:
        return False
    probe = snippet[: min(16, len(snippet))]
    nick = _normalize_nickname(nickname)
    return bool(
        await page.evaluate(
            """
            ({ probe, nick }) => {
                const norm = (s) => (s || '').replace(/\\s+/g, '');
                const rows = document.querySelectorAll(
                    '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"], '
                    + '[class*="reply-item"], [class*="ReplyItem"], [class*="sub-comment"]'
                );
                for (const row of rows) {
                    const t = norm(row.innerText || '');
                    if (!t || !t.includes(probe)) continue;
                    if (nick) {
                        const parent = row.closest('[data-e2e="comment-item"], [class*="CommentItem"]');
                        const block = norm((parent || row).innerText || '');
                        if (!block.includes(norm(nick))) continue;
                    }
                    return true;
                }
                return false;
            }
            """,
            {"probe": probe, "nick": nick},
        )
    )


async def _verify_comment_posted(
    page: Page,
    text: str,
    *,
    nickname: str = "",
    text_match: str = "",
    inline: bool = False,
) -> bool:
    """回复模式：必须在 DOM 中看到回复文案；主评论栏：输入框清空即可。"""
    await random_delay(2.5, 3.5)
    if inline and text:
        for _ in range(3):
            if await _verify_reply_visible_in_dom(page, text, nickname=nickname):
                print("  已确认回复出现在评论区")
                return True
            await asyncio.sleep(1.2)

    remaining = await _get_input_text(
        page, nickname=nickname, text_match=text_match, inline=inline
    )
    remain = (remaining or "").strip()
    if _INPUT_PLACEHOLDER_RE.search(remain):
        remain = ""

    if inline:
        compact_remain = _compact_text(remain)
        compact_text = _compact_text(text)
        if compact_text and compact_text in compact_remain:
            return False
        return False

    if not remain or len(remain) < 2:
        return True
    compact_remain = _compact_text(remain)
    compact_text = _compact_text(text)
    if compact_text and compact_text in compact_remain:
        return False
    if len(compact_remain) >= 6:
        return False
    return True


async def _click_element_handle(page: Page, element) -> bool:
    if not element:
        return False
    try:
        await element.scroll_into_view_if_needed()
        await element.click(timeout=3000)
        return True
    except Exception:
        try:
            box = await element.bounding_box()
            if box:
                await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                return True
        except Exception:
            pass
        try:
            await element.click(timeout=3000, force=True)
            return True
        except Exception:
            return False


async def _click_inline_send_button(
    page: Page, *, nickname: str = "", text_match: str = "", attempt: int = 0
) -> bool:
    """点击内联回复框内最右侧红色圆形发送按钮（禁止用 Enter，那会换行）。"""
    editor_loc = await _find_inline_reply_editor(
        page, nickname=nickname, text_match=text_match
    )
    editor = await _get_inline_reply_editor_element(
        page, nickname=nickname, text_match=text_match
    )
    if not editor and editor_loc:
        try:
            editor = await editor_loc.element_handle()
        except Exception:
            editor = None

    if editor_loc:
        for scope in (
            editor_loc.locator("xpath=ancestor::*[@data-e2e='comment-item'][1]"),
            editor_loc.locator("xpath=ancestor::*[contains(@class,'CommentItem')][1]"),
            editor_loc.locator("xpath=ancestor::div[1]"),
        ):
            try:
                post = scope.locator('[data-e2e="comment-post"], [data-e2e="reply-post"]').first
                if await post.count():
                    await post.scroll_into_view_if_needed()
                    await post.click(timeout=3000)
                    print("  已点击发送按钮 [data-e2e=comment-post]")
                    return True
            except Exception:
                continue

    if editor:
        red_handle = await page.evaluate_handle(_FIND_RED_SEND_BTN_JS, editor)
        red_el = red_handle.as_element()
        if red_el and await _click_element_handle(page, red_el):
            print("  已点击红色圆形发送按钮")
            return True

        try:
            sent_label = await page.evaluate(
                """
                (editor) => {
                    let node = editor.parentElement;
                    for (let depth = 0; depth < 10 && node; depth++) {
                        for (const el of node.querySelectorAll('button, span, div, a')) {
                            if (!el.offsetParent || editor.contains(el)) continue;
                            const t = (el.innerText || '').trim();
                            if (t === '发送' || t === '发布') {
                                el.click();
                                return true;
                            }
                        }
                        node = node.parentElement;
                    }
                    return false;
                }
                """,
                editor,
            )
            if sent_label:
                print("  已点击「发送」文字按钮")
                return True
        except Exception:
            pass

        picked = await page.evaluate(_PICK_INLINE_SEND_BTN_JS, editor)
        if picked and picked.get("score", 0) >= 4000 and not picked.get("looksLikeEmoji"):
            try:
                handle = await page.evaluate_handle(
                    """
                    (editor) => {
                        const btn = editor.closest('[data-e2e="comment-item"], [class*="CommentItem"]')
                            ?.querySelector('[data-e2e="comment-post"], [data-e2e="reply-post"]');
                        return btn && btn.offsetParent ? btn : null;
                    }
                    """,
                    editor,
                )
                el = handle.as_element()
                if el and await _click_element_handle(page, el):
                    print("  已点击 [data-e2e=comment-post] 发送")
                    return True
            except Exception:
                pass

        if picked and not picked.get("looksLikeEmoji") and picked.get("score", 0) >= 2000:
            retry_shift = attempt * 12
            for offset_x in (0, 8):
                x = picked["x"] + offset_x + retry_shift
                y = picked["y"]
                try:
                    await page.mouse.click(x, y)
                    print(
                        f"  已点击发送按钮 ({int(x)}, {int(y)})"
                        f" score={picked.get('score', 0)}"
                    )
                    return True
                except Exception:
                    continue

        pos = await page.evaluate(_REPLY_SEND_POSITION_JS, editor)
        if pos:
            for offset_x in (0, 14, 28):
                x = pos["x"] + offset_x + attempt * 16
                y = pos["y"]
                try:
                    await page.mouse.click(x, y)
                    print(
                        f"  已按容器右缘点击发送 ({int(x)}, {int(y)})"
                        f" source={pos.get('source', '')}"
                    )
                    return True
                except Exception:
                    continue

    return False


async def _click_send_button(
    page: Page,
    *,
    reply_mode: bool = False,
    nickname: str = "",
    text_match: str = "",
    attempt: int = 0,
) -> bool:
    if reply_mode:
        return await _click_inline_send_button(
            page, nickname=nickname, text_match=text_match, attempt=attempt
        )

    handle = await page.evaluate_handle(_FIND_MAIN_SEND_BTN_JS)
    element = handle.as_element()
    if await _click_element_handle(page, element):
        print("  已点击顶部发送按钮")
        return True

    for sel in POST_BUTTON_SELECTORS:
        loc = page.locator(sel)
        if await loc.count():
            try:
                btn = loc.first
                await btn.scroll_into_view_if_needed()
                await btn.click(timeout=3000)
                print(f"  已点击发送: {sel}")
                return True
            except Exception:
                continue
    return False


async def _click_post(
    page: Page,
    *,
    reply_mode: bool = False,
    text: str = "",
    nickname: str = "",
    text_match: str = "",
) -> bool:
    await random_delay(0.4, 0.8)
    before = await _get_input_text(
        page, nickname=nickname, text_match=text_match, inline=reply_mode
    )
    if not before and text:
        return False

    for attempt in range(4):
        if reply_mode and not await _verify_reply_target(
            page, nickname=nickname, text_match=text_match
        ):
            print("  目标评论校验失败，重新定位回复框…")
            await _try_click_reply_js(
                page, text_match=text_match, nickname=nickname
            )
            await random_delay(0.6, 1.0)
            continue

        clicked = await _click_send_button(
            page,
            reply_mode=reply_mode,
            nickname=nickname,
            text_match=text_match,
            attempt=attempt,
        )
        if not clicked and reply_mode and attempt >= 1:
            editor = await _get_inline_reply_editor_element(
                page, nickname=nickname, text_match=text_match
            )
            if editor:
                try:
                    await editor.focus()
                    await page.keyboard.press("Control+Enter")
                    clicked = True
                    print("  已尝试 Ctrl+Enter 发送")
                except Exception:
                    pass
        if clicked:
            if await _verify_comment_posted(
                page,
                text or before,
                nickname=nickname,
                text_match=text_match,
                inline=reply_mode,
            ):
                return True
            print("  发送按钮已点，评论似乎未发出，重试…")
        elif reply_mode:
            print("  未找到发送按钮，重试…")

        await random_delay(0.8, 1.2)

    return False


_FIND_REPLY_JS = """
({ cid, textMatch, nickname, click, topLevelOnly }) => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const topSel = '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"]';
    const isTopLevel = (el) => {
        let p = el.parentElement;
        while (p) {
            if (p !== el && p.matches(topSel)) return false;
            p = p.parentElement;
        }
        return true;
    };
    const isReplyBtn = (el) => {
        const t = norm(el.innerText);
        return (t === '回复' || t.startsWith('回复')) && el.offsetParent !== null;
    };
    const isExpandReplies = (t) => {
        if (!t || t.includes('收起')) return false;
        return /展开.*回复/.test(t) || /查看.*条回复/.test(t);
    };
    const expandInRow = (row) => {
        for (const el of row.querySelectorAll('span, div, button, a, p')) {
            if (!el.offsetParent) continue;
            const t = norm(el.innerText);
            if (isExpandReplies(t)) {
                el.click();
                return true;
            }
        }
        return false;
    };
    const clickReply = (row) => {
        const preferred = row.querySelector('[data-e2e="comment-reply"]');
        if (preferred && isReplyBtn(preferred)) {
            if (click) preferred.click();
            return true;
        }
        const replyBtn = [...row.querySelectorAll('button, span, div, a, p')].find(isReplyBtn);
        if (replyBtn) {
            if (click) replyBtn.click();
            return true;
        }
        return false;
    };

    const matchText = norm(textMatch);
    const nick = norm(nickname);
    const scoreRow = (rowText) => {
        const row = norm(rowText);
        if (!row) return 0;
        let score = 0;
        if (cid && (row.includes(cid))) score += 200;
        if (nick) {
            if (!row.includes(nick)) return 0;
            score += 30;
        }
        if (matchText) {
            const long = matchText.slice(0, Math.min(60, matchText.length));
            const mid = matchText.slice(0, Math.min(40, matchText.length));
            const short = matchText.slice(0, Math.min(24, matchText.length));
            if (nick && row.includes(nick) && row.includes(matchText)) score += 120;
            else if (long.length >= 12 && row.includes(long)) score += 120;
            else if (mid.length >= 10 && row.includes(mid)) score += 80;
            else if (short.length >= 8 && row.includes(short)) score += 40;
            else if (matchText.length >= 2 && row.includes(matchText)) score += 30;
            else return 0;
        } else if (!nick && !cid) {
            return 0;
        }
        return score;
    };

    const selectors = [
        '[data-e2e="comment-item"]',
        '[class*="CommentItem"]',
        '[class*="comment-item"]',
        '[class*="reply-item"]',
        '[class*="ReplyItem"]',
        '[class*="sub-comment"]',
        'li[class*="comment"]',
    ];
    let rows = [];
    for (const sel of selectors) {
        rows.push(...document.querySelectorAll(sel));
    }

    const seen = new Set();
    rows = rows.filter((row) => {
        if (seen.has(row)) return false;
        seen.add(row);
        return true;
    });

    let best = null;
    let bestScore = 0;
    for (const row of rows) {
        if (!row.offsetParent) continue;
        if (topLevelOnly && !isTopLevel(row)) continue;
        const html = row.innerHTML || '';
        let score = scoreRow(row.innerText || '');
        if (score <= 0) continue;
        const rowLen = norm(row.innerText || '').length;
        score -= Math.min(rowLen * 0.12, 100);
        if (!isTopLevel(row)) score += 35;
        const cidHit = cid && (html.includes(cid) || row.getAttribute('data-cid') === cid);
        if (cidHit && score > 0) {
            score = Math.max(score, 250);
        } else if (cidHit && !nick && !matchText) {
            score = 250;
        }
        if (score > bestScore) {
            bestScore = score;
            best = row;
        }
    }

    if (best && bestScore > 0) {
        if (!click) {
            if (clickReply(best)) return true;
            expandInRow(best);
            return clickReply(best);
        }
        if (clickReply(best)) return true;
        if (expandInRow(best)) {
            if (clickReply(best)) return true;
        }
    }
    return false;
}
"""

_VERIFY_REPLY_TARGET_JS = """
({ nickname, textMatch }) => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const nick = norm(nickname);
    const matchText = norm(textMatch);
    const main = document.querySelector('[data-e2e="comment-input"]');
    const isMain = (el) => main && main.contains(el);
    const editors = [...document.querySelectorAll('div[contenteditable="true"]')].filter(
        (el) => el.offsetParent && !isMain(el)
    );
    for (const editor of editors) {
        let node = editor.parentElement;
        for (let i = 0; i < 12 && node; i++) {
            const row = norm(node.innerText || '');
            if (!row) {
                node = node.parentElement;
                continue;
            }
            if (nick && !row.includes(nick)) {
                node = node.parentElement;
                continue;
            }
            if (matchText) {
                const short = matchText.slice(0, Math.min(40, matchText.length));
                if (nick && row.includes(nick) && row.includes(matchText)) return true;
                if (matchText.length >= 12 && row.includes(matchText)) return true;
                if (short.length >= 10 && row.includes(short)) return true;
                if (matchText.length >= 2 && row.includes(matchText) && nick && row.includes(nick)) return true;
                node = node.parentElement;
                continue;
            }
            if (nick) return true;
            node = node.parentElement;
        }
    }
    return false;
}
"""


async def _find_reply_button(page: Page, *, cid: str = "", text_match: str = "", nickname: str = "") -> bool:
    """检测目标评论的「回复」按钮是否可见（不点击）。"""
    return bool(
        await page.evaluate(
            _FIND_REPLY_JS,
            {
                "cid": cid or "",
                "textMatch": text_match or "",
                "nickname": nickname or "",
                "click": False,
            },
        )
    )


async def _try_click_reply_js(
    page: Page,
    *,
    cid: str = "",
    text_match: str = "",
    nickname: str = "",
    top_level_only: bool = True,
) -> bool:
    return bool(
        await page.evaluate(
            _FIND_REPLY_JS,
            {
                "cid": cid or "",
                "textMatch": text_match or "",
                "nickname": nickname or "",
                "click": True,
                "topLevelOnly": top_level_only,
            },
        )
    )


async def _try_click_reply_playwright(
    page: Page, *, text_match: str = "", nickname: str = ""
) -> bool:
    """Playwright 兜底：昵称+正文须同时命中，选评分最高的评论块。"""
    snippet = _normalize_comment_text(text_match) or (text_match or "").strip()
    nick = (nickname or "").strip()
    if not snippet and not nick:
        return False

    rows = page.locator(
        '[data-e2e="comment-item"], [class*="CommentItem"], [class*="comment-item"], '
        '[class*="reply-item"], [class*="ReplyItem"], [class*="sub-comment"]'
    )
    count = await rows.count()
    best_idx = -1
    best_score = 0
    for i in range(min(count, 40)):
        row = rows.nth(i)
        try:
            row_text = (await row.inner_text() or "").strip()
            if nick and nick not in row_text:
                continue
            score = 20 if nick else 0
            if snippet:
                long = snippet[:60]
                mid = snippet[:40]
                short = snippet[:24]
                if len(long) >= 12 and long in row_text:
                    score += 120
                elif len(mid) >= 10 and mid in row_text:
                    score += 80
                elif len(short) >= 8 and short in row_text:
                    score += 40
                else:
                    continue
            elif not nick:
                continue
            if score > best_score:
                best_score = score
                best_idx = i
        except Exception:
            continue

    if best_idx < 0:
        return False

    row = rows.nth(best_idx)
    for reply_sel in ('[data-e2e="comment-reply"]', "text=回复"):
        reply = row.locator(reply_sel).first
        try:
            await reply.scroll_into_view_if_needed()
            await reply.click(timeout=3000)
            return True
        except Exception:
            continue
    return False


async def _click_reply_button(
    page: Page,
    *,
    cid: str = "",
    text_match: str = "",
    nickname: str = "",
    max_scrolls: int = 120,
    list_index: int | None = None,
    dom_index: int | None = None,
    scroll_top: int | None = None,
    same_page: bool = False,
    skip_expand: bool = False,
    top_level_only: bool = True,
) -> bool:
    """边滑边找目标评论，点击「回复」并等待内联输入框出现。"""
    match_text = _normalize_comment_text(text_match) or text_match
    nick = _normalize_nickname(nickname)

    row = await _scroll_to_target_comment(
        page,
        nickname=nick,
        text_match=match_text,
        max_scrolls=max_scrolls,
        list_index=list_index,
        dom_index=dom_index,
        scroll_top=scroll_top,
        same_page=same_page,
        skip_expand=skip_expand,
        top_level_only=top_level_only,
    )
    if not row:
        return False

    if not skip_expand:
        await _expand_collapsed_reply_threads(
            page, nickname=nick, text_match=match_text, near_only=True, max_clicks=4
        )
    row = await _locate_target_comment_row(
        page,
        nickname=nick,
        text_match=match_text,
        top_level_only=top_level_only,
    ) or row

    print("  点击「回复」按钮…", flush=True)
    clicked = await _click_reply_on_row(page, row)
    if not clicked:
        clicked = await _try_click_reply_js(
            page,
            cid=cid,
            text_match=match_text,
            nickname=nick,
            top_level_only=top_level_only,
        )
        if clicked:
            print("  已通过 JS 点击回复", flush=True)
    if not clicked:
        await _expand_collapsed_reply_threads(
            page, nickname=nick, text_match=match_text, near_only=False, max_clicks=15
        )
        row = await _locate_target_comment_row(
            page, nickname=nick, text_match=match_text
        )
        if row:
            clicked = await _click_reply_on_row(page, row)
        if not clicked and not await _try_click_reply_js(
            page, cid=cid, text_match=match_text, nickname=nick
        ):
            print("  未能点击回复按钮", flush=True)
            return False

    print("  等待内联回复输入框…", flush=True)
    ready = await _wait_inline_reply_editor(
        page, nickname=nick, text_match=match_text, waits=12
    )
    if not ready:
        print("  内联输入框未出现", flush=True)
    return ready


async def _reply_input_ready(page: Page, nickname: str = "") -> bool:
    return bool(
        await page.evaluate(
            """
            (nickname) => {
                const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                const editors = [...document.querySelectorAll('div[contenteditable="true"], textarea')];
                for (const el of editors) {
                    const ph = el.getAttribute('placeholder') || el.getAttribute('data-placeholder') || '';
                    const txt = norm(el.innerText || el.value || '');
                    if (/回复/.test(ph) || (nickname && txt.includes('@' + nickname))) return true;
                    if (document.activeElement === el && txt.length >= 0) return true;
                }
                const main = document.querySelector('[data-e2e="comment-input"]');
                if (main && main.contains(document.activeElement)) return true;
                return false;
            }
            """,
            nickname or "",
        )
    )


async def _save_debug_screenshot(page: Page, name: str = "reply_debug") -> None:
    out = _ROOT / "outputs" / "douyin_scraper" / f"{name}_{int(time.time())}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        await page.screenshot(path=str(out), full_page=True)
        print(f"已保存调试截图: {out}")
    except Exception:
        pass


async def post_video_comment(
    page: Page,
    video_url: str,
    text: str,
    *,
    dry_run: bool = False,
) -> dict:
    """在视频下发表新评论（非回复）。"""
    url = _video_url(video_url)
    print(f"打开视频: {url}")
    await page.goto(url, wait_until="domcontentloaded")
    await on_page_navigated(page)
    await random_delay(2, 3)
    await _scroll_to_comments(page)
    await random_delay(1, 1.5)

    if dry_run:
        return {"ok": True, "dry_run": True, "action": "post", "url": url, "text": text}

    if not await _type_comment(page, text):
        return {"ok": False, "error": "未找到评论输入框", "url": url}

    await random_delay(0.5, 1)
    if not await _click_post(page, text=text):
        return {"ok": False, "error": "未找到发布按钮", "url": url}

    await random_delay(2, 3)
    return {"ok": True, "action": "post", "url": url, "text": text}


def _comment_position_kwargs(comment: dict | None = None, **kwargs) -> dict:
    """从评论对象或显式参数提取位置字段。"""
    src = comment or {}
    out: dict = {}
    is_reply = bool(src.get("is_reply"))
    dom_val = kwargs.get("dom_index")
    if dom_val is None:
        if not is_reply and src.get("dom_index_top") is not None:
            dom_val = src.get("dom_index_top")
        else:
            dom_val = src.get("dom_index")
    if dom_val is not None and dom_val != "":
        try:
            out["dom_index"] = int(dom_val)
        except (TypeError, ValueError):
            pass
    for key in ("list_index", "scroll_top"):
        val = kwargs.get(key, src.get(key))
        if val is None or val == "":
            continue
        try:
            out[key] = int(val)
        except (TypeError, ValueError):
            continue
    return out


async def reply_to_comment(
    page: Page,
    video_url: str,
    text: str,
    *,
    cid: str = "",
    text_match: str = "",
    nickname: str = "",
    list_index: int | None = None,
    dom_index: int | None = None,
    scroll_top: int | None = None,
    dry_run: bool = False,
    same_page: bool = False,
    skip_expand: bool = False,
    top_level_only: bool = True,
) -> dict:
    """回复指定评论。"""
    if not cid and not text_match:
        return {"ok": False, "error": "请提供 --to-cid 或 --match"}

    text_match = _normalize_comment_text(text_match) or (text_match or "").strip()
    if len(text_match) > 60:
        text_match = text_match[:60]

    url = _video_url(video_url)
    if same_page:
        ready = await _video_page_ready(page, url)
        if ready.get("ok"):
            print(f"已在目标视频评论区: {url}")
        else:
            await ensure_video_comment_context(page, url)
    else:
        print(f"打开视频: {url}")
        await ensure_video_comment_context(page, url)
    if not same_page:
        await _scroll_to_comments(page)
    from douyin_scraper.browser_comment_index import _wait_comment_panel_ready

    if not await _wait_comment_panel_ready(page):
        print("  评论区加载较慢，继续尝试定位…")
    await _wait_for_comment_list(page)
    await asyncio.sleep(0.2)

    target_desc = f"nick={nickname}" if nickname else ""
    if cid:
        target_desc += f" cid={cid}" if target_desc else f"cid={cid}"
    if text_match:
        target_desc += f" | text={text_match[:30]}"

    nick = _normalize_nickname(nickname)
    pos_kwargs = _comment_position_kwargs(
        list_index=list_index, dom_index=dom_index, scroll_top=scroll_top
    )
    if dry_run:
        row = await _scroll_to_target_comment(
            page,
            nickname=nick,
            text_match=text_match,
            max_scrolls=120,
            same_page=same_page,
            skip_expand=skip_expand,
            top_level_only=top_level_only,
            **pos_kwargs,
        )
        found = row is not None
        if not found:
            await _save_debug_screenshot(page)
            hint = "建议加 --match \"评论正文片段\""
            if not text_match and cid:
                hint = "页面通常不含 cid，请加 --match \"评论正文片段\""
            return {
                "ok": False,
                "dry_run": True,
                "error": f"试运行：未找到目标评论 ({target_desc})。{hint}",
                "url": url,
            }
        print("  试运行：定位成功，跳过点击发送", flush=True)
        return {"ok": True, "dry_run": True, "action": "reply", "url": url, "target": target_desc, "text": text}

    found = await _click_reply_button(
        page,
        cid=cid,
        text_match=text_match,
        nickname=nick,
        max_scrolls=120,
        same_page=same_page,
        skip_expand=skip_expand,
        top_level_only=top_level_only,
        **pos_kwargs,
    )
    if not found:
        await _save_debug_screenshot(page, "reply_not_found")
        hint = "可尝试 --match \"评论正文片段\""
        if not text_match and cid:
            hint = "页面通常不含 cid，请用 --match \"评论正文片段\""
        return {
            "ok": False,
            "error": f"未找到目标评论或回复输入框 ({target_desc})。{hint}",
            "url": url,
        }

    print("  输入回复内容…", flush=True)
    typed = False
    for attempt in range(6):
        if await _type_comment(
            page,
            text,
            reply_mode=True,
            nickname=nick,
            text_match=text_match,
        ):
            typed = True
            break
        row = await _locate_target_comment_row(
            page, nickname=nick, text_match=text_match
        )
        if row:
            await _expand_collapsed_reply_threads(
                page, nickname=nick, text_match=text_match, near_only=True
            )
            row = await _locate_target_comment_row(
                page, nickname=nick, text_match=text_match
            ) or row
            await _click_reply_on_row(page, row)
        await asyncio.sleep(0.35)
    if not typed:
        await _save_debug_screenshot(page, "reply_no_input")
        return {"ok": False, "error": f"回复输入框未出现 ({target_desc})", "url": url, "target": target_desc}

    if not await _verify_reply_target(page, nickname=nick, text_match=text_match):
        await _save_debug_screenshot(page, "reply_wrong_target")
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        return {
            "ok": False,
            "error": f"目标评论校验失败，已中止发送（避免回复错人）: {target_desc}",
            "url": url,
            "target": target_desc,
        }

    await asyncio.sleep(0.15)
    print(f"准备发送: {text} | 目标: {target_desc}")
    if not await _click_post(
        page,
        reply_mode=True,
        text=text,
        nickname=nick,
        text_match=text_match,
    ):
        await _save_debug_screenshot(page, "reply_no_post")
        return {"ok": False, "error": "发送失败：未能点击发送按钮或评论未成功发布", "url": url, "target": target_desc}

    await asyncio.sleep(0.4)
    result = {"ok": True, "action": "reply", "url": url, "target": target_desc, "text": text}
    if cid:
        result["cid"] = cid
        _save_progress(cid)
    return result


def _collect_comments_from_json(data: dict, *, only_top_level: bool = True) -> list[dict]:
    comments: list[dict] = []
    if data.get("all_comments"):
        comments.extend(data["all_comments"])
    else:
        for item in data.get("items") or []:
            video = item.get("video") or {}
            for c in item.get("comments") or []:
                row = {**c}
                row.setdefault("work_id", video.get("work_id", ""))
                row.setdefault("video_url", video.get("work_url", ""))
                row.setdefault("video_title", video.get("title", ""))
                comments.append(row)

    if only_top_level:
        comments = [c for c in comments if not c.get("is_reply")]
    return comments


async def batch_reply(
    json_path: Path | str = "",
    text: str = "",
    *,
    targets: list[dict] | None = None,
    limit: int = 10,
    skip_replied: bool = True,
    dry_run: bool = False,
    delay_range: tuple[float, float] = (60.0, 60.0),
    headless: bool = False,
    browser_session: Any | None = None,
) -> dict:
    """根据 search-comments 导出的 JSON 批量回复。可复用已有 browser_session。"""
    from douyin_scraper.browser_session import BrowserSession, open_browser_session

    done = _load_progress() if skip_replied else set()

    if targets is None:
        data = json.loads(Path(json_path).read_text(encoding="utf-8"))
        comments = _collect_comments_from_json(data)
        targets = []
        for c in comments:
            cid = str(c.get("cid", ""))
            if not cid:
                continue
            if skip_replied and cid in done:
                continue
            if not c.get("video_url") and c.get("work_id"):
                c["video_url"] = f"{BASE_URL}/video/{c['work_id']}"
            if not c.get("video_url"):
                continue
            targets.append(c)
            if len(targets) >= limit:
                break

    print(f"待回复 {len(targets)} 条（跳过已回复 {len(done)} 条）")
    results: list[dict] = []

    owns_session = browser_session is None
    if owns_session:
        browser_session = await open_browser_session(headless=headless)
    page = browser_session.page

    from autodouyin import wait_until_logged_in
    from douyin_scraper.browser_session import ensure_page_ready, is_session_usable

    page = await ensure_page_ready(browser_session, headless=headless)
    await wait_until_logged_in(page, browser_session.context)
    try:
        for i, comment in enumerate(targets, 1):
            reply_text = comment.get("reply_text") or _render_template(text, comment)
            score = comment.get("intent_score")
            extra = f" | 需求分={score}" if score is not None else ""
            print(f"[{i}/{len(targets)}] 回复 {comment.get('nickname')} | {comment.get('text', '')[:30]}{extra}")
            print(f"  -> {reply_text[:50]}")
            nick, match_text = _comment_match_parts(comment)
            pos_kwargs = _comment_position_kwargs(comment)
            res: dict[str, Any] | None = None
            for attempt in range(2):
                try:
                    if not is_session_usable(browser_session):
                        page = await ensure_page_ready(browser_session, headless=headless)
                    res = await reply_to_comment(
                        page,
                        comment["video_url"],
                        reply_text,
                        cid=str(comment.get("cid", "")),
                        text_match=match_text,
                        nickname=nick,
                        dry_run=dry_run,
                        **pos_kwargs,
                    )
                    break
                except PlaywrightError as exc:
                    if attempt == 0 and "closed" in str(exc).lower():
                        print("  浏览器已关闭，正在恢复后重试…")
                        page = await ensure_page_ready(browser_session, headless=headless)
                        continue
                    res = {"ok": False, "error": str(exc)}
                    break
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                    break
            if res is None:
                res = {"ok": False, "error": "未知错误"}
            results.append({**res, "comment": comment})
            if res.get("ok") and not dry_run:
                print("  ✓ 已发送")
            elif not res.get("ok"):
                print(f"  ✗ {res.get('error')}")
            if i < len(targets):
                await random_delay(*delay_range)
    finally:
        if owns_session:
            await browser_session.close(save_cookie=not dry_run)

    ok_count = sum(1 for r in results if r.get("ok"))
    return {
        "total": len(targets),
        "success": ok_count,
        "failed": len(targets) - ok_count,
        "results": results,
        "dry_run": dry_run,
    }


async def run_reply_job(
    *,
    video_url: str = "",
    text: str = "",
    cid: str = "",
    text_match: str = "",
    nickname: str = "",
    json_path: str = "",
    limit: int = 10,
    dry_run: bool = False,
    headless: bool = False,
    mode: str = "reply",
) -> dict:
    if json_path:
        return await batch_reply(
            json_path,
            text,
            limit=limit,
            dry_run=dry_run,
            headless=headless,
        )

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless, args=BROWSER_ARGS)
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="zh-CN",
        )
        await context.add_init_script(CLIPBOARD_HOOK_SCRIPT)
        page = await context.new_page()
        cookie_loaded = await load_cookies(context)

        await page.goto(BASE_URL, wait_until="domcontentloaded")
        await prepare_browser_session(page)
        await random_delay(2, 3)
        await ensure_logged_in(page, context, cookie_loaded)

        if mode == "post":
            result = await post_video_comment(page, video_url, text, dry_run=dry_run)
        else:
            result = await reply_to_comment(
                page,
                video_url,
                text,
                cid=cid,
                text_match=text_match,
                nickname=nickname,
                dry_run=dry_run,
            )

        if not dry_run:
            await save_cookies(context)
        await browser.close()
        return result


def run_reply_sync(**kwargs: Any) -> dict:
    return asyncio.run(run_reply_job(**kwargs))
