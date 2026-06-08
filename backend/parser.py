"""
SubtitleParser — SRT 字幕解析 + 关键词提取

输入：.srt 文件路径
输出：list[dict]
      每条: {index, start, end, duration, text, safe_text, keywords}

调用方式：
    parser = SubtitleParser(srt_path)
    segments = parser.parse()
"""
import re
from pathlib import Path


STOP_WORDS = {
    "的", "了", "是", "在", "我", "你", "他", "她", "它", "们", "这", "那",
    "吗", "呢", "啊", "吧", "嘛", "哦", "嗯", "哈", "呀", "哇", "哎", "喂",
    "嗨", "呵", "嘿", "哟", "么", "不", "就", "都", "也", "还", "又", "很",
    "太", "真", "好", "要", "会", "能", "去", "来", "看", "让", "把", "被",
    "给", "对", "和", "与", "或", "但", "而", "且", "所以", "因为", "如果",
    "虽然", "然后", "什么", "怎么", "怎样", "哪里", "哪个", "谁", "多少", "几",
    "一", "个", "些", "次", "种", "点", "下", "上", "里", "外", "中", "前",
    "后", "左", "右", "大", "小", "多", "少", "高", "低", "长", "短", "新",
    "旧", "可以", "就是", "这个", "那个", "这样", "那样", "已经", "非常", "比较",
    "还是", "没有", "知道", "觉得", "应该", "可能", "必须", "一定", "不用",
    "大家", "我们", "自己", "一下", "一点", "一个", "这种", "那种", "各种",
    "有些", "有的", "很多", "真的", "特别", "这里", "那里", "哪呢",
}

PUNCTUATION = re.compile(r"[，。！？、；：\s\"''""'']")


class SubtitleParser:

    def __init__(self, srt_path: str | Path):
        self.srt_path = Path(srt_path)
        self._segments: list[dict] = []

    # ------------------------------------------------------------------
    def parse(self) -> list[dict]:
        text = self.srt_path.read_text(encoding="utf-8-sig")
        blocks = re.split(r"\n\s*\n", text.strip())
        for bi, block in enumerate(blocks):
            lines = block.strip().split("\n")
            if len(lines) < 2:
                continue
            tl = self._find_time_line(lines)
            if not tl:
                continue
            m = re.match(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)", tl)
            if not m:
                continue
            start = self._time_to_sec(m.group(1))
            end = self._time_to_sec(m.group(2))
            text_content = " ".join(lines[lines.index(tl) + 1:]).strip()
            if not text_content:
                continue
            safe = self._safe_text(text_content)
            keywords = self._extract_keywords(text_content)
            self._segments.append({
                "index": bi + 1,
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(end - start, 3),
                "text": text_content,
                "safe_text": safe,
                "keywords": keywords,
            })
        return self._segments

    # ------------------------------------------------------------------
    def _find_time_line(self, lines: list[str]) -> str | None:
        return next(
            (l for l in lines
             if re.search(r"\d+:\d+:\d+[,.]\d+\s*-->\s*\d+:\d+:\d+[,.]\d+", l)),
            None,
        )

    # ------------------------------------------------------------------
    def _time_to_sec(self, ts: str) -> float:
        t, ms = ts.replace(",", ".").split(".")
        h, m, s = map(int, t.split(":"))
        return h * 3600 + m * 60 + s + int(ms or "0") / 1000

    # ------------------------------------------------------------------
    def _safe_text(self, text: str) -> str:
        return PUNCTUATION.sub("", text)

    # ------------------------------------------------------------------
    def _extract_keywords(self, text: str) -> list[str]:
        cleaned = PUNCTUATION.sub("|", text)
        cleaned = re.sub(r"\|+", "|", cleaned).strip("|")
        tokens = cleaned.split("|")
        return [
            t.strip() for t in tokens
            if 2 <= len(t.strip()) <= 10
            and not re.match(r"^\d+$", t.strip())
            and t.strip() not in STOP_WORDS
        ][:4]

    # ------------------------------------------------------------------
    @property
    def segments(self) -> list[dict]:
        return self._segments


if __name__ == "__main__":
    from backend.config import SRT_DIR
    srt = next(SRT_DIR.glob("1.srt"), None)
    if srt:
        parser = SubtitleParser(srt)
        result = parser.parse()
        print(f"解析 {srt.name}: {len(result)} 条字幕\n")
        for seg in result[:6]:
            print(f"  #{seg['index']:02d}  {seg['start']:.1f}-{seg['end']:.1f}s ({seg['duration']:.1f}s)")
            print(f"       text:      {seg['text'][:50]}")
            print(f"       safe_text: {seg['safe_text'][:50]}")
            print(f"       keywords:  {seg['keywords']}")
            print()
