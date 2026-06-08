"""
FastAPI 后端 — 视频合成工作台
端口 8000
"""
import re
import base64
import binascii
import json
import mimetypes
import os
import sys
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent.parent
SRT_DIR = BASE / "字幕文件"
AUDIO_DIR = BASE / "douyin_audio"
ASSETS_DIR = BASE / "assets"
PROJECT_ASSETS_DIR = ASSETS_DIR / "projects"
OUTPUT_DIR = BASE / "output"
PREVIEW_DIR = OUTPUT_DIR / "previews"
EXPORT_DIR = OUTPUT_DIR / "exports"
PROJECT_STATE_FILE = OUTPUT_DIR / "project_state.json"
FRONTEND_DIR = BASE / "video_frontend_project"
ASSETS_DIR.mkdir(parents=True, exist_ok=True)
PROJECT_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
EXPORT_DIR.mkdir(parents=True, exist_ok=True)
LAST_PROJECT_CONTEXT: dict = {}

app = FastAPI(title="视频合成工作台")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/assets-static", StaticFiles(directory=str(ASSETS_DIR)), name="assets")
app.mount("/output-static", StaticFiles(directory=str(OUTPUT_DIR)), name="output")

STOP_WORDS = {
    "的", "了", "是", "在", "我", "你", "他", "她", "它", "们", "这", "那",
    "吗", "呢", "啊", "吧", "嘛", "哦", "嗯", "哈", "呀", "哇", "哎", "喂",
    "嗨", "呵", "嘿", "哟", "么", "不", "就", "都", "也", "还", "又", "很",
    "太", "真", "好", "要", "会", "能", "去", "来", "看", "让", "把", "被",
    "给", "对", "和", "与", "或", "但", "而", "且", "所以", "因为", "如果",
    "虽然", "然后", "什么", "怎么", "怎样", "哪里", "哪个", "谁", "多少", "几",
    "一", "个", "些", "次", "种", "点", "下", "上", "里", "外", "中", "前",
    "后", "左", "右", "大", "小", "多", "少", "高", "低", "长", "短", "新",
    "旧", "可以", "就是", "这个", "那个", "这样", "那样", "已经", "非常", "比较",
    "还是", "没有", "知道", "觉得", "应该", "可能", "必须", "一定", "不用",
    "大家", "我们", "自己", "一下", "一点", "一个", "这种", "那种", "各种",
    "有些", "有的", "很多", "真的", "特别", "这里", "那里", "哪呢",
}

# ---------------------------------------------------------------------------
# 字幕
# ---------------------------------------------------------------------------
def _list_srt():
    result = []
    for f in sorted(SRT_DIR.glob("*.srt"), key=lambda x: int(x.stem) if x.stem.isdigit() else 9999):
        try:
            text = f.read_text(encoding="utf-8-sig")
            count = len(re.findall(r"\d+:\d+:\d+[,.]\d+\s*-->\s*\d+:\d+:\d+[,.]\d+", text))
        except Exception:
            count = 0
        result.append({"name": f.name, "stem": f.stem, "count": count, "size": f.stat().st_size})
    return result


@app.get("/api/srt/list")
def srt_list():
    return JSONResponse(_list_srt())


# ---------------------------------------------------------------------------
# 音频
# ---------------------------------------------------------------------------
def _list_audio():
    result = []
    for f in sorted(AUDIO_DIR.glob("*.mp3"), key=lambda x: int(x.stem) if x.stem.isdigit() else 9999):
        if not f.is_file():
            continue
        result.append({"name": f.name, "stem": f.stem, "size": f.stat().st_size})
    return result


@app.get("/api/audio/list")
def audio_list():
    return JSONResponse(_list_audio())


# ---------------------------------------------------------------------------
# 素材
# ---------------------------------------------------------------------------
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv"}
ASSET_EXTS = IMAGE_EXTS | VIDEO_EXTS
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
ONLINE_VIDEO_HOSTS = {
    "pexels.com",
    "videos.pexels.com",
    "images.pexels.com",
    "pixabay.com",
    "cdn.pixabay.com",
}


def _safe_existing_file(directory: Path, name: str, allowed_exts: set[str] | None = None) -> Path:
    candidate = (directory / Path(name).name).resolve()
    if directory.resolve() not in candidate.parents:
        raise HTTPException(400, "文件名不合法")
    if allowed_exts and candidate.suffix.lower() not in allowed_exts:
        raise HTTPException(400, "文件类型不支持")
    if not candidate.exists():
        raise HTTPException(404, f"文件不存在: {Path(name).name}")
    return candidate


def _safe_asset_name(name: str, default_stem: str = "asset") -> str:
    raw = Path(name or "").name.strip()
    stem = Path(raw).stem or default_stem
    ext = Path(raw).suffix.lower()
    if ext not in ASSET_EXTS:
        ext = ".png"
    stem = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", stem, flags=re.UNICODE).strip("._")
    if not stem:
        stem = default_stem
    return f"{stem}{ext}"


def _safe_online_video_name(name: str, provider: str = "online") -> str:
    raw = Path(name or "").name.strip()
    ext = Path(raw).suffix.lower()
    if ext not in VIDEO_EXTS:
        ext = ".mp4"
    stem = Path(raw).stem or f"{provider}_video"
    stem = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", stem, flags=re.UNICODE).strip("._")
    return f"{stem or provider + '_video'}{ext}"


def _safe_dir_name(value: str, default_name: str = "default") -> str:
    stem = Path(value or "").stem or default_name
    stem = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", stem, flags=re.UNICODE).strip("._")
    return stem or default_name


def _decode_data_url(data: str) -> bytes:
    clean = data.split(",", 1)[-1] if "," in data else data
    try:
        return base64.b64decode(clean, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(400, "素材数据不是有效的 base64") from exc


def _project_asset_dir(srt: str, audio: str = "", segment_idx: int | None = None) -> Path:
    srt_part = _safe_dir_name(srt, "srt")
    audio_part = _safe_dir_name(audio, "no_audio") if audio else "no_audio"
    project_dir = PROJECT_ASSETS_DIR / f"{srt_part}__{audio_part}"
    if segment_idx is None:
        return project_dir
    return project_dir / f"segment_{segment_idx:03d}"


def _segment_folder_payload(srt: str, audio: str, idx: int) -> dict:
    folder = _project_asset_dir(srt or "default", audio, idx)
    folder.mkdir(parents=True, exist_ok=True)
    return {
        "ok": True,
        "folderPath": str(folder),
        "relativeFolder": folder.relative_to(BASE).as_posix(),
    }


def _unique_asset_path(name: str, directory: Path | None = None) -> Path:
    safe = _safe_asset_name(name)
    target_dir = directory or ASSETS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / safe
    if not dest.exists():
        return dest
    stem = dest.stem
    ext = dest.suffix
    for i in range(2, 10000):
        candidate = target_dir / f"{stem}_{i}{ext}"
        if not candidate.exists():
            return candidate
    raise HTTPException(409, "素材重名过多，请换一个名称")


def _asset_payload(path: Path, material_id: str | None = None) -> dict:
    mime, _ = mimetypes.guess_type(str(path))
    rel = path.relative_to(ASSETS_DIR).as_posix()
    return {
        "id": material_id or path.stem,
        "name": path.name,
        "type": "video" if path.suffix.lower() in VIDEO_EXTS else "image",
        "url": f"/assets-static/{rel}",
        "relativePath": rel,
        "path": str(path),
        "saved": True,
        "size": path.stat().st_size,
        "mime": mime or "",
    }


def _project_key(srt: str, audio: str = "") -> str:
    return f"{Path(srt or '').name}|{Path(audio or '').name}"


def _load_project_states() -> dict:
    if not PROJECT_STATE_FILE.exists():
        return {}
    try:
        return json.loads(PROJECT_STATE_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_project_states(states: dict) -> None:
    PROJECT_STATE_FILE.write_text(json.dumps(states, ensure_ascii=False, indent=2), encoding="utf-8")


def _save_project_state(srt: str, audio: str, segments: list[dict]) -> dict:
    key = _project_key(srt, audio)
    state_segments = []
    for seg in segments:
        materials = [_normalize_material(m) for m in seg.get("materials", [])]
        state_segments.append({
            "index": seg.get("index"),
            "autoName": seg.get("autoName", ""),
            "materials": materials,
        })
    states = _load_project_states()
    states[key] = {
        "srt": Path(srt).name,
        "audio": Path(audio).name if audio else "",
        "segments": state_segments,
    }
    _save_project_states(states)
    return states[key]


def _apply_project_state(segments: list[dict], srt: str, audio: str) -> None:
    state = _load_project_states().get(_project_key(srt, audio), {})
    saved_segments = {
        int(seg.get("index")): seg
        for seg in state.get("segments", [])
        if str(seg.get("index", "")).isdigit()
    }
    for seg in segments:
        saved = saved_segments.get(seg["index"])
        if not saved:
            continue
        if saved.get("autoName"):
            seg["autoName"] = saved["autoName"]
        seg["materials"] = [_normalize_material(m) for m in saved.get("materials", [])]


def _material_path_from_payload(material: dict) -> Path | None:
    raw_path = str(material.get("path") or "")
    if raw_path:
        candidate = Path(raw_path)
        if candidate.exists() and ASSETS_DIR.resolve() in candidate.resolve().parents:
            return candidate
    rel = str(material.get("relativePath") or "").replace("\\", "/").strip("/")
    if rel:
        candidate = (ASSETS_DIR / rel).resolve()
        if ASSETS_DIR.resolve() in candidate.parents and candidate.exists():
            return candidate
    saved_name = Path(str(material.get("name", ""))).name
    if saved_name:
        candidates = list(PROJECT_ASSETS_DIR.rglob(saved_name)) + [ASSETS_DIR / saved_name]
        for path in candidates:
            if path.exists():
                return path
    return None


def _normalize_material(material: dict) -> dict:
    path = _material_path_from_payload(material)
    saved_name = path.name if path else Path(str(material.get("name", ""))).name
    rel = path.relative_to(ASSETS_DIR).as_posix() if path else str(material.get("relativePath") or "")
    item = {
        "id": material.get("id") or (path.stem if path else str(uuid.uuid4())[:8]),
        "name": saved_name,
        "type": material.get("type") or ("video" if path and path.suffix.lower() in VIDEO_EXTS else "image"),
        "url": f"/assets-static/{rel}" if rel else material.get("url") or material.get("blobUrl") or "",
        "relativePath": rel,
        "path": str(path) if path and path.exists() else material.get("path", ""),
        "saved": bool(material.get("saved", True)),
    }
    if path and path.exists():
        item["size"] = path.stat().st_size
    return item


def _find_font_name() -> str:
    candidates = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return Path(path).stem
    return "Arial"


def _sec_to_ass_timecode(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _write_ass_file(path: Path, text: str, duration: float, width: int, height: int) -> None:
    clean_text = re.sub(r"<[^>]+>", "", text or "").replace("\n", r"\N")
    content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{_find_font_name()},48,&H00FFFFFF,&H00000000,&H99000000,0,0,0,0,100,100,0,0,1,3,1,2,60,60,90,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,{_sec_to_ass_timecode(duration)},Default,,0,0,0,,{clean_text}
"""
    path.write_text(content, encoding="utf-8")


def _ffmpeg_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", r"\:")


def _layout_positions(layout: str, width: int, height: int, count: int) -> tuple[int, int, list[tuple[int, int]]]:
    gap = 28
    if layout == "split_h" and count >= 2:
        cell_w, cell_h = 470, 620
        y = (height - cell_h) // 2 - 60
        return cell_w, cell_h, [(54, y), (width - cell_w - 54, y)]
    if layout == "top1_bottom2" and count >= 3:
        cell_w, cell_h = 420, 500
        top_y = 150
        bottom_y = top_y + cell_h + gap
        return cell_w, cell_h, [
            ((width - cell_w) // 2, top_y),
            ((width - cell_w * 2 - gap) // 2, bottom_y),
            ((width + gap) // 2, bottom_y),
        ]
    if layout == "grid_2x2" or count >= 4:
        cell_w, cell_h = 460, 540
        grid_w = cell_w * 2 + gap
        grid_h = cell_h * 2 + gap
        x = (width - grid_w) // 2
        y = (height - grid_h) // 2 - 60
        return cell_w, cell_h, [
            (x, y), (x + cell_w + gap, y),
            (x, y + cell_h + gap), (x + cell_w + gap, y + cell_h + gap),
        ]
    cell_w, cell_h = 760, 980
    return cell_w, cell_h, [((width - cell_w) // 2, (height - cell_h) // 2 - 80)]


def _run_ffmpeg(args: list[str], description: str) -> None:
    result = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if result.returncode != 0:
        msg = result.stderr.strip()[-800:] if result.stderr else "未知错误"
        raise HTTPException(500, f"{description}失败: {msg}")


def _render_segment_video(segment: dict, output_path: Path, ass_dir: Path, width: int = 1080, height: int = 1920, fps: int = 30) -> dict:
    duration = max(float(segment.get("duration") or 0), 0.5)
    materials = [_normalize_material(m) for m in segment.get("materials", [])]
    materials = [m for m in materials if m.get("path") and Path(m["path"]).exists()][:4]

    ass_path = ass_dir / f"{output_path.stem}.ass"
    _write_ass_file(ass_path, segment.get("text", ""), duration, width, height)

    inputs: list[str] = ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", f"color=c=0x111111:s={width}x{height}:r={fps}"]
    for material in materials:
        path = material["path"]
        if material.get("type") == "video":
            inputs += ["-stream_loop", "-1", "-t", f"{duration:.3f}", "-i", path]
        else:
            inputs += ["-loop", "1", "-t", f"{duration:.3f}", "-i", path]

    layout = (segment.get("plan") or {}).get("layout") or segment.get("layout") or "center"
    cell_w, cell_h, positions = _layout_positions(layout, width, height, len(materials))
    fade_dur = min(float((segment.get("plan") or {}).get("fadeDuration") or segment.get("fadeDuration") or 0.35), duration)
    stagger = float((segment.get("plan") or {}).get("stagger") or segment.get("stagger") or 0.3)

    filters = ["[0:v]format=rgba[base]"]
    prev = "base"
    for i, material in enumerate(materials):
        input_index = i + 1
        enter = min(i * stagger, max(duration - 0.05, 0))
        filters.append(
            f"[{input_index}:v]scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,"
            f"pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,format=rgba,fade=t=in:st={enter:.3f}:d={fade_dur:.3f}:alpha=1[m{i}]"
        )
        x, y = positions[i] if i < len(positions) else positions[-1]
        out = f"lay{i}"
        filters.append(f"[{prev}][m{i}]overlay=x={x}:y={y}:shortest=1[{out}]")
        prev = out

    filters.append(f"[{prev}]ass='{_ffmpeg_filter_path(ass_path)}',fps={fps},format=yuv420p[vout]")

    _run_ffmpeg([
        *inputs,
        "-filter_complex", ";".join(filters),
        "-map", "[vout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-an",
        str(output_path),
    ], f"渲染第{segment.get('index', '?')}段")

    return {"path": str(output_path), "duration": duration, "materials": materials}


def _render_preview_mp4(segment: dict, audio_name: str = "") -> dict:
    width, height, fps = 1080, 1920, 30
    duration = max(float(segment.get("duration") or 0), 0.5)
    materials = [_normalize_material(m) for m in segment.get("materials", [])]
    materials = [m for m in materials if m.get("path") and Path(m["path"]).exists()][:4]
    if not materials:
        raise HTTPException(400, "当前段没有可渲染的素材")

    preview_id = f"preview_{segment.get('index', 0)}_{uuid.uuid4().hex[:8]}"
    output_path = PREVIEW_DIR / f"{preview_id}.mp4"
    video_info = _render_segment_video(segment, output_path, PREVIEW_DIR, width, height, fps)

    audio_path = None
    output_with_audio = PREVIEW_DIR / f"{preview_id}_audio.mp4"
    if audio_name:
        candidate = _safe_existing_file(AUDIO_DIR, audio_name, {".mp3"})
        audio_path = candidate
        _run_ffmpeg([
            "-i", str(output_path),
            "-ss", f"{float(segment.get('start') or 0):.3f}", "-t", f"{duration:.3f}", "-i", str(candidate),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(output_with_audio),
        ], "真实预览音频合并")
        output_path = output_with_audio

    return {
        "ok": True,
        "url": f"/output-static/previews/{output_path.name}",
        "path": str(output_path),
        "duration": duration,
        "materials": video_info["materials"],
    }


def _concat_video_segments(segment_paths: list[Path], concat_file: Path, output_path: Path) -> None:
    concat_file.write_text(
        "".join(f"file '{path.resolve().as_posix()}'\n" for path in segment_paths),
        encoding="utf-8",
    )
    _run_ffmpeg([
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-c", "copy",
        str(output_path),
    ], "拼接视频段")


def _segments_from_request(srt_name: str, audio_name: str, request_segments: list[dict]) -> list[dict]:
    srt_path = _safe_existing_file(SRT_DIR, srt_name, {".srt"})
    parsed_segments = _parse_srt(srt_path.read_text(encoding="utf-8-sig"))
    _apply_project_state(parsed_segments, srt_path.name, audio_name)
    by_index = {
        int(seg.get("index")): seg
        for seg in request_segments
        if str(seg.get("index", "")).isdigit()
    }
    for seg in parsed_segments:
        incoming = by_index.get(seg["index"])
        if not incoming:
            continue
        seg["autoName"] = incoming.get("autoName") or seg["autoName"]
        seg["materials"] = [_normalize_material(m) for m in incoming.get("materials", [])]
        if incoming.get("plan"):
            seg["plan"] = incoming["plan"]
    _auto_plan(parsed_segments)
    for seg in parsed_segments:
        incoming = by_index.get(seg["index"])
        if incoming and incoming.get("plan"):
            seg["plan"].update(incoming["plan"])
    return [seg for seg in parsed_segments if float(seg.get("duration") or 0) > 0]


def _export_full_video(srt_name: str, audio_name: str, request_segments: list[dict]) -> dict:
    if audio_name:
        audio_path = _safe_existing_file(AUDIO_DIR, audio_name, {".mp3"})
    else:
        audio_path = None

    segments = _segments_from_request(srt_name, audio_name, request_segments)
    if not segments:
        raise HTTPException(400, "没有可导出的字幕段")

    export_id = f"export_{Path(srt_name).stem}_{uuid.uuid4().hex[:8]}"
    work_dir = OUTPUT_DIR / ".export_work" / export_id
    work_dir.mkdir(parents=True, exist_ok=True)
    final_path = EXPORT_DIR / f"{export_id}.mp4"
    video_only_path = work_dir / "video_only.mp4"

    segment_paths: list[Path] = []
    rendered_segments = []
    for seg in segments:
        seg_path = work_dir / f"seg_{int(seg['index']):03d}.mp4"
        info = _render_segment_video(seg, seg_path, work_dir)
        segment_paths.append(seg_path)
        rendered_segments.append({
            "index": seg["index"],
            "duration": info["duration"],
            "materialCount": len(info["materials"]),
        })

    _concat_video_segments(segment_paths, work_dir / "concat_v.txt", video_only_path)

    if audio_path:
        _run_ffmpeg([
            "-i", str(video_only_path),
            "-i", str(audio_path),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(final_path),
        ], "合并完整音频")
    else:
        _run_ffmpeg([
            "-i", str(video_only_path),
            "-c", "copy",
            "-movflags", "+faststart",
            str(final_path),
        ], "生成无音频成片")

    return {
        "ok": True,
        "url": f"/output-static/exports/{final_path.name}",
        "path": str(final_path),
        "size": final_path.stat().st_size,
        "segments": rendered_segments,
        "totalSegments": len(rendered_segments),
        "duration": round(sum(item["duration"] for item in rendered_segments), 3),
    }


@app.get("/api/assets/list")
def asset_list():
    result = []
    for f in sorted(ASSETS_DIR.rglob("*"), key=lambda x: x.name):
        if f.suffix.lower() in ASSET_EXTS:
            result.append(_asset_payload(f))
    return JSONResponse(result)


class SaveAsset(BaseModel):
    name: str
    data: str
    srt: str = ""
    audio: str = ""
    segmentIndex: int | None = None


@app.post("/api/assets/save")
def asset_save(body: SaveAsset):
    target_dir = None
    if body.segmentIndex and body.segmentIndex > 0:
        target_dir = _project_asset_dir(body.srt or LAST_PROJECT_CONTEXT.get("srt", "default"), body.audio or LAST_PROJECT_CONTEXT.get("audio", ""), body.segmentIndex)
    elif body.srt:
        target_dir = _project_asset_dir(body.srt, body.audio, 0)
    else:
        context_srt = LAST_PROJECT_CONTEXT.get("srt", "")
        context_audio = LAST_PROJECT_CONTEXT.get("audio", "")
        stem = Path(body.name).stem
        for seg in LAST_PROJECT_CONTEXT.get("segments", []):
            auto_name = seg.get("autoName", "")
            if stem == auto_name or stem.startswith(auto_name + "_"):
                target_dir = _project_asset_dir(context_srt or "default", context_audio, int(seg["index"]))
                break
    if target_dir is None:
        target_dir = _project_asset_dir("unassigned", "", 0)
    dest = _unique_asset_path(body.name, target_dir)
    dest.write_bytes(_decode_data_url(body.data))
    payload = _asset_payload(dest, str(uuid.uuid4())[:8])
    payload["ok"] = True
    return payload


# ---------------------------------------------------------------------------
# Online video search
# ---------------------------------------------------------------------------
class OnlineSearchRequest(BaseModel):
    text: str = ""
    srt: str = ""
    audio: str = ""
    segmentIndex: int | None = None
    limit: int = 12


class OnlineDownloadRequest(BaseModel):
    url: str
    name: str = ""
    provider: str = "online"
    sourceUrl: str = ""
    author: str = ""
    license: str = ""
    query: str = ""
    srt: str = ""
    audio: str = ""
    segmentIndex: int


# ---------------------------------------------------------------------------
# 统一项目加载（核心接口）
# ---------------------------------------------------------------------------
def _extract_keywords(text: str):
    cleaned = re.sub(r"[，。！？、；：\s\"''""'']", "|", text)
    cleaned = re.sub(r"\|+", "|", cleaned).strip("|")
    tokens = cleaned.split("|")
    return [t.strip() for t in tokens
            if 2 <= len(t.strip()) <= 10
            and not re.match(r"^\d+$", t.strip())
            and t.strip() not in STOP_WORDS][:4]


def _time_to_sec(ts: str) -> float:
    t, ms = ts.replace(",", ".").split(".")
    h, m, s = map(int, t.split(":"))
    return h * 3600 + m * 60 + s + int(ms or "0") / 1000


def _parse_srt(text: str):
    blocks = re.split(r"\n\s*\n", text.strip())
    result = []
    for bi, block in enumerate(blocks):
        lines = block.strip().split("\n")
        if len(lines) < 2:
            continue
        tl = next((l for l in lines if re.search(r"\d+:\d+:\d+[,.]\d+\s*-->\s*\d+:\d+:\d+[,.]\d+", l)), None)
        if not tl:
            continue
        m = re.match(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)", tl)
        if not m:
            continue
        start = _time_to_sec(m.group(1))
        end = _time_to_sec(m.group(2))
        text_content = " ".join(lines[lines.index(tl) + 1:]).strip()
        if not text_content:
            continue
        keywords = _extract_keywords(text_content)
        auto_name = keywords[0] if keywords else f"未命名_{bi + 1}"

        # 自动规划
        result.append({
            "index": bi + 1,
            "start": round(start, 3),
            "end": round(end, 3),
            "duration": round(end - start, 3),
            "text": text_content,
            "keywords": keywords,
            "autoName": auto_name,
            "materials": [],
            "plan": {},
        })
    return result


def _auto_plan(segments):
    """为每段自动规划布局和动效"""
    for i, seg in enumerate(segments):
        n = len(seg.get("materials", []))
        if n == 0:
            layout = "placeholder"
            anim = "none"
        elif n == 1:
            layout = "center"
            anim = "fade_in"
        elif n == 2:
            layout = "split_h"
            anim = "slide_left"
        elif n == 3:
            layout = "top1_bottom2"
            anim = "slide_up"
        else:
            layout = "grid_2x2"
            anim = "fade_in"

        stagger = round(max(0.3, seg["duration"] * 0.15 / max(n, 1)), 2)
        fade_dur = 0.35

        seg["plan"] = {
            "layout": layout,
            "animation": anim,
            "stagger": stagger,
            "fadeDuration": fade_dur,
        }


class ProjectLoadRequest(BaseModel):
    srt: str
    audio: str = ""


@app.post("/api/project/load")
def project_load(body: ProjectLoadRequest):
    global LAST_PROJECT_CONTEXT
    srt_path = _safe_existing_file(SRT_DIR, body.srt, {".srt"})

    audio_name = body.audio or ""
    audio_exists = False
    if audio_name:
        _safe_existing_file(AUDIO_DIR, audio_name, {".mp3"})
        audio_name = Path(audio_name).name
        audio_exists = True

    text = srt_path.read_text(encoding="utf-8-sig")
    segments = _parse_srt(text)
    _apply_project_state(segments, srt_path.name, audio_name)
    _auto_plan(segments)
    LAST_PROJECT_CONTEXT = {
        "srt": srt_path.name,
        "audio": audio_name,
        "segments": [{"index": seg["index"], "autoName": seg["autoName"]} for seg in segments],
    }

    return JSONResponse({
        "srt": body.srt,
        "srtStem": srt_path.stem,
        "audio": audio_name,
        "audioExists": audio_exists,
        "segments": segments,
        "total": len(segments),
    })


# ---------------------------------------------------------------------------
# 素材管理
# ---------------------------------------------------------------------------
class AddMaterial(BaseModel):
    name: str
    data: str
    srt: str = ""
    audio: str = ""


class ProjectSaveRequest(BaseModel):
    srt: str
    audio: str = ""
    segments: list[dict] = []


@app.post("/api/project/segment/{idx}/material")
def segment_add_material(idx: int, body: AddMaterial):
    """上传 base64 图片并直接存到 assets/"""
    if idx < 1:
        raise HTTPException(400, "段落编号不合法")
    if body.srt:
        _safe_existing_file(SRT_DIR, body.srt, {".srt"})
    if body.audio:
        _safe_existing_file(AUDIO_DIR, body.audio, {".mp3"})
    target_dir = _project_asset_dir(body.srt or "default", body.audio, idx)
    dest = _unique_asset_path(body.name, target_dir)
    dest.write_bytes(_decode_data_url(body.data))
    payload = _asset_payload(dest, str(uuid.uuid4())[:8])
    payload["ok"] = True
    payload["segmentIndex"] = idx
    payload.update(_segment_folder_payload(body.srt, body.audio, idx))
    return payload


@app.post("/api/project/segment/{idx}/folder")
def segment_folder(idx: int, body: ProjectLoadRequest):
    if idx < 1:
        raise HTTPException(400, "段落编号不合法")
    if body.srt:
        _safe_existing_file(SRT_DIR, body.srt, {".srt"})
    if body.audio:
        _safe_existing_file(AUDIO_DIR, body.audio, {".mp3"})
    return JSONResponse(_segment_folder_payload(body.srt, body.audio, idx))


@app.post("/api/project/segment/{idx}/open_folder")
def segment_open_folder(idx: int, body: ProjectLoadRequest):
    if idx < 1:
        raise HTTPException(400, "段落编号不合法")
    if body.srt:
        _safe_existing_file(SRT_DIR, body.srt, {".srt"})
    if body.audio:
        _safe_existing_file(AUDIO_DIR, body.audio, {".mp3"})
    payload = _segment_folder_payload(body.srt, body.audio, idx)
    explorer = shutil.which("explorer.exe") or "explorer.exe"
    subprocess.Popen([explorer, payload["folderPath"]])
    return JSONResponse(payload)


@app.post("/api/project/save")
def project_save(body: ProjectSaveRequest):
    srt_path = _safe_existing_file(SRT_DIR, body.srt, {".srt"})
    audio_name = ""
    if body.audio:
        audio_name = _safe_existing_file(AUDIO_DIR, body.audio, {".mp3"}).name
    state = _save_project_state(srt_path.name, audio_name, body.segments)
    return JSONResponse({"ok": True, "savedSegments": len(state.get("segments", []))})


# ---------------------------------------------------------------------------
# 渲染计划 JSON（不实际渲染）
# ---------------------------------------------------------------------------
class BuildPlanRequest(BaseModel):
    srt: str
    audio: str = ""
    segments: list[dict] = []


class PreviewRenderRequest(BaseModel):
    audio: str = ""
    segment: dict


class FullExportRequest(BaseModel):
    srt: str
    audio: str = ""
    segments: list[dict] = []


@app.post("/api/project/build_plan")
def build_plan(body: BuildPlanRequest):
    srt_path = _safe_existing_file(SRT_DIR, body.srt, {".srt"})
    audio_name = ""
    if body.audio:
        audio_path = _safe_existing_file(AUDIO_DIR, body.audio, {".mp3"})
        audio_name = audio_path.name

    text = srt_path.read_text(encoding="utf-8-sig")
    all_segments = _parse_srt(text)

    # 按用户上传的素材更新 segments
    for us in body.segments:
        for s in all_segments:
            if s["index"] == us.get("index"):
                s["materials"] = [_normalize_material(m) for m in us.get("materials", [])]

    _auto_plan(all_segments)

    # 构建 render_plan
    render_plan = []
    active_segments = [s for s in all_segments if s["materials"]]

    if active_segments:
        for s in active_segments:
            plan_item = {
                "index": s["index"],
                "start": s["start"],
                "end": s["end"],
                "duration": s["duration"],
                "text": s["text"],
                "layout": s["plan"]["layout"],
                "animation": s["plan"]["animation"],
                "materials": s["materials"],
                "stagger": s["plan"]["stagger"],
                "fadeDuration": s["plan"]["fadeDuration"],
            }
            render_plan.append(plan_item)

    return JSONResponse({
        "segments": all_segments,
        "renderPlan": render_plan,
        "total": len(render_plan),
        "srtStem": srt_path.stem,
        "audio": audio_name,
    })


@app.post("/api/export/preview")
def export_preview(body: PreviewRenderRequest):
    return JSONResponse(_render_preview_mp4(body.segment, body.audio))


@app.post("/api/export/full")
def export_full(body: FullExportRequest):
    return JSONResponse(_export_full_video(body.srt, body.audio, body.segments))


# ======================================================================
# v3 API 层 — 对接 plan_builder / renderer / slot_manager
# ======================================================================

from backend.plan_builder import RenderPlanBuilder
from backend.renderer import FFmpegRenderer
from backend.slot_manager import SegmentSlotManager

_v3_projects: dict[str, dict] = {}

_storage_path = ASSETS_DIR
_mgr = SegmentSlotManager(_storage_path)

_SEGMENTS_DIR = ASSETS_DIR / "segments"


def _restore_segment_assets(plan: dict) -> None:
    if not _SEGMENTS_DIR.exists():
        return
    segments = plan.get("segments", [])
    for seg in segments:
        meta = _mgr.read_segment_meta(seg)
        if meta.get("assets"):
            for a in meta["assets"]:
                path = a.get("path", "")
                if path:
                    try:
                        rel = Path(path).resolve().relative_to(ASSETS_DIR.resolve()).as_posix()
                        a["url"] = f"/assets-static/{rel}"
                    except ValueError:
                        pass
            seg["assets"] = meta["assets"]
            if seg["assets"]:
                builder = RenderPlanBuilder(
                    Path(SRT_DIR) / plan["srt_file"], plan["audio_file"], plan["project_id"]
                )
                builder.rebuild_segment(plan, seg["segment_id"])


class V3InitRequest(BaseModel):
    srt: str
    audio: str = ""


class V3UploadAssetRequest(BaseModel):
    data: str   # base64 data URL
    name: str


@app.post("/api/v3/project/init")
def v3_project_init(body: V3InitRequest):
    srt_path = _safe_existing_file(SRT_DIR, body.srt, {".srt"})
    audio_name = ""
    if body.audio:
        _safe_existing_file(AUDIO_DIR, body.audio, {".mp3"})
        audio_name = body.audio

    project_id = Path(body.srt).stem
    builder = RenderPlanBuilder(str(srt_path), audio_name, project_id)
    plan = builder.build_initial_plan()

    _restore_segment_assets(plan)

    _v3_projects[project_id] = plan

    return JSONResponse({
        "project_id": project_id,
        "srt": body.srt,
        "audio": audio_name,
        "total_segments": len(plan["segments"]),
        "segments": plan["segments"],
    })


@app.get("/api/v3/project/{project_id}/segments")
def v3_get_segments(project_id: str):
    plan = _v3_projects.get(project_id)
    if not plan:
        raise HTTPException(404, f"项目不存在: {project_id}")
    return JSONResponse(plan["segments"])


@app.get("/api/v3/project/{project_id}/segments/{segment_id}")
def v3_get_segment(project_id: str, segment_id: str):
    plan = _v3_projects.get(project_id)
    if not plan:
        raise HTTPException(404, f"项目不存在: {project_id}")
    for seg in plan["segments"]:
        if seg["segment_id"] == segment_id:
            return JSONResponse(seg)
    raise HTTPException(404, f"段不存在: {segment_id}")


@app.post("/api/v3/project/{project_id}/segments/{segment_id}/assets")
def v3_upload_asset(project_id: str, segment_id: str, body: V3UploadAssetRequest):
    plan = _v3_projects.get(project_id)
    if not plan:
        raise HTTPException(404, f"项目不存在: {project_id}")

    seg = None
    for s in plan["segments"]:
        if s["segment_id"] == segment_id:
            seg = s
            break
    if not seg:
        raise HTTPException(404, f"段不存在: {segment_id}")

    try:
        data_bytes = body.data
        if "," in body.data:
            data_bytes = body.data.split(",", 1)[1]
        file_data = base64.b64decode(data_bytes)
    except Exception as e:
        raise HTTPException(400, f"数据解码失败: {e}")

    asset = _mgr.save_asset(seg, file_data, body.name)
    seg.setdefault("assets", []).append(asset)

    builder = RenderPlanBuilder(
        Path(SRT_DIR) / plan["srt_file"], plan["audio_file"], project_id
    )
    builder.rebuild_segment(plan, segment_id)

    return JSONResponse({"ok": True, "asset": asset, "segment": seg})


@app.post("/api/v3/project/{project_id}/segments/{segment_id}/auto_plan")
def v3_auto_plan_segment(project_id: str, segment_id: str):
    plan = _v3_projects.get(project_id)
    if not plan:
        raise HTTPException(404, f"项目不存在: {project_id}")

    builder = RenderPlanBuilder(
        Path(SRT_DIR) / plan["srt_file"], plan["audio_file"], project_id
    )
    rebuilt = builder.rebuild_segment(plan, segment_id)
    if not rebuilt:
        raise HTTPException(404, f"段不存在: {segment_id}")

    return JSONResponse({"ok": True, "segment": rebuilt})


@app.get("/api/v3/project/{project_id}/render_plan")
def v3_get_render_plan(project_id: str):
    plan = _v3_projects.get(project_id)
    if not plan:
        raise HTTPException(404, f"项目不存在: {project_id}")
    return JSONResponse(plan)


@app.post("/api/v3/project/{project_id}/export/full")
def v3_export_full(project_id: str):
    plan = _v3_projects.get(project_id)
    if not plan:
        raise HTTPException(404, f"项目不存在: {project_id}")

    audio_name = plan.get("audio_file", "")
    audio_path = AUDIO_DIR / audio_name if audio_name else None
    if not audio_path or not audio_path.exists():
        raise HTTPException(400, f"音频文件不存在: {audio_name}")

    out_dir = OUTPUT_DIR / "v3_exports" / project_id
    renderer = FFmpegRenderer(plan, str(audio_path), out_dir)
    final = renderer.render_all()

    return JSONResponse({
        "project_id": project_id,
        "url": f"/output-static/v3_exports/{project_id}/final.mp4",
        "path": str(final),
        "duration": sum(float(s["duration"]) for s in plan["segments"]),
        "size": final.stat().st_size,
    })


app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

if __name__ == "__main__":
    import uvicorn
    print(f"字幕: {SRT_DIR}  ({len(_list_srt())} 个文件)")
    print(f"音频: {AUDIO_DIR}  ({len(_list_audio())} 个文件)")
    print(f"素材: {ASSETS_DIR}")
    print(f"前端: {FRONTEND_DIR}")
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
