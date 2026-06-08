"""
RenderPlanBuilder — 串联所有模块生成 render_plan.json

输入：SRT 文件路径 + 音频文件名 + project_id
输出：RenderPlan dict（可序列化为 JSON）

流水线：
  SubtitleParser → segments
  VisualClassifier → visual_class + pattern
  AssetMatcher + KeywordTriggerPlanner → triggers
  PatternEventBuilder → events
  汇总 → RenderPlan

调用方式：
    builder = RenderPlanBuilder(srt_path, audio_name, "proj_001")
    plan = builder.build_initial_plan()
    builder.save(plan, output_path)
"""
import json
import hashlib
import time
from pathlib import Path

from backend.parser import SubtitleParser
from backend.classifier import VisualClassifier
from backend.trigger_planner import KeywordTriggerPlanner
from backend.pattern_builder import PatternEventBuilder
from backend.asset_matcher import AssetMatcher


class RenderPlanBuilder:

    def __init__(self, srt_path: str | Path, audio_name: str, project_id: str):
        self.srt_path = Path(srt_path)
        self.audio_name = audio_name
        self.project_id = project_id
        self._parser = SubtitleParser(srt_path)
        self._classifier = VisualClassifier()
        self._matcher = AssetMatcher()
        self._trigger_planner = KeywordTriggerPlanner()
        self._event_builder = PatternEventBuilder()

    # ------------------------------------------------------------------
    def build_initial_plan(self) -> dict:
        raw_segments = self._parser.parse()

        segments: list[dict] = []
        for raw in raw_segments:
            seg = {
                "segment_id": f"seg_{raw['index']:03d}",
                "index": raw["index"],
                "start": raw["start"],
                "end": raw["end"],
                "duration": raw["duration"],
                "text": raw["text"],
                "safe_text": raw["safe_text"],
                "keywords": raw["keywords"],
                "visual_class": "fallback_background",
                "pattern": "fallback_background",
                "assets": [],
                "triggers": [],
                "events": [],
                "cache_file": None,
                "dirty": True,
                "content_hash": "",
                "metadata": {},
            }

            # 分类
            cr = self._classifier.classify(raw["text"])
            seg["visual_class"] = cr["visual_class"]
            seg["pattern"] = cr["pattern"]
            seg["metadata"]["classification"] = cr

            # 触发点（仅 keyword_trigger_visual）
            if seg["visual_class"] == "keyword_trigger_visual":
                seg["triggers"] = self._trigger_planner.plan(seg)

            # 事件
            seg["events"] = self._event_builder.build(seg)

            # hash
            seg["content_hash"] = self._hash_segment(seg)

            segments.append(seg)

        plan = {
            "project_id": self.project_id,
            "audio_file": self.audio_name,
            "srt_file": self.srt_path.name,
            "resolution": "1080x1920",
            "fps": 30,
            "segments": segments,
            "metadata": {
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "total_segments": len(segments),
                "srt_path": str(self.srt_path),
            },
        }
        return plan

    # ------------------------------------------------------------------
    def rebuild_segment(self, plan: dict, segment_id: str) -> dict | None:
        seg = self._find_segment(plan, segment_id)
        if not seg:
            return None

        # 重新分类
        cr = self._classifier.classify(seg["text"])
        seg["visual_class"] = cr["visual_class"]
        seg["pattern"] = cr["pattern"]
        seg["metadata"]["classification"] = cr

        # 重新规划 triggers
        if seg["visual_class"] == "keyword_trigger_visual":
            seg["triggers"] = self._trigger_planner.plan(seg)
        else:
            seg["triggers"] = []

        # 重新生成 events
        seg["events"] = self._event_builder.build(seg)

        seg["dirty"] = True
        seg["content_hash"] = self._hash_segment(seg)
        return seg

    # ------------------------------------------------------------------
    def _find_segment(self, plan: dict, segment_id: str) -> dict | None:
        for seg in plan.get("segments", []):
            if seg.get("segment_id") == segment_id:
                return seg
        return None

    # ------------------------------------------------------------------
    def _hash_segment(self, seg: dict) -> str:
        raw = json.dumps({
            "text": seg.get("text"),
            "visual_class": seg.get("visual_class"),
            "pattern": seg.get("pattern"),
            "assets": seg.get("assets", []),
        }, sort_keys=True, ensure_ascii=False)
        return hashlib.md5(raw.encode()).hexdigest()[:12]

    # ------------------------------------------------------------------
    def save(self, plan: dict, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(plan, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def load(self, plan_path: Path) -> dict:
        return json.loads(plan_path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 独立测试
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile
    from backend.config import SRT_DIR, PROJECTS_DIR

    srt = next(SRT_DIR.glob("1.srt"), None)
    if not srt:
        print("找不到 1.srt")
        exit(1)

    builder = RenderPlanBuilder(str(srt), "1.mp3", "test_001")
    plan = builder.build_initial_plan()

    # 1. 基础断言
    assert plan["project_id"] == "test_001"
    assert plan["srt_file"] == "1.srt"
    assert plan["resolution"] == "1080x1920"
    assert len(plan["segments"]) == 55
    print(f"1. 55 segments OK")

    # 2. 字段完整性
    seg = plan["segments"][0]
    assert seg["segment_id"] == "seg_001"
    assert seg["visual_class"] != ""
    assert seg["pattern"] != ""
    assert seg["dirty"] is True
    assert seg["cache_file"] is None
    assert seg["content_hash"]
    print(f"2. seg_001: visual_class={seg['visual_class']}, pattern={seg['pattern']}, hash={seg['content_hash']} OK")

    # 3. keyword_trigger_visual 段有 triggers
    kw_segs = [s for s in plan["segments"] if s["visual_class"] == "keyword_trigger_visual"]
    assert len(kw_segs) > 0
    assert len(kw_segs[0]["triggers"]) > 0
    print(f"3. {len(kw_segs)} keyword_trigger_visual 段, 首段 {len(kw_segs[0]['triggers'])} triggers OK")

    # 4. 所有段有 events
    for s in plan["segments"]:
        assert len(s["events"]) > 0, f"seg_{s['index']:03d} has no events"
    print(f"4. 所有段都有 events OK")

    # 5. save / load
    tmp_dir = Path(tempfile.mkdtemp())
    out = tmp_dir / "render_plan.json"
    builder.save(plan, out)
    assert out.exists()
    loaded = builder.load(out)
    assert loaded["project_id"] == "test_001"
    assert len(loaded["segments"]) == 55
    print(f"5. save/load OK ({out.stat().st_size / 1024:.0f} KB)")

    # 6. rebuild_segment
    seg1_before = plan["segments"][0]["content_hash"]
    rebuilt = builder.rebuild_segment(plan, "seg_001")
    assert rebuilt is not None
    assert rebuilt["dirty"] is True
    # hash 可能变也可能不变（取决于是否有分类变动）
    print(f"6. rebuild_segment OK (hash: {seg1_before} → {rebuilt['content_hash']})")

    # 7. 统计
    from collections import Counter
    vc_counter = Counter(s["visual_class"] for s in plan["segments"])
    pt_counter = Counter(s["pattern"] for s in plan["segments"])
    print(f"\n7. 分类统计:")
    for vc, cnt in vc_counter.most_common():
        print(f"   {vc:30s} {cnt:2d} ({cnt*100/55:.0f}%)")

    print(f"\nALL TESTS PASSED")
