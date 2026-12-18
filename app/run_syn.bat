@echo off
cd /d "%~dp0"

set "ALIYUN_SSH_PASSWORD=202112Mouse@"
py -3.13 ".\pdf-bookmark-web\deploy\sync_bookmark_script.py"

pause