@echo off
rem A-Lang Studio - double-click launcher (Windows)
rem ASCII only on purpose: cmd.exe parses batch files in the OEM codepage,
rem so non-ASCII text inside a .cmd can corrupt command parsing.
setlocal
title A-Lang Studio
cd /d "%~dp0"

set "PY="
if defined PYTHON set "PY=%PYTHON%"
if defined PY goto have_py
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto have_py
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto have_py

echo [X] Python not found. Install Python 3.10+ from https://www.python.org/downloads/
pause
exit /b 1

:have_py
%PY% -c "import alang" >nul 2>nul
if errorlevel 1 goto not_installed
%PY% -m alang.launcher
echo.
echo A-Lang Studio stopped.
pause
exit /b 0

:not_installed
echo [!] alang-dsl is not installed for this interpreter: %PY%
echo     Run install.cmd in this folder first, or:
echo     %PY% -m pip install alang-dsl
echo.
pause
exit /b 1
