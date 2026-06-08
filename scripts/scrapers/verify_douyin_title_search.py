"""
用抖音搜索验证：JSON 里的标题能否搜到对应视频（对比 video_id）。

用法:
  python verify_douyin_title_search.py kuaizi_output/投放链接_20260604_135045.json
  python verify_douyin_title_search.py ... --limit 20   # 先试 20 条
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from project_paths import setup_sys_path

setup_sys_path()

from playwright.async_api import async_playwright

from autodouyin import (
    COOKIE_FILE,
    VIDEO_ID_RE,
    load_cookies,
    random_delay,
    save_cookies,
    switch_to_video_tab,
    wait_for_search_results,
)


async def ensure_douyin_ready(page, context, cookie_loaded: bool):
    if not cookie_loaded:
        raise SystemExit(
            "未找到 douyin_cookies.json，请先运行 autodouyin.py 登录抖音一次。"
        )
    logged = await page.evaluate(
        """
        () => document.cookie.includes('passport_csrf_token')
            || document.cookie.includes('LOGIN_STATUS')
            || document.cookie.includes('sid_guard')
        """
    )
    if not logged:
        raise SystemExit("抖音 Cookie 已过期，请重新打开 autodouyin.py 登录后再运行本脚本。")

VIDEO_ID_FROM_LINK = re.compile(r"/(?:video|note)/(\d+)")


def _search_queries(title: str) -> list[str]:
    """多种搜索词：先短句，再略长，提高命中率。"""
    main = title.split("#")[0].strip() or title.strip()
    queries: list[str] = []
    if main:
        queries.append(main[:22] if len(main) > 22 else main)
        if len(main) > 22:
            queries.append(main[:35] if len(main) > 35 else main)
    tags = [t.strip() for t in title.split("#")[1:3] if t.strip()]
    if tags:
        queries.append(tags[0][:20])
    out: list[str] = []
    for q in queries:
        if q and q not in out:
            out.append(q)
    return out or [title[:28]]


def _extract_vid(link: str) -> str:
    m = VIDEO_ID_FROM_LINK.search(link or "")
    return m.group(1) if m else ""


COLLECT_IDS_JS = """
() => {
    const ids = new Set();
    const texts = [];
    const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
    const root =
        document.querySelector('[data-e2e="search-result"]')
        || document.querySelector('main')
        || document.body;
    root.querySelectorAll('a[href*="/video/"], a[href*="/note/"]').forEach((a) => {
        const h = a.href || '';
        const m = h.match(/\\/(?:video|note)\\/(\\d+)/);
        if (m) ids.add(m[1]);
        const card = a.closest(
            '[data-e2e="search-video-item"], [data-e2e="search-card-video"], li, div'
        );
        const t = norm(card ? card.innerText : a.innerText);
        if (t.length > 8) texts.push(t.slice(0, 300));
    });
    return { ids: [...ids], texts };
}
"""


def _title_overlap(expected: str, found_text: str) -> bool:
    a = expected.split("#")[0].strip()[:30]
    b = found_text
    if len(a) < 8:
        return False
    return a in b or b[:30] in expected


async def search_and_match(
    page,
    *,
    title: str,
    expected_vid: str,
    queries: list[str],
) -> dict:
    last_result: dict = {
        "found": False,
        "match_type": "not_found",
        "error": "",
        "result_ids": [],
        "search_query": queries[0] if queries else "",
    }
    for query in queries:
        r = await _search_once(page, title=title, expected_vid=expected_vid, query=query)
        last_result = r
        if r.get("found"):
            return r
        if r.get("match_type") != "error":
            return r
        await asyncio.sleep(1.5)
    return last_result


async def _search_once(
    page,
    *,
    title: str,
    expected_vid: str,
    query: str,
) -> dict:
    encoded = quote(query)
    url = f"https://www.douyin.com/search/{encoded}?type=video"
    last_err = ""
    raw: dict = {"ids": [], "texts": []}

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=35000)
        await asyncio.sleep(2.5)
        try:
            await switch_to_video_tab(page)
        except Exception:
            pass
        await page.evaluate("() => window.scrollBy(0, 500)")
        await asyncio.sleep(1.2)
        try:
            await wait_for_search_results(page, query, timeout_ms=8000)
        except Exception as wait_exc:
            last_err = str(wait_exc)[:120]
        raw = await page.evaluate(COLLECT_IDS_JS)
        if not raw.get("ids") and not raw.get("texts"):
            last_err = last_err or "首屏无搜索结果"
    except Exception as exc:
        last_err = str(exc)[:200]

    if not raw.get("ids") and not raw.get("texts") and last_err:
        return {
            "found": False,
            "match_type": "error",
            "error": last_err,
            "result_ids": [],
            "search_query": query,
        }

    ids = set(raw.get("ids", []))
    texts = raw.get("texts", [])

    if expected_vid and expected_vid in ids:
        return {
            "found": True,
            "match_type": "video_id",
            "error": "",
            "result_ids": list(ids)[:20],
            "search_query": query,
        }

    for t in texts:
        if _title_overlap(title, t):
            return {
                "found": True,
                "match_type": "title_similar",
                "error": "",
                "result_ids": list(ids)[:20],
                "search_query": query,
            }

    return {
        "found": False,
        "match_type": "not_found",
        "error": "",
        "result_ids": list(ids)[:20],
        "search_query": query,
    }


def _load_retry_items(src: Path, retry_csv: Path | None) -> tuple[list[dict], dict[int, dict]]:
    """从 JSON 加载；若指定 retry_csv 则只重试 错误/搜不到 的序号。"""
    items = json.loads(src.read_text(encoding="utf-8"))
    prior: dict[int, dict] = {}
    if not retry_csv or not retry_csv.exists():
        return items, prior

    with retry_csv.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            seq = int(row.get("序号") or 0)
            prior[seq] = row

    retry_status = {"错误", "搜不到"}
    seqs = {s for s, r in prior.items() if r.get("能否搜到") in retry_status}
    filtered = [x for x in items if int(x.get("序号", 0)) in seqs]
    print(f"续跑模式: 从上次结果重试 {len(filtered)} 条（跳过已「能搜到」的 {len(prior) - len(filtered)} 条）")
    return filtered, prior


def _merge_results(prior: dict[int, dict], new_results: list[dict]) -> list[dict]:
    merged = dict(prior)
    for rec in new_results:
        merged[int(rec["序号"])] = rec
    return [merged[k] for k in sorted(merged)]


async def run(args: argparse.Namespace):
    src = Path(args.json_path)
    if not src.exists():
        raise SystemExit(f"文件不存在: {src}")

    prior: dict[int, dict] = {}
    items, prior = _load_retry_items(src, Path(args.retry_csv) if args.retry_csv else None)
    if args.start_from > 1:
        items = items[args.start_from - 1 :]
    if args.limit:
        items = items[: args.limit]

    out_dir = src.parent
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_csv = out_dir / f"标题搜索验证_{stamp}.csv"
    out_json = out_dir / f"标题搜索验证_{stamp}.json"

    fieldnames = [
        "序号",
        "原标题",
        "搜索词",
        "期望视频ID",
        "链接",
        "能否搜到",
        "匹配方式",
        "首屏结果数",
        "备注",
    ]

    results: list[dict] = []
    found_n = 0
    not_found_n = 0
    error_n = 0

    headless = args.headless
    t0 = time.time()
    total = len(items)
    print(f"共 {total} 条，开始按标题在抖音搜索验证…\n")

    async with async_playwright() as p:
        cookie_loaded = False
        browser = None
        context = None
        page = None

        async def _open_browser():
            nonlocal browser, context, page, cookie_loaded
            if browser:
                try:
                    await browser.close()
                except Exception:
                    pass
            browser = await p.chromium.launch(
                headless=headless,
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                locale="zh-CN",
            )
            page = await context.new_page()
            cookie_loaded = await load_cookies(context)
            await page.goto("https://www.douyin.com", wait_until="domcontentloaded")
            await random_delay(2, 3)
            await ensure_douyin_ready(page, context, cookie_loaded)
            print("  浏览器已就绪\n")

        await _open_browser()

        for i, row in enumerate(items, 1):
            if i > 1 and (i - 1) % args.restart_every == 0:
                print(f"  --- 每 {args.restart_every} 条重启浏览器防崩溃 ---")
                await save_cookies(context)
                await _open_browser()

            title = (row.get("标题") or "").strip()
            link = (row.get("链接") or "").strip()
            vid = _extract_vid(link)
            queries = _search_queries(title)

            print(f"[{i}/{total}] 搜: {queries[0][:42]}…")
            try:
                match = await search_and_match(
                    page, title=title, expected_vid=vid, queries=queries
                )
            except Exception as exc:
                print(f"       页面异常，重启浏览器: {exc}")
                await _open_browser()
                match = await search_and_match(
                    page, title=title, expected_vid=vid, queries=queries
                )

            if match.get("error"):
                error_n += 1
                status = "错误"
            elif match["found"]:
                found_n += 1
                status = "能搜到"
            else:
                not_found_n += 1
                status = "搜不到"

            rec = {
                "序号": row.get("序号", i),
                "原标题": title,
                "搜索词": match.get("search_query", queries[0]),
                "期望视频ID": vid,
                "链接": link,
                "能否搜到": status,
                "匹配方式": match.get("match_type", ""),
                "首屏结果数": len(match.get("result_ids", [])),
                "备注": match.get("error", ""),
            }
            results.append(rec)

            write_header = not out_csv.exists() or out_csv.stat().st_size == 0
            with out_csv.open("a", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fieldnames)
                if write_header:
                    w.writeheader()
                w.writerow(rec)

            print(f"       → {status} ({match.get('match_type')})")
            await asyncio.sleep(random.uniform(args.delay_min, args.delay_max))

        if context:
            await save_cookies(context)
        if browser:
            await browser.close()

    all_results = _merge_results(prior, results) if prior else results
    all_total = len(all_results)
    all_found = sum(1 for r in all_results if r.get("能否搜到") == "能搜到")
    all_not = sum(1 for r in all_results if r.get("能否搜到") == "搜不到")
    all_err = sum(1 for r in all_results if r.get("能否搜到") == "错误")

    summary = {
        "源文件": str(src),
        "本轮条数": total,
        "本轮能搜到": found_n,
        "本轮搜不到": not_found_n,
        "本轮错误": error_n,
        "合并后总数": all_total,
        "合并后能搜到": all_found,
        "合并后搜不到": all_not,
        "合并后错误": all_err,
        "能搜到占比": round(all_found / all_total * 100, 1) if all_total else 0,
        "耗时秒": round(time.time() - t0, 1),
        "明细": all_results,
    }
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 56)
    print(f"  本轮:     {total} 条 → 能搜到 {found_n} / 搜不到 {not_found_n} / 错误 {error_n}")
    if prior:
        print(f"  合并后:   {all_total} 条 → 能搜到 {all_found} ({summary['能搜到占比']}%)")
    print(f"  耗时:     {summary['耗时秒']} 秒")
    print(f"  CSV:      {out_csv}")
    print(f"  JSON:     {out_json}")
    print("=" * 56)


def main():
    parser = argparse.ArgumentParser(description="验证抖音标题搜索能否找到对应视频")
    parser.add_argument("json_path", help="投放链接 JSON 路径")
    parser.add_argument("--limit", type=int, default=None, help="只测前 N 条")
    parser.add_argument("--start-from", type=int, default=1, help="从第几条开始（断点续跑）")
    parser.add_argument(
        "--retry-csv",
        default=None,
        help="上次验证 CSV，只重试其中「错误/搜不到」的条目",
    )
    parser.add_argument("--restart-every", type=int, default=25, help="每 N 条重启浏览器")
    parser.add_argument("--delay-min", type=float, default=2.5, help="每条间隔最小秒")
    parser.add_argument("--delay-max", type=float, default=4.5, help="每条间隔最大秒")
    parser.add_argument(
        "--headed",
        action="store_true",
        help="显示浏览器（推荐，无头模式易被抖音拦截）",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="无头模式（更快但易失败）",
    )
    args = parser.parse_args()
    args.headless = args.headless and not args.headed
    if not args.headless and not args.headed:
        args.headed = True
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\n已中断，部分结果已写入 CSV。")
        sys.exit(130)


if __name__ == "__main__":
    main()
