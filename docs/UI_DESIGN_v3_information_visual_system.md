# 视频合成工作台 — 设计文档 v3：字幕驱动的信息画面自动生成系统

> 本版基于 v2 继续升级：不再把“自动网上搜索视频素材”作为主方案，而是改为 **用户核心素材 + 系统自动生成信息画面 + 少量氛围素材兜底**。  
> 目标是让测评类、知识类、带货类视频更稳定、更准确、更适合量产。

---

## 0. 版本结论

### 最终方向

本系统不是“自动找素材拼视频系统”，而是：

**字幕驱动的信息画面自动生成系统。**

核心原则：

```text
音频 + 字幕 = 时间确定性
字幕语义 = 画面意图
画面意图 = 镜头模式
镜头模式 = 素材 / 图文卡 / 图表 / 动效事件
```

### 为什么不以网上素材搜索为主

对于测评类视频，很多字幕表达的是产品、检测、成分、筛选、淘汰、实验、结果、排行榜。这些内容需要准确画面支撑，随机网上素材往往只能提供泛泛的氛围，不能表达核心信息。

例如：

```text
17款洗发水进行评测
成分筛选
筛掉一半样品
四类易致敏防腐剂
9号、12号、14号、5号刺激性较低
沉淀越少，刺激性越强
```

这些段落不应该靠“洗头”“洗发水瓶子”“美女头发”一类 b-roll 承载，而应该由系统自动生成：

```text
产品矩阵图
淘汰动画
成分风险卡
检测流程图
实验示意图
结果卡
排行榜卡
章节卡
关键词卡
```

### 画面来源优先级

```text
第 1 优先级：用户提供核心素材
第 2 优先级：系统自动生成信息卡片 / 图表 / 视觉模板
第 3 优先级：当前字幕段本地素材库
第 4 优先级：项目全局素材库
第 5 优先级：网上氛围 b-roll
第 6 优先级：系统兜底背景 + 字幕
```

---

## 1. 系统目标

用户准备：

```text
1. 字幕文件 subtitle.srt
2. 音频文件 voice.mp3
3. 产品图、成分表、检测图、实验图、贴纸、背景图等核心素材
```

系统自动完成：

```text
1. 解析字幕时间轴
2. 为每条字幕生成 SegmentSlot
3. 判断字幕段画面类型 visual_class
4. 规划镜头模式 pattern
5. 根据字幕段生成素材槽位、关键词触发点、渲染事件
6. 对核心信息生成信息卡片 / 图表 / 产品矩阵 / 结果卡
7. 对痛点枚举生成关键词触发画面
8. 对口播过渡段使用动态背景或少量氛围 b-roll
9. 输出 render_plan.json
10. 渲染完整视频
```

---

## 2. 核心流水线

```text
上传音频 + 字幕
      ↓
SubtitleParser 解析 SRT
      ↓
TimelineBuilder 构建时间轴
      ↓
SegmentSlotManager 为每段字幕创建槽位
      ↓
VisualClassifier 判断画面类型
      ↓
ScenePlanner 选择镜头模式
      ↓
素材策略分流：
    ├─ 用户核心素材
    ├─ 系统生成信息画面
    ├─ 关键词触发素材
    ├─ 项目全局素材
    ├─ 氛围 b-roll
    └─ 兜底背景
      ↓
VisualCardGenerator / PatternEventBuilder 生成画面事件
      ↓
RenderPlanBuilder 输出 render_plan.json
      ↓
FFmpegRenderer 逐段渲染 + concat + 合并音频
      ↓
完整视频输出
```

---

## 3. 画面类型 visual_class

系统必须先判断每个字幕段属于哪类画面。  
这一步比素材匹配更重要。

| visual_class | 说明 | 推荐画面来源 |
|---|---|---|
| `core_product_visual` | 产品、产品集合、产品编号、淘汰/保留样品 | 用户素材 / 产品矩阵 |
| `core_data_visual` | 成分、检测结果、标准、数字、结论 | 系统生成图表 / 文字卡 / 用户截图 |
| `core_experiment_visual` | 实验过程、检测过程、方法说明 | 用户实拍 / 实验示意图 / 少量实验室 b-roll |
| `keyword_trigger_visual` | 一句里多个痛点、功能、标签依次出现 | 用户关键词素材 / 图文卡 / AI图 |
| `text_card` | 章节标题、重点观点、梗点、转场标题 | 系统自动生成 |
| `concept_explainer` | 机制解释、因果关系、原理说明 | 系统图解动画 |
| `reuse_previous_visual` | 复用前面素材做四宫格、汇总、回顾 | 系统复用 |
| `atmosphere_broll` | 过渡、铺垫、生活化场景、情绪反应 | 网上 b-roll / 动态背景 |
| `fallback_background` | 无法判断或没有素材时兜底 | 动态背景 + 字幕 |

---

## 4. 画面类型判断规则

### 4.1 核心判断

系统判断某段是不是氛围补充画面，不看它有没有“洗发水、头发”关键词，而看它是不是核心证据。

如果字幕段包含：

```text
产品数量 / 产品编号 / 淘汰结果 / 保留结果 / 成分名称 / 检测结论 / 实验方法 / 数据关系
```

则不能当普通氛围画面处理。

如果字幕段主要是：

```text
过渡句 / 铺垫句 / 生活化提问 / 情绪反应 / 泛化解释 / 引导语
```

才可以归为 `atmosphere_broll`。

### 4.2 规则 JSON

```json
{
  "visual_classification_rules": {
    "core_product_visual": {
      "signals": ["款洗发水", "17款", "9款", "8款", "号", "样品", "退出评测", "剩下"],
      "preferred_sources": ["user_assets", "generated_product_grid"],
      "avoid_sources": ["random_web_broll"]
    },
    "core_data_visual": {
      "signals": ["成分表", "成分", "防腐剂", "二恶烷", "符合标准", "结果", "筛掉", "一半", "检测费", "沉淀", "刺激性越强"],
      "preferred_sources": ["generated_chart", "generated_text_card", "user_screenshot"],
      "avoid_sources": ["random_web_broll"]
    },
    "core_experiment_visual": {
      "signals": ["检测", "测试", "测定", "送去检测", "实验", "玉米醇溶蛋白", "吸油纸", "各洗半边头"],
      "preferred_sources": ["user_assets", "experiment_diagram", "web_lab_broll"],
      "avoid_sources": ["unrelated_lifestyle_broll"]
    },
    "keyword_trigger_visual": {
      "signals": ["谁是", "控油能力", "柔顺能力", "去屑能力", "蓬松能力", "大油头", "稻草头", "头发塌", "满头飘雪"],
      "preferred_sources": ["segment_assets", "generated_label_cards", "generated_keyword_cards"],
      "avoid_sources": ["single_generic_broll"]
    },
    "text_card": {
      "signals": ["首先", "第二趴", "第三趴", "成分筛选", "刺激性检测", "功效测试", "注意看看", "小秘密", "what"],
      "preferred_sources": ["generated_text_card"],
      "avoid_sources": ["random_web_broll"]
    },
    "atmosphere_broll": {
      "signals": ["接下来", "一起来看看", "小伙伴", "有没有", "时候", "可能会", "生产过程中", "需求", "高兴"],
      "preferred_sources": ["web_broll", "animated_background", "stock_video"],
      "avoid_sources": []
    }
  }
}
```

---

## 5. 字幕段内部关键词触发机制

原来的“一条字幕 = 一个素材”不够灵活。  
系统必须支持：

```text
一条字幕段 = 多个关键词触发点 = 多个素材事件
```

例如字幕：

```text
大油头，稻草头，头发塌，满头飘雪，你是
```

应识别：

```text
大油头
稻草头
头发塌
满头飘雪
```

并在音频念到对应词时依次触发素材。

### 5.1 KeywordTrigger

```json
{
  "trigger_id": "seg_001_trigger_001",
  "segment_id": "seg_001",
  "keyword": "大油头",
  "matched_asset_id": "seg_001_asset_001",
  "start_offset": 0.0,
  "end_offset": 1.1,
  "absolute_start": 0.345,
  "absolute_end": 1.445,
  "confidence": 0.92,
  "time_source": "text_position_estimate"
}
```

### 5.2 时间来源优先级

```text
第 1 优先级：word_timestamps / forced alignment
第 2 优先级：字幕已经拆成词组级短字幕
第 3 优先级：按关键词在字幕文本中的字符位置估算
第 4 优先级：平均分配
```

### 5.3 文本位置估算公式

```text
trigger_start_offset = segment_duration * keyword_char_index / clean_text_length
```

例如：

```text
字幕：大油头稻草头头发塌满头飘雪你是
时长：3.68s
关键词位置：
大油头 index=0
稻草头 index=3
头发塌 index=6
满头飘雪 index=9
```

系统即可估算每个关键词出现时间。

### 5.4 事件结束时间

```text
当前关键词开始时间 → 下一个关键词开始时间 + overlap
```

推荐：

```json
{
  "overlap": 0.3,
  "min_duration": 0.5,
  "max_duration": 1.5
}
```

---

## 6. SegmentSlot 素材槽位系统

每个字幕段都创建一个独立素材槽位。  
用户点击字幕段上传素材，素材自动归档到该字幕段目录，并按字幕自动命名。

### 6.1 目录结构

```text
project_001/
├─ audio/
│  └─ voice.mp3
├─ subtitle/
│  └─ subtitle.srt
├─ segments/
│  ├─ seg_001_大油头稻草头头发塌满头飘雪你是/
│  │  ├─ meta.json
│  │  ├─ seg_001_000034_000402_大油头_image_001.jpg
│  │  ├─ seg_001_000034_000402_稻草头_image_002.jpg
│  │  ├─ seg_001_000034_000402_头发塌_image_003.jpg
│  │  └─ seg_001_000034_000402_满头飘雪_image_004.jpg
│  └─ seg_002_哪一种啊这次我们买了大家呼声很高/
├─ render_plan.json
└─ slot_index.json
```

### 6.2 自动命名格式

```text
{segment_id}_{start_code}_{end_code}_{keyword}_{asset_type}_{asset_index}.{ext}
```

示例：

```text
seg_001_000034_000402_大油头_image_001.jpg
```

### 6.3 SegmentSlot 数据结构

```json
{
  "segment_id": "seg_001",
  "index": 1,
  "start": 0.345,
  "end": 4.025,
  "duration": 3.68,
  "text": "大油头，稻草头，头发塌，满头飘雪， 你是",
  "safe_text": "大油头稻草头头发塌满头飘雪你是",
  "visual_class": "keyword_trigger_visual",
  "scene_type": "keyword_enumeration",
  "pattern": "keyword_cascade",
  "local_asset_dir": "project_001/segments/seg_001_大油头稻草头头发塌满头飘雪你是",
  "assets": [],
  "keyword_triggers": [],
  "render_events": []
}
```

### 6.4 AssetItem

```json
{
  "asset_id": "seg_001_asset_001",
  "segment_id": "seg_001",
  "file": "seg_001_000034_000402_大油头_image_001.jpg",
  "original_file": "IMG_9821.jpg",
  "type": "image",
  "tags": ["大油头", "油头"],
  "role": "main_visual",
  "source": "user_upload"
}
```

---

## 7. 镜头模式库 Pattern Library

### 7.1 `keyword_cascade`

适合：

```text
大油头，稻草头，头发塌，满头飘雪
控油能力、柔顺能力、去屑能力、蓬松能力
谁是油头福音，谁是头屑杀手
```

行为：

```text
多个关键词对应素材/标签依次弹出
允许轻微重叠
可在结尾收拢成四宫格或标签墙
```

配置：

```json
{
  "pattern": "keyword_cascade",
  "layout_sequence": ["left_center", "right_center", "left_bottom", "right_bottom"],
  "enter_effect": "pop_in",
  "hold_effect": "slight_zoom",
  "exit_effect": "fade_out",
  "overlap": 0.3,
  "summary_at_end": true
}
```

### 7.2 `product_grid`

适合：

```text
17款洗发水进行评测
剩下9款洗发水
这8款先退出评测
```

行为：

```text
产品图矩阵展示
可支持高亮、打叉、灰掉、保留、淘汰动画
```

### 7.3 `elimination_board`

适合：

```text
筛掉一半的样品
8款用了易致敏防腐剂，退出评测
```

行为：

```text
左侧：筛选前数量
中间：打叉淘汰
右侧：剩余数量
```

### 7.4 `ingredient_warning_card`

适合：

```text
四类防腐剂都是易致敏防腐剂
头皮敏感的小伙伴最好避开
```

行为：

```text
警示卡片
成分列表
红/橙色风险提示
```

### 7.5 `experiment_flow`

适合：

```text
送去检测二恶烷
用玉米醇溶蛋白测表活刺激程度
用吸油纸记录头皮出油
```

行为：

```text
实验步骤流程图
样品 → 检测 → 结果
```

### 7.6 `result_card`

适合：

```text
大家都符合标准
9号、12号、14号、5号刺激性较低
```

行为：

```text
结果高亮
绿色合格卡 / 排名卡 / 推荐卡
```

### 7.7 `chapter_card`

适合：

```text
首先还是老规矩，成分筛选
第二趴，刺激性检测
第三趴，功效测试
```

行为：

```text
全屏标题卡
大字章节名
短动效入场
```

### 7.8 `concept_explainer`

适合：

```text
沉淀越少，代表刺激性越强
洗太干净反而加速头皮分泌油脂
```

行为：

```text
因果箭头
对比示意
简化图解
```

### 7.9 `atmosphere_background`

适合：

```text
接下来呢，我们就一起来看看
在这里呢也教各位小伙伴
先告诉大家一个小秘密
```

行为：

```text
动态背景 / 轻量 b-roll / 背景纹理 + 字幕
```

---

## 8. 系统自动生成信息画面

这是本系统的主力能力。

### 8.1 VisualCardGenerator

负责根据字幕和结构化信息生成 PNG / 透明图层 / RenderEvent。

支持：

```text
章节卡
关键词卡
痛点卡
产品矩阵卡
淘汰卡
成分风险卡
实验流程卡
机制解释卡
结果卡
排行榜卡
梗点卡
```

### 8.2 输入

```json
{
  "card_type": "elimination_card",
  "segment_id": "seg_010",
  "title": "成分筛选",
  "main_text": "筛掉一半样品",
  "before_count": 17,
  "removed_count": 8,
  "remain_count": 9,
  "style": "dark_neon",
  "duration": 2.56
}
```

### 8.3 输出 RenderEvent

```json
{
  "event_id": "seg_010_card_001",
  "segment_id": "seg_010",
  "asset_id": "generated_seg_010_elimination_card",
  "layer": "main",
  "start_offset": 0.0,
  "end_offset": 2.56,
  "layout": {
    "type": "full_screen"
  },
  "effect": {
    "enter": {
      "type": "slide_in_bottom",
      "duration": 0.3
    },
    "hold": {
      "type": "subtle_pulse"
    },
    "exit": {
      "type": "fade_out",
      "duration": 0.2
    }
  }
}
```

---

## 9. 网上 b-roll 的定位

网上素材搜索不做主流程，只做低优先级兜底。

### 9.1 可使用场景

```text
购物/挑选产品
护发日常
洗头泡沫
实验室空镜
产品桌面空镜
美发沙龙
人物惊讶/疑问反应
```

### 9.2 不可使用场景

```text
产品结果
检测结论
产品编号
成分风险
淘汰结果
实验关键步骤
排名推荐
```

### 9.3 B-roll 搜索分类

| broll_scene_type | 搜索词方向 |
|---|---|
| `shopping_broll` | woman choosing shampoo, shampoo aisle |
| `haircare_broll` | hair care routine, woman brushing hair |
| `washing_broll` | woman washing hair, shampoo foam hair |
| `lab_broll` | cosmetic lab test, laboratory glassware |
| `review_setup_broll` | shampoo bottles on table, beauty products review setup |
| `reaction_broll` | surprised reaction, secret reveal reaction |

### 9.4 b-roll 字典

```json
{
  "shopping_broll": {
    "queries": [
      "woman choosing shampoo",
      "shampoo aisle",
      "hair care products shelf",
      "beauty products shopping"
    ],
    "avoid": ["food", "car", "medicine"]
  },
  "washing_broll": {
    "queries": [
      "woman washing hair",
      "shampoo foam hair",
      "hair washing salon",
      "washing hair in shower"
    ],
    "avoid": ["car wash", "dish washing"]
  },
  "lab_broll": {
    "queries": [
      "cosmetic lab test",
      "scientist testing samples",
      "laboratory glassware",
      "lab testing liquid"
    ],
    "avoid": ["hospital surgery", "blood test"]
  },
  "review_setup_broll": {
    "queries": [
      "shampoo bottles on table",
      "hair care products flat lay",
      "beauty products review setup",
      "shampoo product review"
    ],
    "avoid": ["food review", "car review"]
  }
}
```

---

## 10. LLM 职责边界 v3

LLM 仍然只能做有限、可验证的选择。

### LLM 可以做

```text
1. 从固定 visual_class 枚举中选择画面类型
2. 从固定 pattern 枚举中选择镜头模式
3. 从固定 card_type 枚举中选择信息卡类型
4. 从已有素材索引中选择 asset_id
5. 从固定动效枚举中选择 effect
6. 为 b-roll 生成英文搜索意图，但不能直接决定最终素材
```

### LLM 不可以做

```text
1. 不参与时间轴计算
2. 不自由生成 ffmpeg 命令
3. 不自由生成动画代码
4. 不修改用户确定的字幕
5. 不把网上素材当核心信息来源
6. 不绕过 visual_class 规则直接分配画面
```

### 输出必须是 JSON

例如：

```json
{
  "segment_id": "seg_012",
  "visual_class": "atmosphere_broll",
  "pattern": "atmosphere_background",
  "reason": "过渡和教学导入句，没有具体产品、数据或实验结论",
  "asset_strategy": "web_broll_or_animated_background",
  "fallback": "generated_text_card"
}
```

---

## 11. 渲染计划结构 v3

### 11.1 RenderPlan

```json
{
  "project_id": "project_001",
  "audio_file": "voice.mp3",
  "resolution": "1080x1920",
  "fps": 30,
  "segments": [
    {
      "segment_id": "seg_001",
      "index": 1,
      "start": 0.345,
      "end": 4.025,
      "duration": 3.68,
      "text": "大油头，稻草头，头发塌，满头飘雪， 你是",
      "visual_class": "keyword_trigger_visual",
      "scene_type": "keyword_enumeration",
      "pattern": "keyword_cascade",
      "keyword_triggers": [],
      "render_events": []
    }
  ]
}
```

### 11.2 RenderEvent

```json
{
  "event_id": "seg_001_event_001",
  "segment_id": "seg_001",
  "trigger_id": "seg_001_trigger_001",
  "asset_id": "seg_001_asset_001",
  "asset_type": "image",
  "layer": "main",
  "start_offset": 0.0,
  "end_offset": 1.1,
  "absolute_start": 0.345,
  "absolute_end": 1.445,
  "duration": 1.1,
  "layout": {
    "type": "floating_card",
    "position": "left_center",
    "fit": "cover"
  },
  "effect": {
    "enter": {
      "type": "pop_in",
      "duration": 0.22
    },
    "hold": {
      "type": "slight_zoom"
    },
    "exit": {
      "type": "fade_out",
      "duration": 0.15
    }
  }
}
```

---

## 12. 前端界面调整

### 12.1 中栏：字幕段列表

每个字幕段展示：

```text
#1  0.345 - 4.025
大油头，稻草头，头发塌，满头飘雪，你是

类型：关键词触发
模式：keyword_cascade
素材：4/4 已补齐
状态：可渲染
```

### 12.2 右栏：当前段画面规划

点击字幕段后展示：

```text
画面类型 visual_class
镜头模式 pattern
识别关键词
素材槽位
生成卡片
渲染事件时间轴
预览当前段
```

示例：

```text
识别关键词：
[大油头] [稻草头] [头发塌] [满头飘雪]

素材槽位：
[上传大油头图] [上传稻草头图] [上传头发塌图] [上传满头飘雪图]

自动规划：
大油头     0.00s 出现 → 1.10s 消失
稻草头     0.80s 出现 → 1.90s 消失
头发塌     1.60s 出现 → 2.70s 消失
满头飘雪   2.40s 出现 → 3.50s 消失
```

### 12.3 增加“自动生成信息画面”按钮

适用于：

```text
章节卡
成分风险卡
淘汰卡
结果卡
实验流程图
排行榜卡
```

按钮：

```text
[自动生成卡片]
[重新生成布局]
[编辑文字]
[替换样式]
```

---

## 13. 后端模块拆分

### 13.1 `SubtitleParser`

```text
解析 SRT，输出字幕段列表。
```

### 13.2 `SegmentSlotManager`

```text
根据字幕创建 SegmentSlot。
管理每段素材目录。
自动命名上传素材。
维护 meta.json 和 slot_index.json。
```

### 13.3 `VisualClassifier`

```text
根据字幕判断 visual_class。
优先使用规则分类，LLM 只做辅助。
```

### 13.4 `KeywordTriggerPlanner`

```text
识别字幕段内关键词。
计算触发时间。
匹配关键词素材。
输出 KeywordTrigger。
```

### 13.5 `ScenePlanner`

```text
根据 visual_class 选择 pattern。
```

### 13.6 `VisualCardGenerator`

```text
生成章节卡、数据卡、淘汰卡、成分卡、实验图、结果卡。
```

### 13.7 `PatternEventBuilder`

```text
根据 pattern 生成 RenderEvent。
```

### 13.8 `BrollSearchPlanner`

```text
低优先级模块。
只为 atmosphere_broll 搜索网络素材。
不可覆盖核心信息画面。
```

### 13.9 `RenderPlanBuilder`

```text
汇总所有 SegmentSlot、KeywordTrigger、RenderEvent。
输出 render_plan.json。
```

### 13.10 `FFmpegRenderer`

```text
根据 render_plan 逐段渲染。
concat 拼接视频段。
合并原始音频底轨。
输出完整 MP4。
```

---

## 14. API 设计 v3

### 初始化项目

```http
POST /api/project/init
```

输入：

```json
{
  "audio_file": "voice.mp3",
  "subtitle_file": "subtitle.srt"
}
```

输出：

```json
{
  "project_id": "project_001",
  "segments": []
}
```

### 获取字幕段

```http
GET /api/project/{project_id}/segments
```

### 获取单段详情

```http
GET /api/project/{project_id}/segments/{segment_id}
```

### 上传素材到字幕段

```http
POST /api/project/{project_id}/segments/{segment_id}/assets
```

FormData：

```text
file = xxx.jpg
keyword = 大油头
role = main_visual
```

### 自动规划单段

```http
POST /api/project/{project_id}/segments/{segment_id}/auto_plan
```

输出：

```json
{
  "visual_class": "keyword_trigger_visual",
  "pattern": "keyword_cascade",
  "keyword_triggers": [],
  "render_events": []
}
```

### 自动生成信息卡

```http
POST /api/project/{project_id}/segments/{segment_id}/generate_card
```

输入：

```json
{
  "card_type": "ingredient_warning_card",
  "style": "dark_neon"
}
```

### 更新时间点

```http
PATCH /api/project/{project_id}/segments/{segment_id}/triggers/{trigger_id}
```

输入：

```json
{
  "start_offset": 0.75,
  "end_offset": 1.8
}
```

### 构建总渲染计划

```http
POST /api/project/{project_id}/render_plan/build
```

### 导出完整视频

```http
POST /api/project/{project_id}/export/full
```

输出：

```json
{
  "url": "/outputs/project_001/final.mp4",
  "path": "outputs/project_001/final.mp4",
  "duration": 125.4,
  "size": 82451200
}
```

---

## 15. 示例：洗发水评测片段规划

### 字幕 1

```text
大油头，稻草头，头发塌，满头飘雪， 你是
```

规划：

```json
{
  "visual_class": "keyword_trigger_visual",
  "scene_type": "keyword_enumeration",
  "pattern": "keyword_cascade",
  "asset_strategy": "segment_keyword_assets_or_generated_cards",
  "keywords": ["大油头", "稻草头", "头发塌", "满头飘雪"]
}
```

### 字幕 2

```text
哪一种啊？这次我们买了大家呼声很高
```

规划：

```json
{
  "visual_class": "reuse_previous_visual",
  "scene_type": "question_recap_to_product_intro",
  "pattern": "grid_summary_then_product_intro",
  "asset_strategy": "reuse_previous_keyword_assets_then_product_assets"
}
```

### 字幕 3

```text
的17款洗发水进行评测。
```

规划：

```json
{
  "visual_class": "core_product_visual",
  "pattern": "product_grid",
  "asset_strategy": "user_product_assets_required"
}
```

### 字幕 7

```text
首先还是老规矩啊， 成分筛选。
```

规划：

```json
{
  "visual_class": "text_card",
  "pattern": "chapter_card",
  "card_type": "chapter_card",
  "title": "第一趴",
  "main_text": "成分筛选"
}
```

### 字幕 10-11

```text
直接就可以筛掉一半的样品，检测费瞬间省下了一半！
```

规划：

```json
{
  "visual_class": "core_data_visual",
  "pattern": "elimination_board",
  "card_type": "elimination_card",
  "before_count": 17,
  "removed_count": 8,
  "remain_count": 9,
  "main_text": "筛掉一半样品"
}
```

### 字幕 24

```text
第二趴，刺激性检测。
```

规划：

```json
{
  "visual_class": "text_card",
  "pattern": "chapter_card",
  "title": "第二趴",
  "main_text": "刺激性检测"
}
```

### 字幕 34-36

```text
9号、12号、14号、5号洗发水的刺激性相对较低一点，头皮敏感的小伙伴，可以考虑这几款。
```

规划：

```json
{
  "visual_class": "core_data_visual",
  "pattern": "result_card",
  "card_type": "recommendation_card",
  "highlight_products": ["9号", "12号", "14号", "5号"],
  "main_text": "刺激性较低",
  "sub_text": "敏感头皮可考虑"
}
```

---

## 16. 当前实现状态与调整方向

### 已有设计基础

v2 已经明确：

```text
音频 + 字幕是唯一时间确定性来源
时间线计算由纯代码完成
LLM 只做有限语义选择
ffmpeg 是主力渲染引擎
前端已有字幕段、素材上传、单段预览基础
```

### v3 需要修正的方向

| 原方向 | v3 修正 |
|---|---|
| 素材匹配以 LLM 选择素材为重点 | 改为 visual_class + pattern + 信息画面生成 |
| 网上素材可作为补充来源 | 只能低优先级兜底，不能承载核心信息 |
| 每条字幕一个视觉槽位 | 升级为 SegmentSlot + KeywordTrigger + RenderEvent |
| 产品测评依赖素材视频 | 改为产品图/数据卡/图表/实验图解为主 |
| 动效只绑定素材 | 动效绑定 RenderEvent，可控制同一字幕段内多个事件 |

---

## 17. 开发执行计划

### 阶段 1：核心规划数据结构

实现：

```text
SegmentSlot
AssetItem
KeywordTrigger
RenderEvent
RenderPlan
```

输出：

```text
slot_index.json
每段 meta.json
render_plan.json
```

### 阶段 2：VisualClassifier

实现规则分类：

```text
core_product_visual
core_data_visual
core_experiment_visual
keyword_trigger_visual
text_card
concept_explainer
reuse_previous_visual
atmosphere_broll
fallback_background
```

### 阶段 3：SegmentSlotManager

实现：

```text
按字幕段创建目录
上传素材自动命名
按 keyword 保存素材
维护 meta.json
```

### 阶段 4：KeywordTriggerPlanner

实现：

```text
从字幕和素材标签提取关键词
按文本位置估算关键词触发时间
生成 KeywordTrigger
```

### 阶段 5：PatternEventBuilder

优先实现：

```text
keyword_cascade
chapter_card
product_grid
elimination_board
ingredient_warning_card
result_card
concept_explainer
atmosphere_background
```

### 阶段 6：VisualCardGenerator

生成：

```text
PNG 卡片 / 透明图层 / ffmpeg 可叠加素材
```

### 阶段 7：完整视频导出

打通：

```text
render_plan.json
    ↓
逐段 ffmpeg filter_complex
    ↓
段缓存
    ↓
concat
    ↓
合并原音频
    ↓
final.mp4
```

### 阶段 8：增量渲染

实现：

```text
改某段素材 / 文字 / 触发点 → 只重渲染该段
未变段直接复用缓存
最终重新 concat
```

---

## 18. MVP 范围

第一版只做这些：

```text
1. SRT 解析
2. SegmentSlot 创建
3. 素材上传自动命名
4. VisualClassifier 规则分类
5. KeywordTriggerPlanner 文本位置估算
6. keyword_cascade
7. chapter_card
8. product_grid
9. elimination_board
10. result_card
11. render_plan.json
12. ffmpeg 完整导出
```

暂时不做：

```text
1. 自动网上找素材作为主流程
2. 逐字音频对齐
3. LLM 自由生成动画
4. 复杂 3D 动效
5. 自动识别图片内容
```

---

## 19. 给 Agent 的执行原则

```text
本项目不要以网上素材搜索作为主素材来源。
核心画面应由“用户产品素材 + 系统自动生成的信息卡片/图表/标签/淘汰动画/实验示意图”组成。
网上 b-roll 仅作为低优先级兜底，用于过渡、生活化场景和氛围补充。
不能用网上 b-roll 承载产品结果、成分数据、实验结论、编号推荐等核心信息。
```

### 强制约束

```text
1. 所有时间轴必须来自字幕/音频，不由 LLM 决定。
2. 所有动效必须来自预定义枚举。
3. 所有画面类型必须来自 visual_class 枚举。
4. 所有镜头模式必须来自 pattern 枚举。
5. 核心信息优先生成卡片/图表，不优先搜索视频。
6. 搜索素材失败不影响视频生成，必须有 generated_card 或 fallback_background。
```

---

## 20. 一句话总结

v3 的核心升级：

```text
从“素材匹配系统”
升级为
“字幕驱动的信息画面自动生成系统”
```

真正稳定的量产方案是：

```text
字幕决定时间
语义决定画面类型
模板决定镜头模式
用户素材承载核心事实
系统卡片承载信息表达
少量 b-roll 承载氛围
ffmpeg 执行确定性渲染
```
