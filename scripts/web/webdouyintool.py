import json
import re
import subprocess
import sys
import threading
from pathlib import Path

import openpyxl
from flask import Flask, Response, jsonify, render_template, request, send_file

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from project_paths import (
    AUDIO_DIR,
    DATA_DIR,
    ID_MAP_FILE,
    TEMPLATES_DIR,
    VIDEOS_DIR,
    setup_sys_path,
)

setup_sys_path()

from douyin_core import download_from_share, extract_fst_url

app = Flask(__name__, template_folder=str(TEMPLATES_DIR))

EXCEL_PATH = DATA_DIR / "洗发水链接(1).xlsx"
VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
MAP_FILE = ID_MAP_FILE

_short_to_real: dict[str, str] = {}


def _load_map():
    global _short_to_real
    if MAP_FILE.exists():
        try:
            _short_to_real = json.loads(MAP_FILE.read_text(encoding="utf-8"))
        except Exception:
            _short_to_real = {}


def _save_map():
    MAP_FILE.write_text(json.dumps(_short_to_real, ensure_ascii=False), encoding="utf-8")


_load_map()


def _parse_excel():
    wb = openpyxl.load_workbook(EXCEL_PATH)
    ws = wb.active
    videos = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row[1]:
            continue
        raw_text = str(row[1]).strip()
        share_url = extract_fst_url(raw_text)
        if not share_url:
            continue
        title = _extract_title(raw_text)
        short_id = share_url.rstrip("/").split("/")[-1]
        videos.append({
            "short_id": short_id,
            "title": title,
            "share_url": share_url,
            "raw_text": raw_text,
        })
    return videos


def _extract_title(text):
    before_url = re.split(r'\s*https?://', text, maxsplit=1)[0]
    bracket_match = re.search(r'看看【(.+?)的作品】(.+)', before_url)
    if bracket_match:
        author = bracket_match.group(1)
        content = bracket_match.group(2).strip().rstrip("，,。. #…")
        if content:
            return f"@{author} - {content[:40]}"
        return f"@{author} 的作品"
    before_url = re.sub(r'^\d+\.\d{2}\s*', '', before_url)
    before_url = before_url.strip()
    before_url = before_url.replace("复制打开抖音，看看", "").strip()
    if not before_url:
        return "无标题"
    if len(before_url) > 50:
        before_url = before_url[:50] + "..."
    return before_url


def _real_id(short_id):
    return _short_to_real.get(short_id, short_id)


def _video_path(short_id):
    real = _real_id(short_id)
    return VIDEOS_DIR / f"{real}.mp4"


def _video_exists(short_id):
    return _video_path(short_id).exists()


def _download_one(raw_text: str, short_id: str) -> dict:
    """下载单个视频，返回前端可用的条目。"""
    global _short_to_real
    saved_path = download_from_share(raw_text, VIDEOS_DIR)
    real_id = Path(saved_path).stem
    _short_to_real[short_id] = real_id
    _save_map()
    title = _extract_title(raw_text)
    return {
        "id": real_id,
        "short_id": short_id,
        "title": title,
        "downloaded": True,
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/videos")
def api_videos():
    videos = _parse_excel()
    result = []
    for v in videos:
        sid = v["short_id"]
        result.append({
            "id": _real_id(sid),
            "short_id": sid,
            "title": v["title"],
            "downloaded": _video_exists(sid),
        })
    return jsonify(result)


@app.route("/api/download_video/<short_id>", methods=["POST"])
def api_download_video(short_id):
    videos = _parse_excel()
    entry = next((v for v in videos if v["short_id"] == short_id), None)
    if not entry:
        return jsonify({"error": "视频不存在"}), 404
    if _video_exists(short_id):
        return jsonify({
            "id": _real_id(short_id),
            "short_id": short_id,
            "title": entry["title"],
            "downloaded": True,
        })
    try:
        return jsonify(_download_one(entry["raw_text"], short_id))
    except Exception as e:
        return jsonify({"error": f"下载失败: {e}"}), 500


@app.route("/api/video/<video_id>/stream")
def api_video_stream(video_id):
    path = VIDEOS_DIR / f"{video_id}.mp4"
    if not path.exists():
        return jsonify({"error": "视频尚未下载"}), 404
    return send_file(str(path), mimetype="video/mp4")


@app.route("/api/video/<video_id>/audio")
def api_video_audio(video_id):
    video_path = VIDEOS_DIR / f"{video_id}.mp4"
    if not video_path.exists():
        return jsonify({"error": "视频尚未下载"}), 404

    audio_path = AUDIO_DIR / f"{video_id}.mp3"
    if not audio_path.exists():
        try:
            cmd = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(video_path),
                "-vn", "-acodec", "libmp3lame", "-q:a", "2",
                str(audio_path),
            ]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                err_msg = result.stderr.strip()[-300:] if result.stderr else "未知错误"
                return jsonify({"error": f"音频提取失败: {err_msg}"}), 500
        except FileNotFoundError:
            return jsonify({"error": "服务器未安装 ffmpeg，无法提取音频"}), 500

    return send_file(
        str(audio_path),
        mimetype="audio/mpeg",
        as_attachment=True,
        download_name=f"{video_id}.mp3",
    )


_extra_videos: list[dict] = []
_extra_lock = threading.Lock()


@app.route("/api/add_video", methods=["POST"])
def api_add_video():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "请输入视频链接或分享文本"}), 400

    share_url = extract_fst_url(text)
    if not share_url:
        return jsonify({"error": "未识别到抖音链接"}), 400

    short_id = share_url.rstrip("/").split("/")[-1]

    try:
        entry = _download_one(text, short_id)
    except Exception as e:
        return jsonify({"error": f"下载失败: {e}"}), 500
    with _extra_lock:
        _extra_videos.append(entry)

    return jsonify(entry)


@app.route("/api/extra_videos")
def api_extra_videos():
    with _extra_lock:
        return jsonify(list(_extra_videos))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)
