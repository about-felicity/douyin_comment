import subprocess
from pathlib import Path


def run_ffmpeg(args: list[str], description: str = "") -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + args
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        msg = result.stderr.strip()[-500:] if result.stderr else ""
        raise RuntimeError(f"ffmpeg {description} 失败: {msg}")


def sec_to_ass_timecode(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ffmpeg_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


def escape_drawtext(text: str) -> str:
    return text.replace("'", "").replace("\\", "\\\\").replace(":", "\\:").replace("\n", " ")


def write_ass_file(path: Path, text: str, duration: float,
                  width: int, height: int, font_path: str, font_size: int = 48) -> None:
    import re
    clean_text = re.sub(r"<[^>]+>", "", text or "").replace("\n", "\\N")
    font_name = Path(font_path).stem
    end_ts = sec_to_ass_timecode(duration)
    content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2.5,1.5,2,40,40,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,{end_ts},Default,,0,0,0,,{clean_text}
"""
    path.write_text(content, encoding="utf-8")
