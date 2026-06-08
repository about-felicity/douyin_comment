"""Cookie 加载与转换。"""

from __future__ import annotations

import json
from pathlib import Path


def load_cookies(path: Path | str | None) -> dict[str, str]:
    """支持 Playwright 列表格式或 name:value 字典。"""
    if not path:
        return {}
    cookie_path = Path(path)
    if not cookie_path.exists():
        return {}

    raw = json.loads(cookie_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return {
            item["name"]: item["value"]
            for item in raw
            if isinstance(item, dict) and item.get("name") and "value" in item
        }
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    return {}


def cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items())
