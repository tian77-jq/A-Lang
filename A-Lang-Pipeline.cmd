@echo off
rem A-Lang Pipeline - double-click launcher (Windows)
rem Runs the full-chain evaluation (brain/hands/knowledge/harness/healing/RSI)
rem and opens the generated Markdown report.
rem ASCII only on purpose: cmd.exe parses batch files in the OEM codepage,
rem so non-ASCII text inside a .cmd can corrupt command parsing.
setlocal
title A-Lang Pipeline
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

set "OUT=reports\pipeline"
%PY% -m alang pipeline --agent mock --qps 20 --duration 2 --out "%OUT%"
echo.
echo Report directory: %CD%\%OUT%
for /f "delims=" %%f in ('dir /b /o-d "%OUT%\pipeline-*.md" 2^>nul') do (
  set "LATEST=%OUT%\%%f"
  goto opened
)
:opened
if defined LATEST (
  echo Opening: %LATEST%
  start "" "%LATEST%"
)
echo.
pause
exit /b 0

:not_installed
echo [X] alang is not installed in this Python.
echo     Install with:  pip install alang-dsl
echo     Or run from the source tree:  python -m alang pipeline --agent mock
pause
exit /b 1
