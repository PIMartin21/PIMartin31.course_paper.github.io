@echo off
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto run
set "PY=%~dp0..\..\..\module\.venv\Scripts\python.exe"
if exist "%PY%" goto run
echo Python environment not found.
echo Install dependencies: py -m pip install -r requirements.txt
pause
exit /b 1
:run
"%PY%" -m streamlit run main.py
pause
