@echo off
setlocal
cd /d "%~dp0"

echo ==> Building standalone DragonDive.exe with PyInstaller...
if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else if exist "..\.venv\Scripts\python.exe" (
    set "PY=..\.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

"%PY%" -m pip install pyinstaller mss
set "ICON_ARG="
if exist "assets\DragonDive.ico" set "ICON_ARG=--icon=assets\DragonDive.ico"

if exist "windows\dragondive_win.py" (
    set "ENTRY=windows\dragondive_win.py"
) else (
    set "ENTRY=dragondive_win.py"
)

"%PY%" -m PyInstaller --noconfirm --clean --noconsole --onefile --name DragonDive %ICON_ARG% "%ENTRY%"
echo [OK] Standalone executable ready at dist\DragonDive.exe
