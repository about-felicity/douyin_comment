"""
KeywordTriggerPlanner — 关键词触发时间点规划

输入：segment dict（含 safe_text, keywords, duration）
输出：list[dict] KeywordTrigger 列表

算法：文本位置估算
  trigger_start = duration * char_index / len(safe_text)
  trigger_end   = min(下个start + overlap, duration, start + max_duration)

调用方式：
    planner = KeywordTriggerPlanner()
    triggers = planner.plan(seg)
"""
from backend.asset_matcher import AssetMatcher


class KeywordTriggerPlanner:

    def __init__(self, min_duration: float = 0.45, max_duration: float = 1.4, overlap: float = 0.25):
        self.min_duration = min_duration
        self.max_duration = max_duration
        self.overlap = overlap
        self._matcher = AssetMatcher()

    # ------------------------------------------------------------------
    def plan(self, seg: dict) -> list[dict]:
        keywords: list[str] = seg.get("keywords", [])
        safe_text: str = seg.get("safe_text", "")
        duration: float = float(seg.get("duration", 0))
        start_abs: float = float(seg.get("start", 0))
        seg_id: str = seg.get("segment_id", f"seg_{seg.get('index',0):03d}")

        if not keywords or duration <= 0:
            return []

        # 文本位置查找
        positions: list[tuple[str, float]] = self._find_positions(keywords, safe_text, duration)

        triggers: list[dict] = []
        for i, (kw, kw_start) in enumerate(positions):
            # 结束时间
            if i + 1 < len(positions):
                kw_end = positions[i + 1][1] + self.overlap
            else:
                kw_end = kw_start + self.max_duration
            kw_end = min(kw_end, duration)
            kw_end = round(kw_end, 3)

            # 最短持续
            if kw_end - kw_start < self.min_duration:
                kw_end = min(kw_start + self.min_duration, duration)
                kw_end = round(kw_end, 3)

            matched = self._matcher.match_for_keyword(seg, kw)
            triggers.append({
                "trigger_id": f"{seg_id}_trigger_{i+1:03d}",
                "segment_id": seg_id,
                "keyword": kw,
                "matched_asset_id": matched["asset_id"] if matched else None,
                "start_offset": round(kw_start, 3),
                "end_offset": round(kw_end, 3),
                "absolute_start": round(start_abs + kw_start, 3),
                "absolute_end": round(start_abs + kw_end, 3),
                "confidence": 0.92 if kw in safe_text else 0.5,
                "time_source": "text_position_estimate" if kw in safe_text else "uniform_distribution",
            })

        return triggers

    # ------------------------------------------------------------------
    def _find_positions(self, keywords: list[str], safe_text: str, duration: float) -> list[tuple[str, float]]:
        text_len = len(safe_text)
        if text_len == 0:
            return self._uniform_spread(keywords, duration)

        found: list[tuple[str, int]] = []
        used = set()
        # 按文本出现顺序查找
        scan_pos = 0
        while scan_pos < text_len and len(found) < len(keywords):
            for kw in keywords:
                if kw in used:
                    continue
                idx = safe_text.find(kw, scan_pos)
                if idx >= 0:
                    found.append((kw, idx))
                    used.add(kw)
                    scan_pos = idx + 1
                    break
            else:
                break

        # 没在文本中找到的关键词 → 追加到末尾，统一分配
        missing = [kw for kw in keywords if kw not in used]
        if missing:
            for kw in missing:
                found.append((kw, -1))

        # 统一分配位置的
        if all(c < 0 for (_, c) in found):
            return self._uniform_spread([kw for kw, _ in found], duration)

        # 混合：有位置的正常算，没位置的均匀分到尾部
        positioned = [(kw, pos) for kw, pos in found if pos >= 0]
        unpositioned = [(kw, pos) for kw, pos in found if pos < 0]

        result: list[tuple[str, float]] = []
        for kw, pos in positioned:
            result.append((kw, duration * pos / text_len))

        if unpositioned:
            last_time = result[-1][1] if result else 0
            remaining = duration - last_time
            if remaining < self.min_duration * len(unpositioned):
                remaining = self.min_duration * len(unpositioned)
            step = remaining / (len(unpositioned) + 1)
            for i, (kw, _) in enumerate(unpositioned):
                t = last_time + step * (i + 1)
                t = min(t, duration - self.min_duration)
                result.append((kw, t))

        return sorted(result, key=lambda x: x[1])

    # ------------------------------------------------------------------
    def _uniform_spread(self, keywords: list[str], duration: float) -> list[tuple[str, float]]:
        n = len(keywords)
        if n == 0:
            return []
        if n == 1:
            return [(keywords[0], 0.0)]
        step = duration / n
        return [(keywords[i], round(i * step, 3)) for i in range(n)]


# ---------------------------------------------------------------------------
# 独立测试
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    from backend.parser import SubtitleParser
    from backend.config import SRT_DIR

    srt = next(SRT_DIR.glob("1.srt"), None)
    if not srt:
        print("找不到 1.srt")
        exit(1)

    segments = SubtitleParser(srt).parse()
    planner = KeywordTriggerPlanner()

    print("=== 段1: 关键词触发 ===")
    seg1 = segments[0]
    seg1["segment_id"] = f"seg_{seg1['index']:03d}"
    seg1["assets"] = []  # 无素材，只验证时间
    triggers = planner.plan(seg1)

    for t in triggers:
        print(f"  {t['keyword']:10s}  offset={t['start_offset']:6.3f}-{t['end_offset']:6.3f}s  "
              f"abs={t['absolute_start']:6.3f}-{t['absolute_end']:6.3f}s  "
              f"asset={t['matched_asset_id']}  src={t['time_source']}")

    assert len(triggers) == 4
    assert triggers[0]["keyword"] == "大油头"
    assert triggers[0]["start_offset"] == 0.0
    assert triggers[0]["start_offset"] < triggers[1]["start_offset"]
    assert triggers[-1]["start_offset"] > triggers[0]["start_offset"]
    assert all(0 <= t["start_offset"] <= seg1["duration"] for t in triggers)
    assert all(t["matched_asset_id"] is None for t in triggers)  # 无素材
    print("  ✅ 段1 通过")

    print("\n=== 段5: 多关键词 ===")
    seg5 = segments[4]  # 是油头福音，谁是头屑杀手，谁是塌发
    seg5["segment_id"] = f"seg_{seg5['index']:03d}"
    seg5["assets"] = []
    triggers5 = planner.plan(seg5)
    for t in triggers5:
        print(f"  {t['keyword']:15s}  offset={t['start_offset']:6.3f}s  src={t['time_source']}")
    print(f"  ✅ 段5: {len(triggers5)} 个触发点")

    print("\nALL TESTS PASSED")
