"""搜索关键词与视频标题的相关性过滤。"""

from __future__ import annotations

import re
from typing import TypedDict

# 其他产品线特征词：命中且不符合当前品类则剔除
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


# 显式规则：品牌词搜索必须「含品牌 + 含品类 + 非其他产品线」
KEYWORD_RULES: dict[str, _Rule] = {
    "梵玢祛痘精华液": _rule(r"梵玢|FBCY", r"祛痘|痘痘|痘肌|闭口|粉刺|痘印|水杨酸"),
    "梵玢染发剂": _rule(r"梵玢|FBCY", r"染发|盖白|遮白|发色|染发剂|染发膏"),
    "科熙本蓬松洗发水": _rule(r"科熙本", r"洗发|蓬松|控油|油头|高颅顶|细软塌|洗护"),
}

# 品类词：不要求品牌，但标题须含品类词
CATEGORY_RULES: dict[str, re.Pattern[str]] = {
    "祛痘精华液": re.compile(r"祛痘|痘痘|痘肌|闭口|粉刺|痘印", re.I),
    "蓬松洗发水": re.compile(r"洗发|蓬松|控油|油头|洗头", re.I),
    "染发剂": re.compile(r"染发|染发剂|染发膏|盖白|发色", re.I),
}


def _infer_rule(keyword: str) -> _Rule | None:
    brand_pat: re.Pattern[str] | None = None
    topic_pat: re.Pattern[str] | None = None

    if re.search(r"梵玢|FBCY", keyword, re.I):
        brand_pat = re.compile(r"梵玢|FBCY", re.I)
    elif "科熙本" in keyword:
        brand_pat = re.compile(r"科熙本", re.I)

    if re.search(r"祛痘|痘痘|痘肌", keyword):
        topic_pat = re.compile(r"祛痘|痘痘|痘肌|闭口|粉刺|痘印|水杨酸", re.I)
    elif re.search(r"洗发|蓬松", keyword):
        topic_pat = re.compile(r"洗发|蓬松|控油|油头|高颅顶|细软塌|洗护", re.I)
    elif "染发" in keyword:
        topic_pat = re.compile(r"染发|盖白|遮白|发色|染发剂|染发膏", re.I)

    if brand_pat and topic_pat:
        return {"brand": brand_pat, "topic": topic_pat}
    return None


def _get_rule(keyword: str) -> _Rule | None:
    if keyword in KEYWORD_RULES:
        return KEYWORD_RULES[keyword]
    return _infer_rule(keyword)


def check_relevance(keyword: str, title: str) -> tuple[bool, str]:
    """判断视频标题是否与搜索关键词相关。返回 (是否保留, 剔除原因)。"""
    title = (title or "").strip()
    if not title:
        return False, "标题为空"

    rule = _get_rule(keyword)
    if rule:
        if rule["brand"] and not rule["brand"].search(title):
            return False, "标题未含品牌名"
        if OTHER_PRODUCT_LINES.search(title) and not rule["topic"].search(title):
            return False, "属于其他产品线"
        if not rule["topic"].search(title):
            return False, "标题未含品类关键词"
        return True, ""

    cat_pat = CATEGORY_RULES.get(keyword)
    if cat_pat:
        if not cat_pat.search(title):
            return False, "标题未含品类关键词"
        if OTHER_PRODUCT_LINES.search(title) and not cat_pat.search(title):
            return False, "属于其他产品线"
        return True, ""

    return True, ""


def is_brand_keyword(keyword: str) -> bool:
    return keyword in KEYWORD_RULES or _infer_rule(keyword) is not None


def split_by_relevance(keyword: str, items: list[dict]) -> tuple[list[dict], list[dict]]:
    """返回 (相关视频, 剔除的无关视频)。"""
    relevant: list[dict] = []
    irrelevant: list[dict] = []
    for item in items:
        title = item.get("title", "")
        ok, reason = check_relevance(keyword, title)
        if ok:
            relevant.append(item)
        else:
            irrelevant.append({**item, "filter_reason": reason})
    return relevant, irrelevant


def filter_note(keyword: str, total: int, kept: int, removed: int) -> str:
    if removed == 0:
        return f"「{keyword}」：保留全部 {total} 条"
    rule = _get_rule(keyword) or CATEGORY_RULES.get(keyword)
    if rule:
        return (
            f"「{keyword}」：抓取 {total} 条，保留相关 {kept} 条，"
            f"剔除无关 {removed} 条（须含品牌+品类，排除眉毛/睫毛/护发等其他产品线）"
        )
    return f"「{keyword}」：抓取 {total} 条，保留 {kept} 条，剔除 {removed} 条"
