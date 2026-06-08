@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

set "PY=%~dp0TiktokDouyinCrawler\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

echo.
echo 抖音自动回评论
echo.
echo 单条回复示例:
echo   python douyin_scraper\main.py reply --url 视频链接 --to-cid 评论ID --text "感谢支持"
echo.
echo 批量回复示例:
echo   python douyin_scraper\main.py reply --json outputs\douyin_scraper\xxx.json --text "感谢{nickname}" --limit 5
echo.

if "%~1"=="" (
    "%PY%" douyin_scraper\main.py reply --help
) else (
    "%PY%" douyin_scraper\main.py reply %*
)
pause
