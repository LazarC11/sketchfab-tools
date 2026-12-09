@echo off
REM Builds dist\SketchfabTools.exe locally (one file, no console window).
REM Normally GitHub Actions does this for you on every release tag.
cd /d "%~dp0"

echo [1/2] Installing build requirements...
python -m pip install -r requirements.txt pyinstaller || goto :err

echo [2/2] Building exe...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name SketchfabTools ^
  --icon icon.ico ^
  --collect-data customtkinter ^
  --add-data "core\mask_worker.py;core" ^
  --add-data "icon.ico;." ^
  --add-data "ui\viewer;ui\viewer" ^
  --collect-all webview ^
  --collect-all pythonnet ^
  --collect-all clr_loader ^
  app.py || goto :err

echo.
echo Done: dist\SketchfabTools.exe
pause
exit /b 0

:err
echo.
echo Build failed - see the messages above.
pause
exit /b 1
