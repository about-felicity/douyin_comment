"""工具全局配置。所有模块通过此文件约定路径与文件名。"""

from __future__ import annotations

from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = TOOL_ROOT.parent
OUTPUT_ROOT = TOOL_ROOT / "output"

# 每个任务目录内的标准文件名
RAW_FILE = "00_raw.json"
FILTERED_OUT_FILE = "00_filtered_out.json"
METADATA_FILE = "01_metadata.json"
REPORT_FILE_SUFFIX = "_数据报告.xlsx"
COMPARE_INPUT_FILE = "compare_input.json"
COMPARE_REPORT_FILE = "对比分析报告.xlsx"


def job_dir(keyword: str, *, job_id: str | None = None) -> Path:
    """单关键词工作目录。"""
    if job_id:
        return OUTPUT_ROOT / job_id / _safe(keyword)
    return OUTPUT_ROOT / _safe(keyword)


def pair_job_dir(keyword_a: str, keyword_b: str, *, job_id: str | None = None) -> Path:
    """双关键词对比任务根目录。"""
    name = f"{_safe(keyword_a)}_vs_{_safe(keyword_b)}"
    if job_id:
        return OUTPUT_ROOT / job_id
    return OUTPUT_ROOT / name


def _safe(text: str) -> str:
    import re

    return re.sub(r'[\\/:*?"<>|]', "_", text.strip())[:60] or "keyword"


def ensure_in_path() -> None:
    """将项目根目录加入 sys.path，便于调用 douyin_keyword_pipeline。"""
    import sys

    root = str(PROJECT_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    from project_paths import setup_sys_path

    setup_sys_path()
