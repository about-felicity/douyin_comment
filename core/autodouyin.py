"""
抖音 Web 自动化：搜索 -> 进入视频页 -> hover 分享 -> 点击复制链接 -> 可选下载

使用方法:
  1. pip install playwright requests
  2. playwright install chromium
  3. 第一次运行会打开浏览器，手动登录抖音后按回车继续
  4. python autodouyin.py
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import sys
import time
import weakref
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from playwright.async_api import BrowserContext, Page, async_playwright

from douyin_core import download_from_share, extract_fst_url

import sys

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from project_paths import (  # noqa: E402
    DOUYIN_COOKIES_FILE,
    DOUYIN_LINKS_JSON,
    DOUYIN_LINKS_TXT,
    VIDEOS_DIR,
    setup_sys_path,
)

setup_sys_path()

# ========== 配置区 ==========
KEYWORD = "浅香氨基酸蓬松洗发水"
MAX_VIDEOS = 10
OUTPUT_FILE = DOUYIN_LINKS_JSON
OUTPUT_TXT = DOUYIN_LINKS_TXT
COOKIE_FILE = DOUYIN_COOKIES_FILE
HEADLESS = False
DOWNLOAD_VIDEOS = False          # True=抓到链接后立即下载；False=只写入 douyin_links.txt
MAX_RETRY = 99
# ============================

SHARE_URL_RE = re.compile(r"https?://v\.douyin\.com/[A-Za-z0-9_-]+/?")
VIDEO_ID_RE = re.compile(r"/video/(\d+)")

CLIPBOARD_HOOK_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.__copiedShareText = null;
if (!window.__shareHookInstalled) {
    window.__shareHookInstalled = true;
    if (navigator.clipboard && navigator.clipboard.writeText) {
        const origWrite = navigator.clipboard.writeText.bind(navigator.clipboard);
        navigator.clipboard.writeText = async (text) => {
            window.__copiedShareText = text;
            try { return await origWrite(text); } catch (_) { return; }
        };
    }
    const origExec = document.execCommand.bind(document);
    document.execCommand = function(cmd, ...rest) {
        const result = origExec(cmd, ...rest);
        if (cmd === 'copy') {
            const text = window.getSelection()?.toString?.() || '';
            if (text) window.__copiedShareText = text;
        }
        return result;
    };
}
"""


async def random_delay(min_sec=0.8, max_sec=2.5):
    await asyncio.sleep(random.uniform(min_sec, max_sec))


async def save_cookies(context: BrowserContext):
    cookies = await context.cookies()
    Path(COOKIE_FILE).write_text(
        json.dumps(cookies, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Cookie 已保存到 {COOKIE_FILE}")


async def load_cookies(context: BrowserContext) -> bool:
    cookie_path = Path(COOKIE_FILE)
    if not cookie_path.exists():
        return False
    try:
        cookies = json.loads(cookie_path.read_text(encoding="utf-8"))
        await context.add_cookies(cookies)
        print(f"已加载 Cookie: {COOKIE_FILE}")
        return True
    except Exception as exc:
        print(f"Cookie 加载失败: {exc}")
        return False


async def get_login_status(page: Page) -> dict:
    """检测当前页面登录状态。"""
    return await page.evaluate(
        """
        () => {
            const cookie = document.cookie || '';
            const hasPassport = cookie.includes('passport_csrf_token')
                || cookie.includes('sid_tt')
                || cookie.includes('sessionid')
                || cookie.includes('uid_tt');
            const hasLoginFlag = /LOGIN_STATUS=1/.test(cookie);
            const avatar = document.querySelector(
                '[data-e2e="user-avatar"], [data-e2e="live-avatar"], '
                + '[data-e2e="nav-avatar"], header [class*="avatar"]'
            );
            const loginTexts = new Set(['登录', '立即登录', '扫码登录']);
            const loginBtn = [...document.querySelectorAll('button, p, span, div, a')].find((el) => {
                if (!el.offsetParent) return false;
                const t = (el.innerText || '').trim();
                return loginTexts.has(t) || (t.length <= 6 && /^登录/.test(t));
            });
            const logged_in = (!!avatar && hasPassport) || hasLoginFlag
                || (hasPassport && !loginBtn);
            return {
                logged_in,
                has_passport: hasPassport,
                has_login_flag: hasLoginFlag,
                has_avatar: !!avatar,
                has_login_btn: !!loginBtn,
            };
        }
        """
    )


def is_logged_in(status: dict) -> bool:
    """已登录：页面上有头像/登录标记，或有效 Cookie 且无登录按钮。"""
    return bool(status.get("logged_in"))


_COMMENT_LOGIN_GATE_JS = """
() => {
    const body = (document.body?.innerText || '').replace(/\\s+/g, '');
    if (/登录后.*(查看|发表|畅享|更多)|请先登录|登录查看更多|登录后查看/.test(body)) {
        return true;
    }
    return [...document.querySelectorAll('div, p, span, button, a')].some((el) => {
        if (!el.offsetParent) return false;
        const t = (el.innerText || '').replace(/\\s+/g, '');
        return t.length > 0 && t.length <= 36
            && /登录后/.test(t)
            && /(查看|发表|更多|评论|畅享)/.test(t);
    });
}
"""


async def detect_comment_login_gate(page: Page) -> bool:
    """评论区是否提示需要登录（未登录时通常只能看到少量评论）。"""
    try:
        return bool(await page.evaluate(_COMMENT_LOGIN_GATE_JS))
    except Exception:
        return False


async def wait_until_logged_in(
    page: Page,
    context: BrowserContext,
    *,
    timeout: float = 600.0,
    poll_interval: float = 2.0,
) -> bool:
    """轮询等待用户在浏览器中完成登录，检测到后自动继续。"""
    deadline = time.monotonic() + timeout
    prompted = False
    while time.monotonic() < deadline:
        try:
            status = await get_login_status(page)
        except Exception:
            status = {}
        if is_logged_in(status):
            print("登录状态: 已登录，开始执行任务")
            await save_cookies(context)
            return True
        if not prompted:
            print("请在浏览器中完成登录，检测到登录后自动开始（无需按回车）…")
            prompted = True
        await asyncio.sleep(poll_interval)
    print("登录等待超时，仍将继续尝试（可能失败）")
    return False


async def ensure_logged_in(page: Page, context: BrowserContext, cookie_loaded: bool):
    status = await get_login_status(page)
    if is_logged_in(status):
        print("登录状态: 已登录")
        return

    print("登录状态: 未登录")
    if cookie_loaded:
        print("已加载 Cookie 但可能已过期，请在浏览器中重新登录")
    print("\n" + "=" * 52)
    print("  请在弹出的浏览器窗口中完成抖音登录")
    print("  登录成功后程序会自动继续（无需按回车）")
    print("=" * 52 + "\n")

    ok = await wait_until_logged_in(page, context, timeout=600.0)
    if ok:
        return

    status = await get_login_status(page)
    if is_logged_in(status):
        print("登录状态: 已登录")
        return
    print("登录状态: 仍未检测到登录，后续操作可能失败（评论抓取/回复会受限）")


async def ensure_comment_access(page: Page, context: BrowserContext) -> bool:
    """视频页评论操作前：检查登录与评论区门禁，未通过则提醒并等待登录。"""
    status = await get_login_status(page)
    gated = await detect_comment_login_gate(page)

    if is_logged_in(status) and not gated:
        return True

    if gated:
        print("评论区提示需要登录才能查看更多评论")
    elif not is_logged_in(status):
        print("当前未登录，只能看到少量评论")

    await ensure_logged_in(page, context, Path(COOKIE_FILE).exists())
    await asyncio.sleep(1.0)

    try:
        await page.reload(wait_until="domcontentloaded")
        await asyncio.sleep(1.2)
    except Exception:
        pass

    status = await get_login_status(page)
    gated = await detect_comment_login_gate(page)
    if is_logged_in(status) and not gated:
        print("登录验证通过，可正常抓取/回复评论")
        return True

    if gated:
        print("警告: 登录后评论区仍有限制，请确认账号已登录或手动刷新页面")
    elif not is_logged_in(status):
        print("警告: 仍未检测到登录，将继续尝试但可能只能抓到少量评论")
    return is_logged_in(status)


LOGIN_SAVE_DISMISS_LABELS = (
    "暂不",
    "以后再说",
    "取消",
    "关闭",
    "我知道了",
    "知道了",
    "不用了",
    "下次再说",
    "不再提示",
    "Skip",
    "Not now",
)

_OVERLAY_SESSIONS: weakref.WeakKeyDictionary[BrowserContext, OverlaySession] = weakref.WeakKeyDictionary()


@dataclass
class OverlaySession:
    """每个浏览器会话的弹窗状态（登录保存/验证弹窗只会出现一次）。"""

    login_save_handled: bool = False
    verify_handled: bool = False


def _overlay_session(context: BrowserContext) -> OverlaySession:
    session = _OVERLAY_SESSIONS.get(context)
    if session is None:
        session = OverlaySession()
        _OVERLAY_SESSIONS[context] = session
    return session


async def _has_login_save_popup(page: Page) -> bool:
    return bool(
        await page.evaluate(
            """
            () => {
                const body = document.body;
                if (!body) return false;
                const bodyText = body.innerText || '';
                return /保存.*登录|登录.*保存|记住.*登录|是否保存|保存密码/.test(bodyText);
            }
            """
        )
    )


async def _click_overlay_button(page: Page, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        try:
            btn = page.get_by_text(label, exact=True).first
            if await btn.is_visible(timeout=250):
                await btn.click(timeout=2000)
                return label
        except Exception:
            continue

    return await page.evaluate(
        """
        (labels) => {
            const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const clickables = [...document.querySelectorAll('button, span, div, a, p')];
            for (const label of labels) {
                const btn = clickables.find((el) => norm(el.innerText) === label && el.offsetParent);
                if (btn) {
                    btn.click();
                    return label;
                }
            }
            const close = document.querySelector(
                '[aria-label="关闭"], [aria-label="close"], [class*="close-icon"], [class*="Close"]'
            );
            if (close && close.offsetParent) {
                (close.closest('button, div, span') || close).click();
                return 'close-icon';
            }
            return null;
        }
        """,
        list(labels),
    )


async def _has_verify_overlay(page: Page) -> bool:
    """仅识别真正挡住操作的验证弹窗，避免把普通页面元素误判为验证码。"""
    return bool(
        await page.evaluate(
            """
            () => {
                const visible = (el) => {
                    if (!el || !el.offsetParent) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 80 && r.height > 40;
                };
                const captchaNodes = [
                    ...document.querySelectorAll(
                        '[class*="captcha"], [class*="secsdk-captcha"], [id*="captcha"], '
                        + 'iframe[src*="captcha"], iframe[src*="secsdk"]'
                    ),
                ].filter(visible);
                if (captchaNodes.length) return true;

                const dialogs = [...document.querySelectorAll('div, section')].filter((el) => {
                    if (!visible(el)) return false;
                    const t = (el.innerText || '').replace(/\\s+/g, '');
                    return /安全验证|人机验证|请完成验证|滑动验证|拖动滑块/.test(t)
                        && t.length < 400;
                });
                return dialogs.length > 0;
            }
            """
        )
    )


async def _dismiss_login_save_popup(page: Page, wait_seconds: float = 6.0) -> None:
    """处理「是否保存登录信息」弹窗（每会话仅出现一次）。"""
    if not await _has_login_save_popup(page):
        return

    print("检测到登录保存弹窗…")
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        clicked = await _click_overlay_button(page, LOGIN_SAVE_DISMISS_LABELS)
        if clicked:
            print(f"  已关闭: {clicked}")
            await asyncio.sleep(0.6)
            if not await _has_login_save_popup(page):
                return

        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass

        if not await _has_login_save_popup(page):
            return
        await asyncio.sleep(0.5)

    if await _has_login_save_popup(page):
        print(f"  等待约 {wait_seconds:.0f}s 自动消失（也可手动点击）…")
        await asyncio.sleep(wait_seconds)


async def _wait_verify_overlay(page: Page, timeout: float = 45.0) -> None:
    """等待用户手动完成验证弹窗。"""
    session = _overlay_session(page.context)
    if session.verify_handled:
        return
    if not await _has_verify_overlay(page):
        session.verify_handled = True
        return

    print("检测到验证窗口，请在浏览器中完成验证（滑块/验证码）…")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await asyncio.sleep(1.5)
        if not await _has_verify_overlay(page):
            print("  验证已完成")
            session.verify_handled = True
            return

    print("  验证等待超时，继续执行…")
    session.verify_handled = True


async def prepare_browser_session(page: Page, *, login_wait_seconds: float = 6.0) -> None:
    """浏览器首次打开后调用一次：处理登录保存弹窗 + 验证窗。"""
    session = _overlay_session(page.context)
    if not session.login_save_handled:
        await _dismiss_login_save_popup(page, wait_seconds=login_wait_seconds)
        session.login_save_handled = True
    await _wait_verify_overlay(page, timeout=45)


async def on_page_navigated(page: Page, *, verify_timeout: float = 0.0) -> None:
    """页面跳转后：若出现验证窗则等待；否则仅在首次打开时做一次检查。"""
    session = _overlay_session(page.context)
    if await _has_verify_overlay(page):
        await _wait_verify_overlay(page, timeout=verify_timeout or 45.0)
        return
    if session.verify_handled:
        return
    if verify_timeout <= 0:
        return
    await _wait_verify_overlay(page, timeout=verify_timeout)


async def dismiss_page_overlays(page: Page, wait_seconds: float = 7.0) -> None:
    """兼容旧调用：等价于 prepare + navigate 的合并逻辑。"""
    session = _overlay_session(page.context)
    if not session.login_save_handled:
        await prepare_browser_session(page, login_wait_seconds=wait_seconds)
    else:
        await on_page_navigated(page, verify_timeout=min(30.0, wait_seconds))


async def wait_for_search_results(page: Page, keyword: str, timeout_ms: int = 12000):
    """快速轮询搜索结果，有视频链接即返回。"""
    print("  等待搜索结果…")
    started = time.monotonic()
    deadline = started + timeout_ms / 1000
    last_print = started
    while time.monotonic() < deadline:
        if await _has_verify_overlay(page):
            print("  搜索页出现验证窗口，请完成滑块/验证码…")
            await _wait_verify_overlay(page, timeout=60.0)

        count = await page.locator('a[href*="/video/"]').count()
        if count > 0:
            print(f"  搜索结果已加载，可见视频 {count} 个")
            return

        now = time.monotonic()
        if now - last_print >= 3:
            print(f"  加载中… {int(now - started)}s，可见视频 {count} 个")
            last_print = now

        try:
            await page.mouse.wheel(0, 700)
        except Exception:
            pass
        await asyncio.sleep(0.35)

    try:
        await page.screenshot(path="debug_search_results.png")
    except Exception:
        pass
    raise RuntimeError(f"搜索结果未加载: {keyword}")


async def switch_to_video_tab(page: Page):
    """从「综合」切到「视频」标签（对应截图顶部的 综合 / 视频 / 用户 / 直播）。"""
    if "type=video" in (page.url or ""):
        print("  已在「视频」搜索结果页，跳过标签切换")
        return
    tab_selectors = [
        '[data-e2e="search-tab-video"]',
        'span:text-is("视频")',
        'div[role="tab"]:has-text("视频")',
    ]
    for sel in tab_selectors:
        tab = page.locator(sel).first
        try:
            if await tab.is_visible(timeout=2000):
                await tab.click()
                await asyncio.sleep(0.25)
                print("  已切换到「视频」标签")
                return
        except Exception:
            continue


async def _open_video_search_url(page: Page, keyword: str) -> None:
    encoded = quote(keyword, safe="")
    search_url = f"https://www.douyin.com/search/{encoded}?type=video"
    await page.goto(search_url, wait_until="domcontentloaded")
    await asyncio.sleep(0.25)
    print(f"  直达视频搜索: {search_url}")


async def _search_via_searchbar(page: Page, keyword: str) -> None:
    search_input = page.locator(
        'input[data-e2e="searchbar-input"], '
        'input[placeholder*="搜索"], '
        'input[type="search"]'
    ).first
    await search_input.wait_for(state="visible", timeout=4000)
    await search_input.click()
    await asyncio.sleep(0.15)
    await search_input.fill("")
    await search_input.fill(keyword)
    await asyncio.sleep(0.15)

    search_btn = page.locator(
        '[data-e2e="searchbar-button"], button:has-text("搜索")'
    ).first
    if await search_btn.is_visible(timeout=800):
        await search_btn.click()
    else:
        await page.keyboard.press("Enter")

    await asyncio.sleep(0.8)
    if "/search/" not in page.url and "type=video" not in page.url:
        raise RuntimeError("搜索框提交后未进入搜索结果页")
    print(f"  搜索框提交成功: {page.url}")


async def search_keyword(page: Page, keyword: str):
    """
    搜索关键词，进入视频搜索结果页。

    默认直达 /search/{keyword}?type=video（最快）；
    失败再回退顶部搜索框。
    """
    print(f"\n搜索关键词: {keyword}")

    try:
        await _open_video_search_url(page, keyword)
    except Exception as exc:
        print(f"  直达 URL 失败 ({exc})，改用搜索框")
        await _search_via_searchbar(page, keyword)
        await switch_to_video_tab(page)

    await on_page_navigated(page, verify_timeout=15.0)
    await wait_for_search_results(page, keyword)


async def search_keyword_with_retry(page: Page, keyword: str):
    for attempt in range(1, MAX_RETRY + 1):
        try:
            await search_keyword(page, keyword)
            return
        except Exception as exc:
            reason = f"搜索「{keyword}」第 {attempt} 次失败: {exc}"
            print(f"  {reason}")
            try:
                await page.screenshot(path=f"debug_search_{attempt}.png")
            except Exception:
                pass
            wait_for_manual_fix(reason)
    raise RuntimeError(f"搜索失败: {keyword}")


async def collect_video_ids(page: Page, max_videos: int) -> list[str]:
    """从搜索结果页收集 /video/{id}，滚动加载直到数量足够。"""
    seen: set[str] = set()
    stable_rounds = 0

    # 优先只在搜索结果区域内取链接，避免右侧推荐区干扰
    scope_selectors = [
        '[data-e2e="search-result"] a[href*="/video/"]',
        '[data-e2e="search-video-item"] a[href*="/video/"]',
        'main a[href*="/video/"]',
        'a[href*="/video/"]',
    ]

    while len(seen) < max_videos and stable_rounds < 5:
        hrefs: list[str] = []
        for sel in scope_selectors:
            hrefs = await page.eval_on_selector_all(
                sel,
                "els => els.map(el => el.href || el.getAttribute('href')).filter(Boolean)",
            )
            if hrefs:
                break

        before = len(seen)
        for href in hrefs:
            match = VIDEO_ID_RE.search(href)
            if match:
                seen.add(match.group(1))
            if len(seen) >= max_videos:
                break

        print(f"  已收集 {len(seen)}/{max_videos} 个视频 ID")

        if len(seen) == before:
            stable_rounds += 1
        else:
            stable_rounds = 0

        if len(seen) < max_videos:
            await page.mouse.wheel(0, 1200)
            await asyncio.sleep(random.uniform(0.4, 0.7))

    video_ids = list(seen)[:max_videos]
    print(f"共收集到 {len(video_ids)} 个视频 ID")
    return video_ids


async def install_clipboard_hook(page: Page):
    await page.evaluate(
        """
        () => {
            window.__copiedShareText = null;
        }
        """
    )


async def wait_for_video_page(page: Page):
    """等待视频页核心区域加载完成。"""
    markers = [
        "video",
        '[data-e2e="video-player"]',
        '[data-e2e="browse-video"]',
        '[data-e2e="video-desc"]',
    ]
    for sel in markers:
        try:
            await page.locator(sel).first.wait_for(state="visible", timeout=12000)
            return
        except Exception:
            continue


async def find_share_button(page: Page):
    """
    视频页右侧操作栏的分享按钮（截图里是心形/评论/收藏/分享那一列）。
    优先 data-e2e，其次按「分享」文案或 share-count 附近元素定位。
    """
    selectors = [
        '[data-e2e="video-share-icon-container"]',
        '[data-e2e="share-icon"]',
        '[data-e2e="video-share-icon"]',
        '[data-e2e="share-btn"]',
        '[data-e2e="video-share-container"]',
        'div[class*="share-icon"]',
    ]
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if await loc.is_visible(timeout=1500):
                return loc
        except Exception:
            continue

    share_count = page.locator('[data-e2e="share-count"]').first
    try:
        if await share_count.is_visible(timeout=1500):
            container = share_count.locator(
                "xpath=ancestor::*[contains(@class,'share') or contains(@class,'action')][1]"
            )
            if await container.count() > 0:
                return container.first
            return share_count
    except Exception:
        pass

    return page.get_by_role("button", name=re.compile("分享")).first


async def find_copy_link_button(page: Page):
    """分享弹层左下角的「复制链接」。"""
    selectors = [
        '[data-e2e="share-copy"]',
        '[data-e2e="share-copy-link"]',
        '[data-e2e="video-share-copy-link"]',
    ]
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if await loc.is_visible(timeout=1500):
                return loc
        except Exception:
            continue

    return page.get_by_text("复制链接", exact=True).first


async def open_share_panel(page: Page, share_btn):
    """先 hover 弹出分享层；没出现则 click 再试（两种页面布局）。"""
    await share_btn.hover()
    await random_delay(0.8, 1.5)
    copy_btn = page.get_by_text("复制链接", exact=True).first
    if await copy_btn.count() > 0:
        try:
            if await copy_btn.is_visible(timeout=2000):
                return copy_btn
        except Exception:
            pass

    await share_btn.click()
    await random_delay(0.8, 1.5)
    return await find_copy_link_button(page)


def extract_share_url(text: str | None) -> str | None:
    if not text:
        return None
    match = SHARE_URL_RE.search(text)
    return match.group(0) if match else extract_fst_url(text)


def append_link_to_txt(item: dict):
    """只写入含 v.douyin.com 的有效分享口令。"""
    line = (item.get("share_text") or item.get("share_url") or "").strip()
    if not line or not SHARE_URL_RE.search(line):
        return
    txt_path = Path(OUTPUT_TXT)
    existing = txt_path.read_text(encoding="utf-8") if txt_path.exists() else ""
    if line in existing:
        return
    with txt_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(f"  已写入 {OUTPUT_TXT}")


def wait_for_manual_fix(reason: str):
    """失败后暂停，用户手动过验证/操作后按回车重试上一步。"""
    print(f"\n{'=' * 56}")
    print(f"  需要人工处理: {reason}")
    print("  请在浏览器中完成验证或手动复制链接，然后回到终端按回车重试...")
    print(f"{'=' * 56}")
    input()


async def get_share_link_from_video_page(page: Page, video_id: str) -> dict:
    """
    进入单个视频页，hover 分享按钮，点击「复制链接」，返回分享口令/短链。
    """
    page_url = f"https://www.douyin.com/video/{video_id}"
    await page.goto(page_url, wait_until="domcontentloaded")
    await on_page_navigated(page)
    await wait_for_video_page(page)
    await random_delay(1.5, 2.5)
    await install_clipboard_hook(page)

    captured_from_network: list[str] = []

    async def on_response(response):
        try:
            url = response.url
            if "share" not in url.lower() or response.status != 200:
                return
            body = await response.json()
            text = json.dumps(body, ensure_ascii=False)
            match = SHARE_URL_RE.search(text)
            if match:
                captured_from_network.append(match.group(0))
        except Exception:
            pass

    def handle_response(response):
        asyncio.create_task(on_response(response))

    page.on("response", handle_response)

    share_btn = await find_share_button(page)
    await share_btn.scroll_into_view_if_needed()
    copy_btn = await open_share_panel(page, share_btn)
    await copy_btn.wait_for(state="visible", timeout=8000)
    await copy_btn.click()
    await random_delay(0.5, 1.0)

    share_text = await page.evaluate("window.__copiedShareText")
    if not share_text:
        try:
            share_text = await page.evaluate(
                "async () => { try { return await navigator.clipboard.readText(); } catch (_) { return null; } }"
            )
        except Exception:
            share_text = None

    share_url = extract_share_url(share_text)
    if not share_url and captured_from_network:
        share_url = captured_from_network[-1]

    title = ""
    try:
        title = await page.locator(
            '[data-e2e="video-desc"], [class*="title"], h1'
        ).first.inner_text(timeout=2000)
        title = title.strip().split("\n")[0][:120]
    except Exception:
        pass

    page.remove_listener("response", handle_response)

    return {
        "video_id": video_id,
        "page_url": page_url,
        "title": title,
        "share_text": share_text or "",
        "share_url": share_url or "",
    }


async def read_clipboard_share(page: Page) -> str | None:
    try:
        text = await page.evaluate(
            "async () => { try { return await navigator.clipboard.readText(); } catch (_) { return null; } }"
        )
        if text and ("douyin" in text or SHARE_URL_RE.search(text)):
            return text.strip()
    except Exception:
        pass
    return None


async def get_share_link_with_retry(page: Page, video_id: str) -> dict:
    """失败或未拿到短链时暂停，用户手动过验证后自动重试当前视频。"""
    last_item: dict = {
        "video_id": video_id,
        "page_url": f"https://www.douyin.com/video/{video_id}",
        "share_text": "",
        "share_url": "",
    }

    for attempt in range(1, MAX_RETRY + 1):
        try:
            if attempt > 1:
                manual_text = await read_clipboard_share(page)
                if manual_text:
                    share_url = extract_share_url(manual_text)
                    if share_url or manual_text:
                        last_item = {
                            "video_id": video_id,
                            "page_url": f"https://www.douyin.com/video/{video_id}",
                            "title": last_item.get("title", ""),
                            "share_text": manual_text,
                            "share_url": share_url or extract_fst_url(manual_text) or "",
                        }
                        print("  已从剪贴板读取分享内容")
                        return last_item

            last_item = await get_share_link_from_video_page(page, video_id)
            if last_item.get("share_url") or last_item.get("share_text"):
                return last_item

            reason = f"视频 {video_id} 第 {attempt} 次未拿到分享链接"
            print(f"  {reason}")
            await page.screenshot(path=f"debug_{video_id}_{attempt}.png")
            wait_for_manual_fix(reason)
        except Exception as exc:
            reason = f"视频 {video_id} 第 {attempt} 次出错: {exc}"
            print(f"  {reason}")
            await page.screenshot(path=f"debug_{video_id}_{attempt}.png")
            wait_for_manual_fix(reason)

    return last_item


async def search_and_collect(keyword: str, max_videos: int) -> list[dict]:
    results: list[dict] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="zh-CN",
            permissions=["clipboard-read", "clipboard-write"],
        )
        await context.add_init_script(CLIPBOARD_HOOK_SCRIPT)

        page = await context.new_page()
        cookie_loaded = await load_cookies(context)

        print("正在打开抖音...")
        await page.goto("https://www.douyin.com", wait_until="domcontentloaded")
        await prepare_browser_session(page)
        await random_delay(2, 3)
        await ensure_logged_in(page, context, cookie_loaded)

        await search_keyword_with_retry(page, keyword)
        video_ids = await collect_video_ids(page, max_videos)

        txt_path = Path(OUTPUT_TXT)
        if not txt_path.exists():
            txt_path.write_text(
                f"# 关键词: {keyword} | 开始: {datetime.now().isoformat(timespec='seconds')}\n",
                encoding="utf-8",
            )

        for idx, video_id in enumerate(video_ids, start=1):
            print(f"\n[{idx}/{len(video_ids)}] 处理视频 {video_id}")
            item = await get_share_link_with_retry(page, video_id)

            if item.get("share_url"):
                print(f"  分享短链: {item['share_url']}")
            if item.get("share_text"):
                print(f"  分享口令: {item['share_text'][:80]}...")
            append_link_to_txt(item)

            if DOWNLOAD_VIDEOS and item.get("share_url"):
                VIDEOS_DIR.mkdir(exist_ok=True)
                try:
                    saved = download_from_share(
                        item["share_text"] or item["share_url"],
                        VIDEOS_DIR,
                    )
                    item["video_path"] = saved
                    print(f"  视频已下载: {saved}")
                except Exception as exc:
                    item["download_error"] = str(exc)
                    print(f"  下载失败: {exc}")
                    wait_for_manual_fix(f"视频 {video_id} 下载失败: {exc}")
                    try:
                        saved = download_from_share(
                            item["share_text"] or item["share_url"],
                            VIDEOS_DIR,
                        )
                        item["video_path"] = saved
                        item.pop("download_error", None)
                        print(f"  重试下载成功: {saved}")
                    except Exception as retry_exc:
                        item["download_error"] = str(retry_exc)
                        print(f"  重试下载仍失败: {retry_exc}")

            results.append(item)
            await random_delay(1.5, 3.0)

        await save_cookies(context)
        await browser.close()

    return results


async def main():
    keyword = KEYWORD
    max_videos = MAX_VIDEOS
    if len(sys.argv) >= 2:
        keyword = sys.argv[1]
    if len(sys.argv) >= 3:
        max_videos = int(sys.argv[2])

    print("=" * 56)
    print("  抖音 Web 自动化：搜索 -> 分享 -> 复制链接 -> 下载")
    print("=" * 56)
    print(f"  关键词: {keyword}")
    print(f"  目标数量: {max_videos}")
    print(f"  输出 JSON: {OUTPUT_FILE}")
    print(f"  输出 TXT:  {OUTPUT_TXT}")
    print(f"  自动下载: {DOWNLOAD_VIDEOS}")
    print("  用法: python autodouyin.py [关键词] [数量]")
    print("=" * 56)

    start = time.time()
    results = await search_and_collect(keyword, max_videos)

    payload = {
        "keyword": keyword,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "count": len(results),
        "items": results,
    }
    Path(OUTPUT_FILE).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    ok = sum(1 for item in results if item.get("share_url"))
    downloaded = sum(1 for item in results if item.get("video_path"))
    print(f"\n完成: 共 {len(results)} 条，拿到分享链 {ok} 条，下载成功 {downloaded} 条")
    print(f"耗时: {time.time() - start:.1f} 秒")
    print(f"结果已保存: {OUTPUT_FILE} / {OUTPUT_TXT}")


if __name__ == "__main__":
    asyncio.run(main())
