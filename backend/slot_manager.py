"""
SegmentSlotManager — 段槽位管理

功能：
  1. 创建项目目录
  2. 为每个字幕段创建独立素材目录
  3. 素材保存 + 自动命名
  4. 读写段 meta.json / 项目 meta.json

调用方式：
    mgr = SegmentSlotManager(project_dir)
    mgr.init_project("proj_001", "1.mp3", "1.srt")
    seg_dir = mgr.ensure_segment_dir(seg)
    asset = mgr.save_asset(seg, file_bytes, "IMG_001.png", keyword="大油头")
"""
import json
import re
import shutil
import time
import uuid
from pathlib import Path

from backend.config import IMAGE_EXTS, VIDEO_EXTS, AUDIO_EXTS, ASSETS_DIR

ALL_VALID_EXTS = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _sanitize_filename(name: str) -> str:
    name = re.sub(r"[^\w\u4e00-\u9fff.-]", "_", name, flags=re.UNICODE)
    name = name.strip("._")[:60]
    return name or "unnamed"


def _type_from_ext(ext: str) -> str:
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    return "unknown"


# ---------------------------------------------------------------------------
# SegmentSlotManager
# ---------------------------------------------------------------------------

class SegmentSlotManager:

    def __init__(self, project_dir: str | Path):
        self.project_dir = Path(project_dir)
        self._project_meta: dict | None = None

    # ------------------------------------------------------------------
    # 项目
    # ------------------------------------------------------------------

    def init_project(self, project_id: str, audio_file: str, srt_file: str) -> Path:
        self.project_dir = self.project_dir / project_id
        self.project_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            "project_id": project_id,
            "audio_file": audio_file,
            "srt_file": srt_file,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.write_project_meta(meta)
        return self.project_dir

    def read_project_meta(self) -> dict:
        if self._project_meta is not None:
            return self._project_meta
        meta_path = self.project_dir / "meta.json"
        if meta_path.exists():
            try:
                self._project_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._project_meta = {}
        else:
            self._project_meta = {}
        return self._project_meta

    def write_project_meta(self, meta: dict) -> None:
        self._project_meta = meta
        (self.project_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ------------------------------------------------------------------
    # 段目录
    # ------------------------------------------------------------------

    def ensure_segment_dir(self, seg: dict) -> Path:
        seg_dir = self._segment_path(seg)
        seg_dir.mkdir(parents=True, exist_ok=True)
        (seg_dir / "assets").mkdir(exist_ok=True)
        (seg_dir / "generated").mkdir(exist_ok=True)
        return seg_dir

    def _segment_path(self, seg: dict) -> Path:
        idx = int(seg.get("index", 0))
        safe_text = _sanitize_filename(seg.get("safe_text", "") or seg.get("text", ""))
        name = f"seg_{idx:03d}_{safe_text[:30]}"
        return self.project_dir / "segments" / name

    # ------------------------------------------------------------------
    # 素材保存
    # ------------------------------------------------------------------

    def save_asset(self, seg: dict, file_data: bytes, original_name: str,
                   keyword: str = "", role: str = "main_visual") -> dict:
        ext = Path(original_name).suffix.lower()
        if ext not in ALL_VALID_EXTS:
            raise ValueError(f"不支持的文件类型: {ext}")

        seg_dir = self.ensure_segment_dir(seg)
        assets_dir = seg_dir / "assets"

        existing = list(assets_dir.iterdir())
        asset_index = len([f for f in existing if f.is_file()]) + 1

        name = _sanitize_filename(Path(original_name).stem)
        if not name:
            name = "素材"
        dest = assets_dir / f"{name}{ext}"
        if dest.exists():
            dest = assets_dir / f"{name}_{uuid.uuid4().hex[:6]}{ext}"

        dest.write_bytes(file_data)

        asset_id = f"seg_{seg['index']:03d}_asset_{asset_index:03d}"
        rel_path = dest.resolve().relative_to(self.project_dir.resolve()).as_posix()
        asset_item = {
            "asset_id": asset_id,
            "segment_id": seg.get("segment_id", f"seg_{seg['index']:03d}"),
            "file": dest.name,
            "original_file": original_name,
            "type": _type_from_ext(ext),
            "tags": [keyword] if keyword else [],
            "role": role,
            "source": "user_upload",
            "path": str(dest.resolve()),
            "url": f"/assets-static/{rel_path}",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "selected": False,
            "metadata": {},
        }

        # 写入段 meta
        seg_meta = self.read_segment_meta(seg)
        assets_list = seg_meta.setdefault("assets", [])
        assets_list.append(asset_item)
        self._write_segment_meta(seg, seg_meta)

        return asset_item

    # ------------------------------------------------------------------
    # 段 meta.json
    # ------------------------------------------------------------------

    def read_segment_meta(self, seg: dict) -> dict:
        meta_path = self._segment_path(seg) / "meta.json"
        if meta_path.exists():
            try:
                return json.loads(meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
        return {}

    def write_segment_meta(self, seg: dict, meta_override: dict | None = None) -> None:
        data = meta_override if meta_override is not None else seg
        meta_path = self._segment_path(seg) / "meta.json"
        meta_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _write_segment_meta(self, seg: dict, meta: dict) -> None:
        meta_path = self._segment_path(seg) / "meta.json"
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # 素材查询 / 删除
    # ------------------------------------------------------------------

    def list_assets(self, seg: dict) -> list[dict]:
        meta = self.read_segment_meta(seg)
        return meta.get("assets", [])

    def delete_asset(self, seg: dict, asset_id: str) -> bool:
        meta = self.read_segment_meta(seg)
        assets: list = meta.get("assets", [])
        for i, a in enumerate(assets):
            if a.get("asset_id") == asset_id:
                file_path = Path(a["path"]) if a.get("path") else None
                assets.pop(i)
                self._write_segment_meta(seg, meta)
                if file_path and file_path.exists():
                    file_path.unlink()
                return True
        return False

    # ------------------------------------------------------------------
    # 缓存 / 导出目录
    # ------------------------------------------------------------------

    def cache_dir(self, seg: dict | None = None) -> Path:
        d = self.project_dir / "cache"
        if seg is not None:
            d = d / "segments"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def exports_dir(self) -> Path:
        d = self.project_dir / "exports"
        d.mkdir(parents=True, exist_ok=True)
        return d


# ---------------------------------------------------------------------------
# 独立测试
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile
    from backend.parser import SubtitleParser
    from backend.config import SRT_DIR

    srt = next(SRT_DIR.glob("1.srt"), None)
    if not srt:
        print("找不到 1.srt")
        exit(1)

    segments = SubtitleParser(srt).parse()
    print(f"解析到 {len(segments)} 条字幕\n")

    tmp = Path(tempfile.mkdtemp())
    projects_root = tmp / "output" / "projects"
    mgr = SegmentSlotManager(projects_root)

    # 1. 初始化项目
    mgr.init_project("test_001", "1.mp3", "1.srt")
    meta = mgr.read_project_meta()
    assert meta["project_id"] == "test_001"
    print("1. init_project OK")

    # 2. 创建段目录
    seg = segments[0]
    seg["segment_id"] = f"seg_{seg['index']:03d}"
    seg_dir = mgr.ensure_segment_dir(seg)
    assert seg_dir.exists()
    assert (seg_dir / "assets").exists()
    print(f"2. segment dir OK: {seg_dir.name}")

    # 3. 保存素材
    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    asset = mgr.save_asset(seg, fake_png, "IMG_001.png", keyword="大油头")
    assert asset["source"] == "user_upload"
    assert asset["type"] == "image"
    assert "大油头" in asset["file"]
    assert Path(asset["path"]).exists()
    print(f"3. save_asset OK: {asset['file']}")

    # 4. 列出素材
    assets = mgr.list_assets(seg)
    assert len(assets) == 1
    assert assets[0]["asset_id"] == asset["asset_id"]
    print(f"4. list_assets OK: {len(assets)} 个")

    # 5. 读取段 meta
    seg_meta = mgr.read_segment_meta(seg)
    assert len(seg_meta["assets"]) == 1
    print(f"5. segment meta OK: {seg_meta['assets'][0]['file']}")

    # 6. 删除素材
    ok = mgr.delete_asset(seg, asset["asset_id"])
    assert ok
    assert len(mgr.list_assets(seg)) == 0
    assert not Path(asset["path"]).exists()
    print("6. delete_asset OK")

    # 7. 缓存/导出目录
    cache = mgr.cache_dir()
    assert cache.exists()
    exports = mgr.exports_dir()
    assert exports.exists()
    print("7. cache/exports dir OK")

    print("\nALL TESTS PASSED")
