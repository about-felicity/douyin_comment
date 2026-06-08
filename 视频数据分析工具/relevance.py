"""搜索关键词与视频标题的相关性过滤（独立副本，可单独运行）。"""

from __future__ import annotations

import re
from typing import TypedDict

OTHER_PRODUCT_LINES = re.compile(
    r"眉毛|眉形|眉尾|养眉|纹绣|野生眉|睫毛|美睫|电眼|"
    r"护发精油|护发心得|育发|防脱|生发|头皮护理液|养发|"
    r"洗发水|洗发露|洗头|蓬松洗发|沐浴油|沐浴精华|"
    r"染发膏|盖白|遮白|发色|黑发直染",
    re.I,
)


class _Rule(TypedDict):
    brand: re.Pattern[str] | None
    topic: re.Pattern[str]


def _rule(brand: str | None, topic: str) -> _Rule:
    return {
        "brand": re.compile(brand, re.I) if brand else None,
        "topic": re.compile(topic, re.I),
    }


KEYWORD_RULES: dict[str, _Rule] = {
    "梵玢祛痘精华液": _rule(r"梵玢|FBCY", r"祛痘|痘痘|痘肌|闭口|粉刺|痘印|水杨酸"),
    "梵玢染发剂": _rule(r"梵玢|FBCY", r"染发|盖白|遮白|发色|染发剂|染发膏"),
    "科熙本蓬松洗发水": _rule(r"科熙本", r"洗发|蓬松|控油|油头|高颅顶|细软塌|洗护"),
}

CATEGORY_RULES: dict[str, re.Pattern[str]] = {
    "祛痘精华液": re.compile(r"祛痘|痘痘|痘肌|闭口|粉刺|痘印", re.I),
    "蓬松洗发水": re.compile(r"洗发|蓬松|控油|油头|洗头", re.I),
    "染发剂": re.compile(r"染发|染发剂|染发膏|盖白|发色", re.I),
}


def _infer_rule(keyword: str) -> _Rule | None:
    brand = topic = None
    if re.search(r"梵玢|FBCY", keyword, re.I):
        brand = re.compile(r"梵玢|FBCY", re.I)
    elif "科熙本" in keyword:
        brand = re.compile(r"科熙本", re.I)
    if re.search(r"祛痘|痘痘|痘肌", keyword):
        topic = re.compile(r"祛痘|痘痘|痘肌|闭口|粉刺|痘印|水杨酸", re.I)
    elif re.search(r"洗发|蓬松", keyword):
        topic = re.compile(r"洗发|蓬松|控油|油头|高颅顶|细软塌|洗护", re.I)
    elif "染发" in keyword:
        topic = re.compile(r"染发|盖白|遮白|发色|染发剂|染发膏", re.I)
    if brand and topic:
        return {"brand": brand, "topic": topic}
    return None


def _get_rule(keyword: str) -> _Rule | re.Pattern[str] | None:
    if keyword in KEYWORD_RULES:
        return KEYWORD_RULES[keyword]
    if keyword in CATEGORY_RULES:
        return CATEGORY_RULES[keyword]
    return _infer_rule(keyword)


def check_relevance(keyword: str, title: str) -> tuple[bool, str]:
    title = (title or "").strip()
    if not title:
        return False, "标题为空"
    rule = _get_rule(keyword)
    if isinstance(rule, dict):
        if rule["brand"] and not rule["brand"].search(title):
            return False, "标题未含品牌名"
        if OTHER_PRODUCT_LINES.search(title) and not rule["topic"].search(title):
            return False, "属于其他产品线"
        if not rule["topic"].search(title):
            return False, "标题未含品类关键词"
        return True, ""
    if isinstance(rule, re.Pattern):
        if not rule.search(title):
            return False, "标题未含品类关键词"
        return True, ""
    return True, ""


def split_items(keyword: str, items: list[dict]) -> tuple[list[dict], list[dict]]:
    kept, removed = [], []
    for item in items:
        ok, reason = check_relevance(keyword, item.get("title", ""))
        if ok:
            kept.append(item)
        else:
            removed.append({**item, "filter_reason": reason})
    return kept, removed


def filter_note(keyword: str, total: int, kept: int, removed: int) -> str:
    if removed == 0:
        return f"「{keyword}」保留全部 {total} 条"
    return f"「{keyword}」抓取 {total} 条，保留 {kept} 条，剔除 {removed} 条"
