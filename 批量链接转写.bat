@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

echo.
echo 批量链接转写: 下载视频 -^> MP3 -^> 文字 -^> Excel/CSV
echo 默认读取 config\urls_batch.txt
echo.
python scripts\pipeline\batch_transcribe_links.py %*
pause
