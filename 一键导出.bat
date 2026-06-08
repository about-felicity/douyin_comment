@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0

if "%~1"=="" (
    set /p KW=请输入搜索关键词: 
) else (
    set KW=%~1
)

echo.
echo 全量执行: 搜索结果全部视频 -^> 链接+标题+账号+MP4+MP3+转写 -^> xlsx
echo 关键词: %KW%
echo.

python scripts\pipeline\douyin_keyword_pipeline.py "%KW%"
pause
