"""
模块：ExportPipeline
主要功能：
    1. 解析 SRT 字幕 → 拿到每条字幕的时间窗和文本
    2. 扫描素材目录 → 按关键词匹配素材
    3. 多关键词合并为一个片段 → 田字格依次入场
    4. 提取音频对应时间段
    5. concat 拼接 + 音视频合并 → 输出成品 MP4

依赖：ffmpeg（系统 PATH 中需可用）
调用方法：
    pipeline = ExportPipeline(srt_file, audio_file, assets_dir, keywords_mapping, output_file)
    pipeline.run_all()
"""

import re
import os
import json
import math
import subprocess
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class ExportPipeline:
    def __init__(self, srt_file, audio_file, assets_dir, keywords_mapping, output_file,
                 width=1080, height=1920, fps=30, font_size=48, max_duration=None):
        self.srt_file = Path(srt_file)
        self.audio_file = Path(audio_file)
        self.assets_dir = Path(assets_dir)
        self.keywords_mapping = keywords_mapping
        self.output_file = Path(output_file)
        self.width = width
        self.height = height
        self.fps = fps
        self.font_size = font_size
        self.max_duration = max_duration
        self.subtitles = []
        self.assets = []
        self.plan = []

    def _run_ffmpeg(self, args, description=""):
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + args
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            msg = result.stderr.strip()[-300:] if result.stderr else ""
            raise RuntimeError(f"ffmpeg {description} 失败: {msg}")
        return result

    # ------------------------------------------------------------------ 字幕
    def parse_srt(self):
        with open(self.srt_file, "r", encoding="utf-8-sig") as f:
            content = f.read()
        blocks = content.strip().split("\n\n")
        for block in blocks:
            lines = block.strip().split("\n")
            if len(lines) < 2:
                continue
            time_line = lines[1] if re.match(r'\d+:\d+:\d+,\d+', lines[1]) else lines[0]
            m = re.match(r'(\d+:\d+:\d+,\d+)\s*-->\s*(\d+:\d+:\d+,\d+)', time_line)
            if not m:
                continue
            start = self._time_to_sec(m.group(1))
            end = self._time_to_sec(m.group(2))
            text_lines = lines[2:] if time_line == lines[1] else lines[1:]
            text = " ".join(text_lines).strip()
            self.subtitles.append({"start": start, "end": end, "text": text})

    def _time_to_sec(self, time_str):
        h, m, s, ms = re.match(r'(\d+):(\d+):(\d+),(\d+)', time_str).groups()
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    # ------------------------------------------------------------------ 素材
    def scan_assets(self):
        for f in self.assets_dir.iterdir():
            if not f.is_file():
                continue
            ext = f.suffix.lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".mkv"):
                continue
            name = f.stem
            tags = name.replace("_", " ").replace("-", " ").split()
            self.assets.append({
                "path": str(f),
                "name": f.name,
                "tags": tags,
                "type": "video" if ext in (".mp4", ".mov", ".mkv") else "image",
            })

    def _find_asset_by_tag(self, tag):
        for a in self.assets:
            if tag in a["tags"]:
                return a
        return None

    def _find_background(self):
        for a in self.assets:
            for t in a["tags"]:
                if "背景" in t or "background" in t.lower():
                    return a["path"]
        return None

    # ------------------------------------------------------------------ 计划
    def build_plan(self):
        accumulated = 0.0
        for sub in self.subtitles:
            duration = sub["end"] - sub["start"]
            if self.max_duration and accumulated + duration > self.max_duration:
                break

            hits = []
            seen = set()
            for kw in self.keywords_mapping:
                if kw in seen:
                    continue
                pos = sub["text"].find(kw)
                if pos >= 0:
                    hits.append((pos, kw))
                    seen.add(kw)
            if not hits:
                continue
            hits.sort(key=lambda x: x[0])

            cells = []
            for hi, (_, kw) in enumerate(hits):
                asset = self._find_asset_by_tag(kw)
                if not asset:
                    continue
                # 依次入场：每个间隔 duration/len(hits) 秒
                enter_time = (hi / max(len(hits), 1)) * duration * 0.7
                cells.append({
                    "asset_path": asset["path"],
                    "asset_name": asset["name"],
                    "tag": kw,
                    "enter_time": enter_time,
                    "cell_index": hi,
                })

            self.plan.append({
                "start": sub["start"],
                "end": sub["end"],
                "text": sub["text"],
                "layout": "grid",
                "cells": cells,
                "srt_item": sub,
            })

            accumulated += duration
            if self.max_duration and accumulated >= self.max_duration:
                break

    # ==================================================================
    # 渲染单段：田字格布局，多图依次入场不消失
    # ==================================================================
    def render_segment(self, item, bg_path, work_dir, idx):
        duration = item["end"] - item["start"]
        cells = item["cells"]
        w, h = self.width, self.height

        # --- 字幕 ASS ---
        ass_file = str(work_dir / f"sub_{idx:03d}.ass")
        text = re.sub(r'<[^>]+>', '', item["text"])
        self._write_ass(ass_file, text, duration)
        ass_escaped = ass_file.replace("\\", "/").replace(":", "\\:")

        # --- 田字格坐标 ---
        # 2×2 网格，居中偏上
        cell_w = 460
        cell_h = 540
        gap = 20
        grid_w = cell_w * 2 + gap
        grid_h = cell_h * 2 + gap
        grid_x = (w - grid_w) // 2
        grid_y = (h - grid_h) // 2 - 60   # 略偏上

        positions = [
            (grid_x, grid_y),                          # 左上
            (grid_x + cell_w + gap, grid_y),           # 右上
            (grid_x, grid_y + cell_h + gap),           # 左下
            (grid_x + cell_w + gap, grid_y + cell_h + gap),  # 右下
        ]

        # --- 构建 ffmpeg 输入 ---
        all_inputs = []

        # 0: 背景
        if bg_path:
            all_inputs += ["-loop", "1", "-t", str(duration), "-i", bg_path]
        else:
            all_inputs += ["-f", "lavfi", "-i", f"color=c=0x222222:s={w}x{h}:d={duration}", "-t", str(duration)]

        # 1..N: 素材图片
        for c in cells:
            all_inputs += ["-loop", "1", "-t", str(duration), "-i", c["asset_path"]]

        # --- filter_complex ---
        fc_parts = []

        # 背景：pad 到全屏
        if bg_path:
            fc_parts.append(
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p[bg0]"
            )
        else:
            fc_parts.append(f"[0:v]setsar=1,format=yuv420p[bg0]")

        # 每张素材图：缩放到 cell 大小 + 渐显入场
        fade_dur = 0.35   # 渐显持续 0.35s
        for ci, c in enumerate(cells):
            slot = ci + 1
            enter_t = c["enter_time"]

            # scale → pad 到 cell 尺寸 → fade 渐显
            fc_parts.append(
                f"[{slot}:v]"
                f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,"
                f"pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:black@0,"
                f"setsar=1,format=rgba,"
                f"fade=t=in:st={enter_t:.3f}:d={fade_dur:.3f}:alpha=1"
                f"[c{ci}]"
            )

        # 依次叠加 = 前一张不消失
        prev_label = "bg0"
        for ci, c in enumerate(cells):
            px, py = positions[ci]
            next_label = f"lay{ci}"
            fc_parts.append(
                f"[{prev_label}][c{ci}]"
                f"overlay=x={px}:y={py}:shortest=1"
                f"[{next_label}]"
            )
            prev_label = next_label

        # 最终叠上 ASS 字幕
        final_label = f"lay{len(cells)-1}"
        fc_parts.append(
            f"[{final_label}]ass='{ass_escaped}',fps={self.fps},format=yuv420p[vout]"
        )

        filter_complex = ";".join(fc_parts)

        # --- 执行 ffmpeg ---
        video_out = str(work_dir / f"seg_{idx:03d}.mp4")
        args = (all_inputs +
                ["-filter_complex", filter_complex,
                 "-map", "[vout]",
                 "-c:v", "libx264", "-preset", "fast", "-crf", "23",
                 "-an",
                 video_out])
        self._run_ffmpeg(args, f"渲染第{idx+1}段 [grid]")

        # --- 音频 ---
        audio_out = str(work_dir / f"seg_{idx:03d}.aac")
        self._run_ffmpeg([
            "-ss", str(item["start"]),
            "-t", str(duration),
            "-i", str(self.audio_file),
            "-acodec", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            audio_out,
        ], f"提取第{idx+1}段音频")

        return video_out, audio_out

    # ------------------------------------------------------------------ ASS
    def _write_ass(self, ass_path, text, duration_sec):
        end_ts = self._sec_to_ass_timecode(duration_sec)
        font_path = self._find_font()
        font_name = Path(font_path).stem
        content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {self.width}
PlayResY: {self.height}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{self.font_size},&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2.5,1.5,2,40,40,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,{end_ts},Default,,0,0,0,,{text}
"""
        Path(ass_path).write_text(content, encoding="utf-8")

    def _sec_to_ass_timecode(self, sec):
        h = int(sec // 3600)
        m = int((sec % 3600) // 60)
        s = int(sec % 60)
        cs = int((sec - int(sec)) * 100)
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

    def _find_font(self):
        candidates = [
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/msyhbd.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/simsun.ttc",
        ]
        for p in candidates:
            if os.path.isfile(p):
                return p
        return "Arial"

    # ------------------------------------------------------------------ 拼接
    def concat_and_merge(self, video_segs, audio_segs, work_dir):
        concat_v = str(work_dir / "concat_v.txt")
        concat_a = str(work_dir / "concat_a.txt")
        merged_v = str(work_dir / "merged_v.mp4")
        merged_a = str(work_dir / "merged_a.aac")

        with open(concat_v, "w", encoding="utf-8") as f:
            for vp in video_segs:
                f.write(f"file '{vp.replace(chr(92), '/')}'\n")
        with open(concat_a, "w", encoding="utf-8") as f:
            for ap in audio_segs:
                f.write(f"file '{ap.replace(chr(92), '/')}'\n")

        self._run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", concat_v, "-c", "copy", merged_v],
            "视频拼接",
        )
        self._run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", concat_a, "-c", "copy", merged_a],
            "音频拼接",
        )
        self._run_ffmpeg(
            ["-i", merged_v, "-i", merged_a,
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
             "-shortest", str(self.output_file)],
            "音视频合并",
        )

    # ------------------------------------------------------------------ 入口
    def run_all(self):
        print("=" * 50)
        print("📄 解析 SRT...")
        self.parse_srt()
        print(f"   → {len(self.subtitles)} 条字幕")

        print("🖼️  扫描素材...")
        self.scan_assets()
        print(f"   → {len(self.assets)} 个素材")

        bg_path = self._find_background()
        print(f"   → 背景: {Path(bg_path).name if bg_path else '纯色'}")

        print("🔗 关键词匹配 → 渲染计划...")
        self.build_plan()
        print(f"   → {len(self.plan)} 个渲染片段")
        for i, item in enumerate(self.plan):
            d = item["end"] - item["start"]
            cell_names = " → ".join(c["asset_name"] for c in item["cells"])
            times = " / ".join(f"{c['enter_time']:.1f}s" for c in item["cells"])
            print(f"   [{i+1}] {item['start']:.1f}s-{item['end']:.1f}s ({d:.1f}s)")
            print(f"         田字格 {len(item['cells'])} 图: {cell_names}")
            print(f"         入场: {times}")

        if not self.plan:
            print("❌ 没有匹配到任何片段，请检查关键词映射")
            return

        work_dir = self.output_file.parent / ".export_work"
        work_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n🎬 渲染 {len(self.plan)} 个片段...")
        video_segs = []
        audio_segs = []
        for idx, item in enumerate(self.plan):
            v, a = self.render_segment(item, bg_path, work_dir, idx)
            video_segs.append(v)
            audio_segs.append(a)
            cells_info = ", ".join(c["asset_name"] for c in item["cells"])
            print(f"   [{idx+1}/{len(self.plan)}] ✓ {cells_info}")

        print("\n🔗 拼接 + 合并...")
        self.concat_and_merge(video_segs, audio_segs, work_dir)

        size_mb = os.path.getsize(self.output_file) / (1024 * 1024)
        print(f"\n✅ 完成! 输出: {self.output_file}")
        print(f"   大小: {size_mb:.1f} MB")
        print("=" * 50)


# ==============================
if __name__ == "__main__":
    from config import ASSETS_DIR, AUDIO_DIR, OUTPUT_DIR, SRT_DIR

    srt_file = SRT_DIR / "1.srt"
    audio_file = AUDIO_DIR / "1.mp3"
    assets_dir = ASSETS_DIR
    output_file = OUTPUT_DIR / "sample_4s.mp4"
    output_file.parent.mkdir(parents=True, exist_ok=True)

    keywords_mapping = {
        "大油头": "problem_item",
        "稻草头": "problem_item",
        "头发塌": "problem_item",
        "满头飘雪": "problem_item",
        "洗发水": "product_overview",
    }

    pipeline = ExportPipeline(
        srt_file=str(srt_file),
        audio_file=str(audio_file),
        assets_dir=str(assets_dir),
        keywords_mapping=keywords_mapping,
        output_file=str(output_file),
        width=1080,
        height=1920,
        fps=30,
        font_size=48,
        max_duration=4.0,
    )
    pipeline.run_all()
