"""
抖音数据抓取工具 — 命令行入口

用法:
  python main.py video <链接>
  python main.py comments <链接> [--max 100]
  python main.py search <关键词> [--num 20]
  python main.py search-comments <关键词> [--num 10] [--max-comments 50]
  python main.py full <链接> [--max-comments 100]
  python main.py reply --url <链接> --text "感谢支持" --to-cid <评论ID>
  python main.py reply --json <搜索评论.json> --text "感谢{nickname}" --limit 5
  python main.py smart-reply --json <搜索评论.json> --keyword 染发剂 --limit 5
  python main.py reply-from <智能分析.json> --limit 3 --dry-run
  python main.py pipeline 染发剂 --num 5 --limit 8

示例:
  python main.py video https://www.douyin.com/video/7258913772092296485
  python main.py comments https://www.douyin.com/video/7258913772092296485 --max 50
  python main.py search 蓬松洗发水 --num 30
  python main.py search-comments 蓬松洗发水 --num 10 --max-comments 50
  # 默认会弹出浏览器；仅当 Cookie 已稳定时可加 --headless 隐藏窗口
  python main.py full https://www.douyin.com/video/7258913772092296485
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_VENV_CANDIDATES = (
    _ROOT / "TiktokDouyinCrawler" / ".venv" / "Scripts" / "python.exe",
    _ROOT / ".venv" / "Scripts" / "python.exe",
)


def _venv_python_paths() -> list[Path]:
    return [p for p in _VENV_CANDIDATES if p.exists()]


def _relaunch_with_venv_if_needed() -> None:
    """系统 python 缺依赖时，自动改用项目虚拟环境。"""
    try:
        import py_mini_racer  # noqa: F401
        return
    except ImportError:
        pass

    main_py = Path(__file__).resolve()
    current = Path(sys.executable).resolve()
    for venv_py in _venv_python_paths():
        if current == venv_py.resolve():
            break
        print(f"当前 Python 缺少 py_mini_racer，切换到项目环境:\n  {venv_py}", flush=True)
        # Windows 下 os.execv 对含空格/括号路径不稳定，改用 subprocess
        import subprocess

        code = subprocess.call([str(venv_py), "-u", str(main_py), *sys.argv[1:]])
        raise SystemExit(code)

    venv_hint = _VENV_CANDIDATES[0]
    print(
        f"警告: 当前 Python ({current}) 缺少 py_mini_racer。\n"
        f"请用项目虚拟环境运行，例如:\n"
        f'  & "{venv_hint}" -u douyin_scraper\\main.py ...\n'
        f"或先激活: TiktokDouyinCrawler\\.venv\\Scripts\\Activate.ps1",
        file=sys.stderr,
        flush=True,
    )


_relaunch_with_venv_if_needed()

# 确保可导入项目根目录的 project_paths
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from project_paths import DOUYIN_COOKIES_FILE  # noqa: E402

from douyin_scraper.client import DouyinScraper  # noqa: E402
from douyin_scraper.browser_reply import run_reply_sync  # noqa: E402
from douyin_scraper.comment_agent import (  # noqa: E402
    run_reply_from_analysis_sync,
    run_smart_reply_sync,
)
from douyin_scraper.export import auto_save, save_search_comments  # noqa: E402


def _configure_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _print_video(info: dict) -> None:
    print(f"作品ID: {info.get('work_id')}")
    print(f"标题: {info.get('title')}")
    print(f"作者: {info.get('nickname')} (@{info.get('user_id')})")
    print(
        f"互动: 播放 {info.get('play_count')} | 点赞 {info.get('digg_count')} | "
        f"评论 {info.get('comment_count')} | 收藏 {info.get('collect_count')} | 分享 {info.get('share_count')}"
    )
    print(f"发布时间: {info.get('create_time_str')}")
    if info.get("topics"):
        print(f"话题: {', '.join(info['topics'])}")


def _print_saved(saved: dict) -> None:
    parts = [f"JSON: {saved['json']}"] if saved.get("json") else []
    if saved.get("xlsx"):
        parts.append(f"Excel: {saved['xlsx']}")
    else:
        parts.append("Excel: 跳过（pip install openpyxl 可启用）")
    print("\n已保存 " + " | ".join(parts))


def _print_comments(comments: list[dict], limit: int = 10) -> None:
    top = [c for c in comments if not c.get("is_reply")]
    replies = [c for c in comments if c.get("is_reply")]
    print(
        f"\n共抓取 {len(comments)} 条（一级 {len(top)}，回复 {len(replies)}），"
        f"预览前 {min(limit, len(comments))} 条:"
    )
    for i, c in enumerate(comments[:limit], 1):
        prefix = "↳ " if c.get("is_reply") else ""
        print(f"  {i}. {prefix}{c.get('nickname')}: {c.get('text')} (赞 {c.get('digg_count')})")


def cmd_video(scraper: DouyinScraper, url: str, args: argparse.Namespace) -> int:
    info = scraper.get_video(url)
    if not info:
        print("获取失败")
        return 1
    _print_video(info)
    if not args.no_save:
        saved = auto_save(mode="video", videos=[info], work_id=str(info.get("work_id", "")))
        _print_saved(saved)
    return 0


def cmd_comments(scraper: DouyinScraper, url: str, args: argparse.Namespace) -> int:
    comments = scraper.get_comments(
        url,
        max_count=args.max,
        with_replies=args.with_replies,
        max_replies_per_comment=args.max_replies,
    )
    _print_comments(comments, limit=args.preview)
    if not args.no_save:
        work_id = url.split("/")[-1].split("?")[0]
        saved = auto_save(mode="comments", comments=comments, work_id=work_id)
        _print_saved(saved)
    return 0


def cmd_search(scraper: DouyinScraper, keyword: str, args: argparse.Namespace) -> int:
    results = scraper.search(keyword, num=args.num, sort_type=args.sort, publish_time=args.time)
    print(f"搜索「{keyword}」共 {len(results)} 条视频:\n")
    for i, v in enumerate(results, 1):
        title = (v.get("title") or "")[:50]
        print(f"  {i}. {v.get('nickname')} | 赞 {v.get('digg_count')} | {title}")
    if not args.no_save:
        saved = auto_save(mode="search", videos=results, keyword=keyword)
        _print_saved(saved)
    return 0


def _progress_search_comments(index: int, total: int, video: dict) -> None:
    nick = (video.get("nickname") or "").strip() or "-"
    likes = (video.get("likes_display") or "").strip()
    if not likes and video.get("digg_count"):
        likes = str(video.get("digg_count"))
    likes = likes or "-"
    work_id = str(video.get("work_id") or "").strip()
    url = (video.get("work_url") or "").strip()
    if not url and work_id:
        url = f"https://www.douyin.com/video/{work_id}"
    url = url or "-"
    title = (video.get("title") or video.get("desc") or "").strip() or "-"
    if len(title) > 50:
        title = title[:50] + "…"
    print(f"[{index}/{total}] 抓取评论: {nick} | {likes} | {url} | {title}")


def cmd_search_comments(scraper: DouyinScraper, keyword: str, args: argparse.Namespace) -> int:
    data = scraper.search_comments(
        keyword,
        num_videos=args.num,
        max_comments_per_video=args.max_comments,
        sort_type=args.sort,
        publish_time=args.time,
        use_browser=not args.no_browser,
        headless=args.headless,
        with_replies=args.with_replies,
        max_replies_per_comment=args.max_replies,
        on_progress=_progress_search_comments,
    )

    summary = data["summary"]
    print(
        f"\n完成: 搜索 {summary['video_count']} 个视频, "
        f"成功 {summary['success_count']} 个, "
        f"共 {summary['total_comments']} 条评论"
    )

    if args.preview > 0 and data.get("all_comments"):
        _print_comments(data["all_comments"], limit=args.preview)

    if not args.no_save:
        saved = save_search_comments(data)
        _print_saved(saved)
    return 0


def cmd_full(scraper: DouyinScraper, url: str, args: argparse.Namespace) -> int:
    data = scraper.fetch_full(
        url,
        max_comments=args.max_comments,
        include_comments=not args.no_comments,
        with_replies=args.with_replies,
        max_replies_per_comment=args.max_replies,
    )
    _print_video(data["video"])
    if data.get("comments"):
        _print_comments(data["comments"], limit=args.preview)
    if not args.no_save:
        saved = auto_save(
            mode="full",
            full_data=data,
            work_id=str(data["video"].get("work_id", "")),
        )
        _print_saved(saved)
    return 0


async def _cmd_pipeline_async(args: argparse.Namespace) -> int:
    """一键流式：每视频 抓评论 → 分析（邻近语境）→ 立即回复。"""
    from douyin_scraper.browser_session import open_browser_session
    from douyin_scraper.comment_agent import run_reply_from_analysis_async

    if getattr(args, "from_analysis", ""):
        analysis_path = Path(args.from_analysis)
        if not analysis_path.exists():
            print(f"分析文件不存在: {analysis_path}")
            return 1
        print(f"\n=== 仅回复模式（跳过抓取/分析）===")
        print(f"分析文件: {analysis_path}")
        result = await run_reply_from_analysis_async(
            analysis_path,
            keyword=args.keyword or "",
            brand=args.brand or "",
            price=args.price or "",
            limit=args.limit,
            min_score=args.min_score,
            max_per_video=args.max_per_video,
            video_url=getattr(args, "video_url", "") or "",
            work_id=getattr(args, "work_id", "") or "",
            dry_run=args.dry_run,
            headless=args.headless,
            delay_range=(args.delay_min, args.delay_max),
        )
        print(f"\n=== 完成 ===")
        print(f"回复结果: 成功 {result.get('success', 0)} / {result.get('total', 0)}")
        if result.get("record_path"):
            print(f"回复记录: {result.get('record_path')}")
        return 0 if result.get("success", 0) > 0 or args.dry_run else 1

    keyword = args.keyword
    video_url = (getattr(args, "video_url", "") or "").strip()
    if not keyword and not video_url:
        print("请提供搜索关键词，或 --video-url 指定单条视频，或使用 --from-analysis")
        return 1
    if not keyword:
        keyword = "染发剂"
        print(f"未指定关键词，使用默认品类: {keyword}")
    cookie_path = Path(args.cookie) if args.cookie else DOUYIN_COOKIES_FILE
    scraper = DouyinScraper(cookie_file=cookie_path if cookie_path.exists() else None)

    reuse_browser = not args.no_browser and not args.analyze_only
    session = None
    if reuse_browser:
        session = await open_browser_session(headless=args.headless)
        print("（浏览器保持打开：抓取完成后直接用于回复，无需重新登录）")

    from project_paths import DOUYIN_SCRAPER_OUTPUT_DIR

    full_comments = not getattr(args, "no_full_comments", False)
    comment_mode = (
        "浏览器滚动抓全(展开子回复)+API补全"
        if full_comments
        else f"API(一级上限={args.max_comments or '不限'})"
    )
    print(f"\n=== 逐条流水线：每视频 抓全 → 批量分析 → 筛选回复 ===")
    if video_url:
        print(f"单视频测试模式 | 关键词={keyword} | 评论模式={comment_mode}")
    else:
        print(f"关键词={keyword} | 视频数={args.num} | 评论模式={comment_mode}")
    print(f"数据将保存到: {DOUYIN_SCRAPER_OUTPUT_DIR}")
    try:
        if video_url:
            from douyin_scraper.client import video_stub_from_url

            videos = [video_stub_from_url(video_url)]
            search_mode = "single_video"
            print(f"指定视频: {videos[0]['work_url']}")
        else:
            videos, search_mode = await scraper._resolve_search_videos_async(
                keyword,
                num_videos=args.num,
                sort_type=args.sort,
                publish_time=args.time,
                use_browser=not args.no_browser,
                headless=args.headless,
                browser_session=session,
                keep_browser_open=reuse_browser and session is not None,
            )
        if not videos:
            print("未搜索到视频")
            return 1

        from douyin_scraper.comment_agent import run_streaming_smart_reply_async

        result = await run_streaming_smart_reply_async(
            scraper,
            keyword,
            videos,
            search_mode=search_mode,
            brand=args.brand or "",
            brands=args.brands or "",
            price=args.price or "",
            product_context=args.product or "",
            limit=args.limit,
            min_score=args.min_score,
            max_per_video=args.max_per_video,
            use_llm=not args.no_llm,
            semantic_rescue=not args.no_rescue,
            analyze_only=args.analyze_only,
            dry_run=args.dry_run,
            headless=args.headless,
            delay_range=(args.delay_min, args.delay_max),
            max_comments_per_video=args.max_comments,
            with_replies=args.with_replies or full_comments,
            max_replies_per_comment=args.max_replies,
            full_comments=full_comments,
            browser_session=session,
            on_progress=_progress_search_comments,
        )

        saved = result.get("saved") or {}
        if saved:
            _print_saved(saved)

        print(f"\n=== 完成 ===")
        print(f"分析文件: {result.get('analysis_path', '')}")
        if result.get("record_path"):
            print(f"回复记录: {result.get('record_path')}")
        if args.analyze_only:
            print(f"共分析 {result.get('total_comments', 0)} 条，候选 {len(result.get('targets', []))} 条")
            return 0
        print(f"回复结果: 成功 {result.get('success', 0)} / {result.get('total', 0)}")
        return 0 if result.get("success", 0) > 0 or args.dry_run else 1
    finally:
        if session:
            await session.close()


def cmd_pipeline(args: argparse.Namespace) -> int:
    import asyncio

    return asyncio.run(_cmd_pipeline_async(args))


def cmd_reply_from(args: argparse.Namespace) -> int:
    src = args.analysis
    if not src:
        print("请提供智能分析 JSON 路径")
        return 1
    src_path = Path(src)
    if not src_path.exists():
        print(f"文件不存在: {src}")
        return 1
    result = run_reply_from_analysis_sync(
        analysis_path=str(src_path),
        keyword=args.keyword or "",
        brand=args.brand or "",
        price=args.price or "",
        limit=args.limit,
        min_score=args.min_score,
        max_per_video=args.max_per_video,
        video_url=getattr(args, "video_url", "") or "",
        work_id=getattr(args, "work_id", "") or "",
        dry_run=args.dry_run,
        headless=args.headless,
        delay_range=(args.delay_min, args.delay_max),
    )
    print(f"\n回复完成: 成功 {result.get('success', 0)} / {result.get('total', 0)}")
    if result.get("record_path"):
        print(f"回复记录: {result.get('record_path')}")
    return 0 if result.get("success", 0) > 0 or args.dry_run else 1


def cmd_smart_reply(args: argparse.Namespace) -> int:
    if getattr(args, "from_analysis", ""):
        args.analysis = args.from_analysis
        return cmd_reply_from(args)

    src = args.json or args.xlsx
    if not src:
        print("请提供 --json / --xlsx 评论数据，或 --from-analysis 智能分析 JSON")
        return 1
    src_path = Path(src)
    if not src_path.exists():
        print(f"文件不存在: {src}")
        return 1
    keyword = args.keyword or ""
    result = run_smart_reply_sync(
        json_path=str(src_path),
        keyword=keyword,
        brand=args.brand or "",
        brands=args.brands or "",
        price=args.price or "",
        product_context=args.product or "",
        limit=args.limit,
        min_score=args.min_score,
        max_per_video=args.max_per_video,
        use_llm=not args.no_llm,
        semantic_rescue=not args.no_rescue,
        analyze_only=args.analyze_only,
        dry_run=args.dry_run,
        headless=args.headless,
        delay_range=(args.delay_min, args.delay_max),
    )
    if args.analyze_only:
        print(f"\n分析完成，共 {result.get('total_comments', 0)} 条评论")
        print(f"候选回复: {len(result.get('targets', []))} 条")
        return 0
    print(f"\n智能回复完成: 成功 {result.get('success', 0)} / {result.get('total', 0)}")
    return 0 if result.get("success", 0) > 0 or args.dry_run else 1


def cmd_reply(args: argparse.Namespace) -> int:
    if not args.text:
        print("请提供 --text 回复内容")
        return 1
    if not args.json and not args.url:
        print("请提供 --url 视频链接，或 --json 批量文件")
        return 1
    if args.json:
        json_path = Path(args.json)
        if not json_path.exists():
            print(f"JSON 文件不存在: {args.json}")
            print("请把 ... 换成真实路径，例如:")
            print('  outputs\\douyin_scraper\\染发剂_搜索评论_20260607_095926.json')
            return 1
        result = run_reply_sync(
            json_path=args.json,
            text=args.text,
            limit=args.limit,
            dry_run=args.dry_run,
            headless=args.headless,
        )
        print(f"\n批量完成: 成功 {result.get('success', 0)} / {result.get('total', 0)}")
        if args.dry_run:
            print("（试运行，未实际发送）")
        return 0 if result.get("success", 0) > 0 or args.dry_run else 1

    result = run_reply_sync(
        video_url=args.url,
        text=args.text,
        cid=args.to_cid or "",
        text_match=args.match or "",
        nickname=args.nickname or "",
        dry_run=args.dry_run,
        headless=args.headless,
        mode="post" if args.post else "reply",
    )
    if result.get("ok"):
        if result.get("dry_run"):
            print("试运行通过（未实际发送）")
        else:
            print("发送成功")
        return 0
    print(f"失败: {result.get('error', '未知错误')}")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="抖音数据抓取工具")
    parser.add_argument(
        "--cookie",
        default=str(DOUYIN_COOKIES_FILE),
        help="Cookie 文件路径（搜索功能需要，默认 config/douyin_cookies.json）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_video = sub.add_parser("video", help="获取单个视频信息")
    p_video.add_argument("url", help="抖音视频链接")
    p_video.add_argument("--no-save", action="store_true", help="不保存文件")

    p_comments = sub.add_parser("comments", help="抓取视频评论")
    p_comments.add_argument("url", help="抖音视频链接")
    p_comments.add_argument("--max", type=int, default=100, help="最多抓取一级评论数")
    p_comments.add_argument("--with-replies", action="store_true", help="同时抓取评论的回复")
    p_comments.add_argument("--max-replies", type=int, default=20, help="每条评论最多抓取回复数")
    p_comments.add_argument("--preview", type=int, default=10, help="终端预览条数")
    p_comments.add_argument("--no-save", action="store_true")

    p_search = sub.add_parser("search", help="关键词搜索视频（需 Cookie）")
    p_search.add_argument("keyword", help="搜索关键词")
    p_search.add_argument("--num", type=int, default=20, help="抓取数量")
    p_search.add_argument("--sort", default="0", choices=["0", "1", "2"], help="0综合 1最多点赞 2最新")
    p_search.add_argument("--time", default="0", choices=["0", "1", "7", "180"], help="发布时间筛选")
    p_search.add_argument("--no-save", action="store_true")

    p_sc = sub.add_parser("search-comments", help="搜索关键词并抓取各视频评论（需 Cookie）")
    p_sc.add_argument("keyword", help="搜索关键词")
    p_sc.add_argument("--num", "--num-videos", type=int, default=10, help="搜索视频数量")
    p_sc.add_argument(
        "--max-comments",
        type=int,
        default=0,
        help="每个视频一级评论上限，0=不限（配合 --no-full-comments 使用 API）",
    )
    p_sc.add_argument(
        "--no-full-comments",
        action="store_true",
        help="不用浏览器滚动抓全，改走 API",
    )
    p_sc.add_argument("--with-replies", action="store_true", help="同时抓取评论的回复")
    p_sc.add_argument("--max-replies", type=int, default=20, help="每条评论最多抓取回复数")
    p_sc.add_argument("--sort", default="0", choices=["0", "1", "2"], help="0综合 1最多点赞 2最新")
    p_sc.add_argument("--time", default="0", choices=["0", "1", "7", "180"], help="发布时间筛选")
    p_sc.add_argument("--preview", type=int, default=5, help="终端预览评论条数")
    p_sc.add_argument(
        "--browser",
        action="store_true",
        help="（已默认启用，保留此参数仅为兼容旧命令）",
    )
    p_sc.add_argument(
        "--headless",
        action="store_true",
        help="隐藏浏览器窗口（默认会弹出浏览器，抖音需要可见窗口才能正常搜索）",
    )
    p_sc.add_argument(
        "--no-browser",
        action="store_true",
        help="不用浏览器，改走 API 搜索（容易失败，不推荐）",
    )
    p_sc.add_argument("--no-save", action="store_true")

    p_full = sub.add_parser("full", help="视频信息 + 评论一次抓取")
    p_full.add_argument("url", help="抖音视频链接")
    p_full.add_argument("--max-comments", type=int, default=100)
    p_full.add_argument("--with-replies", action="store_true", help="同时抓取评论的回复")
    p_full.add_argument("--max-replies", type=int, default=20, help="每条评论最多抓取回复数")
    p_full.add_argument("--preview", type=int, default=10)
    p_full.add_argument("--no-comments", action="store_true")
    p_full.add_argument("--no-save", action="store_true")

    p_reply = sub.add_parser("reply", help="自动发表评论/回复评论（浏览器）")
    p_reply.add_argument("--url", help="视频链接（单条回复/发评论时用）")
    p_reply.add_argument("--json", help="search-comments 导出的 JSON，批量回复")
    p_reply.add_argument("--text", required=True, help="回复内容，批量可用 {nickname} {text} 模板")
    p_reply.add_argument("--to-cid", default="", help="回复指定评论 ID（从抓取结果 JSON 里取 cid）")
    p_reply.add_argument("--match", default="", help="按评论内容模糊匹配后回复（推荐，页面通常不含 cid）")
    p_reply.add_argument("--nickname", default="", help="评论者昵称，与 --match 配合更准")
    p_reply.add_argument("--post", action="store_true", help="发新评论（非回复某条评论）")
    p_reply.add_argument("--limit", type=int, default=10, help="批量模式最多回复几条")
    p_reply.add_argument("--dry-run", action="store_true", help="试运行，不真正发送")
    p_reply.add_argument("--headless", action="store_true", help="隐藏浏览器（默认弹出）")

    p_smart = sub.add_parser("smart-reply", help="Agent 分析需求评论并智能回复（防风控）")
    p_smart.add_argument("--json", default="", help="search-comments 导出的 JSON")
    p_smart.add_argument("--xlsx", default="", help="search-comments 导出的 Excel（评论列表 sheet）")
    p_smart.add_argument(
        "--from-analysis",
        default="",
        help="已有智能分析 JSON，跳过 Agent 直接回复（与 --json 二选一）",
    )
    p_smart.add_argument("--keyword", default="", help="搜索关键词/品类（默认从 JSON 读取）")
    p_smart.add_argument("--brand", default="", help="主推品牌（染发类默认：梵玢）")
    p_smart.add_argument("--price", default="", help="主推品牌参考价，如 198元（默认读配置）")
    p_smart.add_argument("--brands", default="", help="（已弃用）回复中禁止出现竞品")
    p_smart.add_argument("--product", default="", help="产品背景，供 Agent 参考（不要硬广）")
    p_smart.add_argument("--limit", type=int, default=5, help="最多回复几条（建议≤10）")
    p_smart.add_argument("--min-score", type=float, default=0.55, help="需求分阈值 0-1")
    p_smart.add_argument("--max-per-video", type=int, default=2, help="每个视频最多回复几条")
    p_smart.add_argument("--analyze-only", action="store_true", help="只分析不回复")
    p_smart.add_argument("--no-llm", action="store_true", help="不用大模型，仅规则分析")
    p_smart.add_argument("--no-rescue", action="store_true", help="关闭 rule_skip 的 LLM 语义复审")
    p_smart.add_argument("--dry-run", action="store_true", help="试运行，不真正发送")
    p_smart.add_argument("--headless", action="store_true", help="隐藏浏览器")
    p_smart.add_argument("--delay-min", type=float, default=60.0, help="回复间隔下限（秒），默认60=1分钟/条")
    p_smart.add_argument("--delay-max", type=float, default=60.0, help="回复间隔上限（秒），默认60=1分钟/条")

    p_rf = sub.add_parser(
        "reply-from",
        help="从已有智能分析 JSON 直接回复（跳过抓取/Agent，适合反复测试）",
    )
    p_rf.add_argument(
        "analysis",
        help="智能分析 JSON，如 outputs/douyin_scraper/染发剂_智能分析_*.json",
    )
    p_rf.add_argument("--keyword", default="", help="覆盖关键词（默认从 JSON 读取）")
    p_rf.add_argument("--brand", default="", help="主推品牌")
    p_rf.add_argument("--price", default="", help="参考价")
    p_rf.add_argument("--limit", type=int, default=0, help="最多回复几条，0=全部候选")
    p_rf.add_argument("--min-score", type=float, default=0.45, help="需求分阈值")
    p_rf.add_argument("--max-per-video", type=int, default=50, help="每视频最多回复几条")
    p_rf.add_argument("--video-url", default="", help="仅回复该视频下的评论（测试用）")
    p_rf.add_argument("--work-id", default="", help="仅回复该 aweme_id 下的评论")
    p_rf.add_argument("--dry-run", action="store_true", help="试运行，不真正发送")
    p_rf.add_argument("--headless", action="store_true", help="隐藏浏览器")
    p_rf.add_argument("--delay-min", type=float, default=60.0, help="回复间隔秒")
    p_rf.add_argument("--delay-max", type=float, default=60.0, help="回复间隔秒")

    p_pipe = sub.add_parser(
        "pipeline",
        help="一键逐条流水线：每视频抓全分析后筛选并挨个回复",
    )
    p_pipe.add_argument("keyword", nargs="?", default="", help="搜索关键词，如 染发剂")
    p_pipe.add_argument(
        "--from-analysis",
        default="",
        help="已有智能分析 JSON，仅执行回复（跳过抓取/分析）",
    )
    p_pipe.add_argument("--num", "--num-videos", type=int, default=5, help="搜索视频数量（默认5）")
    p_pipe.add_argument(
        "--max-comments",
        type=int,
        default=0,
        help="API模式每视频一级评论上限，0=不限（默认走浏览器抓全，此参数仅 --no-full-comments 时生效）",
    )
    p_pipe.add_argument(
        "--no-full-comments",
        action="store_true",
        help="不用浏览器滚动抓全，改走 API 分页（更快但不全）",
    )
    p_pipe.add_argument("--brand", default="", help="主推品牌（默认读配置：梵玢）")
    p_pipe.add_argument("--price", default="", help="参考价，如 198元")
    p_pipe.add_argument("--brands", default="", help="（已弃用）")
    p_pipe.add_argument("--product", default="", help="产品背景")
    p_pipe.add_argument("--limit", type=int, default=0, help="最多回复几条，0=不限制（回复全部可回复的）")
    p_pipe.add_argument("--min-score", type=float, default=0.45, help="需求分阈值")
    p_pipe.add_argument("--max-per-video", type=int, default=50, help="每视频最多回复几条（默认50）")
    p_pipe.add_argument(
        "--video-url",
        default="",
        help="指定单条视频链接，跳过搜索（测试：抓全→分析→回完该视频）",
    )
    p_pipe.add_argument("--analyze-only", action="store_true", help="只抓取+分析，不回复")
    p_pipe.add_argument("--no-llm", action="store_true", help="不用大模型")
    p_pipe.add_argument("--no-rescue", action="store_true", help="关闭语义复审")
    p_pipe.add_argument("--dry-run", action="store_true", help="试运行不真发")
    p_pipe.add_argument("--headless", action="store_true", help="隐藏浏览器")
    p_pipe.add_argument("--delay-min", type=float, default=60.0, help="回复间隔秒")
    p_pipe.add_argument("--delay-max", type=float, default=60.0, help="回复间隔秒")
    p_pipe.add_argument("--with-replies", action="store_true", help="同时抓取评论的回复")
    p_pipe.add_argument("--max-replies", type=int, default=20)
    p_pipe.add_argument("--sort", default="0", choices=["0", "1", "2"])
    p_pipe.add_argument("--time", default="0", choices=["0", "1", "7", "180"])
    p_pipe.add_argument("--no-browser", action="store_true")
    p_pipe.add_argument("--cookie", default=str(DOUYIN_COOKIES_FILE))

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "reply":
        return cmd_reply(args)
    if args.command == "reply-from":
        return cmd_reply_from(args)
    if args.command == "smart-reply":
        return cmd_smart_reply(args)
    if args.command == "pipeline":
        return cmd_pipeline(args)

    cookie_path = Path(args.cookie) if getattr(args, "cookie", None) else DOUYIN_COOKIES_FILE
    scraper = DouyinScraper(cookie_file=cookie_path if cookie_path.exists() else None)

    handlers = {
        "video": cmd_video,
        "comments": cmd_comments,
        "search": cmd_search,
        "search-comments": cmd_search_comments,
        "full": cmd_full,
    }
    handler = handlers[args.command]

    if args.command in ("video", "comments", "full"):
        return handler(scraper, args.url, args)
    if args.command in ("search", "search-comments"):
        return handler(scraper, args.keyword, args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
