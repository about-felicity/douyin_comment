"""
批量：抖音视频链接 → 下载 MP4 → 提取 MP3 → 语音转文字 → 导出表格

支持:
  - https://www.iesdouyin.com/share/video/{id}
  - https://www.douyin.com/video/{id}
  - https://v.douyin.com/xxx

不支持（会跳过并记入备注）:
  - 抖店/好物商品页 haohuo.jinritemai.com（不是视频）

依赖:
  pip install faster-whisper requests openpyxl
  系统安装 ffmpeg

用法:
  python batch_transcribe_links.py urls_batch.txt
  python batch_transcribe_links.py --url "https://www.iesdouyin.com/share/video/7609624066936802664"
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from project_paths import TRANSCRIBE_OUTPUT_DIR, URLS_BATCH_FILE, setup_sys_path

setup_sys_path()

from douyin_keyword_pipeline import (
    _default_compute_type,
    download_videos,
    extract_audio,
    transcribe_items,
)

OUTPUT_ROOT = TRANSCRIBE_OUTPUT_DIR
VIDEO_ID_RE = re.compile(
    r"(?:iesdouyin\.com/share/video/|douyin\.com/video/|/video/)(\d{10,})"
)
PRODUCT_RE = re.compile(r"jinritemai\.com|haohuo\.", re.I)

TABLE_COLUMNS = [
    "序号",
    "类型",
    "原始链接",
    "视频链接",
    "视频ID",
    "转写文本",
    "视频MP4",
    "音频MP3",
    "备注",
]


def _read_urls(path: Path | None, cli_urls: list[str]) -> list[str]:
    lines: list[str] = []
    if path and path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                lines.append(line)
    lines.extend(cli_urls)
    seen: set[str] = set()
    out: list[str] = []
    for u in lines:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _parse_url(url: str, index: int) -> dict:
    url = url.strip()
    if PRODUCT_RE.search(url):
        return {
            "序号": index,
            "类型": "商品页",
            "原始链接": url,
            "视频链接": "",
            "video_id": "",
            "link": "",
            "转写文本": "",
            "skip": True,
            "备注": "抖店商品链接，非视频，无法转写",
        }

    m = VIDEO_ID_RE.search(url)
    if not m:
        return {
            "序号": index,
            "类型": "未知",
            "原始链接": url,
            "视频链接": "",
            "video_id": "",
            "link": "",
            "转写文本": "",
            "skip": True,
            "备注": "无法识别为抖音视频链接",
        }

    vid = m.group(1)
    share = url if "http" in url else f"https://www.iesdouyin.com/share/video/{vid}"
    if "iesdouyin" not in share and "douyin.com" not in share:
        share = f"https://www.iesdouyin.com/share/video/{vid}"

    return {
        "序号": index,
        "类型": "视频",
        "原始链接": url,
        "视频链接": f"https://www.douyin.com/video/{vid}",
        "video_id": vid,
        "link": share,
        "转写文本": "",
        "skip": False,
        "备注": "",
    }


def _build_notes(item: dict) -> str:
    parts: list[str] = []
    if item.get("备注"):
        parts.append(item["备注"])
    if item.get("download_error"):
        parts.append(f"下载:{item['download_error']}")
    if item.get("audio_error"):
        parts.append(f"音频:{item['audio_error']}")
    if item.get("transcript_error"):
        parts.append(f"转写:{item['transcript_error']}")
    return "；".join(parts)


def export_results(items: list[dict], out_dir: Path, tag: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = re.sub(r'[\\/:*?"<>|]', "_", tag)[:40] or "batch"
    csv_path = out_dir / f"{safe}_{ts}.csv"
    json_path = out_dir / f"{safe}_{ts}.json"

    rows = []
    for item in items:
        rows.append(
            {
                "序号": item.get("序号"),
                "类型": item.get("类型"),
                "原始链接": item.get("原始链接", ""),
                "视频链接": item.get("视频链接", ""),
                "视频ID": item.get("video_id", ""),
                "转写文本": item.get("transcript", ""),
                "视频MP4": item.get("video_path", ""),
                "音频MP3": item.get("audio_path", ""),
                "备注": _build_notes(item),
            }
        )

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=TABLE_COLUMNS)
        w.writeheader()
        w.writerows(rows)

    json_path.write_text(
        json.dumps({"count": len(rows), "items": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    try:
        from openpyxl import Workbook

        xlsx_path = out_dir / f"{safe}_{ts}.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "转写结果"
        ws.append(TABLE_COLUMNS)
        for r in rows:
            ws.append([r[c] for c in TABLE_COLUMNS])
        wb.save(xlsx_path)
        print(f"Excel: {xlsx_path}")
        print(f"CSV:  {csv_path}")
        print(f"JSON: {json_path}")
        return xlsx_path
    except ImportError:
        print("提示: pip install openpyxl 可额外导出 xlsx")

    print(f"CSV:  {csv_path}")
    print(f"JSON: {json_path}")
    return csv_path


def run(args: argparse.Namespace) -> None:
    urls = _read_urls(args.input, args.url)
    if not urls:
        raise SystemExit("请提供链接文件或 --url")

    all_items = [_parse_url(u, i + 1) for i, u in enumerate(urls)]
    video_items = [x for x in all_items if not x.get("skip")]

    out_dir = (args.out or OUTPUT_ROOT / "batch").resolve()
    videos_dir = (args.videos_dir or out_dir / "videos").resolve()
    audio_dir = (args.audio_dir or out_dir / "audio").resolve()
    compute_type = args.compute_type or _default_compute_type(args.device)

    print("=" * 56)
    print("  批量链接语音转文字")
    print("=" * 56)
    print(f"  总链接: {len(all_items)}（视频 {len(video_items)}，跳过 {len(all_items) - len(video_items)}）")
    print(f"  输出:   {out_dir}")
    print(f"  模型:   {args.model} / {args.device}")
    print("=" * 56)

    t0 = time.time()
    if video_items:
        print("\n[1/3] 下载视频…")
        download_videos(video_items, videos_dir)

        print("\n[2/3] 提取音频 (ffmpeg)…")
        extract_audio(video_items, audio_dir)

        print("\n[3/3] 语音转文字 (faster-whisper)…")
        transcribe_items(
            video_items,
            model_size=args.model,
            device=args.device,
            compute_type=compute_type,
        )
        for v in video_items:
            v["转写文本"] = v.get("transcript", "")

    print("\n导出表格…")
    table = export_results(all_items, out_dir, args.tag or "链接转写")

    ok = sum(1 for x in video_items if x.get("transcript"))
    print("\n" + "=" * 56)
    print(f"  视频转写成功: {ok}/{len(video_items)}")
    print(f"  跳过(商品等): {len(all_items) - len(video_items)}")
    print(f"  耗时: {time.time() - t0:.1f} 秒")
    print(f"  结果: {table}")
    print("=" * 56)


def main():
    parser = argparse.ArgumentParser(description="批量抖音链接下载并语音转文字")
    parser.add_argument(
        "input",
        nargs="?",
        default=str(URLS_BATCH_FILE),
        help="链接列表文件，每行一个（默认 config/urls_batch.txt）",
    )
    parser.add_argument("--url", action="append", default=[], help="可多次指定单个链接")
    parser.add_argument("--out", type=Path, default=None, help="输出目录")
    parser.add_argument("--videos-dir", type=Path, default=None)
    parser.add_argument("--audio-dir", type=Path, default=None)
    parser.add_argument("--model", default="small", help="Whisper 模型，CPU 推荐 small")
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda"])
    parser.add_argument("--compute-type", default=None)
    parser.add_argument("--tag", default="链接转写", help="导出文件名前缀")
    args = parser.parse_args()
    if args.input:
        args.input = Path(args.input)
    try:
        run(args)
    except KeyboardInterrupt:
        print("\n已中断")
        sys.exit(130)


if __name__ == "__main__":
    main()
