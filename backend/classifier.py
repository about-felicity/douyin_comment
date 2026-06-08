"""
VisualClassifier — 画面类型规则分类

输入：字幕文本 str
输出：
    {
        "visual_class": VisualClass,
        "pattern": Pattern,
        "confidence": float,
        "matched_signals": list[str],
        "reason": str,
    }

调用方式：
    c = VisualClassifier()
    result = c.classify("大油头，稻草头，头发塌，满地飘雪")
"""
import re

# ---------------------------------------------------------------------------
# 信号词表
# ---------------------------------------------------------------------------

CLASSIFICATION_RULES: list[dict] = [
    # 0. 章节标题 → 最高优先级，最先检查
    {"visual_class": "text_card",
     "pattern": "chapter_card",
     "signals": [
         "第一趴", "第二趴", "第三趴", "第四趴",
         "首先还是老规矩", "成分筛选", "刺激性检测", "功效测试",
         "注意看看", "小秘密",
     ],
     "short_text_only": True,   # 文本短才算是章节标题
     "max_length": 18,
     "confidence": 0.95,
    },
    # 1. 核心产品画面
    {"visual_class": "core_product_visual",
     "pattern": "product_grid",
     "signals": [
         "款洗发水", "17款", "9款", "8款", "剩下",
         "样品", "退出评测", "留下来", "全家福",
         "这8款", "这9款", "进行评测",
     ],
     "confidence": 0.90,
    },
    # 2. 核心数据/检测结果
    {"visual_class": "core_data_visual",
     "pattern": "result_card",
     "signals": [
         "成分表", "防腐剂", "二恶烷", "符合标准",
         "筛掉", "一半", "检测费", "沉淀",
         "刺激性越强", "相对较低", "刺激性较低",
         "显示大家都", "结果", "可以考虑这几款",
     ],
     "confidence": 0.88,
    },
    # 3. 实验/检测过程
    {"visual_class": "core_experiment_visual",
     "pattern": "experiment_flow",
     "signals": [
         "检测", "测试", "测定", "送去检测",
         "玉米醇溶蛋白", "吸油纸", "各洗半边头",
         "送去检测", "实验室", "仪器",
     ],
     "confidence": 0.85,
    },
    # 4. 关键词触发
    {"visual_class": "keyword_trigger_visual",
     "pattern": "keyword_cascade",
     "signals": [
         "谁是", "控油能力", "柔顺能力", "去屑能力", "蓬松能力",
         "大油头", "稻草头", "头发塌", "满头飘雪",
         "出油", "头屑", "塌发",
     ],
     "confidence": 0.90,
    },
    # 5. 章节标题（通用）— 优先级低于关键词触发
    {"visual_class": "text_card",
     "pattern": "chapter_card",
     "signals": [
         "首先", "接下来", "下面",
     ],
     "short_text_only": True,
     "max_length": 16,
     "confidence": 0.75,
    },
    # 6. 概念解释
    {"visual_class": "concept_explainer",
     "pattern": "concept_explainer",
     "signals": [
         "也就是", "也就是说", "什么意思", "什么叫",
         "而是", "因为", "变成", "导致",
     ],
     "confidence": 0.80,
    },
    # 7. 复用前面画面
    {"visual_class": "reuse_previous_visual",
     "pattern": "keyword_cascade",
     "signals": [
         "哪一种啊", "你是哪一种", "怎么样",
     ],
     "confidence": 0.70,
    },
    # 8. 氛围 / 过渡
    {"visual_class": "atmosphere_broll",
     "pattern": "atmosphere_background",
     "signals": [
         "小伙伴", "有没有", "可能会", "需求",
         "高兴", "一起来看看", "大家呼声",
         "老规矩", "教各位", "告诉大家",
         "注意看看", "买洗发水", "这里", "哪里",
         "时候", "生产过程中", "先退出",
     ],
     "confidence": 0.70,
    },
]

# ---------------------------------------------------------------------------
# 默认 pattern 映射
# ---------------------------------------------------------------------------

DEFAULT_PATTERN_BY_CLASS: dict[str, str] = {
    "core_product_visual": "product_grid",
    "core_data_visual": "result_card",
    "core_experiment_visual": "experiment_flow",
    "keyword_trigger_visual": "keyword_cascade",
    "text_card": "chapter_card",
    "concept_explainer": "concept_explainer",
    "reuse_previous_visual": "keyword_cascade",
    "atmosphere_broll": "atmosphere_background",
    "fallback_background": "fallback_background",
}


# ---------------------------------------------------------------------------
# VisualClassifier
# ---------------------------------------------------------------------------

class VisualClassifier:

    def classify(self, text: str) -> dict:
        clean = re.sub(r"[\s，。！？、；：\"'']+", "", text)

        for rule in CLASSIFICATION_RULES:
            if not self._match(clean, rule):
                continue
            visual_class = rule["visual_class"]
            pattern = rule.get("pattern") or DEFAULT_PATTERN_BY_CLASS.get(visual_class, "fallback_background")
            matched = [s for s in rule["signals"] if s in clean]
            return {
                "visual_class": visual_class,
                "pattern": pattern,
                "confidence": rule.get("confidence", 0.8),
                "matched_signals": matched,
                "reason": f"匹配信号: {', '.join(matched[:4])}",
            }

        return {
            "visual_class": "fallback_background",
            "pattern": "fallback_background",
            "confidence": 0.5,
            "matched_signals": [],
            "reason": "无匹配规则，兜底",
        }

    # ------------------------------------------------------------------
    def _match(self, text: str, rule: dict) -> bool:
        if rule.get("short_text_only") and len(text) > rule.get("max_length", 20):
            return False
        return any(s in text for s in rule["signals"])


# ---------------------------------------------------------------------------
# 独立测试
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    from backend.parser import SubtitleParser
    from backend.config import SRT_DIR

    srt = next(SRT_DIR.glob("1.srt"), None)
    if not srt:
        print("找不到 1.srt")
        exit(1)

    segments = SubtitleParser(srt).parse()
    classifier = VisualClassifier()

    stats: dict[str, int] = {}
    for seg in segments:
        r = classifier.classify(seg["text"])
        vc = r["visual_class"]
        stats[vc] = stats.get(vc, 0) + 1
        print(
            f"  #{seg['index']:02d}  [{vc:28s}]  {r['pattern']:24s}  "
            f"{seg['text'][:55]}"
        )

    print(f"\n统计: {stats}")
