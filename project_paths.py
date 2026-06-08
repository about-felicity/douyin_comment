"""项目根目录与常用路径（整理后的统一入口）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 代码
CORE_DIR = ROOT / "core"
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = SCRIPTS_DIR / "pipeline"
ANALYSIS_SCRIPTS_DIR = SCRIPTS_DIR / "analysis"
SCRAPER_SCRIPTS_DIR = SCRIPTS_DIR / "scrapers"
WEB_SCRIPTS_DIR = SCRIPTS_DIR / "web"

# 配置与文档
CONFIG_DIR = ROOT / "config"
DOCS_DIR = ROOT / "docs"
DEBUG_DIR = ROOT / "debug"
DATA_DIR = ROOT / "data"
TEMPLATES_DIR = ROOT / "templates"

# 媒体资源
MEDIA_DIR = ROOT / "media"
VIDEOS_DIR = MEDIA_DIR / "videos"
AUDIO_DIR = MEDIA_DIR / "audio"
DOUYIN_AUDIO_DIR = MEDIA_DIR / "douyin_audio"
ASSETS_DIR = MEDIA_DIR / "assets"
SUBTITLES_DIR = MEDIA_DIR / "字幕文件"

# 输出
OUTPUTS_DIR = ROOT / "outputs"
PIPELINE_OUTPUT_DIR = OUTPUTS_DIR / "pipeline"
KUAIZI_OUTPUT_DIR = OUTPUTS_DIR / "kuaizi"
TRANSCRIBE_OUTPUT_DIR = OUTPUTS_DIR / "transcribe"
PRODUCT_ACCOUNT_STATS_DIR = OUTPUTS_DIR / "product_accounts"
VIDEO_EDITOR_OUTPUT_DIR = OUTPUTS_DIR / "video_editor"
DOUYIN_SCRAPER_OUTPUT_DIR = OUTPUTS_DIR / "douyin_scraper"

# 子项目（保持独立，路径不变）
TIKTOK_CRAWLER_DIR = ROOT / "TiktokDouyinCrawler"
ANALYSIS_TOOL_DIR = ROOT / "视频数据分析工具"
FRONTEND_DIR = ROOT / "video_frontend_project"
BACKEND_DIR = ROOT / "backend"

# 常用配置文件
DOUYIN_COOKIES_FILE = CONFIG_DIR / "douyin_cookies.json"
KUAIZI_COOKIES_FILE = CONFIG_DIR / "kuaizi_cookies.json"
URLS_BATCH_FILE = CONFIG_DIR / "urls_batch.txt"
DOUYIN_LINKS_JSON = CONFIG_DIR / "douyin_links.json"
DOUYIN_LINKS_TXT = CONFIG_DIR / "douyin_links.txt"
ID_MAP_FILE = CONFIG_DIR / "id_map.json"


def setup_sys_path() -> None:
    """把 core 与各 scripts 子目录加入 sys.path，便于互相导入。"""
    for folder in (
        ROOT,
        CORE_DIR,
        PIPELINE_SCRIPTS_DIR,
        ANALYSIS_SCRIPTS_DIR,
        SCRAPER_SCRIPTS_DIR,
        WEB_SCRIPTS_DIR,
    ):
        path = str(folder)
        if path not in sys.path:
            sys.path.insert(0, path)
