"""
Web 集成 API：纯函数接口，无 HTTP 框架依赖，可直接嵌入 Flask/FastAPI。

示例 (Flask):
    from web_handlers import handle_analyze_request
    result = handle_analyze_request({"keywords": ["梵玢祛痘精华液", "祛痘精华液"]})
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from module_compare_agent import run_compare_agent
from module_compare_input import run_compare_input
from module_filter import run_filter
from module_report import run_report
from module_search import run_search
from run_pipeline import run as run_full_pipeline


def handle_search(body: dict[str, Any]) -> dict[str, Any]:
    """POST body: {"keyword": "...", "out_dir": "可选"}"""
    kw = body["keyword"]
    out = Path(body["out_dir"]) if body.get("out_dir") else None
    return run_search(kw, out)


def handle_filter(body: dict[str, Any]) -> dict[str, Any]:
    """POST body: {"keyword": "...", "raw_file": "可选", "out_dir": "可选"}"""
    raw = Path(body["raw_file"]) if body.get("raw_file") else None
    out = Path(body["out_dir"]) if body.get("out_dir") else None
    return run_filter(body["keyword"], raw, out)


def handle_report(body: dict[str, Any]) -> dict[str, Any]:
    """POST body: {"keyword": "...", "out_dir": "可选"}"""
    out = Path(body["out_dir"]) if body.get("out_dir") else None
    return run_report(body["keyword"], out)


def handle_compare_agent(body: dict[str, Any]) -> dict[str, Any]:
    """POST body: {"compare_input_file": "...", "out_dir": "可选"}"""
    inp = Path(body["compare_input_file"])
    out = Path(body["out_dir"]) if body.get("out_dir") else None
    return run_compare_agent(inp, out)


def handle_analyze_request(body: dict[str, Any]) -> dict[str, Any]:
    """
    一站式请求（推荐 Web 应用使用）。
    body:
      keywords: list[str]  长度 1 或 2
      skip_search: bool   默认 false
      job_id: str         可选
    """
    keywords = body.get("keywords") or [body["keyword"]]
    if len(keywords) > 2:
        return {"status": "error", "message": "最多2个关键词"}
    return run_full_pipeline(
        keywords,
        skip_search=bool(body.get("skip_search")),
        job_id=body.get("job_id"),
    )


def handle_status(job_dir: str) -> dict[str, Any]:
    """查询任务目录下已生成的文件。"""
    root = Path(job_dir)
    if not root.exists():
        return {"status": "error", "message": "目录不存在"}
    files = [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()]
    return {"status": "ok", "job_dir": job_dir, "files": sorted(files)}


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python web_handlers.py '{\"keywords\":[\"A\",\"B\"]}'")
        raise SystemExit(1)
    req = json.loads(sys.argv[1])
    print(json.dumps(handle_analyze_request(req), ensure_ascii=False, indent=2))
