"""
筷子科技 · KOC流量包 · 投放记录：逐条点击「投放内容」标题，记录标题与跳转链接。

用法:
  1. pip install playwright
  2. playwright install chromium
  3. python kuaizi_record_scraper.py
     或: python kuaizi_record_scraper.py --url "https://你的筷子后台地址"

流程:
  - 自动打开浏览器（默认筷子后台首页，也可自己改 --url）
  - 你在浏览器里登录，并进入「KOC流量包 → 全部投放记录」列表页
  - 回到终端按回车 → 自动向下滚动加载，逐条点击抓取（非仅第一屏12条）
  - 结果实时写入 kuaizi_output/投放链接_*.csv 与 .json
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.async_api import BrowserContext, Frame, Page, async_playwright

from project_paths import KUAIZI_COOKIES_FILE, KUAIZI_OUTPUT_DIR, setup_sys_path

setup_sys_path()

COOKIE_FILE = KUAIZI_COOKIES_FILE
OUTPUT_DIR = KUAIZI_OUTPUT_DIR
DEFAULT_START_URL = "https://pcp.kuaizi.co/user/login/"
HEADLESS = False
CLICK_DELAY = (1.0, 2.0)
PAGE_TURN_DELAY = (2.0, 3.5)
# 滚动加载：连续多轮没有新标题则停止
MAX_SCROLL_STABLE = 15


def _now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _safe_text(s: str, max_len: int = 500) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())[:max_len]


def _main_page(target: Page | Frame) -> Page:
    return target if isinstance(target, Page) else target.page


async def random_delay(lo: float, hi: float):
    import random

    await asyncio.sleep(random.uniform(lo, hi))


async def save_cookies(context: BrowserContext):
    cookies = await context.cookies()
    COOKIE_FILE.write_text(
        json.dumps(cookies, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Cookie 已保存: {COOKIE_FILE.name}")


async def load_cookies(context: BrowserContext) -> bool:
    if not COOKIE_FILE.exists():
        return False
    try:
        cookies = json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
        await context.add_cookies(cookies)
        print(f"已加载 Cookie: {COOKIE_FILE.name}")
        return True
    except Exception as exc:
        print(f"Cookie 加载失败: {exc}")
        return False


async def pick_active_page(context: BrowserContext, default: Page) -> Page:
    """用户可能在另一个标签页打开了列表，选含「投放内容」的页面。"""
    pages = context.pages
    if len(pages) <= 1:
        return default

    print(f"\n检测到 {len(pages)} 个标签页，正在定位投放记录页…")
    best: Page | None = None
    best_score = -1

    for p in pages:
        try:
            info = await p.evaluate(
                """() => {
                    const t = document.body?.innerText || '';
                    let score = 0;
                    if (t.includes('投放内容')) score += 5;
                    if (t.includes('全部投放记录') || t.includes('投放记录')) score += 4;
                    if (t.includes('发布成功') || t.includes('待发布')) score += 2;
                    const trs = document.querySelectorAll(
                        'table tbody tr, .el-table__body tr, .el-table__row'
                    ).length;
                    return { score, trs, url: location.href };
                }"""
            )
            score = int(info.get("score", 0)) + min(int(info.get("trs", 0)), 50)
            print(f"  · {info.get('url', '')[:80]}…  score={score} 行={info.get('trs')}")
            if score > best_score:
                best_score = score
                best = p
        except Exception:
            continue

    chosen = best or pages[-1]
    if chosen != default:
        print(f"  → 使用标签页: {chosen.url}")
    return chosen


async def wait_user_logged_in(context: BrowserContext, page: Page) -> Page:
    print("\n" + "=" * 60)
    print("  请在浏览器中完成以下操作：")
    print("  1. 登录筷子后台")
    print("  2. 打开左侧「KOC流量包」")
    print("  3. 进入「全部投放记录」列表（能看到「投放内容」那一列）")
    print("  提示: 请在【本程序打开的 Chrome 窗口】里操作，不要另开系统浏览器")
    print("=" * 60)
    print("\n全部准备好后，回到本窗口按【回车】开始抓取…\n")
    try:
        input()
    except EOFError:
        await asyncio.sleep(30)
    await save_cookies(context)
    return await pick_active_page(context, page)


EXTRACT_ROWS_JS = """
() => {
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const rows = [];
    const seen = new Set();
    const debug = { methods: {}, bodyLen: (document.body?.innerText || '').length };

    const badTitle = (t) =>
        !t || t.length < 4
        || /^抖音$|^复制$|^查看$|^重发$|^编辑$/i.test(t)
        || /^ID[:：\\s\\d]+$/i.test(t)
        || /^\\d+$/.test(t)
        || /^\\d{2}:\\d{2}$/.test(t);

    const push = (el, method) => {
        if (!el) return;
        let title = '';
        let href = '';
        const a = el.closest('a') || el.querySelector?.('a') || (el.tagName === 'A' ? el : null);
        if (a) {
            title = norm(a.innerText) || norm(el.innerText);
            href = a.href || a.getAttribute('href') || '';
            el = a;
        } else {
            title = norm(el.innerText);
        }
        if (badTitle(title)) return;
        if (seen.has(title)) return;
        seen.add(title);
        const rowIndex = rows.length;
        try { el.setAttribute('data-kz-scrape-row', String(rowIndex)); } catch (_) {}
        rows.push({ rowIndex, title, href, method });
        debug.methods[method] = (debug.methods[method] || 0) + 1;
    };

    const findContentColIndex = (root) => {
        const ths = [
            ...root.querySelectorAll(
                'table thead th, .el-table__header th, th, [class*="header"] [class*="cell"], [class*="table-header"] *'
            ),
        ];
        for (let i = 0; i < ths.length; i++) {
            if (norm(ths[i].innerText).includes('投放内容')) return i;
        }
        return 0;
    };

    const pickTitleInCell = (cell) => {
        if (!cell) return null;
        const links = [...cell.querySelectorAll('a')];
        for (const a of links) {
            const t = norm(a.innerText);
            if (!badTitle(t)) return a;
        }
        const clickables = [
            ...cell.querySelectorAll(
                '[class*="title"], [class*="name"], [class*="content"], [class*="video"], [class*="link"], span, div, p'
            ),
        ];
        for (const el of clickables) {
            const t = norm(el.innerText);
            if (t.length >= 8 && (t.includes('#') || t.includes('！') || t.includes('?') || t.includes('？'))) {
                const st = getComputedStyle(el);
                if (st.cursor === 'pointer' || el.onclick || el.getAttribute('role') === 'link') return el;
            }
        }
        for (const el of clickables) {
            const t = norm(el.innerText);
            if (!badTitle(t) && t.length >= 10) return el;
        }
        return links[0] || null;
    };

    const colIdx = findContentColIndex(document);

    // 方法1: 标准 table / el-table
    const trs = [
        ...document.querySelectorAll(
            'table tbody tr, .el-table__body tbody tr, .el-table__body-wrapper tbody tr, .el-table__row'
        ),
    ];
    debug.trCount = trs.length;
    trs.forEach((tr) => {
        const tds = tr.querySelectorAll('td, .el-table__cell, [class*="cell"]');
        const cell = tds[colIdx] || tds[0];
        push(pickTitleInCell(cell), 'table');
    });

    // 方法2: ant-design
    if (rows.length === 0) {
        document.querySelectorAll('.ant-table-tbody tr, .ant-table-row').forEach((tr) => {
            const tds = tr.querySelectorAll('td');
            push(pickTitleInCell(tds[colIdx] || tds[0]), 'ant-table');
        });
    }

    // 方法3: 通过「发布成功 / 待发布」反推行
    if (rows.length === 0) {
        document.querySelectorAll('*').forEach((el) => {
            const t = norm(el.innerText);
            if (!/^发布成功$|^待发布$/.test(t)) return;
            const row = el.closest('tr')
                || el.closest('.el-table__row')
                || el.closest('.ant-table-row')
                || el.closest('[class*="row"]')
                || el.closest('[class*="item"]')
                || el.closest('[class*="record"]');
            if (!row) return;
            const cell = row.querySelector('td, [class*="cell"]') || row;
            push(pickTitleInCell(cell), 'status-row');
        });
    }

    // 方法4: 视频时长 00:xx 所在卡片（筷子列表常见）
    if (rows.length === 0) {
        document.querySelectorAll('*').forEach((el) => {
            if (!/^\\d{1,2}:\\d{2}$/.test(norm(el.innerText))) return;
            const card = el.closest('tr')
                || el.closest('.el-table__row')
                || el.closest('[class*="row"]')
                || el.closest('[class*="item"]')
                || el.parentElement?.parentElement;
            if (!card) return;
            let best = null;
            let bestLen = 0;
            card.querySelectorAll('a, span, div, p').forEach((node) => {
                const tx = norm(node.innerText);
                if (badTitle(tx) || tx.length < bestLen) return;
                if (tx.length >= 8 && tx.length <= 200) {
                    best = node.tagName === 'A' ? node : (node.closest('a') || node);
                    bestLen = tx.length;
                }
            });
            push(best, 'duration-card');
        });
    }

    // 方法5: 含 # 话题的标题（抖音文案特征）
    if (rows.length === 0) {
        document.querySelectorAll('a, span, div, p').forEach((el) => {
            const tx = norm(el.innerText);
            if (!tx.includes('#') || tx.length < 8 || tx.length > 220) return;
            const inTable = el.closest('table, .el-table, .ant-table, [class*="table"], [class*="list"]');
            if (!inTable) return;
            push(el.closest('a') || el, 'hashtag');
        });
    }

    // 方法6: Shadow DOM 内表格
    if (rows.length === 0) {
        const visit = (root) => {
            if (!root) return;
            root.querySelectorAll?.('table tbody tr, .el-table__row').forEach((tr) => {
                const cell = tr.querySelector('td, .el-table__cell') || tr;
                push(pickTitleInCell(cell), 'shadow-table');
            });
            root.querySelectorAll?.('*').forEach((el) => {
                if (el.shadowRoot) visit(el.shadowRoot);
            });
        };
        visit(document);
    }

    debug.rowCount = rows.length;
    debug.hasHeader = (document.body?.innerText || '').includes('投放内容');
    debug.hasRecord = (document.body?.innerText || '').includes('全部投放记录')
        || (document.body?.innerText || '').includes('投放记录');
    return { colIdx, rows, debug };
}
"""


async def extract_playwright_fallback(page: Page) -> list[dict]:
    """用 Playwright 定位器兜底：找含 # 或较长文案的可点击标题。"""
    rows: list[dict] = []
    loc = page.locator(
        "table a, .el-table a, .el-table__body a, .ant-table a, "
        "[class*='table'] a, [class*='list'] a, [class*='content'] a, "
        "[class*='title'], [class*='video']"
    )
    count = await loc.count()
    seen: set[str] = set()
    for i in range(min(count, 200)):
        el = loc.nth(i)
        try:
            title = _safe_text(await el.inner_text(timeout=2000))
        except Exception:
            continue
        if len(title) < 8 or title in seen:
            continue
        if re.match(r"^(抖音|复制|查看|ID)", title):
            continue
        if "#" not in title and len(title) < 12:
            continue
        seen.add(title)
        href = await el.get_attribute("href") or ""
        rows.append({"rowIndex": len(rows), "title": title, "href": href, "method": "pw-fallback"})
    return rows


async def wait_list_ready(page: Page, timeout_ms: int = 30000):
    """等待列表区域出现典型文案。"""
    markers = ["投放内容", "全部投放记录", "投放记录", "发布成功", "KOC"]
    for text in markers:
        try:
            await page.wait_for_function(
                f"() => (document.body && document.body.innerText.includes('{text}'))",
                timeout=timeout_ms // len(markers),
            )
            print(f"  页面已出现: 「{text}」")
            return
        except Exception:
            continue
    print("  提示: 未自动检测到列表关键词，仍将尝试抓取…")


async def extract_best(page: Page) -> tuple[object, dict]:
    """在主页面及所有 iframe 中选出行数最多的结果。"""
    targets: list = [page]
    targets.extend(f for f in page.frames if f != page.main_frame)

    best_raw: dict = {"rows": [], "debug": {}}
    best_target = page

    for i, target in enumerate(targets):
        try:
            raw = await target.evaluate(EXTRACT_ROWS_JS)
        except Exception as exc:
            print(f"  frame[{i}] 提取失败: {exc}")
            continue
        n = len(raw.get("rows", []))
        label = "主页面" if target == page else f"iframe#{i}"
        dbg = raw.get("debug", {})
        print(f"  探测 {label}: {n} 条 (table行={dbg.get('trCount')}, 正文={dbg.get('bodyLen')})")
        if n > len(best_raw.get("rows", [])):
            best_raw = raw
            best_target = target

    if not best_raw.get("rows"):
        fb = await extract_playwright_fallback(page)
        if fb:
            print(f"  Playwright 兜底: {len(fb)} 条")
            best_raw = {"rows": fb, "debug": {"methods": {"pw-fallback": len(fb)}}}
            best_target = page

    return best_target, best_raw


async def save_debug_snapshot(page: Page, output_dir: Path):
    output_dir.mkdir(parents=True, exist_ok=True)
    png = output_dir / "debug_no_rows.png"
    html = output_dir / "debug_no_rows.txt"
    try:
        await page.screenshot(path=str(png), full_page=True)
        print(f"  已保存截图: {png}")
    except Exception as exc:
        print(f"  截图失败: {exc}")
    try:
        snippet = await page.evaluate(
            """() => ({
                url: location.href,
                title: document.title,
                text: (document.body?.innerText || '').slice(0, 8000),
            })"""
        )
        html.write_text(json.dumps(snippet, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  已保存页面文本片段: {html}")
    except Exception as exc:
        print(f"  文本保存失败: {exc}")


NEXT_PAGE_SELECTORS = [
    ".el-pagination button.btn-next:not([disabled])",
    ".el-pagination .btn-next:not(.disabled)",
    'button:has-text("下一页"):not([disabled])',
    ".ant-pagination-next:not(.ant-pagination-disabled)",
    '[aria-label="下一页"]:not([disabled])',
    'li.next:not(.disabled) a',
]


def load_existing_keys(csv_path: Path) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    if not csv_path.exists():
        return keys
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                keys.add((row.get("标题", ""), row.get("链接", "")))
    except Exception:
        pass
    return keys


def append_csv_row(csv_path: Path, fieldnames: list[str], row: dict):
    write_header = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            w.writeheader()
        w.writerow(row)


TAG_ROW_JS = """
(rowIndex) => {
    const el = document.querySelector(`[data-kz-scrape-row="${rowIndex}"]`);
    if (el) return true;
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const trs = [
        ...document.querySelectorAll(
            'table tbody tr, .el-table__body tbody tr, .el-table__row, .ant-table-row'
        ),
    ];
    const tr = trs[rowIndex];
    if (!tr) return false;
    const cell = tr.querySelector('td, .el-table__cell, [class*="cell"]') || tr;
    const links = [...cell.querySelectorAll('a, [class*="title"], span, div')];
    for (const node of links) {
        const t = norm(node.innerText);
        if (t.length >= 8) {
            const target = node.closest('a') || node;
            target.setAttribute('data-kz-scrape-row', String(rowIndex));
            return true;
        }
    }
    return false;
}
"""


async def resolve_link_by_click(
    target: Page,
    context: BrowserContext,
    row_index: int,
    title: str,
    fallback_href: str,
) -> tuple[str, str]:
    """点击标题链接，捕获新标签页或跳转后的真实 URL。"""
    await target.evaluate(TAG_ROW_JS, row_index)
    selector = f'[data-kz-scrape-row="{row_index}"]'
    loc = target.locator(selector).first
    if await loc.count() == 0:
        loc = target.get_by_text(title[:24], exact=False).first
    if await loc.count() == 0:
        loc = target.locator("tbody tr").nth(row_index).locator("td").first.locator("a, span, div").first

    if await loc.count() == 0:
        return fallback_href or "", "页面上找不到可点击的标题链接"

    note = ""
    final_url = fallback_href or ""

    try:
        await loc.scroll_into_view_if_needed(timeout=8000)
        await random_delay(*CLICK_DELAY)

        async with context.expect_page(timeout=12000) as pinfo:
            await loc.click(button="left", timeout=10000)
        new_page = await pinfo.value
        try:
            await new_page.wait_for_load_state("domcontentloaded", timeout=15000)
            await random_delay(0.5, 1.0)
            final_url = new_page.url
        finally:
            await new_page.close()
        note = "新标签页"
    except Exception:
        try:
            before = target.url
            await loc.click(button="left", timeout=10000)
            await random_delay(1.0, 1.8)
            after = target.url
            if after != before and after.startswith("http"):
                final_url = after
                note = "同页跳转"
                await _main_page(target).go_back(wait_until="domcontentloaded", timeout=15000)
                await random_delay(1.0, 2.0)
            elif fallback_href and fallback_href.startswith("http"):
                final_url = fallback_href
                note = "使用列表中的 href"
            else:
                note = "点击后未捕获到新 URL"
        except Exception as exc:
            note = f"点击失败: {exc}"

    if not final_url and fallback_href:
        final_url = fallback_href
    return final_url, note


SCROLL_LIST_JS = """
() => {
    const selectors = [
        '.el-table__body-wrapper .el-scrollbar__wrap',
        '.el-table__body-wrapper',
        '.el-scrollbar__wrap',
        '.ant-table-body',
        '[class*="table-body"]',
        '[class*="scroll"]',
    ];
    for (const sel of selectors) {
        const el = document.querySelector(sel);
        if (el && el.scrollHeight > el.clientHeight + 60) {
            const before = el.scrollTop;
            el.scrollTop = Math.min(
                el.scrollTop + Math.max(el.clientHeight * 0.85, 400),
                el.scrollHeight
            );
            if (el.scrollTop > before + 10) {
                return { ok: true, via: sel, top: el.scrollTop, height: el.scrollHeight };
            }
        }
    }
    window.scrollBy(0, Math.max(window.innerHeight * 0.75, 500));
    return { ok: true, via: 'window' };
}
"""


async def scroll_list_down(page: Page, target: Page | Frame) -> None:
    """向下滚动表格区域，触发懒加载。"""
    try:
        await target.evaluate(SCROLL_LIST_JS)
    except Exception:
        pass
    for sel in (".el-table__body-wrapper", ".el-scrollbar__wrap", ".ant-table-body"):
        loc = target.locator(sel).first
        if await loc.count():
            try:
                await loc.hover(timeout=3000)
                await page.mouse.wheel(0, 700)
                break
            except Exception:
                continue
    else:
        await page.mouse.wheel(0, 700)
    await random_delay(1.2, 2.2)


async def go_next_page(page: Page) -> bool:
    for sel in NEXT_PAGE_SELECTORS:
        btn = page.locator(sel).first
        if await btn.count() == 0:
            continue
        disabled = await btn.get_attribute("disabled")
        cls = (await btn.get_attribute("class")) or ""
        if disabled is not None or "disabled" in cls:
            continue
        try:
            await btn.scroll_into_view_if_needed(timeout=5000)
            await btn.click(timeout=8000)
            await random_delay(*PAGE_TURN_DELAY)
            await page.wait_for_load_state("domcontentloaded", timeout=20000)
            return True
        except Exception:
            continue
    return False


async def scrape_all_pages(
    page: Page,
    context: BrowserContext,
    *,
    csv_path: Path,
    json_path: Path,
    max_pages: int | None,
    max_items: int | None,
    skip_click: bool,
) -> list[dict]:
    fieldnames = ["序号", "滚动批次", "标题", "链接", "列表href", "备注", "抓取时间"]
    seen = load_existing_keys(csv_path)
    all_rows: list[dict] = []
    processed_titles: set[str] = {t for t, _ in seen}
    global_idx = len(seen)
    stable_rounds = 0
    scroll_round = 0
    pagination_clicks = 0

    print("模式: 滚动加载（每屏约十几条，自动向下滚直到没有新数据）\n")

    while stable_rounds < MAX_SCROLL_STABLE:
        scrape_target, raw = await extract_best(page)
        batch = raw.get("rows", [])
        dbg = raw.get("debug", {})
        scroll_round += 1
        print(
            f"\n--- 滚动批次 #{scroll_round}：当前屏 {len(batch)} 条，"
            f"已累计 {global_idx} 条 ---"
        )
        if dbg and scroll_round <= 2:
            print(f"  调试: 方法={dbg.get('methods')}")

        if not batch:
            if global_idx == 0:
                await save_debug_snapshot(page, OUTPUT_DIR)
                raise SystemExit(
                    "首屏无数据。已保存 debug_no_rows.png / debug_no_rows.txt 到 kuaizi_output/。"
                )
            stable_rounds += 1
            print(f"  当前屏无数据，稳定 {stable_rounds}/{MAX_SCROLL_STABLE}")
            await scroll_list_down(page, scrape_target)
            continue

        new_in_round = 0
        for item in batch:
            title = _safe_text(item.get("title", ""))
            if not title or title in processed_titles:
                continue

            href = (item.get("href") or "").strip()
            row_index = int(item.get("rowIndex", 0))

            if skip_click or "douyin.com/video" in href:
                url, note = href, "直接读取href" if href else "无href"
            else:
                url, note = await resolve_link_by_click(
                    scrape_target, context, row_index, title, href
                )

            if not url:
                print(f"  跳过无链接: {title[:40]}…")
                processed_titles.add(title)
                continue

            key = (title, url)
            if key in seen:
                processed_titles.add(title)
                continue

            global_idx += 1
            new_in_round += 1
            processed_titles.add(title)
            record = {
                "序号": global_idx,
                "滚动批次": scroll_round,
                "标题": title,
                "链接": url,
                "列表href": href,
                "备注": note,
                "抓取时间": datetime.now().isoformat(timespec="seconds"),
            }
            seen.add(key)
            all_rows.append(record)
            append_csv_row(csv_path, fieldnames, record)

            with json_path.open("w", encoding="utf-8") as jf:
                json.dump(all_rows, jf, ensure_ascii=False, indent=2)

            short = title[:36] + ("…" if len(title) > 36 else "")
            print(f"  [{global_idx}] {short}")
            print(f"       → {url}  [{note}]")

            if max_items and global_idx >= max_items:
                print(f"\n已达 --max-items {max_items}，停止。")
                return all_rows

        if new_in_round == 0:
            stable_rounds += 1
            print(f"  本轮无新记录，稳定 {stable_rounds}/{MAX_SCROLL_STABLE}")
            if stable_rounds >= 5 and pagination_clicks < (max_pages or 9999):
                if await go_next_page(page):
                    pagination_clicks += 1
                    stable_rounds = 0
                    print(f"  已点击分页「下一页」(第 {pagination_clicks} 次)")
                    await random_delay(2.0, 3.0)
                    continue
        else:
            stable_rounds = 0
            print(f"  本轮新增 {new_in_round} 条")

        if max_pages and pagination_clicks >= max_pages:
            print(f"\n已达 --max-pages {max_pages}，停止。")
            break

        await scroll_list_down(page, scrape_target)

    print(f"\n滚动结束：共 {global_idx} 条（{scroll_round} 轮滚动，稳定 {MAX_SCROLL_STABLE} 轮无新数据后停止）")
    return all_rows


async def run(args: argparse.Namespace):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _now_stamp()
    csv_path = OUTPUT_DIR / f"投放链接_{stamp}.csv"
    json_path = OUTPUT_DIR / f"投放链接_{stamp}.json"

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
        )
        await load_cookies(context)
        page = await context.new_page()

        start_url = (args.url or DEFAULT_START_URL).strip()
        print(f"正在打开: {start_url}")
        await page.goto(start_url, wait_until="domcontentloaded", timeout=60000)
        await random_delay(1.5, 2.5)

        page = await wait_user_logged_in(context, page)

        print(f"当前浏览器地址: {page.url}")
        await wait_list_ready(page)
        await random_delay(1.5, 2.5)

        print("开始抓取（逐条点击标题获取链接）…")
        print(f"CSV: {csv_path}")
        print(f"JSON: {json_path}\n")

        t0 = time.time()
        rows = await scrape_all_pages(
            page,
            context,
            csv_path=csv_path,
            json_path=json_path,
            max_pages=args.max_pages,
            max_items=args.max_items,
            skip_click=args.skip_click,
        )
        await save_cookies(context)
        await browser.close()

    print("\n" + "=" * 60)
    print(f"  完成：共记录 {len(rows)} 条")
    print(f"  耗时: {time.time() - t0:.1f} 秒")
    print(f"  CSV:  {csv_path}")
    print(f"  JSON: {json_path}")
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="筷子 KOC 投放记录：点击标题记录链接")
    parser.add_argument(
        "--url",
        default=DEFAULT_START_URL,
        help=f"启动时打开的地址（默认 {DEFAULT_START_URL}）",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="若有底部分页按钮，最多点几次「下一页」（默认不限制）",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=None,
        help="最多抓取多少条（默认全部，2126条会较久）",
    )
    parser.add_argument(
        "--skip-click",
        action="store_true",
        help="不点击，仅读取列表里 <a> 的 href（链接不完整时不要加此参数）",
    )
    args = parser.parse_args()

    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\n已中断，已保存的数据在 kuaizi_output/ 目录。")
        sys.exit(130)


if __name__ == "__main__":
    main()
