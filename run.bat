@echo off
rem Start Phonebook Manager. Runs install.bat first if it is not installed yet.
rem Options are passed on to the app, for example:
rem   run.bat --demo                         the demo phonebook with sample data
rem   run.bat --db "D:\Data\phonebook.db"    a specific database file

setlocal EnableExtensions
cd /d "%~dp0"
call :find_venv
if exist "%VENV%\Scripts\pythonw.exe" goto start

echo Phonebook Manager is not installed yet - running the installer first.
call install.bat --no-pause
if errorlevel 1 goto install_failed
call :find_venv

:start
start "" "%VENV%\Scripts\pythonw.exe" -m phonebook %*
exit /b 0

:install_failed
echo.
echo The installation did not finish - see the messages above.
pause
exit /b 1

:find_venv
set "VENV=%~dp0.venv"
if exist ".phonebook-venv" set /p VENV=<".phonebook-venv"
exit /b 0
