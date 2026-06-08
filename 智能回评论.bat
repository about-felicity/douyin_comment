@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

set "PY=%~dp0TiktokDouyinCrawler\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

echo.
echo 抖音智能回评论（Agent 分析需求 + 防风控回复）
echo.
echo 一键流水线（推荐）:
echo   python douyin_scraper\main.py pipeline 染发剂 --num 5 --max-comments 50 --brand 梵玢
echo.
echo 分步执行:
echo   1. 抓评论: python douyin_scraper\main.py search-comments 染发剂 --num 5 --max-comments 50
echo   2. 分析+回复: python douyin_scraper\main.py smart-reply --xlsx outputs\...\xxx.xlsx --keyword 染发剂 --brand 梵玢 --limit 0
echo.
echo 只分析不回复: 加 --analyze-only
echo 试运行:      加 --dry-run
echo 默认间隔:    1分钟回复1条（可改 --delay-min 60 --delay-max 60）
echo.

if "%~1"=="" (
    "%PY%" douyin_scraper\main.py smart-reply --help
) else (
    "%PY%" douyin_scraper\main.py smart-reply %*
)
pause
