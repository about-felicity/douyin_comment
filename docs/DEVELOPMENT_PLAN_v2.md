# 视频合成工作台 v3 — 分步开发计划（完善版）

> 基于 `UI_DESIGN_v3_information_visual_system.md` 与当前 `DEVELOPMENT_PLAN.md` 修订。  
> 原则：每一步都能独立验收；每一步的产物都能作为下一步输入；优先跑通“字幕驱动的信息画面自动生成 + 完整视频导出”闭环。

---

## 0. 总体判断

当前开发计划方向是对的，核心架构已经比较清晰：

```text
SubtitleParser
  → VisualClassifier
  → SegmentSlotManager
  → KeywordTriggerPlanner
  → PatternEventBuilder
  → VisualCardGenerator
  → RenderPlanBuilder
  → FFmpegRenderer
  → API / 前端
```

但原计划里有几个需要修正的地方：

1. **模型字段不够统一**  
   `AssetItem.type` 写了 `"image" | "video"`，但后面又出现 `"generated_card"`、`"web_broll"`。应统一为 `AssetType`，并允许 `generated_card`、`background`、`text_card`。

2. **`matched_asset_id` 与 `asset_id` 应允许为空**  
   很多系统生成卡片、纯文字卡、背景兜底不一定有真实素材文件。

3. **步骤 6 写“优先实现 MVP 12 项”，但表格只有 6 项**  
   要么改成 MVP 6 项，要么补齐 12 项。建议 MVP 先做 6 项，第二阶段再扩展。

4. **VisualCardGenerator 不建议只返回裸 ffmpeg filter 字符串**  
   原计划“直接返回 filter_complex 片段”可行，但中文文本、冒号、逗号、引号、换行转义会非常容易炸。  
   更稳的方案是：  
   - MVP：`VisualCardGenerator` 生成 **CardSpec** 或 **PNG 卡片图**  
   - `FFmpegRenderer` 统一把卡片当图片/视频层处理  
   - 后续再优化为纯 ffmpeg filter  

   如果坚持 ffmpeg drawtext，也必须实现统一的 `escape_drawtext_text()`。

5. **步骤 5 不应该依赖步骤 4 段目录**  
   `KeywordTriggerPlanner` 只依赖 `SegmentSlot.keywords/safe_text/duration`，不需要知道文件目录。它可以在步骤 3 后就开发。

6. **核心计划缺少 dirty/cache/hash 机制的模型字段**  
   既然目标包含增量渲染，模型里应提前加入 `dirty`、`content_hash`、`cache_file`。

7. **缺少 asset 与 trigger 的匹配规则**  
   `KeywordTriggerPlanner` 生成触发点后，需要 `AssetMatcher` 或在 `PatternEventBuilder` 内完成关键词到素材的绑定。建议新增轻量 `asset_matcher.py`，否则步骤 6 会职责过重。

8. **API 步骤太靠后也可以，但需要先定义接口契约**  
   前后端并行时，最好在步骤 1 后就写 `API_CONTRACT.md`，否则前端难以同步推进。

本完善版将这些问题修掉。

---

# 1. 最终目录结构

```text
backend/
├── __init__.py
├── config.py                 # 全局路径、分辨率、fps、字体、ffmpeg 路径
├── models.py                 # 所有 Pydantic 模型 / 枚举
├── parser.py                 # SRT 解析 + safe_text + keywords
├── classifier.py             # VisualClassifier 画面类型规则分类
├── slot_manager.py           # SegmentSlotManager 段目录 + 素材命名 + meta.json
├── asset_matcher.py          # AssetMatcher：关键词/角色/来源优先级匹配素材
├── trigger_planner.py        # KeywordTriggerPlanner 关键词触发点规划
├── pattern_builder.py        # PatternEventBuilder 镜头模式 → RenderEvent
├── card_generator.py         # VisualCardGenerator：生成 CardSpec / PNG 卡片 / 可选 ffmpeg filter
├── plan_builder.py           # RenderPlanBuilder 汇总 render_plan.json
├── renderer.py               # FFmpegRenderer 逐段渲染 + concat + 合并音频
├── api.py                    # FastAPI 层
├── ffmpeg_utils.py           # _run_ffmpeg、字体查找、ASS、转义、concat 工具
├── storage.py                # 项目路径、静态 URL、文件读写辅助
└── requirements.txt

frontend/
└── video_frontend_project/
    ├── index.html
    ├── css/
    └── js/

output/
└── projects/
    └── {project_id}/
        ├── meta.json
        ├── render_plan.json
        ├── segments/
        │   └── seg_001_xxx/
        │       ├── meta.json
        │       ├── assets/
        │       └── generated/
        ├── cache/
        │   ├── segments/
        │   ├── audio/
        │   └── cards/
        └── exports/
            └── final.mp4
```

---

# 2. 开发原则

## 2.1 不把网上素材搜索作为主流程

主流程优先级：

```text
1. 用户提供的产品/实验/成分/结果素材
2. 系统自动生成的信息卡片、表格、矩阵、结果卡
3. 字幕段本地素材库
4. 少量氛围 b-roll / AI 生成素材
5. fallback 背景 + 字幕
```

## 2.2 所有“智能”都要输出确定结构

LLM 或规则模块不能输出自由文本，必须输出：

```json
{
  "visual_class": "...",
  "pattern": "...",
  "confidence": 0.86,
  "matched_signals": ["..."],
  "reason": "..."
}
```

## 2.3 渲染器只吃 RenderPlan

`FFmpegRenderer` 不做语义判断，不做分类，不做素材选择。  
它只读取：

```text
RenderPlan.segments[].events[]
```

然后执行。

---

# 3. 步骤 0：项目初始化与配置

## 目标

建立 v3 的基础目录与全局配置。

## 任务

1. 创建所有模块空文件。
2. 创建 `backend/__init__.py`。
3. 创建 `output/projects/`。
4. 创建 `backend/config.py`。
5. 创建 `backend/ffmpeg_utils.py` 的空骨架。
6. 更新 `requirements.txt`。

## 推荐依赖

```txt
fastapi
uvicorn
pydantic>=2
python-multipart
Pillow
```

说明：

- `moviepy` 暂不作为主依赖。
- `pysrt` 暂不需要，自己解析 SRT 更可控。
- `Pillow` 推荐加入，用于 MVP 阶段生成信息卡 PNG，比直接写复杂 drawtext filter 更稳。

## `config.py` 示例

```python
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
PROJECTS_DIR = OUTPUT_DIR / "projects"

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
FPS = 30

DEFAULT_BG_COLOR = "#101014"
DEFAULT_FONT_SIZE = 56

# 按实际系统调整
FONT_PATHS = [
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/msyh.ttc",
]
```

## 验收

```bash
python -c "from backend.config import PROJECTS_DIR, VIDEO_WIDTH; print(PROJECTS_DIR, VIDEO_WIDTH)"
```

---

# 4. 步骤 1：数据模型定义

## 目标

定义所有核心模型，保证 JSON 序列化 / 反序列化稳定。

## 建议：使用 Pydantic BaseModel

因为后面要直接用于 API 输入输出，不建议 dataclass 和 Pydantic 混用。

## 枚举

```python
from typing import Literal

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
```

## 必须修正点

- `KeywordTrigger.matched_asset_id: str | None`
- `RenderEvent.asset_id: str | None`
- `RenderEvent.asset_type` 支持 `generated_card`
- `SegmentSlot.cache_file` 之外增加 `dirty`、`content_hash`
- `RenderPlan` 增加 `srt_file`

## 推荐模型

```python
from pydantic import BaseModel, Field
from typing import Optional

class EffectStep(BaseModel):
    type: str = "none"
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
    fit: str = "cover"
    z_index: int = 0
    params: dict = Field(default_factory=dict)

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
    layer: str = "main"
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
```

## 验收

```bash
python -c "from backend.models import SegmentSlot, RenderPlan; print('OK')"
```

---

# 5. 步骤 2：SRT 解析 + 时间轴构建

## 目标

解析 `.srt`，输出原始字幕段。

## 注意事项

解析器必须支持：

- UTF-8 BOM
- CRLF / LF
- 多行字幕
- 空行异常
- 时间格式：`00:00:00,345 --> 00:00:04,025`
- 文本中包含标点、空格、括号、音效描述

## 关键词提取建议

MVP 不做复杂分词。  
使用：

1. 内置关键词字典
2. 长度 2~8 的中文短语规则
3. 过滤停用词
4. 对特殊词保留：`大油头`、`稻草头`、`头发塌`、`满头飘雪`

## 验收用例

```python
text = "大油头，稻草头，头发塌，满头飘雪， 你是"
safe_text == "大油头稻草头头发塌满头飘雪你是"
keywords 包含 ["大油头", "稻草头", "头发塌", "满头飘雪"]
```

---

# 6. 步骤 3：VisualClassifier 画面类型分类

## 目标

输入字幕文本，输出：

```json
{
  "visual_class": "...",
  "pattern": "...",
  "confidence": 0.9,
  "matched_signals": ["..."],
  "reason": "..."
}
```

## 优先级

```text
core_product_visual
> core_data_visual
> core_experiment_visual
> keyword_trigger_visual
> text_card
> concept_explainer
> reuse_previous_visual
> atmosphere_broll
> fallback_background
```

## 修正建议

原计划中“成分筛选”会同时命中 `core_data_visual` 与 `text_card`。  
由于“章节标题”优先应该做标题卡，因此可以加入章节标题优先规则：

```text
如果文本短，且包含“第一趴/第二趴/第三趴/首先/成分筛选/刺激性检测/功效测试”
→ text_card
```

这条规则应在 `core_data_visual` 前执行。

## 推荐 Pattern 映射

```python
DEFAULT_PATTERN_BY_CLASS = {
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
```

## 验收

```python
assert classify("大油头，稻草头，头发塌，满头飘雪")["visual_class"] == "keyword_trigger_visual"
assert classify("的17款洗发水进行评测")["visual_class"] == "core_product_visual"
assert classify("首先还是老规矩啊，成分筛选")["visual_class"] == "text_card"
assert classify("9号、12号、14号、5号洗发水刺激性较低")["visual_class"] == "core_data_visual"
```

---

# 7. 步骤 4：SegmentSlotManager 段槽位管理

## 目标

创建项目、段目录、保存素材、自动命名、读写 meta.json。

## 目录结构

```text
output/projects/{project_id}/
├── meta.json
├── render_plan.json
├── segments/
│   └── seg_001_大油头稻草头头发塌/
│       ├── meta.json
│       ├── assets/
│       │   └── seg_001_000345_004025_大油头_image_001.png
│       └── generated/
└── cache/
```

## 自动命名格式

```text
{segment_id}_{start_ms}_{end_ms}_{keyword}_{asset_type}_{index}.{ext}
```

示例：

```text
seg_001_000345_004025_大油头_image_001.png
```

## 必须处理

- 文件名安全清洗
- 同名文件冲突
- 空 keyword 时使用 `safe_text[:12]`
- 不支持的后缀拒绝
- 上传后更新 `seg.assets`
- 写入段 `meta.json`
- 标记 `seg.dirty = True`

## 验收

```python
asset = mgr.save_asset(seg, file_data, "IMG_001.png", keyword="大油头")
assert asset.source == "user_upload"
assert asset.type == "image"
assert "大油头" in asset.file
assert Path(asset.path).exists()
```

---

# 8. 步骤 5：AssetMatcher 素材匹配

## 为什么新增此步骤

原计划没有独立素材匹配模块，会导致：

- `KeywordTriggerPlanner` 既算时间又找素材，职责过重
- `PatternEventBuilder` 既建事件又选素材，职责不清

## 目标

输入：

```text
segment assets
keyword trigger
global assets 可选
```

输出：

```text
matched_asset_id
```

## 匹配优先级

```text
1. 当前段 assets 中 selected=True
2. 当前段 assets tags 完全包含 keyword
3. 当前段 assets 文件名包含 keyword
4. 当前段 assets role=main_visual
5. 项目全局素材库匹配
6. 返回 None，后续由 generated_card 兜底
```

## 类

```python
class AssetMatcher:
    def match_for_keyword(self, seg: SegmentSlot, keyword: str) -> AssetItem | None: ...
    def match_for_segment(self, seg: SegmentSlot, role: str = "main_visual") -> list[AssetItem]: ...
```

## 验收

```python
asset = matcher.match_for_keyword(seg, "大油头")
assert asset is not None
assert "大油头" in asset.tags or "大油头" in asset.file
```

---

# 9. 步骤 6：KeywordTriggerPlanner 关键词触发

## 目标

为 `keyword_trigger_visual` 段生成关键词触发点。

## 输入

```text
SegmentSlot.keywords
SegmentSlot.safe_text
SegmentSlot.duration
AssetMatcher
```

## 输出

```text
SegmentSlot.triggers
```

## 时间估算算法

```python
trigger_start = duration * char_index / len(safe_text)
```

结束时间：

```text
当前 trigger start → 下一个 trigger start + overlap
最后一个 → min(duration, start + max_duration)
```

推荐参数：

```python
min_duration = 0.45
max_duration = 1.4
overlap = 0.25
```

## 必须处理

- keyword 在 safe_text 中找不到 → 平均分配
- 多个相同 keyword → 按出现顺序
- duration 很短 → 自动压缩 enter/exit 动效
- matched_asset_id 可以为 None

## 验收

```python
triggers = planner.plan(seg)
assert len(triggers) == len(seg.keywords)
assert triggers[0].start_offset == pytest.approx(0.0, abs=0.1)
assert triggers[-1].start_offset > triggers[0].start_offset
```

---

# 10. 步骤 7：PatternEventBuilder 镜头模式 → RenderEvent

## 目标

根据 `SegmentSlot.visual_class`、`pattern`、`triggers`、`assets` 生成可渲染的事件。

## MVP 先实现 6 个 pattern

| pattern | 用途 | 处理方式 |
|---|---|---|
| `keyword_cascade` | 多关键词依次弹出 | trigger → floating_card event |
| `chapter_card` | 章节标题 | 生成 card event |
| `product_grid` | 产品矩阵 | assets → grid events；无素材则 card event |
| `elimination_board` | 淘汰/筛掉 | generated card event |
| `result_card` | 结果/推荐/编号 | generated card event |
| `fallback_background` | 兜底 | background + subtitle |

第二阶段再加：

```text
ingredient_warning_card
experiment_flow
concept_explainer
atmosphere_background
ranking_board
split_compare
```

## RenderEvent 生成原则

- 有素材：`asset_id` 指向素材
- 系统卡片：`asset_id = None`，`asset_type = generated_card`，填写 `card_type/card_params`
- 每个 event 必须有完整时间：
  - `start_offset`
  - `end_offset`
  - `absolute_start`
  - `absolute_end`
  - `duration`

## `keyword_cascade` 规则

```text
位置：left_center, right_center, left_bottom, right_bottom 循环
入场：pop_in
保持：slight_zoom
退场：fade_out
```

如果 trigger 没有素材：

```text
生成 keyword_label_card
```

## 验收

```python
events = builder.build(seg)
assert len(events) > 0
assert all(e.duration > 0 for e in events)
assert all(e.absolute_start >= seg.start for e in events)
```

---

# 11. 步骤 8：VisualCardGenerator 信息卡片生成

## 目标

生成系统信息画面。

## 重要修正

不建议 MVP 只返回 ffmpeg filter 字符串。  
推荐 MVP 输出 PNG：

```text
card_generator.generate_png(card_type, params, output_path) -> Path
```

原因：

- 中文字体更容易控制
- 换行更容易
- 表格、圆角、图标、布局更稳定
- ffmpeg 只需要把 PNG 当图片叠进去

可保留：

```text
generate_filter()
```

作为第二阶段优化。

## MVP card_type

| card_type | 用途 |
|---|---|
| `chapter_card` | 章节标题 |
| `keyword_label_card` | 关键词标签 |
| `elimination_card` | 筛掉/淘汰 |
| `result_card` | 结果列表 |
| `fallback_card` | 兜底背景 |

## 类

```python
class VisualCardGenerator:
    def generate_png(self, card_type: str, params: dict, output_path: Path) -> Path: ...
    def _chapter_card(self, params: dict, output_path: Path) -> Path: ...
    def _elimination_card(self, params: dict, output_path: Path) -> Path: ...
    def _result_card(self, params: dict, output_path: Path) -> Path: ...
    def _keyword_label_card(self, params: dict, output_path: Path) -> Path: ...
```

## 验收

```python
path = cg.generate_png("chapter_card", {"title": "成分筛选", "subtitle": "第一趴"}, tmp / "card.png")
assert path.exists()
assert path.stat().st_size > 0
```

---

# 12. 步骤 9：RenderPlanBuilder 渲染计划构建

## 目标

串联：

```text
SRT → slots → classify → triggers → events → render_plan.json
```

## 注意

RenderPlanBuilder 不负责上传素材。  
它可以先生成一个没有素材的初始 plan。  
用户上传素材后，重新对单段执行：

```text
classify → trigger → event build
```

## 类

```python
class RenderPlanBuilder:
    def build_initial_plan(self) -> RenderPlan: ...
    def rebuild_segment(self, plan: RenderPlan, segment_id: str) -> SegmentSlot: ...
    def save(self, plan: RenderPlan, output_path: Path) -> None: ...
    def load(self, plan_path: Path) -> RenderPlan: ...
```

## 验收

```python
plan = builder.build_initial_plan()
assert len(plan.segments) > 0
assert plan.segments[0].visual_class
assert plan.segments[0].pattern
assert plan.segments[0].events
```

---

# 13. 步骤 10：FFmpegRenderer 完整视频导出

## 目标

读取 `RenderPlan`，生成最终视频。

## 渲染策略

```text
for segment in plan.segments:
    if cache exists and not dirty:
        reuse cache
    else:
        render segment to cache/segments/seg_001.mp4
extract audio slice to cache/audio/seg_001.aac
concat segment videos
concat audio slices
merge final.mp4
```

## 段渲染类型

### 1. 用户素材事件

- image：`-loop 1 -t duration`
- video：截取/循环/裁剪到段长
- layout：scale/pad/crop/overlay
- effect：MVP 先只做 fade_in / fade_out

### 2. generated_card

- 调用 `VisualCardGenerator.generate_png()`
- 将 PNG 当 image clip 渲染

### 3. fallback_background

- 纯色背景 + 字幕

## MVP 动效

先只做：

```text
fade_in
fade_out
static
```

`pop_in` 可以先映射为 `fade_in + scale`，第二阶段再精细实现。

## 必须实现的工具

- `escape_drawtext_text()`
- `find_font()`
- `write_ass()`
- `run_ffmpeg()`
- `concat_videos()`
- `merge_audio_video()`

## 验收

```python
final = renderer.render_all()
assert final.exists()
assert final.stat().st_size > 0
```

并用 ffprobe 检查：

```bash
ffprobe -v error -show_entries format=duration -of default=nk=1:nw=1 final.mp4
```

---

# 14. 步骤 11：API 层对接

## MVP 接口

| 方法 | 路径 | 功能 |
|---|---|---|
| GET | `/api/srt/list` | SRT 列表 |
| GET | `/api/audio/list` | 音频列表 |
| POST | `/api/project/init` | 创建项目并生成初始 RenderPlan |
| GET | `/api/project/{project_id}/segments` | 获取所有段 |
| GET | `/api/project/{project_id}/segments/{segment_id}` | 获取单段详情 |
| POST | `/api/project/{project_id}/segments/{segment_id}/assets` | 上传素材到段 |
| POST | `/api/project/{project_id}/segments/{segment_id}/auto_plan` | 重建单段 triggers/events |
| GET | `/api/project/{project_id}/render_plan` | 获取完整计划 |
| POST | `/api/project/{project_id}/export/full` | 导出完整视频 |

## 上传素材后的流程

```text
save_asset()
  → update segment meta
  → rebuild_segment()
  → save render_plan.json
  → return updated segment
```

## 导出后的返回

```json
{
  "project_id": "project_001",
  "video_url": "/static/projects/project_001/exports/final.mp4",
  "video_path": ".../final.mp4",
  "duration": 124.5,
  "size": 12345678
}
```

---

# 15. 步骤 12：前端改造

## MVP 改造点

1. 初始化项目  
   - 选择 SRT + 音频
   - 调 `/api/project/init`

2. 字幕段列表  
   - 显示 index、time、text
   - 显示 visual_class 标签
   - 显示 pattern 标签

3. 段详情  
   - 显示关键词
   - 每个关键词一个上传按钮
   - 显示素材缩略图
   - 显示 render_events 时间线

4. 操作按钮  
   - 自动规划本段
   - 真实预览本段
   - 导出完整视频

---

# 16. 推荐执行顺序

## 第一阶段：数据闭环

```text
0 config
1 models
2 parser
3 classifier
4 slot_manager
5 asset_matcher
6 trigger_planner
7 pattern_builder
9 plan_builder
```

目标：

```text
输入 SRT → 输出 render_plan.json
```

## 第二阶段：视觉闭环

```text
8 card_generator
10 renderer
```

目标：

```text
render_plan.json → final.mp4
```

## 第三阶段：产品闭环

```text
11 API
12 前端
```

目标：

```text
前端上传素材 → 自动规划 → 导出完整视频
```

---

# 17. 每阶段最小验收

## 阶段 1 验收

```text
给定一个 SRT，能生成 render_plan.json
每段都有 visual_class、pattern、events
keyword_trigger_visual 段有 triggers
```

## 阶段 2 验收

```text
没有任何用户素材时，也能生成一个带字幕和卡片的 final.mp4
```

这点很重要，说明系统有完整兜底能力。

## 阶段 3 验收

```text
用户给 seg_001 上传 4 张图
系统自动生成 keyword_cascade events
导出视频中 4 张图按关键词顺序出现
```

---

# 18. 最重要的开发提醒

1. **先不要追求复杂动效**  
   先跑通：字幕 → 分类 → 卡片 → 视频。

2. **先不要接网上素材搜索**  
   这是低优先级兜底，不是主流程。

3. **先不要接 LLM**  
   第一版用规则分类，输出稳定后再接 LLM 作为辅助。

4. **所有模块都必须可单独测试**  
   不要把逻辑堆在 API 里。

5. **渲染器不做语义判断**  
   所有语义判断必须在 RenderPlan 生成阶段完成。

6. **卡片生成建议先 PNG，后 ffmpeg filter**  
   这样中文、布局、调试都会舒服很多。

---

# 19. 给 agent 的最终执行指令

```text
请按 DEVELOPMENT_PLAN_v2.md 分步骤开发。
每一步必须：
1. 只实现当前步骤，不跨步堆功能。
2. 每个模块使用 class 封装。
3. 每个 class 顶部写明主要功能、调用方式、输入输出。
4. 每一步完成后提供最小可运行测试。
5. 所有输出数据必须符合 backend/models.py。
6. 第一阶段不要接 LLM，不要接网上素材搜索，不要接 moviepy。
7. 所有渲染最终统一进入 FFmpegRenderer。
8. 如果某段没有素材，必须能用 generated_card 或 fallback_background 兜底。
```

---

# 20. 修订版相对原计划的主要变化

| 原计划 | 修订后 |
|---|---|
| AssetItem.type 只支持 image/video | 支持 generated_card/background/unknown |
| `matched_asset_id` 默认 str | 改为 `str | None` |
| Pattern MVP 写 12 项但只列 6 项 | 改为 MVP 6 项，第二阶段扩展 |
| VisualCardGenerator 只返回 ffmpeg filter | MVP 推荐生成 PNG，后续可优化 filter |
| 无素材匹配独立模块 | 新增 `asset_matcher.py` |
| KeywordTriggerPlanner 依赖段目录 | 改为只依赖 SegmentSlot 文本与时长 |
| 缓存字段不足 | 加入 dirty/content_hash/cache_file |
| 网上素材搜索可能被误认为主流程 | 明确为低优先级兜底 |
