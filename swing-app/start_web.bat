@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0"

set "PYTHON_EXE="
if exist "%~dp0.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%~dp0.venv\python.exe" set "PYTHON_EXE=%~dp0.venv\python.exe"
if not defined PYTHON_EXE set "PYTHON_EXE=python"

set "LOG_DIR=%~dp0logs"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
set "LOG_FILE=%LOG_DIR%\streamlit_runner.log"

:run
echo [Premo] Using Python: %PYTHON_EXE%
echo [%DATE% %TIME%] Streamlit start >> "%LOG_FILE%"
"%PYTHON_EXE%" -m streamlit run app.py 2>> "%LOG_FILE%"
set "EXITCODE=%ERRORLEVEL%"

if not "%EXITCODE%"=="0" (
    echo.
    echo [Premo] Streamlit exited with code %EXITCODE%.
    echo [Premo] Error log: "%LOG_FILE%"
    echo [Premo] Restarting in 2 seconds... (close this window to stop)
    timeout /t 2 > nul
    goto run
)

endlocal
