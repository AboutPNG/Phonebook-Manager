@echo off
rem Phonebook Manager - dependency checker and installer for Windows.
rem
rem   install.bat               check everything and install what is missing
rem   install.bat --check       only report what is missing (changes nothing)
rem   install.bat --shortcut    also create Start menu and desktop shortcuts
rem   install.bat --yes         do not ask before installing
rem   install.bat --help        all options
rem
rem This script makes sure a 64-bit Python 3.9 or newer is available (offering to
rem install it with winget) and then runs tools\install_deps.py, which does the
rem actual checking and installing.

setlocal EnableExtensions
cd /d "%~dp0"
title Phonebook Manager - installer

set "PAUSE_AT_END=1"
set "CHECK_ONLY=0"
set "ASSUME_YES=0"
set "EXITCODE=0"
for %%A in (%*) do (
    if /i "%%~A"=="--no-pause" set "PAUSE_AT_END=0"
    if /i "%%~A"=="--check" set "CHECK_ONLY=1"
    if /i "%%~A"=="--yes" set "ASSUME_YES=1"
    if /i "%%~A"=="-y" set "ASSUME_YES=1"
)

call :find_python
if defined PY goto have_python

echo.
echo Phonebook Manager needs a 64-bit Python 3.9 or newer, which was not found.
if "%CHECK_ONLY%"=="1" goto check_failed
where winget >nul 2>nul
if errorlevel 1 goto manual_python
if "%ASSUME_YES%"=="1" goto winget_python
choice /c YN /m "Install Python 3.13 now with winget"
if errorlevel 2 goto manual_python

:winget_python
winget install -e --id Python.Python.3.13 --scope user --accept-package-agreements --accept-source-agreements
set "WINGET_RESULT=%ERRORLEVEL%"
rem winget does not update PATH for this window, so search the install folders again.
call :find_python
if defined PY goto have_python
if not "%WINGET_RESULT%"=="0" goto winget_failed
echo.
echo Python was installed, but this window cannot see it yet.
echo Close this window and run install.bat again.
set "EXITCODE=1"
goto end

:winget_failed
echo.
echo winget could not install Python (exit code %WINGET_RESULT%).

:manual_python
echo.
echo Please install Python from https://www.python.org/downloads/windows/
echo   - choose the "Windows installer (64-bit)"
echo   - tick "Add python.exe to PATH" on the first screen of the installer
echo Then run install.bat again.
set "EXITCODE=1"
goto end

:check_failed
echo [FAIL] Python 3.9+ is not installed. Run install.bat to install it.
set "EXITCODE=1"
goto end

:have_python
echo Using Python: %PY%
%PY% tools\install_deps.py %*
set "EXITCODE=%ERRORLEVEL%"
goto end

:find_python
rem Sets PY to the first 64-bit Python 3.9+ found: the py launcher, PATH, then the usual install folders.
set "PY="
call :try_python py -3-64
if not defined PY call :try_python py -3
if not defined PY call :try_python python
if not defined PY call :try_python python3
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if not defined PY call :try_python "%%~fD\python.exe"
if not defined PY for /d %%D in ("%ProgramFiles%\Python3*") do if not defined PY call :try_python "%%~fD\python.exe"
exit /b 0

:try_python
rem Accept the command in %* if it starts a 64-bit Python 3.9 or newer.
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if "%ERRORLEVEL%"=="0" set "PY=%*"
exit /b 0

:end
if "%PAUSE_AT_END%"=="1" (
    echo.
    pause
)
exit /b %EXITCODE%
