"""
AssetMatcher — 关键词/角色/来源匹配素材

输入：segment dict（含 assets 列表）、keyword、可选的全局素材
输出：匹配到的 asset dict 或 None

优先级：
  1. 当前段 selected=True 的素材
  2. tags 包含 keyword
  3. 文件名包含 keyword
  4. role == 目标角色
  5. 项目全局素材库（预留）
  6. 返回 None（上层用 generated_card 兜底）

调用方式：
    matcher = AssetMatcher()
    asset = matcher.match_for_keyword(seg, "大油头")
    assets = matcher.match_for_segment(seg, role="main_visual")
"""


class AssetMatcher:

    def match_for_keyword(self, seg: dict, keyword: str) -> dict | None:
        assets: list[dict] = seg.get("assets", [])
        if not assets or not keyword:
            return None

        k = keyword.strip()
        if not k:
            return None

        # 1. selected=True
        for a in assets:
            if a.get("selected"):
                return a

        # 2. tags 包含 keyword
        for a in assets:
            tags: list[str] = a.get("tags", [])
            for tag in tags:
                if k in tag:
                    return a

        # 3. 文件名包含 keyword
        for a in assets:
            fname = a.get("file", "")
            if k in fname:
                return a

        # 无匹配 → None（由上层 generated_card 兜底）
        return None

    def match_for_segment(self, seg: dict, role: str = "main_visual") -> list[dict]:
        assets: list[dict] = seg.get("assets", [])
        if not assets:
            return []

        # 1. selected 优先
        selected = [a for a in assets if a.get("selected")]
        if selected:
            return selected

        # 2. 按 role 筛选
        matched = [a for a in assets if a.get("role") == role]
        if matched:
            return matched

        # 3. 所有素材
        return assets

    def match_all_keywords(self, seg: dict, keywords: list[str]) -> dict[str, dict | None]:
        result: dict[str, dict | None] = {}
        for kw in keywords:
            result[kw] = self.match_for_keyword(seg, kw)
        return result


# ---------------------------------------------------------------------------
# 独立测试
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    seg = {
        "index": 1,
        "segment_id": "seg_001",
        "assets": [
            {
                "asset_id": "a1",
                "file": "seg_001_000345_004025_大油头_image_001.png",
                "tags": ["大油头"],
                "role": "main_visual",
                "selected": False,
            },
            {
                "asset_id": "a2",
                "file": "seg_001_000345_004025_稻草头_image_002.png",
                "tags": ["稻草头"],
                "role": "main_visual",
                "selected": False,
            },
            {
                "asset_id": "a3",
                "file": "seg_001_000345_004025_头发塌_image_003.png",
                "tags": ["头发塌"],
                "role": "main_visual",
                "selected": False,
            },
            {
                "asset_id": "a4",
                "file": "seg_001_000345_004025_满头飘雪_image_004.png",
                "tags": ["满头飘雪"],
                "role": "main_visual",
                "selected": False,
            },
        ],
    }

    matcher = AssetMatcher()

    # 1. 关键词精确匹配
    a = matcher.match_for_keyword(seg, "大油头")
    assert a is not None and a["asset_id"] == "a1"
    print("1. 大油头 → a1 OK")

    a = matcher.match_for_keyword(seg, "满头飘雪")
    assert a is not None and a["asset_id"] == "a4"
    print("2. 满头飘雪 → a4 OK")

    # 2. 文件名匹配（keyword 出现在文件名中）
    a = matcher.match_for_keyword(seg, "稻草")
    assert a is not None and a["asset_id"] == "a2"
    print("3. 稻草（文件名匹配）→ a2 OK")

    # 3. 无匹配 → None
    a = matcher.match_for_keyword(seg, "控油")
    assert a is None
    print("4. 控油（无匹配）→ None OK")

    # 4. selected 优先
    seg["assets"][2]["selected"] = True  # a3 标记选中
    a = matcher.match_for_keyword(seg, "大油头")
    assert a is not None and a["asset_id"] == "a3"
    print("5. selected 优先 → a3 OK")
    seg["assets"][2]["selected"] = False  # 恢复

    # 5. match_for_segment
    result = matcher.match_for_segment(seg)
    assert len(result) == 4
    print(f"6. match_for_segment → {len(result)} 个 OK")

    result = matcher.match_for_segment(seg, role="background")
    assert len(result) == 4  # 没有 background role，fallback 到全部
    print("7. match_for_segment(role=background) → fallback 全部 OK")

    # 6. match_all_keywords
    mapping = matcher.match_all_keywords(seg, ["大油头", "稻草头", "头发塌", "满头飘雪", "控油"])
    assert mapping["大油头"]["asset_id"] == "a1"
    assert mapping["控油"] is None
    print(f"8. match_all_keywords → {sum(1 for v in mapping.values() if v)}/5 命中 OK")

    # 7. 空素材
    empty_seg = {"assets": []}
    assert matcher.match_for_keyword(empty_seg, "大油头") is None
    assert matcher.match_for_segment(empty_seg) == []
    print("9. 空素材 → None/[] OK")

    print("\nALL TESTS PASSED")
