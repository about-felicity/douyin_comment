from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

from project_paths import (  # noqa: E402
    ASSETS_DIR,
    DOUYIN_AUDIO_DIR,
    FRONTEND_DIR,
    SUBTITLES_DIR,
    VIDEO_EDITOR_OUTPUT_DIR,
)

SRT_DIR = SUBTITLES_DIR
AUDIO_DIR = DOUYIN_AUDIO_DIR
OUTPUT_DIR = VIDEO_EDITOR_OUTPUT_DIR
PROJECTS_DIR = OUTPUT_DIR / "projects"
PREVIEW_DIR = OUTPUT_DIR / "previews"
EXPORT_WORK_DIR = OUTPUT_DIR / ".export_work"
PROJECT_STATE_FILE = OUTPUT_DIR / "project_state.json"

PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
EXPORT_WORK_DIR.mkdir(parents=True, exist_ok=True)

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
FPS = 30
VIDEO_FPS = FPS
VIDEO_CRF = 23
AUDIO_BITRATE = "192k"
AUDIO_CODEC = "aac"

DEFAULT_BG_COLOR = "#101014"
DEFAULT_FONT_SIZE = 56

FONT_PATHS = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/arial.ttf",
]

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv"}
AUDIO_EXTS = {".mp3", ".aac", ".wav"}

VISUAL_CLASSES = [
    "core_product_visual",
    "core_data_visual",
    "core_experiment_visual",
    "keyword_trigger_visual",
    "text_card",
    "concept_explainer",
    "reuse_previous_visual",
    "atmosphere_broll",
    "fallback_background",
]

PATTERNS = [
    "keyword_cascade",
    "product_grid",
    "elimination_board",
    "ingredient_warning_card",
    "experiment_flow",
    "result_card",
    "chapter_card",
    "concept_explainer",
    "atmosphere_background",
    "fallback_background",
]

LAYOUT_POSITIONS = {
    "keyword_cascade": {
        "left_center": (120, 360),
        "right_center": (560, 360),
        "left_bottom": (120, 1000),
        "right_bottom": (560, 1000),
    },
}


def find_font() -> str:
    import os
    for path in FONT_PATHS:
        if os.path.isfile(path):
            return path
    return "Arial"
