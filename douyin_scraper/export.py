"""导出 JSON / Excel。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


def _safe_name(text: str) -> str:
    return re.sub(r'[\\/:*?"<>| ]+', "_", text).strip()[:40] or "douyin"


def _cell_value(value: Any) -> str | int | float | bool:
    """将 list/dict 等转为 Excel 可写入的标量。"""
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def save_json(data: Any, path: Path | str) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def save_xlsx(
    videos: list[dict] | None = None,
    comments: list[dict] | None = None,
    path: Path | str | None = None,
    *,
    keyword: str = "",
) -> Path:
    try:
        import openpyxl
    except ImportError as exc:
        raise ImportError("导出 Excel 需要: pip install openpyxl") from exc

    out = Path(path) if path else Path("douyin_export.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    if videos:
        ws = wb.create_sheet("视频列表")
        headers = list(videos[0].keys())
        ws.append(headers)
        for row in videos:
            ws.append([_cell_value(row.get(h, "")) for h in headers])

    if comments:
        ws = wb.create_sheet("评论列表")
        headers = list(comments[0].keys())
        ws.append(headers)
        for row in comments:
            ws.append([_cell_value(row.get(h, "")) for h in headers])

    if not wb.sheetnames:
        ws = wb.create_sheet("空")
        ws.append(["无数据"])

    wb.save(out)
    return out


def default_output_dir(base: Path | None = None) -> Path:
    root = base or Path(__file__).resolve().parent.parent
    out = root / "outputs" / "douyin_scraper"
    out.mkdir(parents=True, exist_ok=True)
    return out


def auto_save(
    *,
    mode: str,
    videos: list[dict] | None = None,
    comments: list[dict] | None = None,
    full_data: dict | None = None,
    keyword: str = "",
    work_id: str = "",
) -> dict[str, Path]:
    """按模式自动保存到 outputs/douyin_scraper/。"""
    out_dir = default_output_dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    saved: dict[str, Path] = {}

    def _try_xlsx(**kwargs: Any) -> Path | None:
        try:
            return save_xlsx(**kwargs)
        except ImportError:
            return None

    if full_data is not None:
        name = _safe_name(work_id or full_data.get("video", {}).get("work_id", "video"))
        json_path = out_dir / f"{name}_完整数据_{stamp}.json"
        save_json(full_data, json_path)
        saved["json"] = json_path
        xlsx_path = _try_xlsx(
            videos=[full_data.get("video")] if full_data.get("video") else None,
            comments=full_data.get("comments"),
            path=out_dir / f"{name}_完整数据_{stamp}.xlsx",
        )
        if xlsx_path:
            saved["xlsx"] = xlsx_path
        return saved

    if videos:
        label = _safe_name(keyword or videos[0].get("work_id", "videos"))
        json_path = out_dir / f"{label}_{mode}_{stamp}.json"
        save_json(videos, json_path)
        saved["json"] = json_path
        xlsx_path = _try_xlsx(
            videos=videos,
            path=out_dir / f"{label}_{mode}_{stamp}.xlsx",
            keyword=keyword,
        )
        if xlsx_path:
            saved["xlsx"] = xlsx_path

    if comments and not videos:
        label = _safe_name(work_id or "comments")
        json_path = out_dir / f"{label}_评论_{stamp}.json"
        save_json(comments, json_path)
        saved["json"] = json_path
        xlsx_path = _try_xlsx(
            comments=comments,
            path=out_dir / f"{label}_评论_{stamp}.xlsx",
        )
        if xlsx_path:
            saved["xlsx"] = xlsx_path

    return saved


def save_search_comments(data: dict, out_dir: Path | None = None) -> dict[str, Path]:
    """保存「搜索 + 评论」结果。"""
    folder = out_dir or default_output_dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    keyword = _safe_name(data.get("keyword", "keyword"))
    saved: dict[str, Path] = {}

    json_path = folder / f"{keyword}_搜索评论_{stamp}.json"
    save_json(data, json_path)
    saved["json"] = json_path

    videos = data.get("videos") or []
    comments = data.get("all_comments") or []
    try:
        xlsx_path = folder / f"{keyword}_搜索评论_{stamp}.xlsx"
        save_xlsx(videos=videos or None, comments=comments or None, path=xlsx_path)
        saved["xlsx"] = xlsx_path
    except ImportError:
        pass
    except Exception as exc:
        print(f"Excel 导出跳过: {exc}")

    return saved
