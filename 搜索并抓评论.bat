@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

set "PY=%~dp0TiktokDouyinCrawler\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

if "%~1"=="" (
    set /p KW=请输入搜索关键词: 
) else (
    set KW=%~1
)

echo.
echo 搜索关键词并抓取各视频评论
echo 关键词: %KW%
echo 默认: 10 个视频, 每个最多 50 条评论
echo.

"%PY%" douyin_scraper\main.py search-comments "%KW%" --num 10 --max-comments 50 %2 %3 %4 %5
pause
