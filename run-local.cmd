@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Create the virtual environment and install deploy\requirements.txt first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -B -c "import sys; sys.path.insert(0, 'deploy'); from local_config import FINISHED_MODEL_SETS, find_finished_model_files; sys.exit(find_finished_model_files().keys() != FINISHED_MODEL_SETS.keys())"
if errorlevel 1 (
    ".venv\Scripts\python.exe" -B -X utf8 "deploy\select_models.py"
    if errorlevel 1 exit /b 1
)
echo Swift QC: http://127.0.0.1:8080/login
".venv\Scripts\python.exe" -B -X utf8 "deploy\main.py"
if errorlevel 1 pause
