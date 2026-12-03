@echo off
rem MiniDict launcher: double-click to start the GUI.
rem Uses pythonw (no console window); falls back to python if unavailable.

cd /d "%~dp0"

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw minidict.py
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 (
    start "" python minidict.py
    exit /b 0
)

echo Python not found in PATH. Please install Python 3 with tkinter.
pause
exit /b 1
