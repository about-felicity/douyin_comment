@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

echo 续跑：只重试上次「错误/搜不到」的条目（约186条，需数小时）
python scripts\scrapers\verify_douyin_title_search.py "outputs/kuaizi/投放链接_20260604_135045.json" --retry-csv "outputs/kuaizi/标题搜索验证_20260604_151335.csv" --headed
pause
