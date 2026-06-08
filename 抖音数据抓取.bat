@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

echo.
echo 抖音数据抓取工具
echo   video    获取视频信息
echo   comments 抓取评论
echo   search           关键词搜索（需 Cookie）
echo   search-comments  搜索并抓取各视频评论（默认弹出浏览器）
echo   full             视频+评论
echo   reply            自动回复评论
echo.
echo 示例: python douyin_scraper\main.py video https://www.douyin.com/video/xxxxx
echo.

set "PY=%~dp0TiktokDouyinCrawler\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

if "%~1"=="" (
    "%PY%" douyin_scraper\main.py --help
) else (
    "%PY%" douyin_scraper\main.py %*
)
pause
