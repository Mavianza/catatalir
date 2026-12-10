@echo off
setlocal
where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%~dp0app.py"
) else (
    where python >nul 2>nul
    if errorlevel 1 goto missing
    python "%~dp0app.py"
)
if errorlevel 1 pause
exit /b

:missing
echo Python 3.10 atau lebih baru diperlukan.
pause
exit /b 1
