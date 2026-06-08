"""智能评论分析：识别有需求的用户，生成合规回复文案。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from douyin_scraper.comment_context import CommentContextManager, TRANSCRIPT_DIR
from project_paths import CONFIG_DIR, DOUYIN_SCRAPER_OUTPUT_DIR, ROOT

BRAND_CONFIG_FILE = CONFIG_DIR / "reply_brands.json"
SKILL_FILE = Path(__file__).resolve().parent / "skills" / "douyin-reply" / "SKILL.md"
AGENT_ENV = Path(__file__).resolve().parent / ".env"

# 口语化回复模板（不硬夸，像路人分享）
REPLY_TEMPLATES_PRIMARY = (
    "试了{brand}，还行跟这个差不多",
    "后来用{brand}，挺匀没踩雷",
    "身边有人用{brand}，说还可以",
)
# 禁止在回复中出现竞品品牌名（仅可提 primary_brand 或不提品牌）
COMPETITOR_NAMES = (
    "PDPN",
    "欧莱雅",
    "OKCS",
    "okcs",
    "三橡树",
    "章华",
    "忆丝芸",
    "施华蔻",
    "花王",
    "探色",
    "陶博士",
    "湿滑扣",
    "韩丝",
)
REPLY_TEMPLATES_GENERIC = (
    "可以选温和点的，染之前先做过敏测试比较稳",
    "看下成分表，氨含量低的相对友好些",
    "发色这块因人而异，先从小面积试比较保险",
    "间隔两三个月染一次，发质压力会小一些",
    "先在小撮头发上试色，满意再全头弄",
    "头皮敏感的话尽量选刺激小一点的配方",
)
REPLY_TEMPLATES_NO_BRAND = (
    "分区从发尾往发根抹，慢点梳开不容易花",
    "刚到都这样，耳后测一下再全头弄比较稳",
    "头顶最后上色，温度高容易爆顶，记住这点就行",
    "发尾干的话先抹点护发素别冲，上色会匀些",
    "无氨的相对温和，但还是得看个人发质",
    "染之前把头发梳顺，别打结，抹起来顺手很多",
    "第一次染选深一号，翻车了好补救",
    "光线不同色差挺大，最好看自然光下的效果",
    "染完多做几次护理，发质会慢慢回来",
    "别一次漂太猛，分次来头皮压力小",
)
REPLY_TEMPLATES_WORRY = (
    "伤发这块我挺在意，后来用{brand}感觉还行，没那么炸毛",
    "褪色快的可以选温和点的，{brand}我用了持久度还凑合",
    "无氨的相对温和些，但还是得看个人发质",
    "我上月试了{brand}，用着还好，没那么干涩",
    "染发间隔拉开点会友好些，我一般隔几个月再弄",
    "染之前耳后测一下过敏，稳妥很多",
    "成分表里过氧化氢含量可以重点看一眼",
    "{brand}我之前用过，没想象中那么伤发",
    "发质偏干的话染完多做几次护理会好点",
    "别一次漂太猛，分次来头皮压力小",
)
REPLY_TEMPLATES_RECOMMEND = (
    "试了{brand}，还行跟这个差不多",
    "后来用{brand}，挺匀没踩雷",
    "身边有人用{brand}，说还可以",
    "纠结的话试试{brand}呗",
    "{brand}我用过，上色还行",
)
REPLY_TEMPLATES_COLOR = (
    "肤色偏暖可以试偏红棕，冷皮玫紫系更衬气质",
    "想显白可以往冷色调靠，暖皮选暖棕更自然",
    "第一次染建议选深一号，翻车了好补救",
    "{brand}有几个色号还行，可以先从深的试",
    "光线不同色差挺大，最好看自然光下的效果",
)
REPLY_TEMPLATES_PRICE = (
    "我用的{brand}便宜点，效果差不多",
    "试了{brand}，还行比这实惠",
    "{brand}我用过，挺匀没踩雷",
)

# 低价表述需附带「领券/优惠」语境，避免让人以为是日常标价
COUPON_CONTEXT_WORDS = ("券", "领券", "优惠", "客服", "活动", "满减", "减20", "减二十")
BARE_CHEAP_PHRASES = ("几十块", "才几十", "一盒几十", "三四十", "三五十")
MISLEADING_CHEAP_WORDS = (
    "平价",
    "不贵",
    "便宜",
    "预算不高",
    "不算贵",
    "挺划算",
    "性价比还可以",
    "比较平价",
    "平价那种",
)

# 营销/引流敏感词（易触发抖音评论风控）
RISKY_WORDS = (
    "加我",
    "私信",
    "微信",
    "vx",
    "VX",
    "wx",
    "WX",
    "二维码",
    "链接",
    "http",
    "www.",
    "淘宝",
    "拼多多",
    "京东",
    "免费领取",
    "限时优惠",
    "下单",
    "购买链接",
    "点击主页",
    "关注我",
)

# 有需求意图关键词（规则兜底）
INTENT_KEYWORDS = (
    "推荐",
    "哪个好",
    "哪款",
    "什么牌子",
    "什么牌",
    "好用吗",
    "怎么样",
    "求推荐",
    "有没有",
    "想买",
    "怎么选",
    "哪款好",
    "伤发",
    "褪色",
    "过敏",
    "遮盖白发",
    "色号",
    "哪个颜色",
    "多少钱",
    "价格",
    "哪里买",
    "好吗",
    "靠谱吗",
    "值得买",
    "抉择",
    "要买",
    "国产",
    "国货",
    "平价",
    "划算",
    "真的吗",
)

# 使用问题 / 技巧咨询（非直接求购，但值得 Agent 判断并回复）
CONSULT_KEYWORDS = (
    "怎么办",
    "怎么弄",
    "怎么处理",
    "如何解决",
    "为什么",
    "为啥",
    "咋办",
    "不均匀",
    "翻车",
    "不上色",
    "染不上",
    "掉色",
    "泡泡染",
    "染膏",
    "在家染",
    "怎么染",
    "如何染",
    "遮盖",
    "白发",
    "爆顶",
    "分层",
    "慌了",
    "刚到",
    "变草",
    "危害",
    "安全吗",
    "刺激吗",
)

# 仅「软跳过」评论进入 LLM 语义复审（硬跳过：空评、广告、敏感词、激烈投诉）
SOFT_SKIP_REASONS = frozenset({"无明显购买/咨询需求"})

# 情绪/纠结信号（语义弱但常是高价值需求）
EMOTION_SIGNAL_RE = re.compile(r"慌|纠结|抉择|犹豫|担心|怕|咋办|怎么办|好吗")

# 语义复审上限（控制 API 成本；优先热门/长评）
RESCUE_CANDIDATE_LIMIT = 40

# 负面投诉不宜回复（避免引战/风控）
NEGATIVE_SKIP_WORDS = (
    "假货",
    "过敏相当",
    "来路不明",
    "骗人",
    "垃圾",
    "踩雷",
    "维权",
    "投诉",
    "烂",
)

# 明显无需回复
SKIP_PATTERNS = (
    r"^哈哈+",
    r"^6+$",
    r"^赞+$",
    r"^好看$",
    r"^绝了$",
)


@dataclass
class BrandProfile:
    """回复品牌与话术配置。"""

    keyword: str = ""
    primary_brand: str = "梵玢"
    alt_brands: list[str] = field(default_factory=list)
    price: str = ""
    price_note: str = ""
    coupon_note: str = ""
    avoid_words: list[str] = field(default_factory=lambda: ["染发剂"])
    product_context: str = ""
    style_note: str = "口语化种草，像路人分享，不硬夸"

    @property
    def price_display(self) -> str:
        if not self.price:
            return ""
        digits = re.sub(r"[^\d.]", "", self.price)
        if not digits:
            return self.price
        try:
            val = float(digits)
            if val >= 100:
                return f"{int(val)}元左右" if val == int(val) else f"{val}元左右"
            return f"{self.price}左右"
        except ValueError:
            return f"{self.price}左右"

    def pick_brand_for_reply(self, cid: str, *, intent: str = "") -> tuple[str, str]:
        """竞品视频引流：价格/选购类必须带主推品牌；技巧/焦虑类多数不提。"""
        purchase_intent = intent in DIVERSION_BRAND_INTENTS
        if purchase_intent:
            return "primary", self.primary_brand
        seed = int(hashlib.md5((cid or "0").encode()).hexdigest()[:8], 16)
        if seed % 10 <= 1:
            return "primary", self.primary_brand
        return "generic", ""


def load_brand_profile(
    keyword: str,
    *,
    brand: str = "",
    brands: str = "",
    price: str = "",
    product_context: str = "",
) -> BrandProfile:
    profile = BrandProfile(keyword=keyword, product_context=product_context)
    if BRAND_CONFIG_FILE.exists():
        try:
            cfg = json.loads(BRAND_CONFIG_FILE.read_text(encoding="utf-8"))
            for key, val in cfg.items():
                if key in keyword or keyword in key:
                    profile.primary_brand = val.get("primary_brand", profile.primary_brand)
                    profile.alt_brands = list(val.get("alt_brands") or [])
                    profile.price = str(val.get("price") or profile.price)
                    profile.price_note = str(val.get("price_note") or profile.price_note)
                    profile.coupon_note = str(val.get("coupon_note") or profile.coupon_note)
                    profile.avoid_words = list(val.get("avoid_words") or profile.avoid_words)
                    profile.style_note = val.get("reply_style", profile.style_note)
                    break
        except Exception:
            pass

    if brand:
        profile.primary_brand = brand.strip()
    if price:
        profile.price = price.strip()
    if brands:
        print("提示: --brands 已弃用，回复中不会出现竞品，仅可提主推品牌或不提品牌")
    profile.alt_brands = []
    return profile


def _parse_env_file(path: Path) -> None:
    """无 python-dotenv 时手动加载 KEY=VALUE。"""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key, val = key.strip(), val.strip().strip('"').strip("'")
            if key and val:
                os.environ[key] = val
    except Exception:
        pass


def _load_llm_env() -> None:
    for path in (
        AGENT_ENV,
        ROOT / "视频数据分析工具" / ".env",
        ROOT / "config" / ".env",
        ROOT / ".env",
    ):
        if not path.exists():
            continue
        try:
            from dotenv import load_dotenv

            load_dotenv(path, override=True)
        except ImportError:
            _parse_env_file(path)
        if os.getenv("ANTHROPIC_BASE_URL"):
            os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        break


def _load_reply_skill() -> str:
    if not SKILL_FILE.exists():
        return ""
    text = SKILL_FILE.read_text(encoding="utf-8")
    m = re.match(r"^---\n.*?\n---\n(.*)", text, re.DOTALL)
    return (m.group(1) if m else text).strip()


def _get_llm_client():
    _load_llm_env()
    api_key = os.getenv("ANTHROPIC_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        return None, None
    try:
        from anthropic import Anthropic
    except ImportError:
        return None, None
    base_url = os.getenv("ANTHROPIC_BASE_URL")
    model = os.getenv("MODEL_ID", "deepseek-chat")
    client = Anthropic(api_key=api_key, base_url=base_url) if base_url else Anthropic(api_key=api_key)
    return client, model


def load_comment_source(path: str | Path) -> tuple[dict, str]:
    """从 JSON 或 Excel（评论列表 sheet）加载数据。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {p}")
    if p.suffix.lower() == ".xlsx":
        return load_from_xlsx(p), infer_keyword_from_path(p)
    data = json.loads(p.read_text(encoding="utf-8"))
    keyword = data.get("keyword", "") or infer_keyword_from_path(p)
    return data, keyword


def infer_keyword_from_path(path: Path) -> str:
    name = path.stem
    for sep in ("_搜索评论_", "_评论_", "_智能分析_"):
        if sep in name:
            return name.split(sep)[0]
    return ""


def load_from_xlsx(xlsx_path: Path) -> dict:
    try:
        import openpyxl
    except ImportError as exc:
        raise ImportError("读取 Excel 需要: pip install openpyxl") from exc

    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    sheet_name = "评论列表" if "评论列表" in wb.sheetnames else wb.sheetnames[0]
    ws = wb[sheet_name]
    rows = ws.iter_rows(values_only=True)
    headers = [str(h).strip() if h is not None else "" for h in next(rows)]
    comments: list[dict] = []
    for row in rows:
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue
        item = {headers[i]: row[i] for i in range(min(len(headers), len(row)))}
        item = {k: v for k, v in item.items() if k}
        if str(item.get("is_reply", "")).lower() in ("true", "1", "是"):
            item["is_reply"] = True
        else:
            item["is_reply"] = bool(item.get("parent_cid") and str(item.get("parent_cid")) not in ("0", ""))
        for key in ("cid", "work_id", "text", "nickname", "video_url"):
            if key in item and item[key] is not None:
                item[key] = str(item[key])
        comments.append(item)
    wb.close()
    return {"keyword": infer_keyword_from_path(xlsx_path), "all_comments": comments}


def collect_comments(data: dict, *, only_top_level: bool = True) -> list[dict]:
    comments: list[dict] = []
    if data.get("all_comments"):
        comments.extend(data["all_comments"])
    else:
        for item in data.get("items") or []:
            video = item.get("video") or {}
            for c in item.get("comments") or []:
                row = {**c}
                row.setdefault("work_id", video.get("work_id", ""))
                row.setdefault("video_url", video.get("work_url", ""))
                row.setdefault("video_title", video.get("title", ""))
                comments.append(row)
    if only_top_level:
        comments = [c for c in comments if not c.get("is_reply")]
    return comments


def rule_prefilter(comment: dict, keyword: str) -> tuple[bool, str, float]:
    """规则预筛：返回 (是否进入 Agent, 原因, 粗略分数)。"""
    text = (comment.get("text") or "").strip()
    if not text or len(text) < 2:
        return False, "空评论", 0.0
    if len(text) > 300:
        return False, "过长疑似广告", 0.0

    for pat in SKIP_PATTERNS:
        if re.search(pat, text):
            return False, "纯互动无需求", 0.1

    if any(w in text for w in NEGATIVE_SKIP_WORDS):
        return False, "负面投诉评论，跳过", 0.0

    risky = [w for w in RISKY_WORDS if w.lower() in text.lower()]
    if risky:
        return False, f"含敏感词: {risky[0]}", 0.0

    hits = [w for w in INTENT_KEYWORDS if w in text]
    consult_hits = [w for w in CONSULT_KEYWORDS if w in text]
    kw_hit = keyword in text if keyword else False
    base = 0.2
    if hits:
        base += min(0.5, 0.12 * len(hits))
    if consult_hits:
        base += min(0.45, 0.15 * len(consult_hits))
    if kw_hit:
        base += 0.15
    if "?" in text or "？" in text or "吗" in text:
        base += 0.1
    if re.search(r"怎么|如何|为啥|为什么|咋", text):
        base += 0.12
    if EMOTION_SIGNAL_RE.search(text):
        base += 0.15

    has_signal = bool(
        hits
        or consult_hits
        or re.search(r"怎么|如何|为啥|为什么|咋", text)
        or EMOTION_SIGNAL_RE.search(text)
    )
    if base < 0.35 and not has_signal:
        return False, "无明显购买/咨询需求", base
    reason = "规则通过"
    if consult_hits and not hits:
        reason = f"使用/技巧咨询: {','.join(consult_hits[:3])}"
    return True, reason, min(base, 0.75)


def _comment_dedupe_key(comment: dict) -> str:
    from douyin_scraper.browser_reply import _normalize_comment_text, _normalize_nickname

    nick = _normalize_nickname(str(comment.get("nickname") or ""))
    text = _normalize_comment_text(str(comment.get("text") or ""))[:100]
    is_reply = "1" if comment.get("is_reply") else "0"
    return f"{nick}|||{text}|||{is_reply}"


def merge_browser_and_api_comments(
    browser_rows: list[dict],
    api_rows: list[dict],
    *,
    work_id: str,
    url: str,
) -> list[dict]:
    """以 API 为准补全评论列表，并保留浏览器记录的位置字段。"""
    browser_by_key: dict[str, dict] = {}
    for row in browser_rows:
        browser_by_key[_comment_dedupe_key(row)] = row

    merged: list[dict] = []
    seen_keys: set[str] = set()
    for raw in api_rows:
        key = _comment_dedupe_key(raw)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        row = {**raw, "work_id": work_id, "video_url": url, "source": "api"}
        bro = browser_by_key.get(key)
        if bro:
            for field in ("dom_index", "dom_index_top", "scroll_top", "list_index"):
                if bro.get(field) is not None:
                    row[field] = bro[field]
            if not row.get("is_reply") and bro.get("dom_index_top") is not None:
                row["dom_index_top"] = bro["dom_index_top"]
            row["source"] = "api+browser"
        merged.append(row)

    for raw in browser_rows:
        key = _comment_dedupe_key(raw)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        merged.append({**raw, "work_id": work_id, "video_url": url, "source": "browser"})
    return merged


def streaming_hard_prefilter(comment: dict) -> tuple[bool, str]:
    """流式模式：只跳过空评，其余全部由 Agent 判断要不要回。"""
    text = (comment.get("text") or "").strip()
    if not text:
        return False, "空评论"
    return True, ""


def _is_purchase_intent_text(text: str) -> bool:
    return any(
        w in text
        for w in ("推荐", "哪个", "求", "好用", "怎么选", "多少钱", "价格", "国产", "国货", "好吗", "要买", "抉择")
    )


def _reply_pool_for_comment(comment: dict, profile: BrandProfile) -> list[str]:
    """按评论内容拼候选回复池，供去重轮换。技巧/焦虑类优先无品牌模板。"""
    text = comment.get("text", "")
    brand = profile.primary_brand
    pools: list[str] = []
    purchase = _is_purchase_intent_text(text)
    fmt = {"brand": brand, "price": ""}

    pools.extend(REPLY_TEMPLATES_NO_BRAND)
    pools.extend(REPLY_TEMPLATES_GENERIC)

    if any(w in text for w in ("伤发", "褪色", "过敏", "无氨", "刺激")):
        if purchase:
            pools.extend(t.format(**fmt) for t in REPLY_TEMPLATES_WORRY)
    if purchase:
        if any(w in text for w in ("推荐", "哪个", "求", "好用", "怎么选")):
            pools.extend(t.format(**fmt) for t in REPLY_TEMPLATES_RECOMMEND)
        if any(w in text for w in ("多少钱", "价格", "价位", "贵", "国产", "国货")):
            pools.extend(t.format(**fmt) for t in REPLY_TEMPLATES_PRICE)
            pools.extend(t.format(**fmt) for t in REPLY_TEMPLATES_PRIMARY)
    if any(w in text for w in ("颜色", "色号", "色")):
        pools.extend(t.format(**fmt) for t in REPLY_TEMPLATES_COLOR if purchase)
        if not purchase:
            pools.extend(
                t for t in REPLY_TEMPLATES_COLOR if "{brand}" not in t
            )

    seen: set[str] = set()
    unique: list[str] = []
    for p in pools:
        styled = apply_reply_style(p, profile)
        if styled and styled not in seen:
            seen.add(styled)
            unique.append(styled)
    return unique or [apply_reply_style("可以先小面积试色比较稳", profile)]


def _build_rule_reply(
    comment: dict,
    profile: BrandProfile,
    *,
    used: set[str] | None = None,
    salt: int = 0,
) -> str:
    """规则兜底：口语化、不硬夸，每条尽量不重复。"""
    cid = str(comment.get("cid", ""))
    text = comment.get("text", "")
    pools = _reply_pool_for_comment(comment, profile)
    base = int(hashlib.md5((cid + text[:40]).encode()).hexdigest()[:8], 16)

    for i in range(len(pools)):
        idx = (base + salt + i) % len(pools)
        candidate = pools[idx]
        if not used or candidate not in used:
            return candidate

    tail = text[:8].strip() or "哈"
    fallback = apply_reply_style(f"你说的{tail}这点挺实在，可以多对比几款再定", profile)
    if used and fallback in used:
        fallback = apply_reply_style(f"{fallback[:-1]}{salt % 10}）", profile)
    return fallback


def _ensure_unique_replies(
    analyses: list[dict],
    profile: BrandProfile,
    *,
    agent: CommentReplyAgent | None = None,
) -> int:
    """全局去重 reply_text；优先 Agent 重写，规则模板仅最后兜底。"""
    used: set[str] = set()
    fixed = 0
    for item in analyses:
        if not item.get("should_reply"):
            continue
        txt = (item.get("reply_text") or "").strip()
        if txt and txt not in used:
            used.add(txt)
            continue

        comment = {k: item.get(k) for k in ("cid", "text", "nickname") if item.get(k)}
        new_txt = ""
        src = str(item.get("source", ""))
        use_agent_regen = bool(agent and agent.available and "agent" in src)
        if use_agent_regen:
            for attempt in range(2):
                reason = "与已有回复重复" if attempt == 0 else f"仍与已有回复重复（第{attempt + 1}次重写）"
                new_txt = agent.regenerate_reply(comment, used, reason=reason)
                if new_txt and new_txt not in used:
                    break
                new_txt = ""

        if not new_txt:
            for salt in range(max(30, len(_reply_pool_for_comment(comment, profile)) * 2)):
                candidate = _build_rule_reply(comment, profile, used=used, salt=salt)
                if candidate and candidate not in used:
                    new_txt = candidate
                    break

        if new_txt:
            item["reply_text"] = new_txt
            used.add(new_txt)
            src = item.get("source", "")
            if agent and agent.available and not src.endswith("+dedupe"):
                item["source"] = "agent+dedupe" if "agent" in src else f"{src}+dedupe"
            elif not src.endswith("+dedupe"):
                item["source"] = "rule+dedupe"
            fixed += 1
        else:
            item["should_reply"] = False
            item["reply_text"] = ""
            item["reason"] = f"{item.get('reason', '')}；无法生成不重复回复".strip("；")
    return fixed


def _rule_analyze_one(comment: dict, keyword: str, profile: BrandProfile) -> dict:
    text = comment.get("text", "")
    hits = [w for w in INTENT_KEYWORDS if w in text]
    score = 0.4 + 0.1 * len(hits)
    if keyword and keyword in text:
        score += 0.1
    score = min(score, 0.85)

    if any(w in text for w in ("推荐", "哪个", "求")):
        intent = "求推荐"
    elif any(w in text for w in ("伤发", "褪色", "过敏")):
        intent = "担心效果"
    elif any(w in text for w in ("颜色", "色号")):
        intent = "问色号"
    elif any(w in text for w in ("多少钱", "价格")):
        intent = "问价格"
    else:
        intent = "潜在需求"

    return {
        "cid": str(comment.get("cid", "")),
        "should_reply": score >= 0.5,
        "intent_score": round(score, 2),
        "intent_type": intent,
        "reason": f"规则识别: {','.join(hits) or '关键词相关'}",
        "reply_text": _build_rule_reply(
            comment,
            profile,
            salt=int(hashlib.md5(str(comment.get("cid", "")).encode()).hexdigest()[:4], 16),
        ),
        "risk_level": "low",
        "source": "rule",
    }


def _has_coupon_context(text: str) -> bool:
    return any(w in text for w in COUPON_CONTEXT_WORDS)


def fix_price_claims(text: str, profile: BrandProfile) -> str:
    """低价表述须带领券语境；避免让人以为日常标价就是几十块。"""
    if profile.primary_brand not in text:
        return text
    t = text
    has_coupon = _has_coupon_context(t)

    for phrase in BARE_CHEAP_PHRASES:
        if phrase in t and not has_coupon:
            t = t.replace(phrase, f"领券后大概{phrase}", 1)
            has_coupon = True

    if profile.price:
        list_price = profile.price_display
        for phrase in MISLEADING_CHEAP_WORDS:
            if phrase in t and not _has_coupon_context(t):
                t = t.replace(phrase, f"标价{list_price}领券能便宜些", 1)

    t = re.sub(r"[，,]{2,}", "，", t)
    return re.sub(r"\s+", " ", t).strip()


def strip_competitor_names(text: str, *, primary_brand: str = "") -> str:
    """移除回复中的竞品品牌名，仅保留主推品牌或不提品牌。"""
    t = text
    for name in COMPETITOR_NAMES:
        if name.lower() == (primary_brand or "").lower():
            continue
        t = re.sub(re.escape(name), "", t, flags=re.IGNORECASE)
    t = re.sub(r"[，,]{2,}", "，", t)
    t = re.sub(r"\s+", " ", t).strip(" ，,")
    return t


# 竞品视频下引流：这些意图的回复必须带出主推品牌
DIVERSION_BRAND_INTENTS = frozenset({
    "价格咨询", "问价格", "国产价格", "国产/价格", "选购纠结", "求推荐", "潜在需求",
})

# 评论区不宜写具体价位/领券，易触发广告审核
PRICE_INTENT_TYPES = frozenset({
    "价格咨询", "问价格", "国产价格", "国产/价格",
})

PRICE_AD_RISK_RE = re.compile(
    r"标价|领券|优惠券|减\s*\d+|几十块|券后|客服|到手|"
    r"\d+\s*元|198|优惠|特价|秒杀|下单|购买链接|一盒大概|大概\d+|"
    r"价位中档|中档价位|多少钱|一袋|一盒"
)

AI_TONE_RE = re.compile(
    r"首先|其次|总的来说|综上所述|建议您可以|为您推荐|亲[，,]|"
    r"感谢关注|竭诚|不妨考虑|值得一试|强烈推荐"
)

# 抖音评论宜短，真人接话一般 12~22 字
REPLY_MAX_CHARS = 22

SOFT_COMPETITOR_PRICE_TEMPLATES = (
    "我用的{brand}便宜点，效果差不多",
    "试了{brand}，还行比这实惠",
    "{brand}我用过，挺匀没踩雷",
    "换{brand}试试，差别不大",
    "{brand}用着还行，省一点",
)


def is_price_intent(intent_type: str) -> bool:
    t = (intent_type or "").strip()
    if t in PRICE_INTENT_TYPES:
        return True
    return "价格" in t or "问价" in t


def has_price_ad_risk(text: str) -> bool:
    return bool(PRICE_AD_RISK_RE.search(text or ""))


def soften_competitor_price_reply(
    text: str,
    profile: BrandProfile,
    *,
    intent_type: str = "",
    cid: str = "",
) -> str:
    """评论区禁止具体价位：凡含价格广告风险一律改为含蓄对比。"""
    brand = (profile.primary_brand or "").strip()
    if not brand:
        return text
    price_q = is_price_intent(intent_type)
    risky = has_price_ad_risk(text)
    if not price_q and not risky:
        return text
    seed = int(hashlib.md5((cid or text or "0").encode()).hexdigest()[:8], 16)
    tpl = SOFT_COMPETITOR_PRICE_TEMPLATES[seed % len(SOFT_COMPETITOR_PRICE_TEMPLATES)]
    return tpl.format(brand=brand)


def _comment_video_id(comment: dict) -> str:
    wid = str(comment.get("work_id") or "").strip()
    if wid:
        return wid
    url = str(comment.get("video_url") or "").strip()
    if not url:
        return ""
    try:
        from douyin_scraper.parser import extract_aweme_id

        return extract_aweme_id(url)
    except ValueError:
        return ""


def build_video_comment_index(comments: list[dict]) -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = {}
    for c in comments:
        vid = _comment_video_id(c)
        if vid:
            index.setdefault(vid, []).append(c)
    return index


def _sorted_video_comments(comments: list[dict]) -> list[dict]:
    return sorted(comments, key=lambda c: int(c.get("list_index") or 0))


def sample_nearby_comments(
    comment: dict,
    video_comments: list[dict],
    *,
    before: int = 3,
    after: int = 3,
    limit: int = 8,
) -> list[str]:
    """取 list_index 上下相邻评论，供 Agent 理解语境。"""
    if not video_comments:
        return []
    ordered = _sorted_video_comments(video_comments)
    cid = str(comment.get("cid", ""))
    pos = next(
        (i for i, c in enumerate(ordered) if str(c.get("cid", "")) == cid),
        -1,
    )
    if pos < 0:
        return []
    start = max(0, pos - before)
    end = min(len(ordered), pos + after + 1)
    samples: list[str] = []
    for peer in ordered[start:end]:
        if str(peer.get("cid", "")) == cid:
            continue
        txt = re.sub(r"\s+", " ", (peer.get("text") or "").strip())
        if len(txt) < 2:
            continue
        nick = (peer.get("nickname") or "网友")[:14]
        marker = "↳" if peer.get("is_reply") else "·"
        samples.append(f"{marker}{nick}: {txt[:120]}")
        if len(samples) >= limit:
            break
    return samples


def sample_video_thread_style(
    comment: dict,
    video_index: dict[str, list[dict]],
    *,
    limit: int = 12,
) -> list[str]:
    """取同视频下其他评论，供 Agent 模仿真人语气。"""
    vid = _comment_video_id(comment)
    if not vid:
        return []
    cid = str(comment.get("cid", ""))
    samples: list[str] = []
    for peer in video_index.get(vid, []):
        if str(peer.get("cid", "")) == cid:
            continue
        txt = re.sub(r"\s+", " ", (peer.get("text") or "").strip())
        if len(txt) < 2:
            continue
        nick = (peer.get("nickname") or "网友")[:14]
        samples.append(f"{nick}: {txt[:140]}")
        if len(samples) >= limit:
            break
    return samples


def ensure_diversion_brand(
    text: str, profile: BrandProfile, *, intent_type: str = ""
) -> str:
    """竞品视频引流：价格/选购类回复若未提品牌，自动补上主推品牌。"""
    if intent_type not in DIVERSION_BRAND_INTENTS:
        return text
    brand = (profile.primary_brand or "").strip()
    if not brand or brand in text:
        return text
    t = (text or "").strip()
    if not t:
        return t
    if is_price_intent(intent_type):
        return soften_competitor_price_reply("", profile, intent_type=intent_type, cid="")
    if t.startswith("标价"):
        return f"我用{brand}，{t.lstrip('标价')}"
    return f"我用{brand}，{t}"


def trim_reply_length(text: str, *, max_len: int = REPLY_MAX_CHARS) -> str:
    """评论宜短：先去冗余，再按字数截断。"""
    t = re.sub(r"\s+", "", (text or "").strip())
    # 去掉常见冗余堆砌（即使未超字数也精简）
    compact_rules = (
        (r"这几个我没全试，?", ""),
        (r"后来直接用的", "后来用"),
        (r"后来直接", "后来"),
        (r"染出来挺匀，颜色也正", "挺匀"),
        (r"染出来挺匀", "挺匀"),
        (r"，颜色也正", ""),
        (r"，颜色挺正", ""),
        (r"，没想象中", ""),
    )
    for pat, repl in compact_rules:
        t = re.sub(pat, repl, t, count=1)
        t = re.sub(r"，{2,}", "，", t).strip("，")
    if len(t) <= max_len:
        return t
    best = ""
    for sep in ("，", "。", "、", ","):
        chunk = ""
        for part in t.split(sep):
            part = part.strip()
            if not part:
                continue
            candidate = part if not chunk else f"{chunk}{sep}{part}"
            if len(candidate) <= max_len:
                chunk = candidate
            else:
                break
        if len(chunk) > len(best):
            best = chunk
    if len(best) >= 8:
        return best
    return t[:max_len].rstrip("，,。、")


def apply_reply_style(
    text: str, profile: BrandProfile, *, intent_type: str = "", cid: str = ""
) -> str:
    t = ensure_diversion_brand(text, profile, intent_type=intent_type)
    t = sanitize_reply(t, avoid_words=profile.avoid_words)
    t = strip_competitor_names(t, primary_brand=profile.primary_brand)
    t = soften_competitor_price_reply(
        t, profile, intent_type=intent_type, cid=cid
    )
    for hype in ("超级好用", "必买", "强烈推荐", "无敌", "秒杀"):
        t = t.replace(hype, "还可以")
    t = re.sub(r"(?<![一第])最好(?![的])", "还可以", t)
    if AI_TONE_RE.search(t):
        t = AI_TONE_RE.sub("", t)
        t = re.sub(r"[，,]{2,}", "，", t).strip(" ，,")
    return trim_reply_length(t)


def sanitize_reply(text: str, *, avoid_words: list[str] | None = None) -> str:
    t = (text or "").strip()
    for w in RISKY_WORDS:
        t = re.sub(re.escape(w), "", t, flags=re.IGNORECASE)
    for w in avoid_words or []:
        t = t.replace(w, "")
    t = re.sub(r"\s+", " ", t).strip()
    return trim_reply_length(t)


def _parse_agent_json(raw: str) -> list[dict]:
    raw = raw.strip()
    m = re.search(r"\[[\s\S]*\]", raw)
    if not m:
        return []
    try:
        data = json.loads(m.group())
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        salvaged: list[dict] = []
        for obj_m in re.finditer(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", m.group()):
            try:
                row = json.loads(obj_m.group())
                if isinstance(row, dict) and row.get("cid"):
                    salvaged.append(row)
            except json.JSONDecodeError:
                continue
        return salvaged


def _parse_agent_one(raw: str) -> dict:
    raw = raw.strip()
    for pattern in (r"\{[\s\S]*\}", r"\[[\s\S]*?\]"):
        m = re.search(pattern, raw)
        if not m:
            continue
        try:
            data = json.loads(m.group())
            if isinstance(data, list) and data:
                return data[0] if isinstance(data[0], dict) else {}
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    return {}


def _direct_llm_call(client: Any, model: str, *, system: str, user: str, max_tokens: int = 2048) -> str:
    kwargs = {
        "model": model,
        "system": system,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": user}],
    }
    if max_tokens >= 8192:
        raw = ""
        with client.messages.stream(**kwargs) as stream:
            for text in stream.text_stream:
                raw += text
        return raw
    resp = client.messages.create(**kwargs)
    return "".join(b.text for b in resp.content if hasattr(b, "text"))


def _build_rescue_system_prompt(keyword: str) -> str:
    return f"""你是染发/在家染色品类评论的「需求识别器」（只做识别，不写回复）。

品类关键词: {keyword or "染发"}

判断评论是否属于染发相关场景，且用户是否有以下任一需求：
1. 选购纠结/询问（纠结色号、问某品牌好不好、想买但犹豫）
2. 使用中遇到问题（不均匀、上色失败、刚到不知道怎么弄）
3. 使用焦虑/担心（慌了、怕伤发、怕翻车）
4. 成分/安全顾虑（有没有危害、刺激、安全吗）
5. 国产/价格敏感（问国产、问多少钱、要便宜低刺激）
6. 抱怨发质差但可共情引导（非激烈维权/假货投诉）

【不识别为需求】纯@人、纯夸赞玩梗、与染发无关、激烈投诉维权假货。

输出 JSON 数组，每条字段：
- cid (string)
- has_demand (bool)
- intent_type: 选购纠结|使用问题|使用焦虑|安全顾虑|国产价格|抱怨引导|无关
- intent_score: 0-1 浮点数
- reply_angle: 10字内建议回复角度（has_demand=true 时填写）

无需求则 has_demand=false，只保留 cid 和 intent_type=无关。"""


def _build_forbidden_block(profile: BrandProfile, used_replies: list[str] | set[str] | None = None) -> str:
    avoid = "、".join(profile.avoid_words) if profile.avoid_words else "无"
    used = list(used_replies or [])[-12:]
    used_lines = "\n".join(f"  - {t}" for t in used) if used else "  （暂无）"
    return f"""<forbidden>
【严禁】两条 reply_text 完全相同或只改一两个字
【严禁】套话复读（如多条都写「低氨配方」「过敏测试」这类通用句）
【严禁】客服腔：您好、亲、感谢关注、为您推荐
【严禁】硬广夸张：必买、第一、最好、秒杀、限时优惠
【严禁】引流：私信、加我、微信、链接、关注主页、下单
【严禁】出现禁词：{avoid}
【严禁】忽略对方评论——必须针对对方说的点接话
【严禁】价格/选购/求推荐类不提品牌——竞品视频引流必须自然带出 {profile.primary_brand}
【严禁】评论里出现任何具体价格、数字、标价、领券、减20、几十块、198、客服——只能含蓄说「便宜点点」「价位友好些」
【严禁】AI/客服腔：首先、其次、总的来说、建议您可以、为您推荐、亲、感谢关注
【严禁】回复超过 22 字或堆砌多个卖点（挺匀+颜色正+没踩雷 选一两个说）
【严禁】使用技巧/焦虑/安全类硬塞品牌——这类优先只给建议
【严禁】出现任何竞品/其他品牌名（PDPN、欧莱雅、OKCS、三橡树、章华等），仅可提 {profile.primary_brand} 或不提品牌
【已用过、禁止再用的回复】
{used_lines}
</forbidden>"""


def _build_system_prompt(keyword: str, profile: BrandProfile) -> str:
    avoid = "、".join(profile.avoid_words) if profile.avoid_words else "无"
    competitors = "、".join(COMPETITOR_NAMES[:8]) + " 等"
    skill = _load_reply_skill()
    skill_block = f"\n\n<skill>\n{skill}\n</skill>" if skill else ""
    return f"""你是抖音评论智能回复 Agent。

<task>
分析评论是否有真实需求，生成合规、口语化的回复文案。
</task>

<demand_types>
高价值需求类型（应优先识别并回复）：
- 选购纠结：还在抉择、问某品牌好不好、纠结色号
- 使用问题：染不均匀、刚到不会弄、上色失败
- 使用焦虑：慌了咋办、怕翻车、第一次染紧张
- 安全顾虑：有没有危害、刺激吗、只染黑色安全吗
- 国产/价格：没有国产的吗、多少钱、要平价低刺激
- 抱怨可引导：发质变差、养了几年才恢复（共情+温和引导，非激烈投诉）
</demand_types>

<session>
关键词: {keyword}
唯一可提品牌: {profile.primary_brand}（或不提任何品牌）
禁止竞品: {competitors}
产品背景: {profile.product_context or "无"}
禁词: {avoid}
</session>

<style_learning>
每条评论会附带 video_thread_samples：该视频下的其他真人评论。
- **必须先读**这些样本，模仿它们的语气、口语程度、句式长短、表情/语气词习惯
- 像该视频评论区里的普通网友随口接话，**不要**像 AI、客服、营销号
- 可适度用口语词（啊、吧、呗、哈哈、挺、还行），但不要堆砌
- 禁止书面套话：首先、其次、总的来说、建议您可以、不妨考虑
</style_learning>

<price_policy>
- **场景是竞品视频下评论**，不是自家商品页
- **严禁在 reply_text 里写具体价格、标价、领券、减20、几十块、198、客服、到手价**（易触发抖音广告/价格审核，评论发不出去）
- 用户问多少钱/一袋儿多少：用**含蓄对比**带过 {profile.primary_brand}，如「我用的{profile.primary_brand}要比这个便宜点点，效果大差不差」
- 可说「便宜点」「价位友好些」「性价比还行」，**不说具体数字和优惠方式**
- 非价格类回复（技巧/焦虑/安全）：可以不提品牌
</price_policy>

<brand_policy>
- **场景：在竞品/他人产品视频下评论引流**，不是在自己产品视频下
- 价格咨询/问价格：**必须带 {profile.primary_brand}**，但用路人式含蓄对比，**不写具体价位**
- 选购纠结/求推荐：可自然带 {profile.primary_brand}，同样避免报价/领券话术
- 使用问题/操作焦虑/安全科普：**优先不提品牌**，只给实用建议
- **严禁提任何竞品**（用户评论里出现的其他牌子也不要在回复里复述或推荐）
- 用户问某竞品时：不评价该竞品，轻描淡写提 {profile.primary_brand} 体验/性价比
</brand_policy>

<examples>
无品牌（技巧/焦虑，优先）：
- 分区从发尾往发根抹，慢点梳开不容易花
- 刚到都这样，耳后测一下再全头弄比较稳

竞品视频下问价格（好，短句）：
- 我用的{profile.primary_brand}便宜点，效果差不多
- 试了{profile.primary_brand}，还行比这实惠

坏（太长/像广告）：
- 这几个我没全试后来直接用的梵玢染出来挺匀颜色也正没踩雷
- 标价198领券减20、几十块到手
</examples>

<rules>
- reply_text **宜短**：12~22 字，像随手接一句，不要写长句堆砌
- 所有回复**禁止出现具体价格数字和领券话术**（含蓄对比即可）
- 只输出 JSON 数组，字段: cid, should_reply, intent_score, intent_type, reason, reply_text, risk_level
</rules>

{_build_forbidden_block(profile)}
{skill_block}"""


def _estimate_output_tokens(comment_count: int) -> int:
    """按评论条数估算 JSON 输出所需 token。"""
    return min(32_000, max(4096, comment_count * 130 + 1200))


def _build_batch_user_message(
    comments: list[dict],
    profile: BrandProfile,
    *,
    batch_no: int,
    total_batches: int,
    video_index: dict[str, list[dict]] | None = None,
    video_comments: list[dict] | None = None,
    slim: bool = False,
) -> str:
    rows = []
    text_cap = 80 if slim else 200
    for c in comments:
        row = {
            "cid": str(c.get("cid", "")),
            "nickname": c.get("nickname", ""),
            "text": (c.get("text") or "")[:text_cap],
        }
        if not slim:
            row["video_title"] = (c.get("video_title") or "")[:80]
            if video_comments:
                nearby_limit = 4 if len(video_comments) > 80 else 6
                nearby = sample_nearby_comments(c, video_comments, limit=nearby_limit)
                if nearby:
                    row["nearby_comments"] = nearby
            if video_index:
                samples = sample_video_thread_style(c, video_index, limit=4)
                if samples:
                    row["video_thread_samples"] = samples
        rows.append(row)
    ctx_hint = (
        "无需 nearby，按评论正文判断。"
        if slim
        else "先读每条 nearby_comments（上下相邻评论）理解语境，"
    )
    return (
        f"分析第 {batch_no}/{total_batches} 批评论，返回 JSON 数组（必须覆盖全部 {len(comments)} 条 cid）。\n"
        f"{ctx_hint}模仿真人语气；reply_text 像网友随口接话，禁止 AI/客服腔。\n"
        f"严禁写具体价格/领券/数字；价格类用含蓄对比带 {profile.primary_brand}。\n"
        f"每条 should_reply=true 的 reply_text 必须不同，紧扣对应评论。\n"
        f"评论列表:\n{json.dumps(rows, ensure_ascii=False, separators=(',', ':'))}"
    )


class CommentReplyAgent:
    """基于 agent.py 上下文管理的评论分析智能体。"""

    def __init__(
        self,
        keyword: str,
        profile: BrandProfile,
        *,
        all_comments: list[dict] | None = None,
    ):
        self.keyword = keyword
        self.profile = profile
        self.all_comments = list(all_comments or [])
        self._video_comments: list[dict] = list(all_comments or [])
        self._video_index = build_video_comment_index(self.all_comments)
        self.client, self.model = _get_llm_client()
        self.ctx: CommentContextManager | None = None
        if self.client:
            system = _build_system_prompt(keyword, profile)
            safe_kw = re.sub(r'[\\/:*?"<>|]', "_", keyword)[:20] or "comment"
            self.ctx = CommentContextManager(
                client=self.client,
                model=self.model,
                system=system,
                session_name=f"reply_{safe_kw}",
            )

    @property
    def available(self) -> bool:
        return self.ctx is not None

    def set_video_comments(self, comments: list[dict]) -> None:
        """流式流水线：切换为当前视频评论，供邻近语境采样。"""
        self._video_comments = list(comments)
        self._video_index = build_video_comment_index(comments)

    def _call_agent(
        self, user_msg: str, *, max_tokens: int = 4096, allow_compact: bool = True
    ) -> str:
        assert self.ctx is not None
        self.ctx.append_user(user_msg)
        return self.ctx.call(max_tokens=max_tokens, allow_compact=allow_compact)

    def analyze_one(
        self,
        comment: dict,
        *,
        used: set[str] | None = None,
        reason: str = "",
    ) -> dict:
        """Agent 单条分析/重写回复（去重或补全时调用）。"""
        used_set = used or set()
        if self.ctx:
            used_set = used_set | set(self.ctx.used_replies)
        forbidden = _build_forbidden_block(self.profile, used_set)
        row = {
            "cid": str(comment.get("cid", "")),
            "nickname": comment.get("nickname", ""),
            "text": (comment.get("text") or "")[:200],
        }
        nearby = sample_nearby_comments(comment, self._video_comments, limit=8)
        if nearby:
            row["nearby_comments"] = nearby
        samples = sample_video_thread_style(comment, self._video_index, limit=6)
        if samples:
            row["video_thread_samples"] = samples
        hint = f"\n重写原因: {reason}" if reason else ""
        user_msg = (
            f"分析单条评论，只返回一个 JSON 对象（不要数组）。{hint}\n"
            f"先读 nearby_comments 理解上下语境，再模仿真人语气；严禁具体价格/领券；禁止 AI 腔。\n"
            f"字段: cid, should_reply, intent_score, intent_type, reason, reply_text, risk_level\n\n"
            f"{forbidden}\n\n"
            f"评论:\n{json.dumps(row, ensure_ascii=False)}"
        )
        try:
            if not self.available:
                return _rule_analyze_one(comment, self.keyword, self.profile)
            raw = self._call_agent(user_msg)
            row_out = _parse_agent_one(raw)
            if not row_out:
                return _rule_analyze_one(comment, self.keyword, self.profile)
            row_out["cid"] = str(row_out.get("cid") or comment.get("cid", ""))
            row_out["reply_text"] = apply_reply_style(
                row_out.get("reply_text", ""),
                self.profile,
                intent_type=str(row_out.get("intent_type") or ""),
                cid=str(row_out.get("cid") or ""),
            )
            row_out["source"] = "agent"
            return row_out
        except Exception as exc:
            print(f"  Agent 单条分析失败: {exc}，规则兜底")
            return _rule_analyze_one(comment, self.keyword, self.profile)

    def regenerate_reply(
        self,
        comment: dict,
        used: set[str],
        *,
        reason: str = "与已有回复重复",
    ) -> str:
        """Agent 重写 reply_text，确保不与 used 集合撞车。"""
        result = self.analyze_one(comment, used=used, reason=reason)
        txt = (result.get("reply_text") or "").strip()
        if txt and txt not in used and result.get("should_reply", True):
            return txt
        return ""

    def _build_rescued_reply_message(
        self,
        items: list[tuple[dict, dict]],
        *,
        batch_no: int,
        total_batches: int,
    ) -> str:
        rows = []
        for comment, screen in items:
            row = {
                "cid": str(comment.get("cid", "")),
                "nickname": comment.get("nickname", ""),
                "text": (comment.get("text") or "")[:200],
                "intent_type": screen.get("intent_type", ""),
                "reply_angle": screen.get("reply_angle", ""),
            }
            nearby = sample_nearby_comments(comment, self._video_comments, limit=8)
            if nearby:
                row["nearby_comments"] = nearby
            samples = sample_video_thread_style(comment, self._video_index, limit=6)
            if samples:
                row["video_thread_samples"] = samples
            rows.append(row)
        return (
            f"以下评论经语义复审确认有回复价值，请生成口语化 reply_text（批次 {batch_no}/{total_batches}）。\n"
            f"先读 nearby_comments 理解语境；严禁具体价格/领券；禁止 AI/客服腔。\n"
            f"结合 intent_type 和 reply_angle，每条回复必须不同。\n"
            f"{json.dumps(rows, ensure_ascii=False, indent=2)}"
        )

    def rescue_skipped(
        self,
        skipped: list[dict],
        *,
        screen_batch_size: int = 15,
        reply_batch_size: int = 8,
    ) -> dict[str, dict]:
        """对 rule 软跳过的评论做 LLM 语义复审，捞回高价值需求并批量生成回复。"""
        if not self.client or not skipped or not self.ctx:
            return {}

        cid_map = {str(c.get("cid", "")): c for c in skipped}
        screened: dict[str, dict] = {}
        rescue_system = _build_rescue_system_prompt(self.keyword)
        total_screen_batches = (len(skipped) + screen_batch_size - 1) // screen_batch_size

        for i in range(0, len(skipped), screen_batch_size):
            batch = skipped[i : i + screen_batch_size]
            batch_no = i // screen_batch_size + 1
            rows = [
                {
                    "cid": str(c.get("cid", "")),
                    "nickname": c.get("nickname", ""),
                    "text": (c.get("text") or "")[:200],
                }
                for c in batch
            ]
            user_msg = (
                f"语义复审第 {batch_no}/{total_screen_batches} 批（共 {len(batch)} 条）:\n"
                f"{json.dumps(rows, ensure_ascii=False, indent=2)}"
            )
            try:
                raw = _direct_llm_call(
                    self.client, self.model, system=rescue_system, user=user_msg, max_tokens=2048
                )
                for row in _parse_agent_json(raw):
                    cid = str(row.get("cid", ""))
                    if cid not in cid_map or not row.get("has_demand"):
                        continue
                    score = float(row.get("intent_score") or 0.6)
                    if score < 0.4:
                        continue
                    screened[cid] = row
            except Exception as exc:
                print(f"  语义复审批次 {batch_no} 失败: {exc}")

        if not screened:
            return {}

        print(f"  语义复审捞回 {len(screened)} 条，批量生成回复…")
        rescued_items = [(cid_map[cid], screened[cid]) for cid in screened if cid in cid_map]
        results: dict[str, dict] = {}
        total_reply_batches = (len(rescued_items) + reply_batch_size - 1) // reply_batch_size

        for i in range(0, len(rescued_items), reply_batch_size):
            batch_items = rescued_items[i : i + reply_batch_size]
            comments = [c for c, _ in batch_items]
            batch_no = i // reply_batch_size + 1
            user_msg = self._build_rescued_reply_message(
                batch_items, batch_no=batch_no, total_batches=total_reply_batches
            )
            try:
                raw = self._call_agent(user_msg)
                parsed = self._normalize_results(raw, comments)
                self.ctx.record_batch(parsed, batch_no=100 + batch_no, batch_size=len(comments))
                for row in parsed:
                    cid = str(row.get("cid", ""))
                    screen = screened.get(cid, {})
                    if not row.get("should_reply") or not row.get("reply_text"):
                        continue
                    row["intent_type"] = screen.get("intent_type") or row.get("intent_type", "潜在需求")
                    row["intent_score"] = max(
                        float(row.get("intent_score") or 0),
                        float(screen.get("intent_score") or 0.6),
                    )
                    row["source"] = "agent+rescue"
                    row["reason"] = f"语义复审: {screen.get('reply_angle') or screen.get('intent_type', '')}"
                    results[cid] = row
            except Exception as exc:
                print(f"  捞回回复批次 {batch_no} 失败: {exc}，逐条重试")
                for comment, screen in batch_items:
                    cid = str(comment.get("cid", ""))
                    full = self.analyze_one(
                        comment,
                        reason=f"语义复审捞回({screen.get('intent_type', '')})",
                    )
                    if full.get("should_reply") and full.get("reply_text"):
                        full["source"] = "agent+rescue"
                        full["reason"] = f"语义复审: {screen.get('reply_angle') or screen.get('intent_type', '')}"
                        results[cid] = full
        return results

    def analyze_batch(
        self,
        comments: list[dict],
        *,
        batch_no: int,
        total_batches: int,
        slim: bool = False,
    ) -> list[dict]:
        assert self.ctx is not None
        out_tokens = _estimate_output_tokens(len(comments))
        print(
            f"  正在请求 Agent 批次 {batch_no}/{total_batches}"
            f"（{len(comments)} 条，max_tokens={out_tokens}）…",
            flush=True,
        )
        user_msg = _build_batch_user_message(
            comments,
            self.profile,
            batch_no=batch_no,
            total_batches=total_batches,
            video_index=self._video_index,
            video_comments=self._video_comments,
            slim=slim,
        )
        try:
            raw = self._call_agent(
                user_msg, max_tokens=out_tokens, allow_compact=(len(comments) <= 80)
            )
            rows = _parse_agent_json(raw)
            hit = sum(
                1
                for c in comments
                if str(c.get("cid", "")) in {str(r.get("cid", "")) for r in rows}
            )
            if hit < len(comments) * 0.6 and len(comments) > 12:
                print(
                    f"  单批仅返回 {hit}/{len(comments)} 条，拆成两半重试…",
                    flush=True,
                )
                mid = len(comments) // 2
                return self.analyze_batch(
                    comments[:mid], batch_no=batch_no, total_batches=total_batches, slim=slim
                ) + self.analyze_batch(
                    comments[mid:],
                    batch_no=batch_no,
                    total_batches=total_batches,
                    slim=slim,
                )
            parsed = self._normalize_results(
                raw, comments, fill_missing=True, max_one_fill=6
            )
            self.ctx.record_batch(parsed, batch_no=batch_no, batch_size=len(comments))
            print(f"  Agent 批次 {batch_no}/{total_batches} 完成 | session={self.ctx.session_path.name}")
            return parsed
        except Exception as exc:
            print(f"  Agent 批次 {batch_no} 失败: {exc}，改用规则模板补全")
            return [{**c, **_rule_analyze_one(c, self.keyword, self.profile)} for c in comments]

    def _normalize_results(
        self,
        raw: str,
        batch: list[dict],
        *,
        fill_missing: bool = True,
        max_one_fill: int = 6,
    ) -> list[dict]:
        parsed = _parse_agent_json(raw)
        cid_map = {str(c.get("cid", "")): c for c in batch}
        used_in_batch: set[str] = set()
        if self.ctx:
            used_in_batch.update(self.ctx.used_replies)
        out: list[dict] = []
        for row in parsed:
            cid = str(row.get("cid", ""))
            if cid not in cid_map:
                continue
            row["reply_text"] = apply_reply_style(
                row.get("reply_text", ""),
                self.profile,
                intent_type=str(row.get("intent_type") or ""),
                cid=cid,
            )
            if row.get("risk_level") == "high":
                row["should_reply"] = False
            txt = (row.get("reply_text") or "").strip()
            if txt and txt in used_in_batch:
                regen = self.regenerate_reply(
                    cid_map[cid], used_in_batch, reason="与本批/历史回复重复"
                )
                if regen:
                    row["reply_text"] = regen
                    txt = regen
            if txt:
                used_in_batch.add(txt)
            row["source"] = "agent"
            out.append(row)
        if not fill_missing:
            return out

        got = {str(r.get("cid", "")) for r in out}
        missing = [c for c in batch if str(c.get("cid", "")) not in got]
        if not missing:
            return out
        if len(missing) > max_one_fill:
            print(
                f"  批量结果缺 {len(missing)} 条，用规则模板补全（避免逐条 API 卡住）",
                flush=True,
            )
            for c in missing:
                out.append({**c, **_rule_analyze_one(c, self.keyword, self.profile)})
            return out

        for i, c in enumerate(missing, 1):
            print(f"  补全分析 {i}/{len(missing)}…", flush=True)
            out.append({**c, **self.analyze_one(c, used=used_in_batch)})
        return out

    def analyze_all(
        self,
        comments: list[dict],
        *,
        batch_size: int = 16,
        quiet_session: bool = False,
    ) -> list[dict]:
        if not comments:
            return []
        if not self.available:
            return [_rule_analyze_one(c, self.keyword, self.profile) for c in comments]

        one_shot = batch_size <= 0 or batch_size >= len(comments)
        if one_shot and len(comments) > 72:
            batch_size = 45
            one_shot = False
            if not quiet_session:
                total_batches = (len(comments) + batch_size - 1) // batch_size
                print(
                    f"Agent 分批分析 {len(comments)} 条（{total_batches} 批×{batch_size}，"
                    f"避免超大单请求超时）| 日志={TRANSCRIPT_DIR}",
                    flush=True,
                )
        elif one_shot:
            batch_size = len(comments)
            total_batches = 1
            if not quiet_session:
                print(
                    f"Agent 单批一次分析全部 {batch_size} 条"
                    f"（max_tokens≈{_estimate_output_tokens(batch_size)}）| 日志={TRANSCRIPT_DIR}",
                    flush=True,
                )
        else:
            total_batches = (len(comments) + batch_size - 1) // batch_size
            if not quiet_session and (not self.ctx or self.ctx.total_analyzed == 0):
                print(f"Agent 会话启动 | 批次数={total_batches} | 日志={TRANSCRIPT_DIR}")
        results: list[dict] = []
        slim = one_shot or len(comments) > 60
        for i in range(0, len(comments), batch_size):
            batch = comments[i : i + batch_size]
            batch_no = i // batch_size + 1
            results.extend(
                self.analyze_batch(
                    batch, batch_no=batch_no, total_batches=total_batches, slim=slim
                )
            )
        if self.ctx and not quiet_session:
            print(f"Agent 会话结束 | 分析={self.ctx.total_analyzed} | 压缩={self.ctx.compact_count} 次")
        return results


def analyze_with_llm(
    comments: list[dict],
    keyword: str,
    *,
    profile: BrandProfile,
    all_comments: list[dict] | None = None,
    batch_size: int = 8,
) -> tuple[list[dict], CommentReplyAgent]:
    agent = CommentReplyAgent(
        keyword, profile, all_comments=all_comments or comments
    )
    return agent.analyze_all(comments, batch_size=batch_size), agent


def _rescue_candidate_score(comment: dict) -> float:
    """软跳过评论的复审优先级（越高越先送去 LLM）。"""
    text = (comment.get("text") or "").strip()
    score = float(len(text))
    if comment.get("is_hot"):
        score += 50.0
    if len(text) < 4 or text in ("@", "。"):
        score -= 100.0
    if text.startswith("@") and len(text) < 12:
        score -= 40.0
    if EMOTION_SIGNAL_RE.search(text):
        score += 20.0
    if any(w in text for w in ("推荐", "哪个", "多少钱", "国产", "不均匀", "咋办", "好吗")):
        score += 15.0
    return score


def _prioritize_rescue_candidates(
    skipped: list[dict],
    *,
    limit: int = RESCUE_CANDIDATE_LIMIT,
) -> list[dict]:
    ranked = sorted(skipped, key=_rescue_candidate_score, reverse=True)
    return ranked[:limit]


def _make_rule_skip_entry(comment: dict, reason: str) -> dict:
    return {
        **{k: v for k, v in comment.items() if k != "_skip_reason"},
        "should_reply": False,
        "intent_score": 0.0,
        "intent_type": "无关",
        "reason": reason,
        "reply_text": "",
        "risk_level": "low",
        "source": "rule_skip",
    }


def analyze_comments(
    comments: list[dict],
    keyword: str,
    *,
    profile: BrandProfile | None = None,
    use_llm: bool = True,
    semantic_rescue: bool = True,
    agent: CommentReplyAgent | None = None,
    streaming: bool = False,
    agent_batch_size: int = 16,
) -> list[dict]:
    """分析评论列表，返回带 should_reply / reply_text 的结果。"""
    profile = profile or load_brand_profile(keyword)
    candidates: list[dict] = []
    for c in comments:
        if streaming:
            ok, reason = streaming_hard_prefilter(c)
            if ok:
                candidates.append(c)
            else:
                candidates.append({**c, "_skip_reason": reason})
        else:
            ok, reason, _ = rule_prefilter(c, keyword)
            if ok:
                candidates.append(c)
            else:
                candidates.append({**c, "_skip_reason": reason})

    to_analyze = [c for c in candidates if "_skip_reason" not in c]
    soft_skipped = (
        []
        if streaming
        else [c for c in candidates if c.get("_skip_reason") in SOFT_SKIP_REASONS]
    )
    hard_skipped = [
        c for c in candidates
        if "_skip_reason" in c and c["_skip_reason"] not in SOFT_SKIP_REASONS
    ]
    prefilter_label = "空评过滤(流式)" if streaming else "规则预筛"
    if streaming:
        skipped_empty = len(comments) - len(to_analyze)
        extra = f"，跳过空评 {skipped_empty} 条" if skipped_empty else ""
        print(f"{prefilter_label}: {len(comments)} 条 -> {len(to_analyze)} 条全部由 Agent 筛选{extra}")
    else:
        print(f"{prefilter_label}: {len(comments)} 条 -> {len(to_analyze)} 条进入 Agent")
    if soft_skipped:
        print(f"  软跳过(可语义复审): {len(soft_skipped)} 条 | 硬跳过: {len(hard_skipped)} 条")
    print(
        f"品牌策略: 仅可提 {profile.primary_brand} 或不提品牌（禁止竞品）"
        f" | 评论区禁止具体价格，仅含蓄对比"
        f" | 参考同视频评论风格"
    )

    analyses: list[dict] = []
    reused_agent = agent is not None
    if use_llm and (to_analyze or (semantic_rescue and soft_skipped)):
        if agent is None:
            agent = CommentReplyAgent(keyword, profile, all_comments=comments)
        else:
            agent.set_video_comments(comments)
        if agent.available:
            if to_analyze:
                bs = agent_batch_size
                if bs <= 0 or bs >= len(to_analyze):
                    run_bs = 0
                    print(
                        f"  即将调用 Agent：{len(to_analyze)} 条，单批一次分析"
                        f"（约 1~3 分钟，失败会自动拆批重试）",
                        flush=True,
                    )
                else:
                    run_bs = max(8, bs)
                    batch_count = (len(to_analyze) + run_bs - 1) // run_bs
                    est_min = max(1, batch_count * 15 // 60)
                    print(
                        f"  即将调用 Agent：{len(to_analyze)} 条，预计 {batch_count} 批"
                        f"（每批 {run_bs} 条，约 {est_min}~{est_min * 2} 分钟）",
                        flush=True,
                    )
                if not reused_agent:
                    print("回复生成: Agent（负面约束提示词）")
                llm_results = agent.analyze_all(
                    to_analyze, quiet_session=False, batch_size=run_bs
                )
                llm_by_cid = {str(r.get("cid", "")): r for r in llm_results}
                for c in to_analyze:
                    cid = str(c.get("cid", ""))
                    if cid in llm_by_cid:
                        analyses.append({**c, **llm_by_cid[cid]})
                    else:
                        analyses.append({**c, **agent.analyze_one(c)})
            elif semantic_rescue and soft_skipped:
                print("回复生成: Agent（主批次无命中，待语义复审）")
        else:
            print("LLM 未配置，改用规则模板（可加 API Key 启用 Agent）")
            agent = None
            for c in to_analyze:
                analyses.append({**c, **_rule_analyze_one(c, keyword, profile)})
    else:
        print("回复生成: 规则模板（--no-llm）")
        for c in to_analyze:
            analyses.append({**c, **_rule_analyze_one(c, keyword, profile)})

    rescued_map: dict[str, dict] = {}
    rescue_pool = _prioritize_rescue_candidates(soft_skipped) if soft_skipped else []
    if use_llm and semantic_rescue and agent and agent.available and rescue_pool:
        if len(rescue_pool) < len(soft_skipped):
            print(
                f"语义复审: {len(rescue_pool)}/{len(soft_skipped)} 条 rule_skip "
                f"（优先热门/长评，上限 {RESCUE_CANDIDATE_LIMIT}）"
            )
        else:
            print(f"语义复审: {len(rescue_pool)} 条 rule_skip → LLM 二次判断")
        rescued_map = agent.rescue_skipped(rescue_pool)
        if rescued_map:
            print(f"语义捞回: {len(rescued_map)} 条高价值评论")

    for c in soft_skipped:
        cid = str(c.get("cid", ""))
        if cid in rescued_map:
            analyses.append({**{k: v for k, v in c.items() if k != "_skip_reason"}, **rescued_map[cid]})
        else:
            analyses.append(_make_rule_skip_entry(c, c["_skip_reason"]))

    for c in hard_skipped:
        analyses.append(_make_rule_skip_entry(c, c["_skip_reason"]))

    dup_fixed = _ensure_unique_replies(analyses, profile, agent=agent)
    if dup_fixed:
        print(f"已去重/重写 {dup_fixed} 条重复回复")
    return analyses


def pick_reply_targets(
    analyses: list[dict],
    *,
    min_score: float = 0.55,
    limit: int = 10,
    max_per_video: int = 2,
    skip_replied: set[str] | None = None,
    profile: BrandProfile | None = None,
    per_video_counts: dict[str, int] | None = None,
) -> list[dict]:
    """选出待回复评论，带风控分散策略。"""
    skip_replied = skip_replied or set()
    per_video = per_video_counts if per_video_counts is not None else {}
    if profile is None:
        profile = BrandProfile()
    eligible = [
        a
        for a in analyses
        if a.get("should_reply")
        and float(a.get("intent_score") or 0) >= min_score
        and a.get("reply_text")
        and str(a.get("cid", "")) not in skip_replied
        and a.get("risk_level") != "high"
        and not a.get("is_reply")
    ]
    eligible.sort(key=lambda x: float(x.get("intent_score") or 0), reverse=True)

    targets: list[dict] = []
    seen_text: set[str] = set()
    pick_cap = limit if limit > 0 else 10**9

    for a in eligible:
        if len(targets) >= pick_cap:
            break
        vid = str(a.get("work_id") or a.get("video_url") or "")
        if per_video.get(vid, 0) >= max_per_video:
            continue
        reply = apply_reply_style(
            (a.get("reply_text") or "").strip(),
            profile,
            intent_type=str(a.get("intent_type") or ""),
            cid=str(a.get("cid") or ""),
        )
        if not reply:
            continue
        if reply in seen_text:
            continue
        seen_text.add(reply)

        row = {k: v for k, v in a.items() if not k.startswith("_")}
        row["reply_text"] = reply
        if not row.get("video_url") and row.get("work_id"):
            row["video_url"] = f"https://www.douyin.com/video/{row['work_id']}"
        targets.append(row)
        per_video[vid] = per_video.get(vid, 0) + 1
    return targets


def save_analysis(
    data: dict,
    analyses: list[dict],
    *,
    keyword: str,
    profile: BrandProfile | None = None,
    out_dir: Path | None = None,
) -> Path:
    out_dir = out_dir or DOUYIN_SCRAPER_OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r'[\\/:*?"<>|]', "_", keyword)[:30]
    path = out_dir / f"{safe_kw}_智能分析_{ts}.json"
    bp = profile or BrandProfile(keyword=keyword)
    session_files = sorted(TRANSCRIPT_DIR.glob("reply_*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    payload = {
        "keyword": keyword,
        "brand_profile": {
            "primary_brand": bp.primary_brand,
            "alt_brands": bp.alt_brands,
            "price": bp.price,
            "coupon_note": bp.coupon_note,
            "price_note": bp.price_note,
            "avoid_words": bp.avoid_words,
        },
        "agent_session": str(session_files[0]) if session_files else "",
        "analyzed_at": datetime.now().isoformat(timespec="seconds"),
        "total": len(analyses),
        "reply_candidates": sum(1 for a in analyses if a.get("should_reply")),
        "analyses": analyses,
        "source_json": data.get("keyword", ""),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def save_reply_record(
    analyses: list[dict],
    *,
    keyword: str,
    profile: BrandProfile | None = None,
    analysis_path: str | Path = "",
    source_files: dict[str, str] | None = None,
    scrape_summary: dict | None = None,
    targets: list[dict] | None = None,
    reply_result: dict | None = None,
    dry_run: bool = False,
    out_dir: Path | None = None,
) -> Path:
    """保存完整回复记录（含分析结果 + 实际发送状态），格式同智能分析 JSON。"""
    out_dir = out_dir or DOUYIN_SCRAPER_OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r'[\\/:*?"<>|]', "_", keyword)[:30]
    path = out_dir / f"{safe_kw}_智能回复记录_{ts}.json"
    bp = profile or BrandProfile(keyword=keyword)
    replied_at = datetime.now().isoformat(timespec="seconds")

    cid_to_result: dict[str, dict] = {}
    for r in (reply_result or {}).get("results") or []:
        comment = r.get("comment") or {}
        cid = str(comment.get("cid", ""))
        if cid:
            cid_to_result[cid] = r

    target_cids = {str(t.get("cid", "")) for t in (targets or []) if t.get("cid")}
    enriched: list[dict] = []
    replies: list[dict] = []

    for a in analyses:
        row = {k: v for k, v in a.items() if not k.startswith("_")}
        cid = str(a.get("cid", ""))
        if cid in cid_to_result:
            res = cid_to_result[cid]
            if dry_run:
                row["reply_status"] = "dry_run"
            elif res.get("ok"):
                row["reply_status"] = "sent"
            else:
                row["reply_status"] = "failed"
            row["replied_at"] = replied_at
            row["reply_error"] = res.get("error", "")
            replies.append(row)
        elif cid in target_cids:
            row["reply_status"] = "skipped"
        enriched.append(row)

    success = sum(1 for r in replies if r.get("reply_status") == "sent")
    failed = sum(1 for r in replies if r.get("reply_status") == "failed")
    dry_count = sum(1 for r in replies if r.get("reply_status") == "dry_run")

    session_files = sorted(TRANSCRIPT_DIR.glob("reply_*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    payload = {
        "keyword": keyword,
        "brand_profile": {
            "primary_brand": bp.primary_brand,
            "alt_brands": bp.alt_brands,
            "price": bp.price,
            "coupon_note": bp.coupon_note,
            "price_note": bp.price_note,
            "avoid_words": bp.avoid_words,
        },
        "agent_session": str(session_files[0]) if session_files else "",
        "source_files": source_files or {},
        "analysis_path": str(analysis_path),
        "scraped_at": (scrape_summary or {}).get("scraped_at", ""),
        "analyzed_at": (scrape_summary or {}).get("analyzed_at", ""),
        "replied_at": replied_at,
        "scrape_summary": scrape_summary or {},
        "reply_summary": {
            "candidates": sum(1 for a in analyses if a.get("should_reply")),
            "attempted": len(targets or []),
            "success": success,
            "failed": failed,
            "dry_run": dry_count,
        },
        "total": len(enriched),
        "reply_candidates": sum(1 for a in enriched if a.get("should_reply")),
        "analyses": enriched,
        "replies": replies,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def run_smart_reply_plan(
    json_path: str | Path,
    keyword: str,
    *,
    brand: str = "",
    brands: str = "",
    price: str = "",
    product_context: str = "",
    limit: int = 5,
    min_score: float = 0.55,
    max_per_video: int = 2,
    use_llm: bool = True,
    semantic_rescue: bool = True,
    skip_replied: set[str] | None = None,
    source_files: dict[str, str] | None = None,
    scrape_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """分析 JSON 评论并生成回复计划（不执行浏览器）。"""
    data, inferred_kw = load_comment_source(json_path)
    keyword = keyword or inferred_kw or data.get("keyword", "")
    profile = load_brand_profile(
        keyword, brand=brand, brands=brands, price=price, product_context=product_context
    )
    comments = collect_comments(data)
    analyses = analyze_comments(
        comments, keyword, profile=profile, use_llm=use_llm, semantic_rescue=semantic_rescue
    )
    targets = pick_reply_targets(
        analyses,
        min_score=min_score,
        limit=limit,
        max_per_video=max_per_video,
        skip_replied=skip_replied,
        profile=profile,
    )
    analysis_path = save_analysis(data, analyses, keyword=keyword, profile=profile)
    analyzed_at = datetime.now().isoformat(timespec="seconds")
    return {
        "keyword": keyword,
        "total_comments": len(comments),
        "analyses": analyses,
        "targets": targets,
        "analysis_path": str(analysis_path),
        "source_files": source_files or {Path(json_path).suffix.lstrip("."): str(json_path)},
        "scrape_summary": {
            **(scrape_summary or {}),
            "analyzed_at": analyzed_at,
            "total_comments": len(comments),
            "reply_targets": len(targets),
        },
    }


def print_analysis_preview(
    targets: list[dict],
    *,
    analyses: list[dict] | None = None,
    limit: int = 10,
) -> None:
    if analyses:
        candidates = [
            a for a in analyses if a.get("should_reply") and a.get("reply_text")
        ]
        candidates.sort(key=lambda x: float(x.get("intent_score") or 0), reverse=True)
        print(f"\nAgent 建议回复（共 {len(candidates)} 条，显示前 {min(limit, len(candidates))} 条）:")
        for i, t in enumerate(candidates[:limit], 1):
            print(
                f"  [{i}] {t.get('nickname')} | 分={t.get('intent_score')} | {t.get('intent_type')} | {t.get('source', '')}"
            )
            print(f"      评论: {(t.get('text') or '')[:60]}")
            print(f"      回复: {t.get('reply_text', '')}")
            print(f"      理由: {t.get('reason', '')[:60]}")
        skipped = [a for a in analyses if not a.get("should_reply") and a.get("reason")]
        if skipped:
            print(f"\n跳过 {len(skipped)} 条（示例）:")
            for t in skipped[:5]:
                print(f"  - {t.get('nickname')}: {(t.get('text') or '')[:30]} → {t.get('reason', '')[:40]}")

    print(f"\n最终待发送（风控筛选后 {len(targets)} 条）:")
    for i, t in enumerate(targets[:limit], 1):
        print(
            f"  [{i}] {t.get('nickname')} | 分={t.get('intent_score')} | {t.get('intent_type')}"
        )
        print(f"      评论: {(t.get('text') or '')[:40]}")
        print(f"      回复: {t.get('reply_text', '')[:80]}")


def load_analysis_file(analysis_path: str | Path) -> dict[str, Any]:
    """加载 *_智能分析_*.json。"""
    path = Path(analysis_path)
    if not path.exists():
        raise FileNotFoundError(f"分析文件不存在: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if "analyses" not in data:
        raise ValueError(f"不是智能分析 JSON（缺少 analyses 字段）: {path}")
    return data


def filter_analyses_by_video(
    analyses: list[dict],
    *,
    video_url: str = "",
    work_id: str = "",
) -> list[dict]:
    """仅保留指定视频下的分析结果。"""
    if not video_url and not work_id:
        return analyses
    target_id = str(work_id or "").strip()
    if not target_id and video_url:
        from douyin_scraper.parser import extract_aweme_id

        target_id = extract_aweme_id(video_url)
    if not target_id:
        return analyses

    out: list[dict] = []
    for row in analyses:
        wid = str(row.get("work_id") or "").strip()
        if not wid and row.get("video_url"):
            try:
                from douyin_scraper.parser import extract_aweme_id

                wid = extract_aweme_id(str(row["video_url"]))
            except ValueError:
                wid = ""
        if wid == target_id:
            out.append(row)
    return out


def build_plan_from_analysis(
    analysis_path: str | Path,
    *,
    keyword: str = "",
    limit: int = 0,
    min_score: float = 0.45,
    max_per_video: int = 50,
    skip_replied: set[str] | None = None,
    video_url: str = "",
    work_id: str = "",
) -> dict[str, Any]:
    """从已有智能分析 JSON 构建回复计划（不调用 Agent）。"""
    data = load_analysis_file(analysis_path)
    kw = keyword or data.get("keyword", "")
    analyses = filter_analyses_by_video(
        data.get("analyses") or [],
        video_url=video_url,
        work_id=work_id,
    )
    done = skip_replied if skip_replied is not None else set()
    bp = data.get("brand_profile") or {}
    profile = load_brand_profile(
        kw,
        brand=bp.get("primary_brand", ""),
        price=str(bp.get("price") or ""),
    )
    targets = pick_reply_targets(
        analyses,
        min_score=min_score,
        limit=limit,
        max_per_video=max_per_video,
        skip_replied=done,
        profile=profile,
    )
    return {
        "keyword": kw,
        "analysis_path": str(Path(analysis_path).resolve()),
        "analyses": analyses,
        "targets": targets,
        "total_comments": data.get("total", len(analyses)),
        "reply_candidates": data.get(
            "reply_candidates", sum(1 for a in analyses if a.get("should_reply"))
        ),
        "brand_profile": data.get("brand_profile") or {},
        "analyzed_at": data.get("analyzed_at", ""),
    }


async def run_reply_from_analysis_async(
    analysis_path: str | Path,
    *,
    keyword: str = "",
    brand: str = "",
    price: str = "",
    limit: int = 0,
    min_score: float = 0.45,
    max_per_video: int = 50,
    video_url: str = "",
    work_id: str = "",
    dry_run: bool = False,
    headless: bool = False,
    delay_range: tuple[float, float] = (60.0, 60.0),
) -> dict[str, Any]:
    """从已有智能分析 JSON 直接回复，跳过抓取与 Agent 分析。"""
    from douyin_scraper.browser_reply import _load_progress, batch_reply

    done = _load_progress()
    plan = build_plan_from_analysis(
        analysis_path,
        keyword=keyword,
        limit=limit,
        min_score=min_score,
        max_per_video=max_per_video,
        skip_replied=done,
        video_url=video_url,
        work_id=work_id,
    )

    print(f"从已有分析加载: {plan['analysis_path']}")
    video_hint = ""
    if video_url or work_id:
        from douyin_scraper.parser import extract_aweme_id

        vid = work_id or extract_aweme_id(video_url)
        video_hint = f" | 仅视频 {vid}"
    print(
        f"关键词={plan['keyword']}{video_hint} | 本批分析 {len(plan['analyses'])} 条 | "
        f"待回复 {len(plan['targets'])} 条（已跳过已回复 {len(done)} 条）"
    )

    preview_n = limit if limit > 0 else 20
    print_analysis_preview(
        plan["targets"], analyses=plan.get("analyses"), limit=max(preview_n, 20)
    )

    if not plan["targets"]:
        print("\n没有符合条件的评论需要回复")
        return {**plan, "total": 0, "success": 0, "failed": 0}

    if dry_run:
        print("\n（试运行：将模拟回复，不真正发送）")

    reply_result = await batch_reply(
        targets=plan["targets"],
        text="",
        dry_run=dry_run,
        delay_range=delay_range,
        headless=headless,
    )

    bp = plan.get("brand_profile") or {}
    profile = load_brand_profile(
        plan["keyword"],
        brand=brand or bp.get("primary_brand", ""),
        price=price or bp.get("price", ""),
    )
    record_path = save_reply_record(
        plan.get("analyses") or [],
        keyword=plan["keyword"],
        profile=profile,
        analysis_path=plan["analysis_path"],
        targets=plan["targets"],
        reply_result=reply_result,
        dry_run=dry_run,
        scrape_summary={"analyzed_at": plan.get("analyzed_at", "")},
    )
    print(f"回复记录已保存: {record_path}")

    return {**plan, **reply_result, "record_path": str(record_path)}


def run_reply_from_analysis_sync(**kwargs: Any) -> dict[str, Any]:
    import asyncio

    return asyncio.run(run_reply_from_analysis_async(**kwargs))


async def run_smart_reply_async(
    json_path: str | Path,
    keyword: str,
    *,
    brand: str = "",
    brands: str = "",
    price: str = "",
    product_context: str = "",
    limit: int = 5,
    min_score: float = 0.55,
    max_per_video: int = 2,
    use_llm: bool = True,
    semantic_rescue: bool = True,
    analyze_only: bool = False,
    dry_run: bool = False,
    headless: bool = False,
    delay_range: tuple[float, float] = (60.0, 60.0),
    source_files: dict[str, str] | None = None,
    scrape_summary: dict[str, Any] | None = None,
    browser_session: Any | None = None,
) -> dict[str, Any]:
    from douyin_scraper.browser_reply import _load_progress, batch_reply

    done = _load_progress()
    if browser_session and not analyze_only:
        print("（Agent 分析中，请勿关闭浏览器；分析结束后自动回复）")
    plan = run_smart_reply_plan(
        json_path,
        keyword,
        brand=brand,
        brands=brands,
        price=price,
        product_context=product_context,
        limit=limit,
        min_score=min_score,
        max_per_video=max_per_video,
        use_llm=use_llm,
        semantic_rescue=semantic_rescue,
        skip_replied=done,
        source_files=source_files,
        scrape_summary=scrape_summary,
    )
    print(f"分析已保存: {plan['analysis_path']}")
    preview_n = limit if limit > 0 else 20
    print_analysis_preview(plan["targets"], analyses=plan.get("analyses"), limit=max(preview_n, 20))

    if analyze_only:
        print("\n（仅分析模式，未执行回复）")
        return plan

    if not plan["targets"]:
        print("\n没有符合条件的评论需要回复")
        return {**plan, "total": 0, "success": 0, "failed": 0}

    if dry_run:
        print("\n（试运行：将模拟回复，不真正发送）")

    targets = plan["targets"]
    if browser_session and not analyze_only:
        from douyin_scraper.browser_comment_index import enrich_reply_targets_with_positions
        from douyin_scraper.browser_session import ensure_page_ready
        from autodouyin import wait_until_logged_in

        print("\n分析完成，准备自动回复（若浏览器曾关闭将自动重连）…")
        page = await ensure_page_ready(browser_session, headless=headless)
        await wait_until_logged_in(page, browser_session.context)
        try:
            targets = await enrich_reply_targets_with_positions(page, targets)
        except Exception:
            page = await ensure_page_ready(browser_session, headless=headless)
            targets = await enrich_reply_targets_with_positions(page, targets)

    reply_result = await batch_reply(
        targets=targets,
        text="",
        dry_run=dry_run,
        delay_range=delay_range,
        headless=headless,
        browser_session=browser_session,
    )

    record_path = save_reply_record(
        plan.get("analyses") or [],
        keyword=plan.get("keyword", keyword),
        profile=load_brand_profile(plan.get("keyword", keyword), brand=brand, price=price),
        analysis_path=plan.get("analysis_path", ""),
        source_files=plan.get("source_files"),
        scrape_summary=plan.get("scrape_summary"),
        targets=plan["targets"],
        reply_result=reply_result,
        dry_run=dry_run,
    )
    print(f"回复记录已保存: {record_path}")

    return {**plan, **reply_result, "record_path": str(record_path)}


def run_smart_reply_sync(**kwargs: Any) -> dict[str, Any]:
    import asyncio

    return asyncio.run(run_smart_reply_async(**kwargs))


def _streaming_reply_text(
    analysis: dict,
    *,
    profile: BrandProfile,
    seen_replies: set[str],
) -> str:
    reply = apply_reply_style(
        (analysis.get("reply_text") or "").strip(),
        profile,
        intent_type=str(analysis.get("intent_type") or ""),
        cid=str(analysis.get("cid") or ""),
    )
    if not reply or reply in seen_replies:
        return ""
    return reply


def _eligible_for_streaming_reply(
    analysis: dict,
    *,
    min_score: float,
    profile: BrandProfile,
    skip_replied: set[str],
    per_video_counts: dict[str, int],
    work_id: str,
    max_per_video: int,
    seen_replies: set[str],
) -> tuple[bool, str]:
    cid = str(analysis.get("cid", ""))
    if cid and cid in skip_replied:
        return False, "已回复过"
    if not analysis.get("should_reply"):
        return False, ""
    if float(analysis.get("intent_score") or 0) < min_score:
        return False, ""
    if analysis.get("risk_level") == "high":
        return False, ""
    if per_video_counts.get(work_id, 0) >= max_per_video:
        return False, "本视频已达回复上限"
    if not _streaming_reply_text(analysis, profile=profile, seen_replies=seen_replies):
        return False, ""
    return True, ""


async def _analyze_one_streaming(
    comment: dict,
    *,
    keyword: str,
    profile: BrandProfile,
    agent: CommentReplyAgent,
    use_llm: bool,
) -> dict:
    import asyncio

    ok, reason = streaming_hard_prefilter(comment)
    if not ok:
        return _make_rule_skip_entry(comment, reason)

    if use_llm and agent.available:
        nick = (comment.get("nickname") or "网友")[:12]
        preview = (comment.get("text") or "")[:24]
        print(f"  · {nick}: {preview} | Agent分析中…", flush=True)
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(agent.analyze_one, comment),
                timeout=90.0,
            )
        except asyncio.TimeoutError:
            print("  · Agent 超时，改用规则模板", flush=True)
            result = _rule_analyze_one(comment, keyword, profile)
        return {**comment, **result}
    return {**comment, **_rule_analyze_one(comment, keyword, profile)}


async def run_streaming_smart_reply_async(
    scraper: Any,
    keyword: str,
    videos: list[dict],
    *,
    search_mode: str = "browser",
    brand: str = "",
    brands: str = "",
    price: str = "",
    product_context: str = "",
    limit: int = 0,
    min_score: float = 0.55,
    max_per_video: int = 2,
    use_llm: bool = True,
    semantic_rescue: bool = True,
    analyze_only: bool = False,
    dry_run: bool = False,
    headless: bool = False,
    delay_range: tuple[float, float] = (60.0, 60.0),
    max_comments_per_video: int = 0,
    with_replies: bool = True,
    max_replies_per_comment: int = 20,
    full_comments: bool = True,
    browser_session: Any | None = None,
    on_progress: Any | None = None,
    video_sleep_range: tuple[float, float] = (2.0, 3.5),
) -> dict[str, Any]:
    """逐条流水线：每出现一条评论 → 分析（邻近语境）→ 符合条件立即回复。"""
    import asyncio

    from autodouyin import random_delay, wait_until_logged_in
    from douyin_scraper.browser_reply import (
        _comment_match_parts,
        _comment_position_kwargs,
        _load_progress,
        reply_to_comment,
    )
    from douyin_scraper.browser_session import ensure_page_ready, open_browser_session

    done = _load_progress()
    profile = load_brand_profile(
        keyword, brand=brand, brands=brands, price=price, product_context=product_context
    )
    _load_llm_env()
    agent = CommentReplyAgent(keyword, profile, all_comments=[])
    if use_llm and not agent.available:
        api_key = os.getenv("ANTHROPIC_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
        try:
            import anthropic  # noqa: F401
        except ImportError:
            anthropic = None  # type: ignore
        print(
            "\n错误: Agent 未就绪，当前在用规则模板（会漏掉大量可回复评论）。\n"
            f"  配置文件: {AGENT_ENV}\n"
            f"  API Key 已读取: {'是' if api_key else '否（检查 .env）'}\n"
            f"  anthropic 包: {'已安装' if anthropic else '未安装'}\n"
            "  修复: pip install anthropic python-dotenv -r douyin_scraper/requirements.txt\n",
            file=sys.stderr,
            flush=True,
        )
    page = browser_session.page if browser_session else None
    owns_session = browser_session is None and (full_comments or not analyze_only)

    if owns_session:
        browser_session = await open_browser_session(headless=headless)
        page = browser_session.page

    all_analyses: list[dict] = []
    all_comments: list[dict] = []
    items: list[dict] = []
    reply_results: list[dict] = []
    per_video_counts: dict[str, int] = {}
    seen_replies: set[str] = set()
    processed_cids: set[str] = set()
    replied_cids: set[str] = set()
    total_dispatched = 0
    success_count = 0
    scraped_at = datetime.now().isoformat(timespec="seconds")

    print(f"\n=== 逐条流水线：每视频 抓全 → 批量分析 → 筛选回复 ===")
    print(f"视频数={len(videos)} | 回复上限={limit or '不限'} | 每视频最多回复={max_per_video}")
    if use_llm:
        print("分析策略: 抓取到的评论全部由 Agent 筛选（仅跳过空评）")
    else:
        print("分析策略: 规则模板（未启用 Agent，可加 API Key 或去掉 --no-llm）")

    def _quota_full() -> bool:
        return limit > 0 and total_dispatched >= limit

    def _video_quota_full(vid: str) -> bool:
        return per_video_counts.get(vid, 0) >= max_per_video

    async def _reply_one(target: dict, url: str) -> dict:
        nonlocal page, browser_session, owns_session, total_dispatched, success_count
        if page is None:
            browser_session = await open_browser_session(headless=headless)
            page = browser_session.page
            owns_session = True
            page = await ensure_page_ready(browser_session, headless=headless)
            await wait_until_logged_in(page, browser_session.context)

        reply_text = target.get("reply_text") or ""
        score = target.get("intent_score")
        extra = f" | 分={score}" if score is not None else ""
        print(
            f"  → 回复 [{total_dispatched + 1}/{limit or '∞'}] "
            f"{target.get('nickname')} | {(target.get('text') or '')[:28]}{extra}"
        )
        print(f"     {reply_text[:50]}")
        nick, match_text = _comment_match_parts(target)
        pos_kwargs = _comment_position_kwargs(target)
        is_sub = bool(target.get("is_reply"))
        skip_expand = not is_sub
        top_level_only = not is_sub
        page = await ensure_page_ready(browser_session, headless=headless)
        res: dict = {"ok": False, "error": "未执行"}
        try:
            for attempt in range(2):
                if attempt == 1:
                    from douyin_scraper.browser_comment_index import (
                        hydrate_comment_list,
                        index_video_comment_positions,
                    )
                    from douyin_scraper.browser_reply import ensure_video_comment_context

                    print("     定位失败，重新加载视频页后重试…", flush=True)
                    await ensure_video_comment_context(page, url)
                    await hydrate_comment_list(page, min_top_level=18)
                    reindexed = await index_video_comment_positions(
                        page, url, [target], max_scrolls=40, skip_navigation=True
                    )
                    if reindexed:
                        target = {**target, **reindexed[0]}
                        pos_kwargs = _comment_position_kwargs(target)
                        nick, match_text = _comment_match_parts(target)

                res = await reply_to_comment(
                    page,
                    url,
                    reply_text,
                    cid=str(target.get("cid", "")),
                    text_match=match_text,
                    nickname=nick,
                    dry_run=dry_run,
                    same_page=(attempt == 0),
                    skip_expand=skip_expand,
                    top_level_only=top_level_only,
                    **pos_kwargs,
                )
                if res.get("ok"):
                    break
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        reply_results.append({**res, "comment": target})
        total_dispatched += 1
        if res.get("ok"):
            success_count += 1
            if dry_run:
                print("     ✓ 试运行通过（已定位，未发送）", flush=True)
            else:
                print("     ✓ 已发送", flush=True)
        else:
            print(f"     ✗ {res.get('error', '失败')}", flush=True)
        if not _quota_full():
            if dry_run:
                await random_delay(0.8, 1.5)
            else:
                await random_delay(*delay_range)
        return res

    async def _collect_comment(
        raw: dict,
        *,
        work_id: str,
        url: str,
        video: dict,
        video_buffer: list[dict],
        track_global: bool = True,
    ) -> None:
        """阶段1：仅抓取评论，不调用 Agent。"""
        cid = str(raw.get("cid", ""))
        if cid and cid in processed_cids:
            return
        if cid:
            processed_cids.add(cid)

        row = {
            **raw,
            "work_id": work_id,
            "video_title": video.get("title", ""),
            "video_nickname": video.get("nickname", ""),
            "video_url": url,
        }
        video_buffer.append(row)
        if track_global:
            all_comments.append(row)

    async def _analyze_video_comments(
        video_buffer: list[dict],
        *,
        work_id: str,
        url: str,
    ) -> list[dict]:
        """阶段2：本视频评论抓完后，批量 Agent 分析（含邻近语境）。"""
        if not video_buffer:
            return []
        agent.set_video_comments(video_buffer)
        print(
            f"  阶段2/3: Agent 批量分析 {len(video_buffer)} 条（参考上下相邻评论）…",
            flush=True,
        )
        analyses = await asyncio.to_thread(
            analyze_comments,
            video_buffer,
            keyword,
            profile=profile,
            use_llm=use_llm,
            semantic_rescue=semantic_rescue,
            agent=agent,
            streaming=True,
            agent_batch_size=0,
        )
        for row in analyses:
            row.setdefault("work_id", work_id)
            row.setdefault("video_url", url)
        candidates = [
            a
            for a in analyses
            if a.get("should_reply") and a.get("reply_text")
        ]
        candidates.sort(key=lambda x: float(x.get("intent_score") or 0), reverse=True)
        print(f"  分析完成: 建议回复 {len(candidates)} 条", flush=True)
        for t in candidates[:5]:
            print(
                f"    · {t.get('nickname')} | 分={t.get('intent_score')} | "
                f"{(t.get('text') or '')[:24]} → {(t.get('reply_text') or '')[:22]}",
                flush=True,
            )
        if len(candidates) > 5:
            print(f"    … 另有 {len(candidates) - 5} 条候选", flush=True)
        return analyses

    async def _reply_video_targets(
        work_id: str,
        url: str,
        video_analyses: list[dict],
    ) -> None:
        """本视频分析完成后，按分数筛选待回复评论并挨个发送。"""
        nonlocal page
        if analyze_only or _quota_full() or not video_analyses:
            return

        remaining = (limit - total_dispatched) if limit > 0 else 10**9
        eligible_count = sum(
            1
            for a in video_analyses
            if a.get("should_reply")
            and float(a.get("intent_score") or 0) >= min_score
            and a.get("reply_text")
            and str(a.get("cid", "")) not in (done | replied_cids)
            and a.get("risk_level") != "high"
        )
        sub_skipped = sum(
            1
            for a in video_analyses
            if a.get("should_reply")
            and a.get("is_reply")
            and float(a.get("intent_score") or 0) >= min_score
        )
        if sub_skipped:
            print(f"  已跳过 {sub_skipped} 条子评论（仅回复一级评论）", flush=True)
        targets = pick_reply_targets(
            video_analyses,
            min_score=min_score,
            limit=remaining,
            max_per_video=max_per_video,
            skip_replied=done | replied_cids,
            profile=profile,
            per_video_counts={},
        )
        if not targets:
            print("  本视频无待回复评论（分析完成）")
            return

        if eligible_count > len(targets):
            print(
                f"  注: 本视频 {eligible_count} 条候选达标，"
                f"受每视频上限 max-per-video={max_per_video} "
                f"及总上限限制，本轮回复 {len(targets)} 条"
            )

        print(f"\n  阶段3/3: 待回复 {len(targets)} 条（按分数筛选）:")
        for i, t in enumerate(targets, 1):
            print(
                f"    [{i}] {t.get('nickname')} | 分={t.get('intent_score')} | "
                f"{(t.get('text') or '')[:28]}"
            )
            print(f"        → {(t.get('reply_text') or '')[:50]}")

        if page and full_comments:
            from douyin_scraper.browser_comment_index import index_video_comment_positions
            from douyin_scraper.browser_reply import ensure_video_comment_context

        min_visible = max(15, min(len(targets) * 4 + 10, 30))
        print(
            f"  阶段3前: 刷新评论区并展开子回复（待回复 {len(targets)} 条，预加载≥{min_visible} 条）…",
            flush=True,
        )
        await ensure_video_comment_context(
            page, url, min_top_level=min_visible
        )
        targets = await index_video_comment_positions(
            page,
            url,
            targets,
            max_scrolls=40,
            skip_navigation=True,
        )

        for target in targets:
            if _quota_full():
                break
            cid = str(target.get("cid", ""))
            reply_text = (target.get("reply_text") or "").strip()
            if reply_text:
                seen_replies.add(reply_text)
            res = await _reply_one(target, url)
            if res.get("ok") or dry_run:
                per_video_counts[work_id] = per_video_counts.get(work_id, 0) + 1
                if cid:
                    replied_cids.add(cid)
                    done.add(cid)
                    from douyin_scraper.browser_reply import _save_progress

                    if res.get("ok") and not dry_run:
                        _save_progress(cid)

    try:
        if page and not analyze_only:
            page = await ensure_page_ready(browser_session, headless=headless)
            await wait_until_logged_in(page, browser_session.context)

        for index, video in enumerate(videos, 1):
            if _quota_full() and not analyze_only:
                print(f"\n已达回复上限 {limit}，后续视频仅抓取分析不回复")

            if on_progress:
                on_progress(index, len(videos), video)

            work_id = str(video.get("work_id", ""))
            url = video.get("work_url") or f"https://www.douyin.com/video/{work_id}"
            item: dict[str, Any] = {
                "video": video,
                "comments": [],
                "fetched_comment_count": 0,
            }
            video_buffer: list[dict] = []
            video_analyses: list[dict] = []

            try:
                if full_comments and page is not None:
                    from douyin_scraper.browser_comments import (
                        extract_comments_from_current_page,
                        scrape_video_comments_full,
                    )

                    item["scrape_mode"] = "browser+api"
                    print(
                        "  阶段1/3: 浏览器滚动抓全（展开子回复）+ API 补全…",
                        flush=True,
                    )

                    scraper.reload_cookies()
                    browser_rows: list[dict] = []
                    try:
                        browser_rows = await scrape_video_comments_full(
                            page, url, work_id=work_id
                        )
                    except Exception as exc:
                        print(f"  浏览器抓评论异常: {exc}", flush=True)

                    api_rows: list[dict] = []
                    api_error = ""
                    reply_cap = (
                        max_replies_per_comment if max_replies_per_comment > 0 else 0
                    )
                    for api_try in range(2):
                        if api_try:
                            print("  API 无数据，刷新 Cookie 后重试…", flush=True)
                            scraper.reload_cookies()
                            await asyncio.sleep(1.5)
                        try:
                            api_rows = await asyncio.to_thread(
                                scraper.get_comments,
                                url,
                                max_count=0,
                                with_replies=True,
                                max_replies_per_comment=reply_cap,
                            )
                        except Exception as exc:
                            api_error = str(exc)
                            api_rows = []
                        if api_rows:
                            break

                    if not browser_rows and api_rows:
                        print(
                            "  浏览器未抓到评论，使用 API 数据…",
                            flush=True,
                        )
                        merged = [
                            {
                                **raw,
                                "work_id": work_id,
                                "video_url": url,
                                "source": "api",
                            }
                            for raw in api_rows
                        ]
                        item["scrape_mode"] = "api_fallback"
                    elif not browser_rows and not api_rows:
                        print(
                            f"  浏览器与 API 均无数据（{api_error or '空列表'}）",
                            flush=True,
                        )
                        merged = []
                    else:
                        merged = merge_browser_and_api_comments(
                            browser_rows,
                            api_rows,
                            work_id=work_id,
                            url=url,
                        )
                        bro_n = sum(1 for r in merged if "browser" in str(r.get("source", "")))
                        print(
                            f"  合并完成: 浏览器 {len(browser_rows)} + API {len(api_rows)} "
                            f"→ 去重后 {len(merged)} 条（含位置信息 {bro_n} 条）",
                            flush=True,
                        )

                    try:
                        video_info = await asyncio.to_thread(scraper.get_video, url)
                        shown = int(video_info.get("comment_count") or 0)
                        if shown and len(merged) < shown:
                            print(
                                f"  提示: 视频显示 {shown} 条评论，当前抓到 {len(merged)} 条，"
                                "可能仍有折叠回复或未加载项",
                                flush=True,
                            )
                    except Exception:
                        pass

                    for li, raw in enumerate(merged):
                        row = {
                            **raw,
                            "work_id": work_id,
                            "video_title": video.get("title", ""),
                            "video_nickname": video.get("nickname", ""),
                            "video_url": url,
                            "list_index": raw.get("list_index", li),
                        }
                        video_buffer.append(row)
                        cid = str(row.get("cid", ""))
                        if cid and cid in processed_cids:
                            continue
                        if cid:
                            processed_cids.add(cid)
                        all_comments.append(row)
                else:
                    comments = await asyncio.to_thread(
                        scraper.get_comments,
                        url,
                        max_count=max_comments_per_video,
                        with_replies=with_replies,
                        max_replies_per_comment=max_replies_per_comment,
                    )
                    item["scrape_mode"] = "api"
                    print(f"  阶段1/3: API 抓取 {len(comments)} 条…")
                    if page is not None and not analyze_only:
                        await page.goto(url, wait_until="domcontentloaded")
                    for li, raw in enumerate(comments):
                        raw = {**raw, "list_index": raw.get("list_index", li)}
                        await _collect_comment(
                            raw,
                            work_id=work_id,
                            url=url,
                            video=video,
                            video_buffer=video_buffer,
                        )

                item["comments"] = video_buffer
                item["fetched_comment_count"] = len(video_buffer)
                top = sum(1 for c in video_buffer if not c.get("is_reply"))
                replies = len(video_buffer) - top
                print(
                    f"  阶段1完成: 共 {len(video_buffer)} 条（一级 {top} + 子回复 {replies}）",
                    flush=True,
                )
                if top <= 10 and item.get("scrape_mode") not in ("browser+api", "api_primary"):
                    print(
                        "  提示: 抓取条数偏少，可能是评论区未滚完或子回复未展开",
                        flush=True,
                    )

                video_analyses = await _analyze_video_comments(
                    video_buffer, work_id=work_id, url=url
                )
                all_analyses.extend(video_analyses)

                if not analyze_only:
                    await _reply_video_targets(work_id, url, video_analyses)

                print(
                    f"  本视频结束: 已回复 {per_video_counts.get(work_id, 0)} 条"
                )
            except Exception as exc:
                item["error"] = str(exc)
                print(f"  ✗ 处理失败: {exc}")

            items.append(item)
            if index < len(videos):
                await random_delay(*video_sleep_range)
    finally:
        if owns_session and browser_session:
            await browser_session.close(save_cookie=not dry_run)

    comment_mode = "browser_full" if full_comments and page else "api"
    data = scraper._pack_search_comments_result(
        keyword,
        videos,
        items,
        all_comments,
        search_mode=search_mode,
        num_videos=len(videos),
        max_comments_per_video=max_comments_per_video,
        sort_type="0",
        publish_time="0",
        use_browser=bool(page),
        with_replies=with_replies,
        max_replies_per_comment=max_replies_per_comment,
        comment_mode=comment_mode,
    )
    data["pipeline_mode"] = "per_video_analyze_then_reply"

    from douyin_scraper.export import save_search_comments

    saved = save_search_comments(data)
    source_files = {k: str(v) for k, v in saved.items()}
    scrape_summary = {
        "scraped_at": scraped_at,
        "video_count": len(videos),
        "success_count": sum(1 for i in items if i.get("fetched_comment_count")),
        "total_comments": len(all_comments),
        "pipeline_mode": "per_video_analyze_then_reply",
    }
    analysis_path = save_analysis(data, all_analyses, keyword=keyword, profile=profile)
    analyzed_at = datetime.now().isoformat(timespec="seconds")
    scrape_summary["analyzed_at"] = analyzed_at

    remaining_quota = limit if limit > 0 else 10**9
    global_targets = pick_reply_targets(
        all_analyses,
        min_score=min_score,
        limit=remaining_quota,
        max_per_video=max_per_video,
        skip_replied=done,
        profile=profile,
    )
    print_analysis_preview(global_targets, analyses=all_analyses, limit=max(limit or 20, 20))

    reply_result = {
        "total": total_dispatched,
        "success": success_count,
        "failed": total_dispatched - success_count,
        "results": reply_results,
        "dry_run": dry_run,
    }
    record_path = ""
    if not analyze_only and reply_results:
        record_path = str(
            save_reply_record(
                all_analyses,
                keyword=keyword,
                profile=profile,
                analysis_path=str(analysis_path),
                source_files=source_files,
                scrape_summary=scrape_summary,
                targets=global_targets,
                reply_result=reply_result,
                dry_run=dry_run,
            )
        )
        print(f"回复记录已保存: {record_path}")

    return {
        "keyword": keyword,
        "total_comments": len(all_comments),
        "analyses": all_analyses,
        "targets": global_targets,
        "analysis_path": str(analysis_path),
        "source_files": source_files,
        "scrape_summary": scrape_summary,
        "saved": saved,
        **reply_result,
        "record_path": record_path,
    }
