"""原始 API 数据解析为结构化字段。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlparse


def extract_aweme_id(url: str) -> str:
    """从抖音链接提取作品 ID。"""
    url = (url or "").strip()
    if not url:
        raise ValueError("链接不能为空")

    parsed = urlparse(url)
    path = parsed.path
    query = parse_qs(parsed.query)
    modal_ids = query.get("modal_id") or []
    modal_id = modal_ids[0] if modal_ids and modal_ids[0].isdigit() else ""

    # 视频页内搜索链接：modal_id 才是弹层里那条视频
    if modal_id and "/search/" in path and "/video/" in path:
        return modal_id

    if "/video/" in path:
        vid = path.split("/video/")[-1].split("/")[0].split("?")[0]
        if vid.isdigit():
            return vid

    if modal_id:
        return modal_id

    match = re.search(r"/(\d{10,})", path)
    if match:
        return match.group(1)

    tail = path.rstrip("/").split("/")[-1]
    if tail.isdigit():
        return tail

    raise ValueError(f"无法从链接解析作品 ID: {url}")


def _ts_to_str(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return str(ts or "")


def parse_video_detail(detail: dict) -> dict:
    """解析 aweme_detail 为统一视频信息。"""
    author = detail.get("author") or {}
    stats = detail.get("statistics") or {}
    video = detail.get("video") or {}

    play_addr = video.get("play_addr") or {}
    cover = video.get("cover") or {}
    avatar = author.get("avatar_thumb") or {}

    topics = [
        item["hashtag_name"]
        for item in (detail.get("text_extra") or [])
        if isinstance(item, dict) and item.get("hashtag_name")
    ]

    aweme_type = detail.get("aweme_type")
    work_type = "图集" if aweme_type == 68 else "视频" if aweme_type == 0 else "未知"

    gender = author.get("gender")
    if gender == 1:
        gender_text = "男"
    elif gender == 0:
        gender_text = "女"
    else:
        gender_text = "未知"

    return {
        "work_id": detail.get("aweme_id", ""),
        "work_url": f"https://www.douyin.com/video/{detail.get('aweme_id', '')}",
        "work_type": work_type,
        "title": detail.get("desc", ""),
        "desc": detail.get("desc", ""),
        "topics": topics,
        "create_time": detail.get("create_time", 0),
        "create_time_str": _ts_to_str(detail.get("create_time")),
        "digg_count": stats.get("digg_count", 0),
        "comment_count": stats.get("comment_count", 0),
        "collect_count": stats.get("collect_count", 0),
        "share_count": stats.get("share_count", 0),
        "play_count": stats.get("play_count", 0),
        "admire_count": stats.get("admire_count", 0),
        "video_url": (play_addr.get("url_list") or [""])[0],
        "cover_url": (cover.get("url_list") or [""])[0],
        "nickname": author.get("nickname", ""),
        "user_id": author.get("unique_id", ""),
        "uid": author.get("uid", ""),
        "sec_uid": author.get("sec_uid", ""),
        "user_url": (
            f"https://www.douyin.com/user/{author.get('sec_uid', '')}"
            if author.get("sec_uid")
            else ""
        ),
        "author_avatar": (avatar.get("url_list") or [""])[0],
        "user_desc": author.get("signature", ""),
        "following_count": author.get("following_count", 0),
        "follower_count": author.get("follower_count", 0),
        "total_favorited": author.get("total_favorited", 0),
        "aweme_count": author.get("aweme_count", 0),
        "gender": gender_text,
        "ip_location": (detail.get("user") or {}).get("ip_location", ""),
    }


def parse_comment(
    item: dict,
    *,
    parent_cid: str = "",
    is_reply: bool = False,
    list_index: int = -1,
) -> dict:
    """解析单条评论（含一级评论与回复）。"""
    user = item.get("user") or {}
    avatar = user.get("avatar_thumb") or {}
    row = {
        "cid": item.get("cid", ""),
        "parent_cid": parent_cid or item.get("reply_id", "") or "",
        "is_reply": is_reply,
        "text": item.get("text", ""),
        "digg_count": item.get("digg_count", 0),
        "reply_count": item.get("reply_comment_total", 0),
        "create_time": item.get("create_time", 0),
        "create_time_str": _ts_to_str(item.get("create_time")),
        "nickname": user.get("nickname", ""),
        "uid": user.get("uid", ""),
        "sec_uid": user.get("sec_uid", ""),
        "user_id": user.get("unique_id", ""),
        "avatar": (avatar.get("url_list") or [""])[0],
        "ip_label": item.get("ip_label", ""),
        "reply_to_username": item.get("reply_to_username", ""),
        "is_hot": bool(item.get("is_hot")),
    }
    if list_index >= 0:
        row["list_index"] = list_index
    return row


def parse_search_item(work: dict) -> dict | None:
    """解析搜索结果中的单条作品。"""
    if "aweme_info" in work:
        data = work["aweme_info"]
    elif "aweme_detail" in work:
        data = work["aweme_detail"]
    else:
        return None
    return parse_video_detail(data)
