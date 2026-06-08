"""
抖音关键词一键流水线（一步完成）：
  搜索 → 链接 + 标题 + 账号名 + 点赞数 → 下载 MP4 → 提取 MP3 → 语音转文字 → 汇总 xlsx

依赖（首次执行）:
  pip install playwright faster-whisper requests openpyxl
  playwright install chromium
  系统安装 ffmpeg

用法（只需关键词，默认 CPU + 扒全部 + 导出 xlsx）:
  python douyin_keyword_pipeline.py "PDPN染发"
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from project_paths import (
    AUDIO_DIR,
    PIPELINE_OUTPUT_DIR,
    VIDEOS_DIR,
    setup_sys_path,
)

setup_sys_path()

from douyin_core import download_from_share
from playwright.async_api import async_playwright

from relevance import check_relevance, filter_note
from autodouyin import (
    CLIPBOARD_HOOK_SCRIPT,
    COOKIE_FILE,
    HEADLESS,
    VIDEO_ID_RE,
    ensure_logged_in,
    on_page_navigated,
    prepare_browser_session,
    load_cookies,
    random_delay,
    save_cookies,
    search_keyword_with_retry,
)

# ========== 默认配置（全量，无条数限制）==========
DEFAULT_WHISPER_MODEL = "small"
MAX_SCROLL_STABLE_ALL = 25
# ==============================


def _safe_dir_name(keyword: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", keyword.strip())[:50] or "keyword"


def _parse_likes_count(raw: str) -> int | None:
    """将页面点赞文案（如 902、1.2万）转为整数。"""
    if not raw:
        return None
    text = raw.strip().replace(",", "")
    if text.endswith("万"):
        try:
            return int(float(text[:-1]) * 10000)
        except ValueError:
            return None
    try:
        return int(text)
    except ValueError:
        return None


def _video_page_url(video_id: str) -> str:
    return f"https://www.douyin.com/video/{video_id}"


async def collect_search_cards(
    page, keyword: str, *, apply_filter: bool = True
) -> tuple[list[dict], list[dict]]:
    """滚动搜索结果到底，抓取视频。apply_filter=False 时全部保留为相关。"""
    seen: dict[str, dict] = {}
    filtered_out: dict[str, dict] = {}
    stable_rounds = 0
    last_count = 0
    scroll_round = 0

    while stable_rounds < MAX_SCROLL_STABLE_ALL:
        raw = await page.evaluate(
            """
            () => {
                const items = [];
                const seenVideo = new Set();

                const pickCard = (videoA) => {
                    const item = videoA.closest(
                        '[data-e2e="search-video-item"], [data-e2e="search-card-video"]'
                    );
                    if (item) return item;
                    let c = videoA.parentElement;
                    for (let i = 0; i < 12 && c; i++) {
                        const t = (c.innerText || '').trim();
                        if (t.length > 15 && t.length < 3000) return c;
                        c = c.parentElement;
                    }
                    return videoA.parentElement;
                };

                const parseName = (card) => {
                    if (!card) return '';
                    const authorLink = card.querySelector(
                        'a[href*="/user/"], a[href*="/@"], [data-e2e*="author"]'
                    );
                    if (authorLink) {
                        const t = (authorLink.innerText || '').trim();
                        if (t.startsWith('@')) return t.split(/\\s/)[0];
                    }
                    const text = card.innerText || '';
                    const m = [...text.matchAll(/@([\\u4e00-\\u9fff\\w（）()·\\-]{2,40})/g)];
                    return m.length ? '@' + m[m.length - 1][1].trim() : '';
                };

                const LIKE_TEXT_RE = /^[\\d.]+万?$/;

                const parseLikes = (card) => {
                    if (!card) return '';
                    for (const sel of [
                        '[data-e2e*="like"]',
                        '[class*="like-count"]',
                        '[class*="digg-count"]',
                        '[class*="LikeCount"]',
                    ]) {
                        const el = card.querySelector(sel);
                        if (el) {
                            const t = (el.innerText || '').trim();
                            if (LIKE_TEXT_RE.test(t)) return t;
                        }
                    }
                    const cover = card.querySelector(
                        '[class*="cover"], [class*="static"], [class*="image"], [class*="videoImage"]'
                    );
                    if (cover) {
                        let overlay = cover.parentElement;
                        for (let i = 0; i < 4 && overlay; i++) {
                            const nums = (overlay.innerText || '')
                                .split('\\n')
                                .map((l) => l.trim())
                                .filter((l) => LIKE_TEXT_RE.test(l) && !/^\\d{1,2}:\\d{2}$/.test(l));
                            if (nums.length) return nums[0];
                            overlay = overlay.parentElement;
                        }
                    }
                    for (const svg of card.querySelectorAll('svg')) {
                        const parent = svg.parentElement;
                        if (!parent) continue;
                        const t = (parent.innerText || '').trim();
                        if (LIKE_TEXT_RE.test(t)) return t;
                        const sib = parent.nextElementSibling;
                        if (sib) {
                            const st = (sib.innerText || '').trim();
                            if (LIKE_TEXT_RE.test(st)) return st;
                        }
                    }
                    const lines = (card.innerText || '').split('\\n').map((l) => l.trim()).filter(Boolean);
                    for (const line of lines) {
                        if (/^\\d{1,2}:\\d{2}$/.test(line)) continue;
                        if (LIKE_TEXT_RE.test(line)) return line;
                    }
                    return '';
                };

                const parseTitle = (card) => {
                    if (!card) return '';
                    for (const sel of [
                        '[data-e2e="search-video-title"]',
                        '[data-e2e="video-desc"]',
                        '[class*="title"]',
                        '[class*="desc"]',
                    ]) {
                        const el = card.querySelector(sel);
                        if (el) {
                            const t = (el.innerText || '').trim();
                            if (t.length > 4 && !t.startsWith('@')) return t.slice(0, 300);
                        }
                    }
                    const lines = (card.innerText || '').split('\\n').map((l) => l.trim()).filter(Boolean);
                    for (const line of lines) {
                        if (line.startsWith('@')) continue;
                        if (/^\\d{1,2}:\\d{2}$/.test(line)) continue;
                        if (LIKE_TEXT_RE.test(line)) continue;
                        if (/^\\d+(天|小时|分钟|周)前$/.test(line)) continue;
                        if (/^昨天$|^前天$/.test(line)) continue;
                        if (/^\\d{1,2}月\\d{1,2}日/.test(line)) continue;
                        if (line.length > 6) return line.slice(0, 300);
                    }
                    return '';
                };

                const root =
                    document.querySelector('[data-e2e="search-result"]')
                    || document.querySelector('main')
                    || document.body;

                const push = (card, vhref) => {
                    if (!vhref || seenVideo.has(vhref)) return;
                    seenVideo.add(vhref);
                    const account = parseName(card);
                    if (!account || account.includes('相关搜索')) return;
                    items.push({
                        videoHref: vhref,
                        accountName: account,
                        title: parseTitle(card),
                        likes: parseLikes(card),
                    });
                };

                root.querySelectorAll(
                    '[data-e2e="search-video-item"], [data-e2e="search-card-video"]'
                ).forEach((card) => {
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

        for row in raw.get("items", []):
            href = row.get("videoHref", "")
            match = VIDEO_ID_RE.search(href)
            if not match:
                continue
            vid = match.group(1)
            if vid in seen:
                continue
            title = (row.get("title") or "").strip()
            account = (row.get("accountName") or "").strip()
            if account and not account.startswith("@"):
                account = "@" + account
            likes_raw = (row.get("likes") or "").strip()
            item = {
                "video_id": vid,
                "link": _video_page_url(vid),
                "title": title,
                "account": account,
                "likes": likes_raw,
                "likes_count": _parse_likes_count(likes_raw),
            }
            if apply_filter:
                ok, reason = check_relevance(keyword, title)
                if not ok:
                    item["filter_reason"] = reason
                    filtered_out[vid] = item
                    continue
            seen[vid] = item
        scroll_round += 1
        total_seen = len(seen) + len(filtered_out)
        if apply_filter:
            print(
                f"  滚动 #{scroll_round}: 相关 {len(seen)} / 累计 {total_seen}"
                f"（已剔除 {len(filtered_out)}）"
            )
        else:
            print(f"  滚动 #{scroll_round}: 已收集 {len(seen)} 个视频")

        if len(seen) == last_count:
            stable_rounds += 1
        else:
            stable_rounds = 0
        last_count = len(seen)

        await page.mouse.wheel(0, 1600)
        await random_delay(1.5, 2.5)
        if scroll_round % 5 == 0:
            await page.mouse.wheel(0, 800)
            await random_delay(0.8, 1.2)

    result = list(seen.values())
    removed = list(filtered_out.values())
    if apply_filter:
        print(filter_note(keyword, len(result) + len(removed), len(result), len(removed)))
    return result, removed


async def search_and_collect_raw(keyword: str) -> list[dict]:
    """仅搜索抓取，不做相关性过滤。供数据分析工具 filter 模块使用。"""
    kept, _ = await search_and_collect_metadata_impl(keyword, apply_filter=False)
    return kept


async def search_and_collect_metadata(keyword: str) -> tuple[list[dict], list[dict]]:
    return await search_and_collect_metadata_impl(keyword, apply_filter=True)


async def search_and_collect_metadata_impl(
    keyword: str, *, apply_filter: bool
) -> tuple[list[dict], list[dict]]:
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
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

        print("正在打开抖音并登录…")
        await page.goto("https://www.douyin.com", wait_until="domcontentloaded")
        await prepare_browser_session(page)
        await random_delay(2, 3)
        await ensure_logged_in(page, context, cookie_loaded)

        print(f"搜索关键词: {keyword}")
        await search_keyword_with_retry(page, keyword)
        await on_page_navigated(page)
        await random_delay(2, 3)

        items, filtered = await collect_search_cards(page, keyword, apply_filter=apply_filter)
        await save_cookies(context)
        await browser.close()

    return items, filtered


def download_videos(items: list[dict], videos_dir: Path) -> None:
    videos_dir.mkdir(parents=True, exist_ok=True)
    for i, item in enumerate(items, 1):
        vid = item["video_id"]
        out = videos_dir / f"{vid}.mp4"
        if out.exists() and out.stat().st_size > 0:
            item["video_path"] = str(out)
            print(f"  [{i}/{len(items)}] 视频已存在 {vid}")
            continue
        print(f"  [{i}/{len(items)}] 下载 {vid}…")
        try:
            saved = download_from_share(item["link"], videos_dir)
            item["video_path"] = saved
            print(f"    完成: {saved}")
        except Exception as exc:
            item["download_error"] = str(exc)
            print(f"    失败: {exc}")


def extract_audio(items: list[dict], audio_dir: Path) -> None:
    audio_dir.mkdir(parents=True, exist_ok=True)
    for i, item in enumerate(items, 1):
        vid = item["video_id"]
        audio_path = audio_dir / f"{vid}.mp3"
        if audio_path.exists() and audio_path.stat().st_size > 0:
            item["audio_path"] = str(audio_path)
            continue
        video_path = item.get("video_path")
        if not video_path or not Path(video_path).exists():
            item["audio_error"] = "无视频文件"
            continue
        print(f"  [{i}/{len(items)}] 提取音频 {vid}…")
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video_path),
            "-vn", "-acodec", "libmp3lame", "-q:a", "2",
            str(audio_path),
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                err = (result.stderr or "").strip()[-300:]
                item["audio_error"] = err or "ffmpeg 失败"
                print(f"    失败: {item['audio_error']}")
            else:
                item["audio_path"] = str(audio_path.resolve())
                print(f"    完成: {audio_path.name}")
        except FileNotFoundError:
            item["audio_error"] = "未安装 ffmpeg"
            raise SystemExit("请先安装 ffmpeg 并加入 PATH") from None


def transcribe_items(
    items: list[dict],
    *,
    model_size: str,
    device: str,
    compute_type: str,
) -> None:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise SystemExit("请安装: pip install faster-whisper") from exc

    print(f"加载 Whisper 模型: {model_size} ({device})…")
    model = WhisperModel(model_size, device=device, compute_type=compute_type)

    for i, item in enumerate(items, 1):
        vid = item["video_id"]
        text_path = Path(item.get("audio_path", "")).with_suffix(".txt") if item.get("audio_path") else None
        if text_path and text_path.exists():
            item["transcript"] = text_path.read_text(encoding="utf-8").strip()
            print(f"  [{i}/{len(items)}] 转写已缓存 {vid}")
            continue

        audio_path = item.get("audio_path")
        if not audio_path or not Path(audio_path).exists():
            item["transcript_error"] = item.get("audio_error") or "无音频"
            continue

        print(f"  [{i}/{len(items)}] 转写 {vid}…")
        try:
            segments, _info = model.transcribe(
                audio_path,
                language="zh",
                vad_filter=True,
            )
            text = "".join(seg.text for seg in segments).strip()
            item["transcript"] = text
            if text_path:
                text_path.write_text(text, encoding="utf-8")
            print(f"    完成，{len(text)} 字")
        except Exception as exc:
            item["transcript_error"] = str(exc)
            print(f"    失败: {exc}")


TABLE_COLUMNS = [
    "视频链接",
    "视频标题",
    "账号名",
    "点赞数",
    "视频MP4",
    "音频MP3",
    "转写文本",
    "视频ID",
    "备注",
]


def _export_row(item: dict) -> dict:
    notes = []
    if item.get("download_error"):
        notes.append(f"下载:{item['download_error']}")
    if item.get("audio_error"):
        notes.append(f"音频:{item['audio_error']}")
    if item.get("transcript_error"):
        notes.append(f"转写:{item['transcript_error']}")
    likes = item.get("likes", "")
    if not likes and item.get("likes_count") is not None:
        likes = str(item["likes_count"])
    return {
        "视频链接": item.get("link", ""),
        "视频标题": item.get("title", ""),
        "账号名": item.get("account", ""),
        "点赞数": likes,
        "视频MP4": item.get("video_path", ""),
        "音频MP3": item.get("audio_path", ""),
        "转写文本": item.get("transcript", ""),
        "视频ID": item.get("video_id", ""),
        "备注": " | ".join(notes),
    }


def export_table(items: list[dict], out_dir: Path, keyword: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = out_dir / f"{_safe_dir_name(keyword)}_{ts}.csv"

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=TABLE_COLUMNS)
        writer.writeheader()
        for item in items:
            writer.writerow(_export_row(item))

    json_path = out_dir / f"{_safe_dir_name(keyword)}_{ts}.json"
    json_path.write_text(
        json.dumps(
            {"keyword": keyword, "count": len(items), "items": items},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise SystemExit("缺少 openpyxl，请执行: pip install openpyxl") from exc

    xlsx_path = out_dir / f"{_safe_dir_name(keyword)}_{ts}.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "全部数据"
    ws.append(TABLE_COLUMNS)
    for item in items:
        ws.append([_export_row(item)[c] for c in TABLE_COLUMNS])
    wb.save(xlsx_path)

    print(f"Excel: {xlsx_path}")
    print(f"CSV:  {csv_path}")
    print(f"JSON: {json_path}")
    return xlsx_path


def _default_compute_type(device: str) -> str:
    if device == "cuda":
        return "float16"
    return "int8"


def _save_links_txt(items: list[dict], path: Path, keyword: str) -> None:
    lines = [f"# 关键词: {keyword} | {datetime.now().isoformat(timespec='seconds')}\n"]
    for item in items:
        lines.append(item.get("link", "") + "\n")
    path.write_text("".join(lines), encoding="utf-8")


async def run_pipeline(
    keyword: str,
    *,
    model_size: str,
    device: str,
    compute_type: str | None,
    work_dir: Path | None,
    videos_dir: Path | None,
    audio_dir: Path | None,
    videos_only: bool,
) -> Path:
    keyword = keyword.strip()
    if not keyword:
        raise ValueError("关键词不能为空")

    base = work_dir or PIPELINE_OUTPUT_DIR / _safe_dir_name(keyword)
    base.mkdir(parents=True, exist_ok=True)
    videos_dir = (videos_dir or VIDEOS_DIR).resolve()
    audio_dir = (audio_dir or AUDIO_DIR).resolve()
    compute_type = compute_type or _default_compute_type(device)

    start = time.time()
    print("=" * 56)
    print("  抖音关键词流水线")
    print("=" * 56)
    print(f"  关键词: {keyword}")
    print("  数量: 全部（搜索结果滚到底）")
    print(
        f"  模式: {'仅下载视频' if videos_only else '链接+标题+账号+点赞+MP4+MP3+转写'}"
    )
    print(f"  表格/数据: {base.resolve()}")
    print(f"  视频目录: {videos_dir}")
    print(f"  音频目录: {audio_dir}")
    print(f"  Whisper: {model_size} / {device}")
    print("=" * 56)

    print("\n[1/4] 搜索并收集链接、标题、账号、点赞数（含相关性过滤）…")
    items, filtered = await search_and_collect_metadata(keyword)
    if not items:
        raise SystemExit("未收集到任何相关视频，请检查关键词或登录状态")
    (base / "01_metadata.json").write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if filtered:
        (base / "00_filtered_out.json").write_text(
            json.dumps(filtered, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"  相关 {len(items)} 条，剔除 {len(filtered)} 条 → 00_filtered_out.json")
    else:
        print(f"  共 {len(items)} 条（无需剔除）")
    _save_links_txt(items, base / "video_links.txt", keyword)
    print(f"  链接列表: {base / 'video_links.txt'}")

    print(f"\n[2/4] 下载视频到 {videos_dir.name} …")
    download_videos(items, videos_dir)

    if videos_only:
        export_table(items, base, keyword)
        ok_dl = sum(1 for x in items if x.get("video_path"))
        print("\n" + "=" * 56)
        print(f"  完成: 已下载视频 {ok_dl}/{len(items)} 个 → {videos_dir}")
        print(f"  总耗时: {time.time() - start:.1f} 秒")
        print("=" * 56)
        return base / "video_links.txt"

    print("\n[3/4] 分离音频 (ffmpeg)…")
    extract_audio(items, audio_dir)

    print("\n[4/4] 语音转文字 (faster-whisper)…")
    transcribe_items(
        items,
        model_size=model_size,
        device=device,
        compute_type=compute_type,
    )

    print("\n导出表格…")
    table_path = export_table(items, base, keyword)

    ok_dl = sum(1 for x in items if x.get("video_path"))
    ok_audio = sum(1 for x in items if x.get("audio_path"))
    ok_txt = sum(1 for x in items if x.get("transcript"))
    print("\n" + "=" * 56)
    print(f"  完成: 视频 {ok_dl}/{len(items)}，音频 {ok_audio}/{len(items)}，转写 {ok_txt}/{len(items)}")
    print(f"  总耗时: {time.time() - start:.1f} 秒")
    print(f"  最终 Excel: {table_path}")
    print("=" * 56)
    return table_path


def main():
    parser = argparse.ArgumentParser(
        description="一步完成：链接+标题+账号+点赞+下载视频+MP3+转写 → xlsx",
    )
    parser.add_argument("keyword", help="搜索关键词，例如：PDPN染发")
    parser.add_argument(
        "--videos-only",
        action="store_true",
        help="高级：只下载视频，不要 MP3 和转写",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_WHISPER_MODEL,
        help="Whisper 模型，无显卡用 small 或 base",
    )
    parser.add_argument(
        "--device",
        default="cpu",
        choices=["cpu", "cuda"],
        help="默认 cpu（无显卡）",
    )
    parser.add_argument("--compute-type", default=None, help="CPU 可用 int8")
    parser.add_argument("--out", type=Path, default=None, help="xlsx 输出目录")
    parser.add_argument("--videos-dir", type=Path, default=None, help="MP4 目录")
    parser.add_argument("--audio-dir", type=Path, default=None, help="MP3 目录")
    args = parser.parse_args()

    print("全量模式: 链接 + 标题 + 账号 + 点赞 + MP4 + MP3 + 转写 → xlsx")
    print(f"命令: python douyin_keyword_pipeline.py \"{args.keyword}\"\n")

    try:
        xlsx = asyncio.run(
            run_pipeline(
                args.keyword,
                model_size=args.model,
                device=args.device,
                compute_type=args.compute_type,
                work_dir=args.out,
                videos_dir=args.videos_dir,
                audio_dir=args.audio_dir,
                videos_only=args.videos_only,
            )
        )
        if str(xlsx).endswith(".xlsx"):
            print(f"\n请打开 Excel: {xlsx}")
    except KeyboardInterrupt:
        print("\n已中断")
        sys.exit(130)


if __name__ == "__main__":
    main()
