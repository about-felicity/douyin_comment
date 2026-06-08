"""Pipeline 复用的 Playwright 浏览器会话。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from autodouyin import (
    CLIPBOARD_HOOK_SCRIPT,
    ensure_logged_in,
    load_cookies,
    prepare_browser_session,
    random_delay,
    save_cookies,
)
from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

BASE_URL = "https://www.douyin.com"

BROWSER_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-sandbox",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


@dataclass
class BrowserSession:
    """持有 playwright / browser / context / page，供搜索与回复共用。"""

    playwright: Playwright
    browser: Browser
    context: BrowserContext
    page: Page
    _owns_playwright: bool = True

    async def close(self, *, save_cookie: bool = True) -> None:
        if save_cookie:
            try:
                await save_cookies(self.context)
            except Exception:
                pass
        try:
            await self.browser.close()
        except Exception:
            pass
        if self._owns_playwright:
            try:
                await self.playwright.stop()
            except Exception:
                pass


async def _page_alive(page: Page) -> bool:
    try:
        await page.evaluate("() => true")
        return True
    except Exception:
        return False


def is_session_usable(session: BrowserSession) -> bool:
    """轻量检查：浏览器进程与标签页是否仍在（不做 evaluate）。"""
    try:
        return bool(session.browser.is_connected() and not session.page.is_closed())
    except Exception:
        return False


async def ensure_page_ready(
    session: BrowserSession, *, headless: bool = False
) -> Page:
    """仅在浏览器/标签页真正不可用时才恢复，避免每条评论都重启。"""
    import asyncio

    if is_session_usable(session):
        for _ in range(3):
            if await _page_alive(session.page):
                return session.page
            await asyncio.sleep(0.4)

    print("浏览器不可用，正在恢复会话（复用 Cookie，不重启整批任务）…")
    try:
        if session.browser.is_connected():
            for p in reversed(session.context.pages):
                if p.is_closed():
                    continue
                session.page = p
                if await _page_alive(p):
                    return session.page
            session.page = await session.context.new_page()
            if await _page_alive(session.page):
                return session.page
    except Exception:
        pass

    try:
        await session.close(save_cookie=False)
    except Exception:
        pass

    fresh = await open_browser_session(headless=headless)
    session.playwright = fresh.playwright
    session.browser = fresh.browser
    session.context = fresh.context
    session.page = fresh.page
    session._owns_playwright = fresh._owns_playwright
    return session.page


async def _launch_chromium(playwright: Playwright, *, headless: bool = False) -> Browser:
    """优先用 Playwright 自带 Chromium，缺失时回退到本机 Chrome。"""
    try:
        return await playwright.chromium.launch(headless=headless, args=BROWSER_ARGS)
    except Exception as exc:
        err = str(exc).lower()
        if "executable doesn't exist" not in err and "failed to launch" not in err:
            raise
        print("未找到 Playwright Chromium，改用本机 Chrome…", flush=True)
        return await playwright.chromium.launch(
            channel="chrome", headless=headless, args=BROWSER_ARGS
        )


async def open_browser_session(*, headless: bool = False) -> BrowserSession:
    pw = await async_playwright().start()
    browser = await _launch_chromium(pw, headless=headless)
    context = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        user_agent=USER_AGENT,
        locale="zh-CN",
    )
    await context.add_init_script(CLIPBOARD_HOOK_SCRIPT)
    page = await context.new_page()
    cookie_loaded = await load_cookies(context)

    print("正在打开抖音…")
    await page.goto(BASE_URL, wait_until="domcontentloaded")
    await prepare_browser_session(page)
    await ensure_logged_in(page, context, cookie_loaded)

    return BrowserSession(playwright=pw, browser=browser, context=context, page=page)


async def session_from_playwright(
    p: Playwright, *, headless: bool = False
) -> BrowserSession:
    """在已有 async_playwright 上下文内创建会话（由 with 语句管理 playwright 生命周期）。"""
    browser = await _launch_chromium(p, headless=headless)
    context = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        user_agent=USER_AGENT,
        locale="zh-CN",
    )
    await context.add_init_script(CLIPBOARD_HOOK_SCRIPT)
    page = await context.new_page()
    cookie_loaded = await load_cookies(context)

    print("正在打开抖音…")
    await page.goto(BASE_URL, wait_until="domcontentloaded")
    await prepare_browser_session(page)
    await ensure_logged_in(page, context, cookie_loaded)

    return BrowserSession(
        playwright=p,
        browser=browser,
        context=context,
        page=page,
        _owns_playwright=False,
    )
