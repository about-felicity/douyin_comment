"""
统计发布包含某商品视频的不同抖音账号数量。

用法:
  python web_product_account_tool.py
  python web_product_account_tool.py --cli "浅香氨基酸洗发水"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from project_paths import PRODUCT_ACCOUNT_STATS_DIR, TEMPLATES_DIR, setup_sys_path

setup_sys_path()

from flask import Flask, jsonify, redirect, render_template, request, url_for

from autodouyin import (
    CLIPBOARD_HOOK_SCRIPT,
    COOKIE_FILE,
    HEADLESS,
    ensure_logged_in,
    load_cookies,
    random_delay,
    save_cookies,
    search_keyword_with_retry,
)
from playwright.async_api import async_playwright

app = Flask(__name__, template_folder=str(TEMPLATES_DIR))

RESULTS_DIR = PRODUCT_ACCOUNT_STATS_DIR
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

USER_URL_RE = re.compile(r"/user/([^/?#]+)|(?:douyin\.com|iesdouyin\.com)/@([^/?#]+)")
SKIP_USER_IDS = frozenset({"self", "login", "notfound", "相关搜索"})
MAX_STABLE_ROUNDS = 10
_state = {
    "running": False,
    "finished": False,
    "keyword": "",
    "account_count": 0,
    "account_names": [],
    "post_count": 0,
    "account_stats": [],
    "error": "",
}
_state_lock = threading.Lock()
_posts_by_video: dict[str, dict] = {}
_search_thread: threading.Thread | None = None
_browser_lock = threading.Lock()


def _update_state(**kwargs):
    with _state_lock:
        _state.update(kwargs)


def _get_state_snapshot() -> dict:
    with _state_lock:
        return dict(_state)


def _normalize_account_name(name: str) -> str | None:
    name = (name or "").strip()
    if not name:
        return None
    if not name.startswith("@"):
        name = "@" + name
    body = name[1:].strip()
    if not body or body in SKIP_USER_IDS or "相关搜索" in body:
        return None
    return "@" + body


def _video_id_from_href(href: str) -> str:
    match = re.search(r"/video/(\d+)", href or "")
    return match.group(1) if match else (href or "").strip()


DATE_TOKEN_PATTERNS = (
    r"\d{4}年\d{1,2}月\d{1,2}日",
    r"\d{1,2}月\d{1,2}日",
    r"\d{1,2}-\d{1,2}",
    r"\d+分钟前",
    r"\d+小时前",
    r"\d+天前",
    r"\d+周前",
    r"两周前",
    r"一周前",
    r"昨天",
    r"前天",
    r"刚刚",
)


def _extract_date_token(text: str) -> str:
    """从「@账号 17小时前」等整行文案里抽出时间片段。"""
    text = (text or "").strip()
    if not text:
        return ""
    for pattern in DATE_TOKEN_PATTERNS:
        m = re.search(pattern, text)
        if m:
            return m.group(0)
    return text


def _parse_publish_date(raw: str, ref: datetime | None = None) -> str | None:
    """把卡片上的发布时间转成 YYYY-MM-DD。"""
    raw = _extract_date_token((raw or "").strip())
    if not raw:
        return None
    ref = ref or datetime.now()

    if raw in ("刚刚",):
        return ref.strftime("%Y-%m-%d")

    m = re.search(r"(\d+)\s*分钟前", raw)
    if m:
        return ref.strftime("%Y-%m-%d")

    m = re.search(r"(\d+)\s*小时前", raw)
    if m:
        hours = int(m.group(1))
        if hours >= 24:
            return (ref - timedelta(days=hours // 24)).strftime("%Y-%m-%d")
        return ref.strftime("%Y-%m-%d")

    m = re.search(r"(\d+)\s*天前", raw)
    if m:
        return (ref - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")

    m = re.search(r"(\d+)\s*周前", raw)
    if m:
        return (ref - timedelta(weeks=int(m.group(1)))).strftime("%Y-%m-%d")
    if raw in ("一周前", "1周前", "两周前", "2周前"):
        weeks = 2 if "两" in raw or raw.startswith("2") else 1
        return (ref - timedelta(weeks=weeks)).strftime("%Y-%m-%d")

    if raw in ("昨天",):
        return (ref - timedelta(days=1)).strftime("%Y-%m-%d")
    if raw in ("前天",):
        return (ref - timedelta(days=2)).strftime("%Y-%m-%d")

    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", raw)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    m = re.search(r"(\d{1,2})月(\d{1,2})日", raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = ref.year
        try:
            d = datetime(year, month, day)
            if d.date() > ref.date():
                year -= 1
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            return None

    m = re.search(r"(\d{1,2})-(\d{1,2})$", raw) or re.search(r"(\d{1,2})-(\d{1,2})(?:\s|$)", raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = ref.year
        try:
            d = datetime(year, month, day)
            if d.date() > ref.date():
                year -= 1
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            return None
    return None


def _resolve_date_label(date_raw: str) -> str:
    """相对时间（如 6天前）转成 YYYY-MM-DD；抓不到则未知。"""
    date_raw = (date_raw or "").strip()
    if not date_raw:
        return "未知日期"
    parsed = _parse_publish_date(date_raw)
    if parsed:
        return parsed
    return f"未识别:{date_raw}"


def _build_account_stats() -> list[dict]:
    """按账号汇总：每天发了几条（基于当前搜索结果）。"""
    acc_date: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    acc_raw: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for post in _posts_by_video.values():
        account = post.get("account")
        if not account:
            continue
        day = post.get("date") or "未知日期"
        acc_date[account][day] += 1
        raw = (post.get("publish_date_raw") or "").strip()
        if raw:
            acc_raw[account][day].add(raw)

    stats: list[dict] = []
    for account in sorted(acc_date.keys()):
        daily_sorted = sorted(acc_date[account].items(), key=lambda x: x[0], reverse=True)
        daily_rows = []
        for d, c in daily_sorted:
            raws = sorted(acc_raw[account][d])
            if len(raws) == 1 and raws[0] != d and not d.startswith("未识别"):
                label = f"{raws[0]} → {d}"
            elif d.startswith("未识别") or d == "未知日期":
                label = raws[0] if len(raws) == 1 else d
            else:
                label = d
            daily_rows.append({"date": d, "count": c, "label": label})
        stats.append({
            "account": account,
            "total": sum(acc_date[account].values()),
            "daily": daily_rows,
        })
    return stats


def _state_payload() -> dict:
    stats = _build_account_stats()
    names = sorted({p["account"] for p in _posts_by_video.values() if p.get("account")})
    return {
        "account_count": len(names),
        "account_names": names,
        "post_count": len(_posts_by_video),
        "account_stats": stats,
    }


def _merge_post_items(items: list[dict]):
    for item in items:
        vid = _video_id_from_href(item.get("videoHref") or "")
        if not vid:
            continue
        account = _parse_account_from_item(item)
        if not account:
            continue
        date_raw = (item.get("publishDate") or "").strip()
        date_key = _resolve_date_label(date_raw)
        _posts_by_video[vid] = {
            "account": account,
            "publish_date_raw": date_raw,
            "date": date_key,
            "video_id": vid,
        }


def _parse_account_from_item(item: dict) -> str | None:
    """优先用卡片里的 @昵称 文本（与页面左下角一致）。"""
    nick = (item.get("accountName") or "").strip()
    if nick:
        return _normalize_account_name(nick)

    href = item.get("userHref") or ""
    match = USER_URL_RE.search(href)
    if match:
        uid = match.group(1) or match.group(2)
        if uid and uid not in SKIP_USER_IDS:
            return _normalize_account_name("@" + uid)
    return None


async def _extract_posts_from_page(page) -> tuple[list[dict], int]:
    """从每个视频卡片抓取 @账号名 + 发布时间。"""
    raw = await page.evaluate(
        """
        () => {
            const names = [];
            const seenVideo = new Set();

            const pickCard = (videoA) => {
                const item = videoA.closest(
                    '[data-e2e="search-video-item"], [data-e2e="search-card-video"]'
                );
                if (item) return item;
                for (const sel of ['[data-e2e="search-result-item"]', 'li']) {
                    const c = videoA.closest(sel);
                    if (c && (c.innerText || '').trim().length > 8) return c;
                }
                let c = videoA.parentElement;
                for (let i = 0; i < 12 && c; i++) {
                    const t = (c.innerText || '').trim();
                    if (t.length > 15 && t.length < 2500) return c;
                    c = c.parentElement;
                }
                return videoA.parentElement;
            };

            const parseName = (card) => {
                if (!card) return '';
                const authorLink = card.querySelector(
                    'a[href*="/user/"], a[href*="/@"], [data-e2e*="author"], [data-e2e*="user"]'
                );
                if (authorLink) {
                    const t = (authorLink.innerText || authorLink.textContent || '').trim();
                    if (t.startsWith('@')) return t.split(/\\s/)[0];
                    const href = authorLink.href || authorLink.getAttribute('href') || '';
                    const m = href.match(/\\/@([^/?#]+)/) || href.match(/\\/user\\/([^/?#]+)/);
                    if (m) return '@' + decodeURIComponent(m[1]);
                }
                const text = (card.innerText || card.textContent || '');
                const matches = [...text.matchAll(/@([\\u4e00-\\u9fff\\w（）()·\\-]{2,40})/g)];
                if (matches.length) return '@' + matches[matches.length - 1][1].trim();
                return '';
            };

            const DATE_PATTERNS = [
                /\\d{4}年\\d{1,2}月\\d{1,2}日/g,
                /\\d{1,2}月\\d{1,2}日/g,
                /\\d{1,2}-\\d{1,2}/g,
                /\\d+分钟前/g,
                /\\d+小时前/g,
                /\\d+天前/g,
                /\\d+周前/g,
                /两周前/g,
                /一周前/g,
                /昨天/g,
                /前天/g,
                /刚刚/g,
            ];

            const pickDateToken = (text) => {
                if (!text) return '';
                const normalized = String(text).replace(/\\s+/g, ' ').trim();
                let last = '';
                for (const p of DATE_PATTERNS) {
                    const re = new RegExp(p.source, p.flags);
                    let m;
                    while ((m = re.exec(normalized)) !== null) {
                        const token = m[0];
                        if (token.length >= 2 && token.length <= 20) last = token;
                    }
                }
                return last;
            };

            const parseDateNearAuthor = (card) => {
                if (!card) return '';
                const authorLink = card.querySelector(
                    'a[href*="/user/"], a[href*="/@"], [data-e2e*="author"], [data-e2e*="user"]'
                );

                const tryText = (text) => pickDateToken(String(text || '').replace(/\\s+/g, ' '));

                if (authorLink) {
                    let hit = tryText(authorLink.innerText || authorLink.textContent);
                    if (hit) return hit;

                    let row = authorLink.parentElement;
                    for (let i = 0; i < 6 && row; i++) {
                        const rowText = (row.innerText || row.textContent || '')
                            .replace(/\\s+/g, ' ').trim();
                        hit = tryText(rowText);
                        if (hit) return hit;
                        const siblings = row.querySelectorAll('span, div, a, time');
                        for (const el of siblings) {
                            const t = (el.innerText || el.textContent || '').trim();
                            if (!t || t.length > 16) continue;
                            hit = tryText(t);
                            if (hit && (t === hit || t.endsWith(hit) || t.includes(hit))) return hit;
                        }
                        if (rowText.length > 120) break;
                        row = row.parentElement;
                    }
                }

                if (card) {
                    const shortEls = card.querySelectorAll('span, div, time, a');
                    for (const el of shortEls) {
                        const t = (el.innerText || el.textContent || '').trim();
                        if (t.length < 2 || t.length > 14) continue;
                        if (!/前|昨天|前天|刚刚|月|年/.test(t)) continue;
                        const hit = tryText(t);
                        if (hit && t.includes(hit)) return hit;
                    }
                }
                return '';
            };

            const parseDate = (card) => {
                if (!card) return '';
                const nearAuthor = parseDateNearAuthor(card);
                if (nearAuthor) return nearAuthor;

                const tryNode = (node) => {
                    if (!node) return '';
                    const timeEl = node.querySelector(
                        '[class*="time"], [class*="Time"], [class*="date"], '
                        + '[data-e2e*="time"], [class*="info"] span, [class*="footer"] span'
                    );
                    if (timeEl) {
                        const t = (timeEl.innerText || timeEl.textContent || '').trim();
                        const hit = pickDateToken(t);
                        if (hit) return hit;
                    }
                    const full = node.innerText || node.textContent || '';
                    const lines = full.split('\\n').map((l) => l.trim()).filter(Boolean);
                    for (let i = lines.length - 1; i >= 0; i--) {
                        const line = lines[i];
                        if (line.includes('@')) {
                            const hit = pickDateToken(line);
                            if (hit) return hit;
                        }
                        const hit = pickDateToken(line);
                        if (hit && line.length < 28) return hit;
                    }
                    return pickDateToken(full);
                };

                let node = card;
                for (let i = 0; i < 5 && node; i++) {
                    const hit = tryNode(node);
                    if (hit) return hit;
                    node = node.parentElement;
                }
                return '';
            };

            const root =
                document.querySelector('[data-e2e="search-result"]')
                || document.querySelector('#search-result-container')
                || document.querySelector('main')
                || document.body;

            const collect = (card) => {
                const videoA = card.querySelector('a[href*="/video/"]');
                if (!videoA) return;
                const vhref = videoA.href || videoA.getAttribute('href') || '';
                if (!vhref || seenVideo.has(vhref)) return;
                seenVideo.add(vhref);
                const accountName = parseName(card);
                if (!accountName || accountName.includes('相关搜索')) return;
                names.push({
                    accountName,
                    publishDate: parseDate(card),
                    videoHref: vhref,
                    userHref: '',
                });
            };

            root.querySelectorAll(
                '[data-e2e="search-video-item"], [data-e2e="search-card-video"]'
            ).forEach(collect);

            root.querySelectorAll('a[href*="/video/"]').forEach((videoA) => {
                const vhref = videoA.href || videoA.getAttribute('href') || '';
                if (!vhref || seenVideo.has(vhref)) return;
                seenVideo.add(vhref);
                const card = pickCard(videoA);
                const accountName = parseName(card);
                if (!accountName || accountName.includes('相关搜索')) return;
                let userHref = '';
                const userA = card?.querySelector('a[href*="/user/"], a[href*="/@"]');
                if (userA) userHref = userA.href || userA.getAttribute('href') || '';
                names.push({
                    accountName,
                    publishDate: parseDate(card),
                    videoHref: vhref,
                    userHref,
                });
            });

            return {
                items: names,
                video_count: seenVideo.size,
                samples: names.slice(0, 3).map((x) => ({
                    account: x.accountName,
                    date: x.publishDate,
                })),
            };
        }
        """
    )
    items = raw.get("items", [])
    video_count = int(raw.get("video_count", 0))
    return items, video_count


async def count_unique_accounts(keyword: str) -> int:
    """搜索并滚动，抓取 @账号 + 发布日期，统计每账号每天发帖数。"""
    global _posts_by_video
    _posts_by_video = {}
    stable_rounds = 0
    scroll_rounds = 0
    last_video_count = 0
    last_name_count = 0

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="zh-CN",
        )
        await context.add_init_script(CLIPBOARD_HOOK_SCRIPT)
        page = await context.new_page()
        cookie_loaded = await load_cookies(context)

        await page.goto("https://www.douyin.com", wait_until="domcontentloaded")
        await random_delay(2, 3)
        await ensure_logged_in(page, context, cookie_loaded)
        await search_keyword_with_retry(page, keyword)
        await random_delay(2, 3)

        while stable_rounds < MAX_STABLE_ROUNDS:
            items, video_count = await _extract_posts_from_page(page)
            before_posts = len(_posts_by_video)
            _merge_post_items(items)
            payload = _state_payload()

            _update_state(
                running=True,
                keyword=keyword,
                **payload,
            )
            print(
                f"  滚动 #{scroll_rounds + 1}: 视频 {video_count}，"
                f"已记录 {payload['post_count']} 条，"
                f"{payload['account_count']} 个账号"
            )
            if scroll_rounds == 0 and items:
                for it in items[:3]:
                    acc = _parse_account_from_item(it)
                    print(f"    样例: {acc} | {it.get('publishDate') or '无日期'}")

            unchanged = (
                len(_posts_by_video) == before_posts
                and video_count == last_video_count
                and len(items) == last_name_count
            )
            if unchanged:
                stable_rounds += 1
            else:
                stable_rounds = 0
            last_video_count = video_count
            last_name_count = len(items)
            scroll_rounds += 1

            await page.mouse.wheel(0, 1400)
            await random_delay(1.2, 2.2)

        await save_cookies(context)
        await browser.close()

    payload = _state_payload()
    count = payload["account_count"]
    print(f"统计完成: 关键词「{keyword}」→ {count} 个账号，{payload['post_count']} 条视频")
    for row in payload["account_stats"]:
        daily_str = "，".join(f"{d['date']}:{d['count']}条" for d in row["daily"])
        print(f"  {row['account']} 共{row['total']}条 → {daily_str}")
    return count


def _save_result(keyword: str, payload: dict) -> None:
    safe = re.sub(r'[\\/:*?"<>|]', "_", keyword)[:40]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = RESULTS_DIR / f"{safe}_{ts}.json"
    path.write_text(
        json.dumps(
            {
                "keyword": keyword,
                "account_count": payload["account_count"],
                "account_names": payload["account_names"],
                "post_count": payload["post_count"],
                "account_stats": payload["account_stats"],
                "created_at": datetime.now().isoformat(timespec="seconds"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _run_search(keyword: str):
    global _search_thread
    try:
        with _browser_lock:
            count = asyncio.run(count_unique_accounts(keyword))
        payload = _state_payload()
        _save_result(keyword, payload)
        _update_state(
            running=False,
            finished=True,
            keyword=keyword,
            error="",
            **payload,
        )
    except Exception as exc:
        print(f"统计失败: {exc}")
        _update_state(
            running=False,
            finished=True,
            keyword=keyword,
            error=str(exc),
        )
    finally:
        _search_thread = None


def _start_search(keyword: str) -> str | None:
    global _search_thread
    with _state_lock:
        if _state["running"]:
            return "正在统计中，请稍候"
        if _search_thread is not None and _search_thread.is_alive():
            return "正在统计中，请稍候"

    _update_state(
        running=True,
        finished=False,
        keyword=keyword,
        account_count=0,
        account_names=[],
        post_count=0,
        account_stats=[],
        error="",
    )

    _search_thread = threading.Thread(target=_run_search, args=(keyword,), daemon=True)
    _search_thread.start()
    return None


@app.route("/")
def index():
    snap = _get_state_snapshot()
    keyword = request.args.get("keyword", "") or snap.get("keyword", "")
    return _render_page(keyword=keyword)


def _render_page(keyword: str = "", **extra):
    snap = _get_state_snapshot()
    return render_template(
        "product_accounts.html",
        keyword=keyword or snap.get("keyword", ""),
        error=extra.get("error", snap.get("error", "")),
    )


@app.route("/search", methods=["GET", "POST"])
def search():
    keyword = (request.form.get("keyword") or request.args.get("keyword") or "").strip()
    if not keyword:
        return redirect(url_for("index"))

    err = _start_search(keyword)
    if request.is_json or "application/json" in (request.content_type or ""):
        if err:
            return jsonify({"error": err}), 409
        return jsonify({"ok": True, "keyword": keyword})

    if err:
        return _render_page(keyword=keyword, running=False, finished=True, error=err)
    return redirect(url_for("index", keyword=keyword, polling=1))


@app.route("/api/progress")
def api_progress():
    return jsonify(_get_state_snapshot())


def run_cli(keyword: str):
    print(f"搜索关键词: {keyword}")
    print("正在抓取搜索结果里的 @账号名…")
    start = time.time()
    count = asyncio.run(count_unique_accounts(keyword))
    payload = _state_payload()
    _save_result(keyword, payload)
    print(f"不同 @账号数: {payload['account_count']}")
    for row in payload["account_stats"]:
        daily_str = "，".join(f"{d['date']}:{d['count']}条" for d in row["daily"])
        print(f"  {row['account']} → {daily_str}")
    print(f"耗时: {time.time() - start:.1f} 秒")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="统计商品相关视频的不同抖音账号数")
    parser.add_argument("--cli", metavar="KEYWORD", help="命令行模式")
    parser.add_argument("--port", type=int, default=5001)
    args = parser.parse_args()

    if args.cli is not None:
        kw = (args.cli or "").strip() or input("请输入商品关键词: ").strip()
        if not kw:
            sys.exit(1)
        run_cli(kw)
    else:
        print(f"打开 http://127.0.0.1:{args.port}")
        app.run(host="0.0.0.0", port=args.port, debug=False, use_reloader=False)
