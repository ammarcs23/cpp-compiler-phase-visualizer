@echo off
rem One click: make a clean environment, install what is needed, build the exe.
rem Run it by double-clicking in the project folder (Python 3.10+ must be installed).
cd /d "%~dp0"
if not exist .venv-build (
    python -m venv .venv-build || goto :err
)
call .venv-build\Scripts\activate || goto :err
python -m pip install --upgrade pip
pip install -r requirements-dev.txt || goto :err
python build_exe.py %* || goto :err
echo.
echo Finished. Your program: dist\CompilerVisualizer\CompilerVisualizer.exe
pause
exit /b 0
:err
echo.
echo Something failed. Read the message above.
pause
exit /b 1