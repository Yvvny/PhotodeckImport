@echo off
setlocal
cd /d "%~dp0"

echo [1/4] Ensure virtualenv
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
)

echo [2/4] Activate venv
call ".venv\Scripts\activate.bat"

echo [3/4] Install dependencies
python -m pip install -U pip
python -m pip install -r requirements.txt

echo [4/4] Build EXE
python -m PyInstaller --noconfirm --clean PhotodeckImportUI.spec

echo.
echo Build complete.
echo EXE: dist\PhotodeckImportUI.exe
echo Put credentials.json next to EXE before first run.
pause
