# 视频数据分析工具

模块化抖音搜索视频数据分析工具，每个模块可独立运行，可嵌入 Web 应用。

## 模块说明

| 模块 | 文件 | 职责 | 独立运行 |
|------|------|------|----------|
| 1 搜索 | `module_search.py` | 抖音搜索抓取 → `00_raw.json` | ✅ |
| 2 过滤 | `module_filter.py` | 剔除无关数据 → `01_metadata.json` | ✅ |
| 3 报告 | `module_report.py` | 单关键词 Excel 报告 | ✅ |
| 4 对比输入 | `module_compare_input.py` | 生成 `compare_input.json` | ✅ |
| 5 Agent分析 | `module_compare_agent.py` | 对比分析 Excel（仅分析） | ✅ |
| 编排 | `run_pipeline.py` | 一键全流程 | ✅ |
| Web API | `web_handlers.py` | 函数式接口，供 Flask/FastAPI 调用 | ✅ |

## 快速开始

```bash
cd 视频数据分析工具

# 单关键词
python run_pipeline.py 梵玢祛痘精华液

# 双关键词对比（输出2个Excel + 1个对比报告）
python run_pipeline.py 梵玢祛痘精华液 祛痘精华液

# 分步执行
python module_search.py 梵玢祛痘精华液
python module_filter.py 梵玢祛痘精华液
python module_report.py 梵玢祛痘精华液
```

## 输出结构

```
output/
  20260605_120000/                    # 双关键词任务
    梵玢祛痘精华液/
      00_raw.json
      01_metadata.json
      00_filtered_out.json
      梵玢祛痘精华液_数据报告.xlsx
    祛痘精华液/
      ...
    compare_input.json
    对比分析报告.xlsx
```

## Web 集成

```python
from web_handlers import handle_analyze_request

result = handle_analyze_request({
    "keywords": ["梵玢祛痘精华液", "祛痘精华液"],
    "skip_search": False,
})
# result["reports"]       → 两个单关键词 Excel
# result["compare_report"] → Agent 对比 Excel
```

## 依赖

- 搜索模块依赖上级目录的 `douyin_keyword_pipeline.py`（需已登录抖音 Cookie）
- Excel 输出依赖 `openpyxl`
