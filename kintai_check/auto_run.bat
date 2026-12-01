@echo off
rem 無人実行用（タスクスケジューラから呼ばれる）。対象月は先月。
chcp 65001 > nul
cd /d %~dp0
if not exist logs mkdir logs
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set TS=%%i
python fetch.py --auto --check > logs\run_%TS%.log 2>&1
