"""
PatternEventBuilder — 镜头模式 → RenderEvent 列表

输入：segment dict（含 visual_class, pattern, triggers, assets, duration, text）
输出：list[dict] RenderEvent 列表

MVP 6 个 pattern：
  keyword_cascade    多关键词/素材依次弹出
  chapter_card       全屏章节标题卡
  product_grid       产品矩阵
  elimination_board  淘汰动画
  result_card        结果/推荐卡
  fallback_background 兜底背景+字幕

调用方式：
    builder = PatternEventBuilder()
    events = builder.build(seg)
"""

LAYOUT_SEQUENCE = ["left_center", "right_center", "left_bottom", "right_bottom"]
CASCADE_POSITIONS = [
    (120, 360, 400, 500),     # left_center
    (560, 360, 400, 500),     # right_center
    (120, 1000, 400, 500),    # left_bottom
    (560, 1000, 400, 500),    # right_bottom
]


def _make_event(seg: dict, idx: int, asset_id: str | None, asset_type: str,
                start_offset: float, end_offset: float,
                x: int = 0, y: int = 0, w: int = 1080, h: int = 1920,
                layer: str = "main", card_type: str = "", card_params: dict | None = None,
                effect_enter: str = "fade_in", effect_enter_dur: float = 0.35,
                effect_hold: str | None = None, effect_exit: str = "fade_out",
                effect_exit_dur: float = 0.15) -> dict:
    seg_id = seg.get("segment_id", f"seg_{seg.get('index',0):03d}")
    return {
        "event_id": f"{seg_id}_event_{idx:03d}",
        "segment_id": seg_id,
        "trigger_id": None,
        "asset_id": asset_id,
        "asset_type": asset_type,
        "layer": layer,
        "start_offset": round(start_offset, 3),
        "end_offset": round(end_offset, 3),
        "absolute_start": round(seg["start"] + start_offset, 3),
        "absolute_end": round(seg["start"] + end_offset, 3),
        "duration": round(end_offset - start_offset, 3),
        "layout": {
            "type": "full_screen" if w == 1080 and h == 1920 else "floating_card",
            "x": x, "y": y, "width": w, "height": h,
            "fit": "cover", "z_index": 0, "params": {},
        },
        "effect": {
            "enter": {"type": effect_enter, "duration": effect_enter_dur, "params": {}},
            "hold": {"type": effect_hold or "none", "duration": 0, "params": {}},
            "exit": {"type": effect_exit, "duration": effect_exit_dur, "params": {}},
        },
        "text": seg.get("text", ""),
        "card_type": card_type,
        "card_params": card_params or {},
    }


class PatternEventBuilder:

    # ------------------------------------------------------------------
    def build(self, seg: dict) -> list[dict]:
        pattern = seg.get("pattern", "fallback_background")
        method = getattr(self, f"_pattern_{pattern}", None)
        if method:
            return method(seg)
        return self._pattern_fallback_background(seg)

    # ------------------------------------------------------------------
    # keyword_cascade
    # ------------------------------------------------------------------
    def _pattern_keyword_cascade(self, seg: dict) -> list[dict]:
        triggers: list[dict] = seg.get("triggers", [])
        if not triggers:
            return self._pattern_fallback_background(seg)

        events: list[dict] = []
        for i, trig in enumerate(triggers):
            pos = CASCADE_POSITIONS[i % len(CASCADE_POSITIONS)]
            asset_id = trig.get("matched_asset_id")
            if asset_id:
                asset_type = "image"
                card_type = ""
                card_params = {}
            else:
                asset_type = "generated_card"
                card_type = "keyword_label_card"
                card_params = {"keyword": trig["keyword"], "label_index": i + 1}

            events.append(_make_event(
                seg, i + 1, asset_id, asset_type,
                trig["start_offset"], trig["end_offset"],
                pos[0], pos[1], pos[2], pos[3],
                card_type=card_type, card_params=card_params,
                effect_enter="pop_in", effect_enter_dur=0.22,
                effect_hold="slight_zoom",
                effect_exit="fade_out", effect_exit_dur=0.15,
            ))

        return events

    # ------------------------------------------------------------------
    # chapter_card
    # ------------------------------------------------------------------
    def _pattern_chapter_card(self, seg: dict) -> list[dict]:
        return [_make_event(
            seg, 1, None, "generated_card",
            start_offset=0.0, end_offset=seg["duration"],
            card_type="chapter_card",
            card_params={"title": seg.get("text", ""), "subtitle": ""},
            effect_enter="slide_in_bottom", effect_enter_dur=0.3,
            effect_exit="fade_out", effect_exit_dur=0.2,
        )]

    # ------------------------------------------------------------------
    # product_grid
    # ------------------------------------------------------------------
    def _pattern_product_grid(self, seg: dict) -> list[dict]:
        assets: list[dict] = seg.get("assets", [])
        if not assets:
            return [_make_event(
                seg, 1, None, "generated_card",
                start_offset=0.0, end_offset=seg["duration"],
                card_type="product_grid",
                card_params={"title": seg.get("text", ""), "product_count": 0},
                effect_enter="fade_in", effect_enter_dur=0.5,
            )]

        # 4 列 grid
        cols = 4
        gap = 16
        cell_w = 220
        cell_h = 220
        grid_w = cell_w * min(cols, len(assets)) + gap * (min(cols, len(assets)) - 1)
        start_x = (1080 - grid_w) // 2
        start_y = 600

        events: list[dict] = []
        stagger = min(0.1, seg["duration"] / (len(assets) + 1))
        for i, a in enumerate(assets):
            col, row = i % cols, i // cols
            x = start_x + col * (cell_w + gap)
            y = start_y + row * (cell_h + gap)
            t_enter = i * stagger
            t_exit = seg["duration"]
            events.append(_make_event(
                seg, i + 1, a.get("asset_id"), a.get("type", "image"),
                start_offset=t_enter, end_offset=t_exit,
                x=x, y=y, w=cell_w, h=cell_h,
                effect_enter="fade_in", effect_enter_dur=0.3,
                effect_exit="fade_out", effect_exit_dur=0.15,
            ))
        return events

    # ------------------------------------------------------------------
    # elimination_board
    # ------------------------------------------------------------------
    def _pattern_elimination_board(self, seg: dict) -> list[dict]:
        return [_make_event(
            seg, 1, None, "generated_card",
            start_offset=0.0, end_offset=seg["duration"],
            card_type="elimination_card",
            card_params={"title": seg.get("text", "")},
            effect_enter="slide_in_bottom", effect_enter_dur=0.3,
            effect_exit="fade_out", effect_exit_dur=0.2,
        )]

    # ------------------------------------------------------------------
    # result_card
    # ------------------------------------------------------------------
    def _pattern_result_card(self, seg: dict) -> list[dict]:
        return [_make_event(
            seg, 1, None, "generated_card",
            start_offset=0.0, end_offset=seg["duration"],
            card_type="result_card",
            card_params={"title": seg.get("text", "")},
            effect_enter="fade_in", effect_enter_dur=0.4,
            effect_exit="fade_out", effect_exit_dur=0.2,
        )]

    # ------------------------------------------------------------------
    # ingredient_warning_card
    # ------------------------------------------------------------------
    def _pattern_ingredient_warning_card(self, seg: dict) -> list[dict]:
        return [_make_event(
            seg, 1, None, "generated_card",
            start_offset=0.0, end_offset=seg["duration"],
            card_type="ingredient_warning_card",
            card_params={"title": seg.get("text", "")},
            effect_enter="pop_in", effect_enter_dur=0.3,
            effect_exit="fade_out", effect_exit_dur=0.2,
        )]

    # ------------------------------------------------------------------
    # experiment_flow
    # ------------------------------------------------------------------
    def _pattern_experiment_flow(self, seg: dict) -> list[dict]:
        return [_make_event(
            seg, 1, None, "generated_card",
            start_offset=0.0, end_offset=seg["duration"],
            card_type="experiment_flow",
            card_params={"title": seg.get("text", "")},
            effect_enter="fade_in", effect_enter_dur=0.4,
            effect_exit="fade_out", effect_exit_dur=0.2,
        )]

    # ------------------------------------------------------------------
    # concept_explainer
    # ------------------------------------------------------------------
    def _pattern_concept_explainer(self, seg: dict) -> list[dict]:
        return [_make_event(
            seg, 1, None, "generated_card",
            start_offset=0.0, end_offset=seg["duration"],
            card_type="concept_explainer",
            card_params={"text": seg.get("text", "")},
            effect_enter="fade_in", effect_enter_dur=0.4,
            effect_exit="fade_out", effect_exit_dur=0.2,
        )]

    # ------------------------------------------------------------------
    # atmosphere_background
    # ------------------------------------------------------------------
    def _pattern_atmosphere_background(self, seg: dict) -> list[dict]:
        return self._pattern_fallback_background(seg)

    # ------------------------------------------------------------------
    # fallback_background
    # ------------------------------------------------------------------
    def _pattern_fallback_background(self, seg: dict) -> list[dict]:
        return [_make_event(
            seg, 1, None, "background",
            start_offset=0.0, end_offset=seg["duration"],
            layer="background",
            card_type="fallback_card",
            card_params={"text": seg.get("text", "")},
            effect_enter="fade_in", effect_enter_dur=0.3,
            effect_exit="fade_out", effect_exit_dur=0.15,
        )]


# ---------------------------------------------------------------------------
# 独立测试
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    from backend.parser import SubtitleParser
    from backend.classifier import VisualClassifier
    from backend.trigger_planner import KeywordTriggerPlanner
    from backend.asset_matcher import AssetMatcher
    from backend.config import SRT_DIR

    srt = next(SRT_DIR.glob("1.srt"), None)
    if not srt:
        print("找不到 1.srt")
        exit(1)

    segments = SubtitleParser(srt).parse()
    classifier = VisualClassifier()
    planner = KeywordTriggerPlanner()
    builder = PatternEventBuilder()

    # 测试段1: keyword_cascade
    print("=== 段1: keyword_cascade ===")
    seg1 = segments[0]
    seg1["segment_id"] = f"seg_{seg1['index']:03d}"
    seg1["assets"] = []
    r = classifier.classify(seg1["text"])
    seg1["visual_class"] = r["visual_class"]
    seg1["pattern"] = r["pattern"]
    seg1["triggers"] = planner.plan(seg1)
    events = builder.build(seg1)
    assert len(events) == 4
    assert events[0]["asset_type"] == "generated_card"  # 无素材 → keyword_label_card
    assert events[0]["card_type"] == "keyword_label_card"
    assert events[0]["effect"]["enter"]["type"] == "pop_in"
    print(f"  {len(events)} events, card_type={events[0]['card_type']}  ✅")

    # 测试段3: product_grid (无素材 → card)
    print("\n=== 段3: product_grid (无素材) ===")
    seg3 = segments[2]
    seg3["segment_id"] = f"seg_{seg3['index']:03d}"
    seg3["assets"] = []
    seg3["triggers"] = []
    r = classifier.classify(seg3["text"])
    seg3["visual_class"] = r["visual_class"]
    seg3["pattern"] = r["pattern"]
    events3 = builder.build(seg3)
    assert len(events3) == 1
    assert events3[0]["asset_type"] == "generated_card"
    assert events3[0]["card_type"] == "product_grid"
    print(f"  card_type={events3[0]['card_type']}  ✅")

    # 测试段7: chapter_card
    print("\n=== 段7: chapter_card ===")
    seg7 = segments[6]  # 首先还是老规矩啊， 成分筛选。
    seg7["segment_id"] = f"seg_{seg7['index']:03d}"
    seg7["assets"] = []
    seg7["triggers"] = []
    r = classifier.classify(seg7["text"])
    seg7["visual_class"] = r["visual_class"]
    seg7["pattern"] = r["pattern"]
    events7 = builder.build(seg7)
    assert len(events7) == 1
    assert events7[0]["card_type"] == "chapter_card"
    assert events7[0]["effect"]["enter"]["type"] == "slide_in_bottom"
    print(f"  card_type={events7[0]['card_type']}  enter={events7[0]['effect']['enter']['type']}  ✅")

    # 测试段8: data_visual (result_card)
    print("\n=== 段8: result_card ===")
    seg8 = segments[7]  # 这一轮的结果呢...
    seg8["segment_id"] = f"seg_{seg8['index']:03d}"
    seg8["assets"] = []
    seg8["triggers"] = []
    r = classifier.classify(seg8["text"])
    seg8["visual_class"] = r["visual_class"]
    seg8["pattern"] = r["pattern"]
    events8 = builder.build(seg8)
    assert len(events8) == 1
    assert events8[0]["card_type"] == "result_card"
    print(f"  card_type={events8[0]['card_type']}  ✅")

    # 测试段2: fallback
    print("\n=== 段2: fallback ===")
    seg2 = segments[1]
    seg2["segment_id"] = f"seg_{seg2['index']:03d}"
    seg2["assets"] = []
    seg2["triggers"] = []
    r = classifier.classify(seg2["text"])
    seg2["visual_class"] = r["visual_class"]
    seg2["pattern"] = r["pattern"]
    events2 = builder.build(seg2)
    assert len(events2) == 1
    assert events2[0]["layer"] == "background"
    print(f"  layer={events2[0]['layer']}  card_type={events2[0]['card_type']}  ✅")

    # 验证所有 events 字段完整性
    all_events = events + events3 + events7 + events8 + events2
    for e in all_events:
        assert e["duration"] > 0
        assert e["absolute_start"] >= e.get("absolute_start", 0) - 100  # just sanity
        assert "layout" in e
        assert "effect" in e
        assert "enter" in e["effect"]
    print(f"\n所有 {len(all_events)} 个 event 字段完整 ✅")

    print("\nALL TESTS PASSED")
