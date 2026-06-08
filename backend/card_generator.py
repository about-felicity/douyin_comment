"""
VisualCardGenerator — 用 Pillow 生成信息卡 PNG

MVP 5 种 card_type：
  chapter_card       全屏章节标题 + 副标题 + 装饰线
  keyword_label_card  关键词彩色标签（4 色循环）
  elimination_card    淘汰动画卡（x→√ 或数字变化）
  result_card         结果显示卡（绿色✓ / 推荐列表）
  fallback_card       兜底纯色背景

调用方式：
    cg = VisualCardGenerator()
    path = cg.generate_png("chapter_card", {"title": "成分筛选"}, output_path)
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from backend.config import VIDEO_WIDTH, VIDEO_HEIGHT, DEFAULT_BG_COLOR, find_font

CARD_COLORS = {
    "bg": (16, 16, 20),           # #101014
    "surface": (30, 30, 42),      # #1e1e2a
    "accent": (79, 195, 247),     # #4fc3f7
    "green": (102, 187, 106),     # #66bb6a
    "orange": (255, 167, 38),     # #ffa726
    "red": (239, 83, 80),         # #ef5350
    "purple": (171, 71, 188),     # #ab47bc
    "white": (255, 255, 255),
    "muted": (136, 136, 136),     # #888
    "divider": (60, 60, 80),      # #3c3c50
}

KEYWORD_COLORS = [
    (79, 195, 247),     # cyan
    (255, 167, 38),     # orange
    (171, 71, 188),     # purple
    (102, 187, 106),    # green
]


class VisualCardGenerator:

    def __init__(self, font_path: str | None = None):
        self.font_path = font_path or find_font()
        self.width = VIDEO_WIDTH
        self.height = VIDEO_HEIGHT
        self._fonts: dict[int, ImageFont.FreeTypeFont] = {}

    # ------------------------------------------------------------------
    def generate_png(self, card_type: str, params: dict, output_path: Path) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGB", (self.width, self.height), CARD_COLORS["bg"])
        draw = ImageDraw.Draw(img)

        dispatch = {
            "chapter_card": self._chapter_card,
            "keyword_label_card": self._keyword_label_card,
            "elimination_card": self._elimination_card,
            "result_card": self._result_card,
            "fallback_card": self._fallback_card,
            "product_grid": self._fallback_card,
            "experiment_flow": self._fallback_card,
            "ingredient_warning_card": self._ingredient_warning_card,
            "concept_explainer": self._fallback_card,
        }
        method = dispatch.get(card_type, self._fallback_card)
        method(draw, params)
        img.save(str(output_path), "PNG")
        return output_path

    # ------------------------------------------------------------------
    # Fonts
    # ------------------------------------------------------------------
    def _font(self, size: int) -> ImageFont.FreeTypeFont:
        if size not in self._fonts:
            try:
                self._fonts[size] = ImageFont.truetype(self.font_path, size)
            except Exception:
                self._fonts[size] = ImageFont.load_default()
        return self._fonts[size]

    def _draw_text(self, draw: ImageDraw.Draw, xy: tuple[int, int], text: str,
                   size: int, color: tuple = (255, 255, 255), anchor: str = "mt"):
        font = self._font(size)
        # Pillow 高版本 anchor 从 xy 参数传入
        draw.text(xy, text, font=font, fill=color, anchor=anchor)

    def _draw_centered(self, draw: ImageDraw.Draw, y: int, text: str,
                       size: int, color: tuple = (255, 255, 255)):
        font = self._font(size)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        x = (self.width - tw) // 2
        draw.text((x, y), text, font=font, fill=color)

    def _text_width(self, text: str, size: int) -> int:
        font = self._font(size)
        bbox = ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), text, font=font)
        return bbox[2] - bbox[0]

    # ------------------------------------------------------------------
    # chapter_card
    # ------------------------------------------------------------------
    def _chapter_card(self, draw: ImageDraw.Draw, params: dict):
        title = params.get("title", "").strip()
        subtitle = params.get("subtitle", "").strip()

        # 背景色块
        draw.rectangle([0, 0, self.width, self.height], fill=CARD_COLORS["bg"])

        center_y = self.height // 2 - 60

        # 装饰线
        line_w = 280
        line_x = (self.width - line_w) // 2
        draw.line([(line_x, center_y - 50), (line_x + line_w, center_y - 50)],
                  fill=CARD_COLORS["accent"], width=3)

        # 标题
        if title:
            self._draw_centered(draw, center_y, title, 64, CARD_COLORS["white"])

        # 副标题
        if subtitle:
            self._draw_centered(draw, center_y + 80, subtitle, 28, CARD_COLORS["muted"])

        # 底部装饰线
        draw.line([(line_x, center_y + 140), (line_x + line_w, center_y + 140)],
                  fill=CARD_COLORS["divider"], width=1)

    # ------------------------------------------------------------------
    # keyword_label_card
    # ------------------------------------------------------------------
    def _keyword_label_card(self, draw: ImageDraw.Draw, params: dict):
        keyword = params.get("keyword", "")
        label_index = params.get("label_index", 1)
        color = KEYWORD_COLORS[(label_index - 1) % len(KEYWORD_COLORS)]

        # 半透明背景
        draw.rectangle([0, 0, self.width, self.height], fill=CARD_COLORS["bg"])

        # 圆角矩形卡片
        card_w = 360
        card_h = 200
        card_x = (self.width - card_w) // 2
        card_y = (self.height - card_h) // 2

        draw.rectangle([card_x, card_y, card_x + card_w, card_y + card_h],
                       fill=CARD_COLORS["surface"], outline=color, width=3)

        # 关键词文字
        if keyword:
            self._draw_centered(draw, card_y + 70, keyword, 48, color)

        # 编号标签
        idx_text = f"#{label_index}"
        self._draw_centered(draw, card_y + 140, idx_text, 20, CARD_COLORS["muted"])

    # ------------------------------------------------------------------
    # elimination_card
    # ------------------------------------------------------------------
    def _elimination_card(self, draw: ImageDraw.Draw, params: dict):
        title = params.get("title", "").strip()

        draw.rectangle([0, 0, self.width, self.height], fill=CARD_COLORS["bg"])

        # 标题
        if title:
            self._draw_centered(draw, 300, title, 48, CARD_COLORS["white"])

        # 装饰区：大号红×
        self._draw_centered(draw, 700, "✕", 120, CARD_COLORS["red"])

        # 说明文字
        self._draw_centered(draw, 900, "不通过 · 退出评测", 36, CARD_COLORS["muted"])

        # 底部装饰线
        line_w = 200
        line_x = (self.width - line_w) // 2
        draw.line([(line_x, 1050), (line_x + line_w, 1050)],
                  fill=CARD_COLORS["divider"], width=1)

    # ------------------------------------------------------------------
    # result_card
    # ------------------------------------------------------------------
    def _result_card(self, draw: ImageDraw.Draw, params: dict):
        title = params.get("title", "").strip()

        draw.rectangle([0, 0, self.width, self.height], fill=CARD_COLORS["bg"])

        if title:
            self._draw_centered(draw, 300, title, 48, CARD_COLORS["white"])

        # 绿色大对勾
        self._draw_centered(draw, 700, "✓", 120, CARD_COLORS["green"])

        # 说明文字
        self._draw_centered(draw, 900, "符合标准 · 推荐", 36, CARD_COLORS["muted"])

        line_w = 200
        line_x = (self.width - line_w) // 2
        draw.line([(line_x, 1050), (line_x + line_w, 1050)],
                  fill=CARD_COLORS["divider"], width=1)

    # ------------------------------------------------------------------
    # ingredient_warning_card
    # ------------------------------------------------------------------
    def _ingredient_warning_card(self, draw: ImageDraw.Draw, params: dict):
        title = params.get("title", "").strip()

        draw.rectangle([0, 0, self.width, self.height], fill=CARD_COLORS["bg"])

        # 警告标题
        self._draw_centered(draw, 200, "⚠", 80, CARD_COLORS["orange"])
        if title:
            self._draw_centered(draw, 350, title, 40, CARD_COLORS["white"])

        # 卡片网格
        items = params.get("items", ["MIT", "CMIT", "甲醛", "异噻唑啉酮"])
        cols = 2
        card_w = 400
        card_h = 200
        gap = 24
        grid_w = card_w * cols + gap * (cols - 1)
        start_x = (self.width - grid_w) // 2
        start_y = 500

        for i, item in enumerate(items[:4]):
            col, row = i % cols, i // cols
            cx = start_x + col * (card_w + gap)
            cy = start_y + row * (card_h + gap)
            color = KEYWORD_COLORS[i % len(KEYWORD_COLORS)]

            draw.rectangle([cx, cy, cx + card_w, cy + card_h],
                           fill=CARD_COLORS["surface"], outline=color, width=2)
            self._draw_centered(draw, cy + 80, item, 36, color)
            self._draw_centered(draw, cy + 140, "⚠ 易致敏", 22, CARD_COLORS["red"])

    # ------------------------------------------------------------------
    # fallback_card
    # ------------------------------------------------------------------
    def _fallback_card(self, draw: ImageDraw.Draw, params: dict):
        draw.rectangle([0, 0, self.width, self.height], fill=CARD_COLORS["bg"])

        # 简单的渐变效果：上下两条装饰线
        draw.line([(0, 500), (self.width, 500)], fill=CARD_COLORS["divider"], width=1)
        draw.line([(0, 1420), (self.width, 1420)], fill=CARD_COLORS["divider"], width=1)

        text = params.get("text", "")[:60]
        if text:
            # 多行处理
            lines = self._wrap_text(text, 48, self.width - 200)
            y = self.height // 2 - len(lines) * 30
            for line in lines:
                self._draw_centered(draw, y, line, 48, CARD_COLORS["white"])
                y += 60

    # ------------------------------------------------------------------
    # 文本换行
    # ------------------------------------------------------------------
    def _wrap_text(self, text: str, size: int, max_width: int) -> list[str]:
        font = self._font(size)
        lines: list[str] = []
        current = ""
        for ch in text:
            test = current + ch
            bbox = ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), test, font=font)
            tw = bbox[2] - bbox[0]
            if tw > max_width and current:
                lines.append(current)
                current = ch
            else:
                current = test
        if current:
            lines.append(current)
        return lines


# ---------------------------------------------------------------------------
# 独立测试
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile

    tmp = Path(tempfile.mkdtemp()) / "cards"
    tmp.mkdir(parents=True, exist_ok=True)
    cg = VisualCardGenerator()

    tests = [
        ("chapter_card", {"title": "成分筛选", "subtitle": "第一趴"}, "card_chapter.png"),
        ("keyword_label_card", {"keyword": "大油头", "label_index": 1}, "card_kw_1.png"),
        ("keyword_label_card", {"keyword": "稻草头", "label_index": 2}, "card_kw_2.png"),
        ("elimination_card", {"title": "筛掉一半样品"}, "card_elimination.png"),
        ("result_card", {"title": "9号·12号·14号·5号 刺激性较低"}, "card_result.png"),
        ("fallback_card", {"text": "接下来呢，我们就一起来看看"}, "card_fallback.png"),
        ("ingredient_warning_card",
         {"title": "四种易致敏防腐剂", "items": ["MIT", "CMIT", "甲醛", "异噻唑啉酮"]},
         "card_warning.png"),
    ]

    for card_type, params, fname in tests:
        path = cg.generate_png(card_type, params, tmp / fname)
        assert path.exists(), f"Missing: {fname}"
        size_kb = path.stat().st_size / 1024
        print(f"  ✅ {card_type:24s} → {fname:22s}  {size_kb:6.1f} KB")

    print(f"\n全部 {len(tests)} 张卡片生成完成: {tmp}")
    print("ALL TESTS PASSED")
