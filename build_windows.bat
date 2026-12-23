@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run setup.bat first.
    exit /b 1
)
".venv\Scripts\python.exe" -m pip show PyInstaller >nul 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install "pyinstaller>=6.19,<7"
    if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --noconfirm MINOR.spec
if errorlevel 1 exit /b 1
copy /y "THIRD_PARTY.md" "dist\MINOR\THIRD_PARTY.md" >nul
copy /y "README.md" "dist\MINOR\README.md" >nul
copy /y "DEMO_GUIDE.md" "dist\MINOR\DEMO_GUIDE.md" >nul
if exist "BUILD_STATUS.md" copy /y "BUILD_STATUS.md" "dist\MINOR\BUILD_STATUS.md" >nul
copy /y "assets\minor.ico" "dist\MINOR\MINOR.ico" >nul
if /i "%~1"=="--nozip" exit /b 0
powershell -NoProfile -Command "Compress-Archive -LiteralPath 'dist\MINOR' -DestinationPath 'dist\MINOR-Windows-x64.zip' -CompressionLevel Fastest -Force"
exit /b %errorlevel%

