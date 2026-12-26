@echo off
REM Oma-Schild starten (Windows). Beim ersten Mal dauert es ein paar Minuten.
cd /d "%~dp0backend"
if not exist .venv (
  echo Erstelle Python-Umgebung ...
  python -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)
REM Modellgroesse: tiny, base, small, medium  (small = guter Kompromiss)
if "%OMA_SCHILD_WHISPER%"=="" set OMA_SCHILD_WHISPER=small
start "" http://localhost:8000
python -m uvicorn app:app --host 127.0.0.1 --port 8000
pause
