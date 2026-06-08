from typing import Literal, Optional

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# 枚举
# ---------------------------------------------------------------------------

AssetType = Literal[
    "image",
    "video",
    "audio",
    "generated_card",
    "text_card",
    "background",
    "unknown",
]

AssetSource = Literal[
    "user_upload",
    "generated_card",
    "web_broll",
    "ai_generated",
    "system_fallback",
]

VisualClass = Literal[
    "core_product_visual",
    "core_data_visual",
    "core_experiment_visual",
    "keyword_trigger_visual",
    "text_card",
    "concept_explainer",
    "reuse_previous_visual",
    "atmosphere_broll",
    "fallback_background",
]

Pattern = Literal[
    "keyword_cascade",
    "product_grid",
    "elimination_board",
    "ingredient_warning_card",
    "experiment_flow",
    "result_card",
    "chapter_card",
    "concept_explainer",
    "atmosphere_background",
    "fallback_background",
]

Layer = Literal["main", "background", "overlay"]

FitMode = Literal["cover", "contain", "fill", "none"]

EffectType = Literal[
    "none",
    "fade_in",
    "fade_out",
    "pop_in",
    "slide_in_bottom",
    "slide_in_left",
    "slide_in_right",
    "slide_in_top",
    "slight_zoom",
    "ken_burns_zoom_in",
    "ken_burns_pan_left",
    "bounce_in",
    "zoom_in_center",
    "static",
]

# ---------------------------------------------------------------------------
# 子模型
# ---------------------------------------------------------------------------


class EffectStep(BaseModel):
    type: EffectType = "none"
    duration: float = 0.0
    params: dict = Field(default_factory=dict)


class RenderEffect(BaseModel):
    enter: EffectStep = Field(default_factory=EffectStep)
    hold: Optional[EffectStep] = None
    exit: Optional[EffectStep] = None


class RenderLayout(BaseModel):
    type: str = "full_screen"
    x: int = 0
    y: int = 0
    width: int = 1080
    height: int = 1920
    fit: FitMode = "cover"
    z_index: int = 0
    params: dict = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 核心模型
# ---------------------------------------------------------------------------


class AssetItem(BaseModel):
    asset_id: str
    segment_id: str
    file: str
    original_file: str = ""
    type: AssetType = "unknown"
    tags: list[str] = Field(default_factory=list)
    role: str = "main_visual"
    source: AssetSource = "user_upload"
    path: str = ""
    url: str = ""
    created_at: str = ""
    selected: bool = False
    metadata: dict = Field(default_factory=dict)


class KeywordTrigger(BaseModel):
    trigger_id: str
    segment_id: str
    keyword: str
    matched_asset_id: Optional[str] = None
    start_offset: float
    end_offset: float
    absolute_start: float
    absolute_end: float
    confidence: float = 1.0
    time_source: str = "text_position_estimate"


class RenderEvent(BaseModel):
    event_id: str
    segment_id: str
    trigger_id: Optional[str] = None
    asset_id: Optional[str] = None
    asset_type: AssetType = "unknown"
    layer: Layer = "main"
    start_offset: float
    end_offset: float
    absolute_start: float
    absolute_end: float
    duration: float
    layout: RenderLayout = Field(default_factory=RenderLayout)
    effect: RenderEffect = Field(default_factory=RenderEffect)
    text: str = ""
    card_type: str = ""
    card_params: dict = Field(default_factory=dict)


class SegmentSlot(BaseModel):
    segment_id: str
    index: int
    start: float
    end: float
    duration: float
    text: str
    safe_text: str = ""
    visual_class: VisualClass = "fallback_background"
    pattern: Pattern = "fallback_background"
    keywords: list[str] = Field(default_factory=list)
    assets: list[AssetItem] = Field(default_factory=list)
    triggers: list[KeywordTrigger] = Field(default_factory=list)
    events: list[RenderEvent] = Field(default_factory=list)
    cache_file: Optional[str] = None
    dirty: bool = True
    content_hash: str = ""
    metadata: dict = Field(default_factory=dict)


class RenderPlan(BaseModel):
    project_id: str
    audio_file: str
    srt_file: str = ""
    resolution: str = "1080x1920"
    fps: int = 30
    segments: list[SegmentSlot] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)
