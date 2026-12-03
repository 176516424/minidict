@echo off
rem MiniDict launcher: double-click to start the GUI (pythonw -m minidict).
rem Picks the first interpreter that actually ships tkinter -- some bundled
rem Python distributions (e.g. sandbox toolchains) install without it, and a
rem failed pythonw start would die silently with no console to show the error.

cd /d "%~dp0"

set "PYEXE="

rem 1) Known-good full install used for development
if exist "C:\Python312\pythonw.exe" set "PYEXE=C:\Python312\pythonw.exe"

rem 2) pythonw on PATH -- but only if it really has tkinter
if not defined PYEXE (
    where pythonw >nul 2>nul && (
        pythonw -c "import tkinter" >nul 2>nul && set "PYEXE=pythonw"
    )
)

rem 3) python on PATH with tkinter (console build, no window flash here)
if not defined PYEXE (
    where python >nul 2>nul && (
        python -c "import tkinter" >nul 2>nul && set "PYEXE=python"
    )
)

if not defined PYEXE (
    echo No Python with tkinter found. Please install Python 3 with tkinter.
    pause
    exit /b 1
)

start "" %PYEXE% -m minidict
exit /b 0
