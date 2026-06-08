# Douyin 评论营销流水线

抖音竞品视频：搜索/指定视频 → API 抓评论 → Agent 分析 → 浏览器自动回复。

## 环境准备

```powershell
cd TiktokDouyinCrawler
python -m venv .venv
.\.venv\Scripts\pip install -r ..\douyin_scraper\requirements.txt
```

复制 `douyin_scraper\.env.example` 为 `douyin_scraper\.env`，填入 API Key。  
登录抖音后 Cookie 保存在 `config/douyin_cookies.json`（勿提交 Git）。

## 常用命令

```powershell
# 单视频完整流水线
python -u douyin_scraper\main.py pipeline 染发剂 --video-url "https://www.douyin.com/video/VIDEO_ID" --limit 10

# 仅回复（已有分析 JSON）
python -u douyin_scraper\main.py reply-from "outputs\douyin_scraper\分析.json" --video-url "..." --limit 5
```

## 目录说明

| 目录 | 说明 |
|------|------|
| `douyin_scraper/` | 主程序：抓取、Agent、浏览器回复 |
| `config/` | Cookie 等配置（本地） |
| `outputs/` | 运行输出（本地生成，未入库） |
| `TiktokDouyinCrawler/` | 签名/API 依赖 |
