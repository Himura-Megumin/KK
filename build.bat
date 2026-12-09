@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
py -m PyInstaller --noconfirm --clean --onefile --console --name "KK修复饰品头发落地" --distpath "%~dp0dist" --workpath "%~dp0_build" --specpath "%~dp0_build" --collect-all UnityPy kk_accessory_fixer.py
if errorlevel 1 (
    echo Build failed.
    rem finished
    exit /b 1
)
echo Built: dist\KK修复饰品头发落地.exe
rem finished
