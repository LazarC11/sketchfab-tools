@echo off
REM Run from source without building the exe.
cd /d "%~dp0"
python -m pip install -q -r requirements.txt
start "" pythonw app.py
