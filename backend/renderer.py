"""
FFmpegRenderer — RenderPlan → final.mp4

输入：RenderPlan dict + audio_path + output_dir + card_generator
输出：final.mp4

渲染策略：
  for each segment:
    if cached and not dirty → 复用
    else:
      构建 ffmpeg filter_complex for events
      渲染 seg_{idx}.mp4
      提取 seg_{idx}.aac
  concat 视频段 → merged_v.mp4
  concat 音频段 → merged_a.aac
  合并 → final.mp4

调用方式：
    renderer = FFmpegRenderer(plan, audio_path, output_dir)
    final = renderer.render_all()
"""
import re
import subprocess
from pathlib import Path

from backend.config import (
    VIDEO_WIDTH, VIDEO_HEIGHT, FPS, VIDEO_CRF,
    AUDIO_DIR, AUDIO_BITRATE, AUDIO_CODEC,
    find_font, DEFAULT_BG_COLOR,
)
from backend.card_generator import VisualCardGenerator, CARD_COLORS


class FFmpegRenderer:

    def __init__(self, plan: dict, audio_path: str | Path, output_dir: str | Path,
                 font_path: str | None = None):
        self.plan = plan
        self.audio_path = Path(audio_path)
        self.output_dir = Path(output_dir)
        self.work_dir = output_dir / ".export_work"
        self.cache_dir = output_dir / "cache" / "segments"
        self.font_path = font_path or find_font()
        self.card_gen = VisualCardGenerator(self.font_path)
        self.width = VIDEO_WIDTH
        self.height = VIDEO_HEIGHT
        self._ensure_dirs()

    def _ensure_dirs(self):
        for d in [self.output_dir, self.work_dir, self.cache_dir]:
            d.mkdir(parents=True, exist_ok=True)

    # ==================================================================
    # 入口
    # ==================================================================

    def render_all(self) -> Path:
        segments = self.plan.get("segments", [])
        active = [s for s in segments if s.get("events")]

        print(f"渲染 {len(active)}/{len(segments)} 个有效段")

        video_paths: list[Path] = []
        audio_paths: list[Path] = []
        for i, seg in enumerate(active):
            vp = self.render_segment(seg)
            ap = self._extract_audio(seg)
            video_paths.append(vp)
            audio_paths.append(ap)
            if (i + 1) % 10 == 0:
                print(f"  [{i+1}/{len(active)}]")

        print(f"\n拼接 {len(video_paths)} 段...")
        final = self._concat_and_merge(video_paths, audio_paths)
        size_mb = final.stat().st_size / (1024 * 1024)
        print(f"✅ 完成: {final} ({size_mb:.1f} MB)")
        return final

    # ==================================================================
    # 渲染单段
    # ==================================================================

    def render_segment(self, seg: dict) -> Path:
        seg_id = seg.get("segment_id", f"seg_{seg.get('index', 0):03d}")
        cache_file = self.cache_dir / f"{seg_id}.mp4"

        # 缓存命中
        if cache_file.exists() and not seg.get("dirty", True):
            return cache_file

        events: list[dict] = seg.get("events", [])
        duration = float(seg.get("duration", 2.0))

        # 事件素材准备
        asset_paths, asset_infos = self._prepare_event_assets(seg, events)

        if not asset_paths:
            return self._render_fallback(seg, cache_file)

        # built ffmpeg filter_complex
        inputs, filters = self._build_events_filter(seg, events, asset_paths, asset_infos, duration)

        # ASS 字幕
        ass_file = self.work_dir / f"{seg_id}.ass"
        self._write_ass(ass_file, seg.get("text", ""), duration)

        ass_escaped = str(ass_file.resolve()).replace("\\", "/").replace(":", "\\:")
        final_label = filters[-1].split("[")[-1].split("]")[0] if filters else "bg0"

        filters.append(
            f"[{final_label}]ass='{ass_escaped}',fps={FPS},format=yuv420p[vout]"
        )

        filter_complex = ";".join(filters)

        args = (inputs +
                ["-filter_complex", filter_complex,
                 "-map", "[vout]",
                 "-c:v", "libx264", "-preset", "fast", "-crf", str(VIDEO_CRF),
                 "-an",
                 str(cache_file)])
        self._run_ffmpeg(args, f"{seg_id}")

        seg["cache_file"] = str(cache_file)
        seg["dirty"] = False
        return cache_file

    # ==================================================================
    # 事件素材准备
    # ==================================================================

    def _prepare_event_assets(self, seg: dict, events: list[dict]) -> tuple[list[str], list[dict]]:
        paths: list[str] = []
        infos: list[dict] = []
        seg_id = seg.get("segment_id", f"seg_{seg.get('index',0):03d}")
        gen_dir = self.work_dir / "generated"

        for i, ev in enumerate(events):
            asset_type = ev.get("asset_type", "unknown")

            # 用户素材
            asset_id = ev.get("asset_id")
            if asset_id and asset_type in ("image", "video"):
                asset = self._find_asset_in_seg(seg, asset_id)
                if asset:
                    path = asset.get("path", "")
                    if path and Path(path).exists():
                        paths.append(path)
                        infos.append(asset)
                        continue

            # generated_card → 生成 PNG
            if asset_type == "generated_card":
                card_type = ev.get("card_type", "fallback_card")
                card_params = ev.get("card_params", {})
                card_path = gen_dir / f"{seg_id}_card_{i:02d}.png"
                gen_dir.mkdir(parents=True, exist_ok=True)
                self.card_gen.generate_png(card_type, card_params, card_path)
                paths.append(str(card_path))
                infos.append({"type": "image", "path": str(card_path), "file": card_path.name})
                continue

            # background
            if asset_type == "background" or ev.get("layer") == "background":
                paths.append("__BG__")
                infos.append({"type": "background", "path": "__BG__"})
                continue

            # fallback
            paths.append("__BG__")
            infos.append({"type": "background", "path": "__BG__"})

        return paths, infos

    def _find_asset_in_seg(self, seg: dict, asset_id: str) -> dict | None:
        for a in seg.get("assets", []):
            if a.get("asset_id") == asset_id:
                return a
        return None

    # ==================================================================
    # ffmpeg filter_complex 构建
    # ==================================================================

    def _build_events_filter(self, seg: dict, events: list[dict],
                              asset_paths: list[str], asset_infos: list[dict],
                              duration: float) -> tuple[list[str], list[str]]:
        w, h = self.width, self.height

        inputs: list[str] = []
        filters: list[str] = []

        # 背景
        inputs += ["-f", "lavfi", "-i", f"color=c=0x101014:s={w}x{h}:d={duration:.3f}"]
        filters.append(f"[0:v]setsar=1,format=rgba[bg0]")

        # 每个 event → ffmpeg 的 input 索引从 1 开始
        prev_label = "bg0"
        for i, (path, info, ev) in enumerate(zip(asset_paths, asset_infos, events)):
            input_idx = i + 1
            atype = info.get("type", "image")

            if atype == "background" or path == "__BG__":
                continue

            # input
            inputs += ["-loop", "1", "-t", f"{duration:.3f}", "-i", path]

            # layout
            layout = ev.get("layout", {})
            x, y = layout.get("x", 0), layout.get("y", 0)
            cw, ch = layout.get("width", 400), layout.get("height", 500)

            # 时间
            enter_t = float(ev.get("start_offset", 0))
            fade_dur = min(ev.get("effect", {}).get("enter", {}).get("duration", 0.35), duration)

            filters.append(
                f"[{input_idx}:v]"
                f"scale={cw}:{ch}:force_original_aspect_ratio=decrease,"
                f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:black@0,"
                f"setsar=1,format=rgba,"
                f"fade=t=in:st={enter_t:.3f}:d={fade_dur:.3f}:alpha=1"
                f"[m{i}]"
            )

            out_label = f"lay{i}"
            filters.append(
                f"[{prev_label}][m{i}]overlay=x={x}:y={y}:shortest=1"
                f"[{out_label}]"
            )
            prev_label = out_label

        return inputs, filters

    # ==================================================================
    # fallback（无可用素材）
    # ==================================================================

    def _render_fallback(self, seg: dict, cache_file: Path) -> Path:
        duration = float(seg.get("duration", 2.0))
        w, h = self.width, self.height
        seg_id = seg.get("segment_id", f"seg_{seg.get('index',0):03d}")

        ass_file = self.work_dir / f"{seg_id}.ass"
        self._write_ass(ass_file, seg.get("text", ""), duration)
        ass_escaped = str(ass_file.resolve()).replace("\\", "/").replace(":", "\\:")

        args = [
            "-f", "lavfi", "-i", f"color=c=0x101014:s={w}x{h}:d={duration:.3f}",
            "-vf", f"ass='{ass_escaped}',fps={FPS},format=yuv420p",
            "-c:v", "libx264", "-preset", "fast", "-crf", str(VIDEO_CRF),
            "-an", str(cache_file),
        ]
        self._run_ffmpeg(args, f"{seg_id} fallback")
        seg["cache_file"] = str(cache_file)
        seg["dirty"] = False
        return cache_file

    # ==================================================================
    # 音频提取
    # ==================================================================

    def _extract_audio(self, seg: dict) -> Path:
        seg_id = seg.get("segment_id", f"seg_{seg.get('index',0):03d}")
        out = self.work_dir / f"{seg_id}.aac"
        if out.exists():
            return out
        start = float(seg.get("start", 0))
        duration = float(seg.get("duration", 2.0))
        self._run_ffmpeg([
            "-ss", f"{start:.3f}",
            "-t", f"{duration:.3f}",
            "-i", str(self.audio_path),
            "-acodec", AUDIO_CODEC, "-b:a", AUDIO_BITRATE,
            "-ar", "44100", "-ac", "2",
            str(out),
        ], f"{seg_id} audio")
        return out

    # ==================================================================
    # concat + merge
    # ==================================================================

    def _concat_and_merge(self, video_paths: list[Path], audio_paths: list[Path]) -> Path:
        concat_v = self.work_dir / "concat_v.txt"
        concat_a = self.work_dir / "concat_a.txt"
        merged_v = self.work_dir / "merged_v.mp4"
        merged_a = self.work_dir / "merged_a.aac"
        final = self.output_dir / "final.mp4"

        concat_v.write_text("\n".join(
            f"file '{str(p.resolve()).replace(chr(92),'/')}'" for p in video_paths
        ), encoding="utf-8")
        concat_a.write_text("\n".join(
            f"file '{str(p.resolve()).replace(chr(92),'/')}'" for p in audio_paths
        ), encoding="utf-8")

        self._run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", str(concat_v),
             "-c", "copy", str(merged_v)],
            "视频拼接"
        )
        self._run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", str(concat_a),
             "-c", "copy", str(merged_a)],
            "音频拼接"
        )
        self._run_ffmpeg(
            ["-i", str(merged_v), "-i", str(merged_a),
             "-c:v", "copy", "-c:a", "aac", "-b:a", AUDIO_BITRATE,
             "-shortest", str(final)],
            "音视频合并"
        )
        return final

    # ==================================================================
    # ASS / ffmpeg
    # ==================================================================

    def _write_ass(self, path: Path, text: str, duration: float):
        clean = re.sub(r"<[^>]+>", "", text or "").replace("\n", "\\N")
        font_name = Path(self.font_path).stem
        end_ts = self._sec_to_ass_timecode(duration)
        content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {self.width}
PlayResY: {self.height}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},48,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2.5,1.5,2,40,40,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,{end_ts},Default,,0,0,0,,{clean}
"""
        path.write_text(content, encoding="utf-8")

    def _sec_to_ass_timecode(self, sec: float) -> str:
        h = int(sec // 3600)
        m = int((sec % 3600) // 60)
        s = int(sec % 60)
        cs = int(round((sec - int(sec)) * 100))
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

    def _run_ffmpeg(self, args: list[str], description: str = ""):
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + args
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            msg = result.stderr.strip()[-500:] if result.stderr else ""
            raise RuntimeError(f"ffmpeg {description} 失败: {msg}")


# ---------------------------------------------------------------------------
# 独立测试：只渲前 5 个有素材的段
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile
    from backend.config import SRT_DIR, AUDIO_DIR
    from backend.plan_builder import RenderPlanBuilder

    srt = next(SRT_DIR.glob("1.srt"), None)
    audio = next(AUDIO_DIR.glob("1.mp3"), None)
    if not srt or not audio:
        print("找不到 1.srt 或 1.mp3")
        exit(1)

    builder = RenderPlanBuilder(str(srt), audio.name, "test_render")
    plan = builder.build_initial_plan()

    # 只渲染前几个段做快速验证
    plan["segments"] = plan["segments"][:6]

    out_dir = Path(tempfile.mkdtemp()) / "render_test"
    renderer = FFmpegRenderer(plan, str(audio), out_dir)

    print(f"测试渲染 6 段 → {out_dir}")
    try:
        final = renderer.render_all()
        print(f"\nfinal.mp4: {final.stat().st_size / 1024:.0f} KB")
        print(f"duration: {sum(float(s['duration']) for s in plan['segments']):.1f}s")
        print("ALL TESTS PASSED")
    except RuntimeError as e:
        print(f"渲染失败: {e}")
