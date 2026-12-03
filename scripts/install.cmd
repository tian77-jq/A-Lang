@echo off
rem ============================================================
rem  A-Lang one-click installer / bootstrap (Windows)
rem
rem  Usage (double-click works too):
rem     install.cmd            install or upgrade, then verify
rem     install.cmd /studio    install then start A-Lang Studio
rem     install.cmd /verify    environment check only
rem     install.cmd /offline   install from the local wheel, no network
rem     install.cmd /nopause   do not pause at the end (for automation)
rem
rem  Optional: set PYTHON=C:\path\to\python.exe to force an interpreter.
rem
rem  NOTE: messages are intentionally ASCII. cmd.exe parses .bat/.cmd in the
rem  ANSI/OEM codepage, so UTF-8 Chinese text inside a batch file corrupts
rem  command parsing. Chinese guidance lives in README / install.sh instead.
rem ============================================================
setlocal
title A-Lang installer

set "PKG=alang-dsl"
set "WANT_STUDIO=0"
set "VERIFY_ONLY=0"
set "OFFLINE=0"
set "NOPAUSE=0"
set "RC=0"

:parse
if "%~1"=="" goto parsed
if /i "%~1"=="/studio"   set "WANT_STUDIO=1"
if /i "%~1"=="--studio"  set "WANT_STUDIO=1"
if /i "%~1"=="/verify"   set "VERIFY_ONLY=1"
if /i "%~1"=="--verify-only" set "VERIFY_ONLY=1"
if /i "%~1"=="/offline"  set "OFFLINE=1"
if /i "%~1"=="--offline" set "OFFLINE=1"
if /i "%~1"=="/nopause"  set "NOPAUSE=1"
shift
goto parse
:parsed

echo A-Lang installer
echo ----------------------------------------

rem ---------- 1. locate python ----------
set "PY="
if defined PYTHON set "PY=%PYTHON%"
if defined PY goto py_found
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto py_found
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto py_found

echo   [X] Python not found. Install Python 3.10+ first:
echo       https://www.python.org/downloads/
echo       Tick "Add python.exe to PATH" during setup.
set "RC=1"
goto end

:py_found
echo   [OK] interpreter: %PY%

%PY% -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 goto old_python
echo   [OK] version check passed
goto probe

:old_python
echo   [X] Python too old, need 3.10+.
%PY% -c "import sys;print('       current: '+sys.version.split()[0])"
set "RC=2"
goto end

rem ---------- 2. already installed? ----------
:probe
set "CUR="
for /f "delims=" %%v in ('%PY% -c "import alang;print(getattr(alang,'__version__','unknown'))" 2^>nul') do set "CUR=%%v"
if not defined CUR goto not_installed
echo   [OK] installed: alang %CUR%
goto after_probe

:not_installed
echo   [!] alang-dsl is not installed yet

:after_probe
if "%VERIFY_ONLY%"=="1" goto verify_only

rem ---------- 3. install (staged fallback) ----------
set "INSTALLED=0"
if "%OFFLINE%"=="1" goto offline_install

echo   -^> installing from default index (may take a while)
%PY% -m pip install --disable-pip-version-check --upgrade %PKG%
if not errorlevel 1 set "INSTALLED=1"
if "%INSTALLED%"=="1" goto installed

echo   -^> default index failed, retry with official PyPI
%PY% -m pip install --disable-pip-version-check --upgrade -i https://pypi.org/simple %PKG%
if not errorlevel 1 set "INSTALLED=1"
if "%INSTALLED%"=="1" goto installed

:offline_install
set "WHEEL="
for %%f in ("%~dp0alang_dsl-*.whl") do set "WHEEL=%%~ff"
if not defined WHEEL goto no_install
echo   -^> installing local wheel: %WHEEL%
%PY% -m pip install --disable-pip-version-check --upgrade "%WHEEL%"
if not errorlevel 1 set "INSTALLED=1"
if "%INSTALLED%"=="1" goto installed

:no_install
echo   [X] Installation failed.
echo       Usual causes: proxy/firewall, restricted intranet, unavailable index.
echo       Manual: %PY% -m pip install -i https://pypi.org/simple alang-dsl
set "RC=3"
goto end

:installed
rem ---------- 4. verify ----------
set "NEWVER="
for /f "delims=" %%v in ('%PY% -c "import alang;print(getattr(alang,'__version__','unknown'))" 2^>nul') do set "NEWVER=%%v"
if not defined NEWVER goto bad_install
echo   [OK] installed alang %NEWVER%
%PY% -c "from alang import press, compare, diagnose, Leaderboard" >nul 2>nul
if errorlevel 1 goto bad_api
echo   [OK] core API importable: press / compare / diagnose / Leaderboard
goto next_steps

:bad_install
echo   [X] pip reported success but "import alang" still fails.
echo       Possibly installed into a different interpreter.
echo       Current interpreter: %PY%
set "RC=4"
goto end

:bad_api
echo   [X] core API import failed, the installed package may be incomplete.
set "RC=4"
goto end

:verify_only
if defined CUR goto verify_ok
echo   verify-only: environment is fine but alang is not installed.
echo   Drop /verify to install.
set "RC=0"
goto end

:verify_ok
echo   environment is usable. Start the workbench: alang-studio
set "RC=0"
goto end

:next_steps
echo.
echo Next steps:
echo   alang-studio             start A-Lang Studio (local workbench)
echo   %PY% -m alang serve      same thing, explicit form
echo   %PY% -m alang --help     list all commands
echo   docs: https://github.com/tian77-jq/A-Lang
set "RC=0"
if "%WANT_STUDIO%"=="1" goto start_studio
goto end

:start_studio
echo.
echo Starting the workbench...
%PY% -m alang.launcher
set "RC=0"
goto end

:end
echo.
if "%NOPAUSE%"=="1" goto quit
pause
:quit
endlocal & exit /b %RC%
