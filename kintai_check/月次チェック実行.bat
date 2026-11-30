@echo off
chcp 65001 > nul
cd /d %~dp0
set /p MONTH=対象月を入力 (例 2026-11、空欄なら先月):
python fetch.py %MONTH% --check
pause
