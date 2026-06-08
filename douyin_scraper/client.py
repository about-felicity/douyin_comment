"""抖音数据抓取统一客户端。"""

from __future__ import annotations

import concurrent.futures
import copy
import json
import random
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

import requests
import urllib3

from .cookies import cookie_header, load_cookies
from .parser import extract_aweme_id, parse_comment, parse_search_item, parse_video_detail

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# 复用 TiktokDouyinCrawler 的 a_bogus 签名
_CRAWLER_DIR = Path(__file__).resolve().parent.parent / "TiktokDouyinCrawler"
if str(_CRAWLER_DIR) not in sys.path:
    sys.path.insert(0, str(_CRAWLER_DIR))

from utils.common_utils import CommonUtils  # noqa: E402

DEFAULT_VERIFY_FP = "verify_lwg2oa43_Ga6DRjOO_v2cd_4NL7_AHTp_qMKyKlDdoqra"
BASE_URL = "https://www.douyin.com"


def video_stub_from_url(url_or_id: str) -> dict:
    """从视频链接或 aweme_id 构造流水线可用的单视频条目。"""
    work_id = extract_aweme_id(url_or_id)
    return {
        "work_id": work_id,
        "work_url": f"{BASE_URL}/video/{work_id}",
        "work_type": "视频",
        "title": "",
        "desc": "",
        "likes_display": "",
        "topics": [],
        "digg_count": 0,
        "comment_count": 0,
        "collect_count": 0,
        "share_count": 0,
        "play_count": 0,
        "nickname": "",
        "user_id": "",
        "search_source": "direct_url",
    }


class DouyinScraper:
    """
    抖音数据抓取工具。

    - 视频详情 / 评论：基于 a_bogus 签名（无需登录 Cookie）
    - 关键词搜索：需要有效 Cookie（config/douyin_cookies.json）
    """

    def __init__(self, cookie_file: Path | str | None = None):
        self.common = CommonUtils()
        self.ua = self.common.user_agent
        self.cookie_file = Path(cookie_file) if cookie_file else None
        self.cookies = load_cookies(cookie_file)
        self._session_cache: tuple[str, str, str] | None = None
        self._init_base_headers()

    def _init_base_headers(self) -> None:
        self._base_headers = {
            "sec-ch-ua": '"Google Chrome";v="123", "Not:A-Brand";v="8", "Chromium";v="123"',
            "Accept": "application/json, text/plain, */*",
            "sec-ch-ua-mobile": "?0",
            "User-Agent": self.ua,
            "sec-ch-ua-platform": '"Windows"',
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }

    def reload_cookies(self, cookie_file: Path | str | None = None) -> None:
        """浏览器重新登录后，从磁盘刷新 Cookie 并清空会话缓存。"""
        path = Path(cookie_file) if cookie_file else self.cookie_file
        if path and path.exists():
            self.cookie_file = path
            self.cookies = load_cookies(path)
        self._session_cache = None
        self._init_base_headers()

    def _verify_fp(self) -> str:
        return self.cookies.get("s_v_web_id") or DEFAULT_VERIFY_FP

    def _fake_webid(self, length: int = 19) -> str:
        return "".join(random.choice("0123456789") for _ in range(length))

    def _session_ids(self, aweme_id: str = "0", *, refresh: bool = False) -> tuple[str, str, str]:
        """获取 ttwid/webid；优先 Cookie，整批抓取复用缓存，避免每个视频都请求 discover。"""
        if not refresh and self._session_cache:
            return self._session_cache

        ttwid = self.cookies.get("ttwid", "")
        webid = ""
        bootstrap = f"{BASE_URL}/discover?modal_id={aweme_id or '0'}"

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                self.common.get_ttwid_webid, bootstrap, 15, 5
            )
            try:
                fetched_ttwid, fetched_webid = future.result(timeout=45)
            except concurrent.futures.TimeoutError:
                fetched_ttwid, fetched_webid = None, None

        if fetched_ttwid:
            ttwid = fetched_ttwid
        if fetched_webid:
            webid = str(fetched_webid)
        if not ttwid:
            ttwid = self.cookies.get("ttwid", "")
        if not webid:
            webid = self._fake_webid()

        verify_fp = self._verify_fp()
        self._session_cache = (ttwid, webid, verify_fp)
        return self._session_cache

    def _use_login_cookie(self) -> bool:
        return bool(self.cookies)

    def _build_unsigned_url(self, path_and_query: str) -> str:
        return f"{BASE_URL}{path_and_query}"

    def _request_signed(
        self,
        unsigned_url: str,
        referer: str,
        ttwid: str,
        *,
        timeout: int = 15,
        use_cookie: bool = False,
        sign: str = "a_bogus",
        retries: int = 0,
    ) -> dict:
        if sign == "x_bogus":
            signed = unsigned_url + "&X-Bogus=" + self.common.get_xbogus(unsigned_url, self.ua)
        else:
            signed = unsigned_url + "&a_bogus=" + self.common.get_abogus(unsigned_url, self.ua)

        headers = copy.deepcopy(self._base_headers)
        headers["Referer"] = referer
        if use_cookie and self.cookies:
            headers["Cookie"] = cookie_header(self.cookies)
        else:
            headers["Cookie"] = f"ttwid={ttwid};"

        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = requests.get(signed, headers=headers, verify=False, timeout=timeout)
                resp.raise_for_status()
                if not resp.text:
                    raise RuntimeError(f"接口返回为空 (HTTP {resp.status_code})")
                return resp.json()
            except (RuntimeError, requests.RequestException) as exc:
                last_error = exc
                if attempt < retries:
                    if "接口返回为空" in str(exc):
                        self._session_cache = None
                        time.sleep(2.0 + attempt * 1.5)
                    else:
                        time.sleep(1.5 + attempt)
                    continue
                raise
        if last_error:
            raise last_error
        raise RuntimeError("接口返回为空")

    def _common_query(self, webid: str, verify_fp: str, ms_token: str) -> str:
        return (
            f"device_platform=webapp&aid=6383&channel=channel_pc_web"
            f"&update_version_code=170400&pc_client_type=1"
            f"&version_code=170400&version_name=17.4.0"
            f"&cookie_enabled=true&screen_width=1920&screen_height=1080"
            f"&browser_language=zh-CN&browser_platform=Win32"
            f"&browser_name=Chrome&browser_version=123.0.0.0"
            f"&browser_online=true&engine_name=Blink&engine_version=123.0.0.0"
            f"&os_name=Windows&os_version=10&cpu_core_num=16&device_memory=8"
            f"&platform=PC&downlink=10&effective_type=4g&round_trip_time=50"
            f"&webid={webid}&verifyFp={verify_fp}&fp={verify_fp}&msToken={ms_token}"
        )

    def get_video(self, url: str) -> dict | None:
        """获取单个视频完整信息。"""
        aweme_id = extract_aweme_id(url)
        referer = f"{BASE_URL}/video/{aweme_id}"
        ms_token = self.common.get_ms_token()
        ttwid, webid, verify_fp = self._session_ids(aweme_id)
        common = self._common_query(webid, verify_fp, ms_token)
        unsigned = self._build_unsigned_url(
            f"/aweme/v1/web/aweme/detail/?{common}&aweme_id={aweme_id}"
        )
        data = self._request_signed(
            unsigned, referer, ttwid, use_cookie=self._use_login_cookie(), retries=1
        )
        detail = data.get("aweme_detail")
        if not detail:
            msg = data.get("status_msg") or data
            raise RuntimeError(f"获取视频失败: {msg}")
        return parse_video_detail(detail)

    def get_comment_replies(
        self,
        aweme_id: str,
        comment_id: str,
        *,
        max_count: int = 20,
        page_size: int = 20,
        sleep_range: tuple[float, float] = (0.3, 0.8),
        ttwid: str | None = None,
        webid: str | None = None,
        verify_fp: str | None = None,
    ) -> list[dict]:
        """抓取某条评论下的回复（二级评论）。"""
        referer = f"{BASE_URL}/video/{aweme_id}"
        ms_token = self.common.get_ms_token()
        if not ttwid or not webid:
            ttwid, webid, verify_fp = self._session_ids(aweme_id)
        verify_fp = verify_fp or self._verify_fp()
        common = self._common_query(webid, verify_fp, ms_token)

        cursor = 0
        results: list[dict] = []
        unlimited = max_count <= 0
        while unlimited or len(results) < max_count:
            remaining = max(page_size, 1) if unlimited else max_count - len(results)
            count = min(page_size, remaining)
            unsigned = self._build_unsigned_url(
                f"/aweme/v1/web/comment/list/reply/?{common}"
                f"&item_id={aweme_id}&comment_id={comment_id}"
                f"&cursor={cursor}&count={count}&item_type=0"
            )
            data = self._request_signed(
                unsigned,
                referer,
                ttwid,
                timeout=15,
                use_cookie=self._use_login_cookie(),
                sign="x_bogus",
                retries=2,
            )
            replies = data.get("comments") or []
            if not replies:
                break

            for reply_i, item in enumerate(replies):
                results.append(
                    parse_comment(
                        item,
                        parent_cid=comment_id,
                        is_reply=True,
                        list_index=reply_i,
                    )
                )
                if not unlimited and len(results) >= max_count:
                    break

            if not data.get("has_more"):
                break
            cursor = data.get("cursor", cursor + len(replies))
            time.sleep(random.uniform(*sleep_range))

        return results

    def get_comments(
        self,
        url: str,
        *,
        max_count: int = 100,
        page_size: int = 20,
        with_replies: bool = False,
        max_replies_per_comment: int = 20,
        sleep_range: tuple[float, float] = (0.3, 0.8),
    ) -> list[dict]:
        """分页抓取评论，可选同时抓取回复。"""
        aweme_id = extract_aweme_id(url)
        referer = f"{BASE_URL}/video/{aweme_id}"
        cursor = 0
        results: list[dict] = []

        ms_token = self.common.get_ms_token()
        ttwid, webid, verify_fp = self._session_ids(aweme_id)
        common = self._common_query(webid, verify_fp, ms_token)
        use_cookie = self._use_login_cookie()

        top_level_count = 0
        unlimited = max_count <= 0

        def _fetch_page(cursor_val: int, count_val: int, *, with_cookie: bool) -> dict:
            unsigned = self._build_unsigned_url(
                f"/aweme/v1/web/comment/list/?{common}"
                f"&aweme_id={aweme_id}&cursor={cursor_val}&count={count_val}"
                f"&item_type=0&insert_ids=&whale_cut_token=&cut_version=1&rcFT="
            )
            return self._request_signed(
                unsigned,
                referer,
                ttwid,
                timeout=20,
                use_cookie=with_cookie,
                retries=2,
            )

        while unlimited or top_level_count < max_count:
            remaining = max(page_size, 1) if unlimited else max_count - top_level_count
            count = min(page_size, remaining)
            try:
                data = _fetch_page(cursor, count, with_cookie=use_cookie)
            except RuntimeError as exc:
                if top_level_count == 0 and cursor == 0 and use_cookie:
                    data = _fetch_page(cursor, count, with_cookie=False)
                else:
                    raise exc from None
            comments = data.get("comments") or []
            if not comments and top_level_count == 0 and cursor == 0:
                ttwid, webid, verify_fp = self._session_ids(aweme_id, refresh=True)
                common = self._common_query(webid, verify_fp, self.common.get_ms_token())
                for with_ck in (use_cookie, False):
                    try:
                        data = _fetch_page(cursor, count, with_cookie=with_ck)
                        comments = data.get("comments") or []
                        if comments:
                            break
                    except RuntimeError:
                        continue
            if not comments:
                break

            for item in comments:
                parsed = parse_comment(item, list_index=top_level_count)
                results.append(parsed)
                top_level_count += 1
                if with_replies and (
                    parsed.get("reply_count", 0) > 0 or max_replies_per_comment <= 0
                ):
                    reply_cap = max_replies_per_comment if max_replies_per_comment > 0 else 9999
                    replies = self.get_comment_replies(
                        aweme_id,
                        parsed["cid"],
                        max_count=reply_cap,
                        ttwid=ttwid,
                        webid=webid,
                        verify_fp=verify_fp,
                    )
                    results.extend(replies)
                    time.sleep(random.uniform(*sleep_range))
                if not unlimited and top_level_count >= max_count:
                    break

            if not data.get("has_more"):
                break
            cursor = data.get("cursor", cursor + len(comments))
            time.sleep(random.uniform(*sleep_range))

        return results

    def search(
        self,
        keyword: str,
        *,
        num: int = 20,
        sort_type: str = "0",
        publish_time: str = "0",
        sleep_range: tuple[float, float] = (0.5, 1.0),
    ) -> list[dict]:
        """
        关键词搜索视频（需要 Cookie）。

        sort_type: 0 综合, 1 最多点赞, 2 最新发布
        publish_time: 0 不限, 1 一天内, 7 一周内, 180 半年内
        """
        if not self.cookies:
            raise RuntimeError(
                "关键词搜索需要 Cookie，请传入 cookie_file 或先运行 autodouyin.py 登录保存 Cookie"
            )

        keyword = keyword.strip()
        referer = f"{BASE_URL}/search/{urllib.parse.quote(keyword)}?type=general"
        offset = "0"
        raw_items: list[dict] = []

        ms_token = self.common.get_ms_token()
        ttwid, webid, verify_fp = self._session_ids("0")
        common = self._common_query(webid, verify_fp, ms_token)
        filter_selected = json.dumps(
            {
                "sort_type": sort_type,
                "publish_time": publish_time,
                "filter_duration": "",
                "search_range": "",
                "content_type": "",
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        encoded_keyword = urllib.parse.quote(keyword)

        while len(raw_items) < num:
            need_filter = "1" if offset == "0" else "0"
            unsigned = self._build_unsigned_url(
                f"/aweme/v1/web/general/search/single/?{common}"
                f"&search_channel=aweme_general&enable_history=1"
                f"&filter_selected={urllib.parse.quote(filter_selected)}"
                f"&keyword={encoded_keyword}&search_source=tab_search"
                f"&query_correct_type=1&is_filter_search=1&from_group_id="
                f"&offset={offset}&count=25&need_filter_settings={need_filter}"
                f"&list_type=single"
            )
            data = self._request_signed(
                unsigned, referer, ttwid, use_cookie=True, timeout=20
            )
            works = data.get("data") or []
            raw_items.extend(works)
            if data.get("has_more") != 1 or len(raw_items) >= num:
                break
            offset = str(int(offset) + len(works))
            time.sleep(random.uniform(*sleep_range))

        results: list[dict] = []
        for work in raw_items[:num]:
            parsed = parse_search_item(work)
            if parsed:
                results.append(parsed)
        return results

    def fetch_full(
        self,
        url: str,
        *,
        max_comments: int = 100,
        include_comments: bool = True,
        with_replies: bool = False,
        max_replies_per_comment: int = 20,
    ) -> dict:
        """一次抓取视频信息 + 评论。"""
        video = self.get_video(url)
        comments = (
            self.get_comments(
                url,
                max_count=max_comments,
                with_replies=with_replies,
                max_replies_per_comment=max_replies_per_comment,
            )
            if include_comments
            else []
        )
        return {
            "video": video,
            "comments": comments,
            "fetched_comment_count": len(comments),
        }

    async def _fetch_comments_for_videos_async(
        self,
        videos: list[dict],
        *,
        max_comments_per_video: int = 0,
        with_replies: bool = True,
        max_replies_per_comment: int = 0,
        on_progress: Any | None = None,
        video_sleep_range: tuple[float, float] = (2.5, 4.5),
        browser_session: Any | None = None,
        full_comments: bool = True,
    ) -> tuple[list[dict], list[dict]]:
        if full_comments and browser_session is not None:
            from .browser_comments import scrape_videos_comments_full

            print("评论抓取模式: 浏览器滚动抓全（含展开子回复）")
            return await scrape_videos_comments_full(
                browser_session.page,
                videos,
                on_progress=on_progress,
                video_sleep_range=video_sleep_range,
            )
        return self._fetch_comments_for_videos(
            videos,
            max_comments_per_video=max_comments_per_video,
            with_replies=with_replies,
            max_replies_per_comment=max_replies_per_comment,
            on_progress=on_progress,
            video_sleep_range=video_sleep_range,
        )

    def _fetch_comments_for_videos(
        self,
        videos: list[dict],
        *,
        max_comments_per_video: int = 0,
        with_replies: bool = True,
        max_replies_per_comment: int = 0,
        on_progress: Any | None = None,
        video_sleep_range: tuple[float, float] = (2.5, 4.5),
    ) -> tuple[list[dict], list[dict]]:
        items: list[dict] = []
        all_comments: list[dict] = []

        cap = "不限" if max_comments_per_video <= 0 else str(max_comments_per_video)
        print(f"评论抓取模式: API 分页（每视频一级评论上限 {cap}）")
        if videos:
            first_id = str(videos[0].get("work_id", "0"))
            self._session_ids(first_id)
            if self.cookies.get("ttwid"):
                print("  使用登录 Cookie + 复用 ttwid/webid")

        for index, video in enumerate(videos, 1):
            if on_progress:
                on_progress(index, len(videos), video)

            work_id = str(video.get("work_id", ""))
            url = video.get("work_url") or f"{BASE_URL}/video/{work_id}"
            item: dict[str, Any] = {
                "video": video,
                "comments": [],
                "fetched_comment_count": 0,
            }

            try:
                comments = self.get_comments(
                    url,
                    max_count=max_comments_per_video,
                    with_replies=with_replies,
                    max_replies_per_comment=max_replies_per_comment,
                )
                item["comments"] = comments
                item["fetched_comment_count"] = len(comments)
                print(f"  ✓ 抓到 {len(comments)} 条评论")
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
                print(f"  ✗ 抓取失败: {exc}")

            items.append(item)
            if index < len(videos):
                time.sleep(random.uniform(*video_sleep_range))

        return items, all_comments

    def _pack_search_comments_result(
        self,
        keyword: str,
        videos: list[dict],
        items: list[dict],
        all_comments: list[dict],
        *,
        search_mode: str,
        num_videos: int,
        max_comments_per_video: int,
        sort_type: str,
        publish_time: str,
        use_browser: bool,
        with_replies: bool,
        max_replies_per_comment: int,
        comment_mode: str = "api",
    ) -> dict:
        return {
            "keyword": keyword,
            "search_mode": search_mode,
            "search_params": {
                "num_videos": num_videos,
                "max_comments_per_video": max_comments_per_video,
                "sort_type": sort_type,
                "publish_time": publish_time,
                "use_browser": use_browser,
                "with_replies": with_replies,
                "max_replies_per_comment": max_replies_per_comment,
                "comment_mode": comment_mode,
            },
            "videos": videos,
            "items": items,
            "all_comments": all_comments,
            "summary": {
                "video_count": len(videos),
                "success_count": sum(1 for x in items if x.get("fetched_comment_count", 0) > 0),
                "failed_count": sum(1 for x in items if x.get("error")),
                "total_comments": len(all_comments),
            },
        }

    async def _resolve_search_videos_async(
        self,
        keyword: str,
        *,
        num_videos: int,
        sort_type: str,
        publish_time: str,
        use_browser: bool,
        headless: bool,
        browser_session: Any | None,
        keep_browser_open: bool,
    ) -> tuple[list[dict], str]:
        search_mode = "api"
        videos: list[dict] = []

        if use_browser:
            from .browser_search import browser_search

            print("使用浏览器搜索（Playwright）…")
            videos = await browser_search(
                keyword,
                num=num_videos,
                headless=headless,
                session=browser_session,
                keep_open=keep_browser_open,
            )
            search_mode = "browser"
        else:
            try:
                videos = self.search(
                    keyword,
                    num=num_videos,
                    sort_type=sort_type,
                    publish_time=publish_time,
                )
            except RuntimeError as exc:
                print(f"API 搜索失败: {exc}")

            if not videos:
                from .browser_search import browser_search

                print("API 搜索无结果，自动切换为浏览器搜索…")
                videos = await browser_search(
                    keyword,
                    num=num_videos,
                    headless=headless,
                    session=browser_session,
                    keep_open=keep_browser_open,
                )
                search_mode = "browser"

        return videos, search_mode

    def _resolve_search_videos_sync(
        self,
        keyword: str,
        *,
        num_videos: int,
        sort_type: str,
        publish_time: str,
        use_browser: bool,
        headless: bool,
        browser_session: Any | None,
        keep_browser_open: bool,
    ) -> tuple[list[dict], str]:
        search_mode = "api"
        videos: list[dict] = []

        if use_browser:
            from .browser_search import browser_search_sync

            print("使用浏览器搜索（Playwright）…")
            videos = browser_search_sync(
                keyword,
                num=num_videos,
                headless=headless,
                session=browser_session,
                keep_open=keep_browser_open,
            )
            search_mode = "browser"
        else:
            try:
                videos = self.search(
                    keyword,
                    num=num_videos,
                    sort_type=sort_type,
                    publish_time=publish_time,
                )
            except RuntimeError as exc:
                print(f"API 搜索失败: {exc}")

            if not videos:
                from .browser_search import browser_search_sync

                print("API 搜索无结果，自动切换为浏览器搜索…")
                videos = browser_search_sync(
                    keyword,
                    num=num_videos,
                    headless=headless,
                    session=browser_session,
                    keep_open=keep_browser_open,
                )
                search_mode = "browser"

        return videos, search_mode

    async def search_comments_async(
        self,
        keyword: str,
        *,
        num_videos: int = 10,
        max_comments_per_video: int = 0,
        sort_type: str = "0",
        publish_time: str = "0",
        use_browser: bool = True,
        headless: bool = False,
        with_replies: bool = True,
        max_replies_per_comment: int = 0,
        on_progress: Any | None = None,
        video_sleep_range: tuple[float, float] = (2.5, 4.5),
        browser_session: Any | None = None,
        keep_browser_open: bool = False,
        full_comments: bool = True,
    ) -> dict:
        """异步版 search_comments，供 pipeline 等在已有事件循环中调用。"""
        videos, search_mode = await self._resolve_search_videos_async(
            keyword,
            num_videos=num_videos,
            sort_type=sort_type,
            publish_time=publish_time,
            use_browser=use_browser,
            headless=headless,
            browser_session=browser_session,
            keep_browser_open=keep_browser_open,
        )
        items, all_comments = await self._fetch_comments_for_videos_async(
            videos,
            max_comments_per_video=max_comments_per_video,
            with_replies=with_replies,
            max_replies_per_comment=max_replies_per_comment,
            on_progress=on_progress,
            video_sleep_range=video_sleep_range,
            browser_session=browser_session,
            full_comments=full_comments,
        )
        comment_mode = "browser_full" if full_comments and browser_session else "api"
        return self._pack_search_comments_result(
            keyword,
            videos,
            items,
            all_comments,
            search_mode=search_mode,
            num_videos=num_videos,
            max_comments_per_video=max_comments_per_video,
            sort_type=sort_type,
            publish_time=publish_time,
            use_browser=use_browser,
            with_replies=with_replies,
            max_replies_per_comment=max_replies_per_comment,
            comment_mode=comment_mode,
        )

    def search_comments(
        self,
        keyword: str,
        *,
        num_videos: int = 10,
        max_comments_per_video: int = 50,
        sort_type: str = "0",
        publish_time: str = "0",
        use_browser: bool = True,
        headless: bool = False,
        with_replies: bool = False,
        max_replies_per_comment: int = 20,
        on_progress: Any | None = None,
        video_sleep_range: tuple[float, float] = (2.5, 4.5),
        browser_session: Any | None = None,
        keep_browser_open: bool = False,
    ) -> dict:
        """
        搜索关键词，并抓取搜索结果中每个视频的评论。

        :param use_browser: True 时强制用浏览器搜索；False 时 API 无结果则自动降级
        :param on_progress: 可选回调 (index, total, video_info) -> None
        """
        import asyncio

        try:
            asyncio.get_running_loop()
            raise RuntimeError(
                "search_comments 不能在 pipeline 异步流程中调用，请改用 await search_comments_async(...)"
            )
        except RuntimeError as exc:
            if "search_comments_async" in str(exc):
                raise

        videos, search_mode = self._resolve_search_videos_sync(
            keyword,
            num_videos=num_videos,
            sort_type=sort_type,
            publish_time=publish_time,
            use_browser=use_browser,
            headless=headless,
            browser_session=browser_session,
            keep_browser_open=keep_browser_open,
        )
        items, all_comments = self._fetch_comments_for_videos(
            videos,
            max_comments_per_video=max_comments_per_video,
            with_replies=with_replies,
            max_replies_per_comment=max_replies_per_comment,
            on_progress=on_progress,
            video_sleep_range=video_sleep_range,
        )
        return self._pack_search_comments_result(
            keyword,
            videos,
            items,
            all_comments,
            search_mode=search_mode,
            num_videos=num_videos,
            max_comments_per_video=max_comments_per_video,
            sort_type=sort_type,
            publish_time=publish_time,
            use_browser=use_browser,
            with_replies=with_replies,
            max_replies_per_comment=max_replies_per_comment,
        )
