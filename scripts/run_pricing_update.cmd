@echo off
setlocal
cd /d "%~dp0.."
if not exist "reports" mkdir "reports"
echo [%DATE% %TIME%] pricing sync start>>"reports\pricing_update.log"
if exist "C:\Windows\py.exe" (
  "C:\Windows\py.exe" -3 "%~dp0update_pricing.py" --source all >>"reports\pricing_update.log" 2>&1
) else (
  python "%~dp0update_pricing.py" --source all >>"reports\pricing_update.log" 2>&1
)
set "RC=%ERRORLEVEL%"
echo [%DATE% %TIME%] pricing sync exit=%RC%>>"reports\pricing_update.log"
exit /b %RC%