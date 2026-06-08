@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

echo.
echo 筷子 KOC 投放记录抓取
echo 1. 浏览器打开后请登录并进入「全部投放记录」
echo 2. 回到本窗口按回车开始
echo.
python scripts\scrapers\kuaizi_record_scraper.py %*
pause
