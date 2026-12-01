@echo off
rem タスクスケジューラに月次勤怠チェックを登録する（まだ実行していません）
rem   /D 3 /ST 09:00 = 毎月3日 9:00。変更する場合はここを書き換えてから実行してください。
rem   SSO ログイン画面を出すため、PC にログオン中のときだけ実行されます（/IT）。
chcp 65001 > nul
schtasks /Create /F /TN "月次勤怠チェック" /TR "\"%~dp0auto_run.bat\"" /SC MONTHLY /D 3 /ST 09:00 /IT
echo.
echo 解除するとき: schtasks /Delete /TN "月次勤怠チェック" /F
pause
