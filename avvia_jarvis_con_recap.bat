@echo off
setlocal

set "ROOT=%~dp0"
set "PYTHON=%ROOT%.venv\Scripts\python.exe"
if not defined JARVIS_EXE set "JARVIS_EXE=%ROOT%dist\JARVIS.exe"
if not defined RECAP_DIR set "RECAP_DIR=%USERPROFILE%\Desktop\jarvis recap"
if not defined JARVIS_ENDPOINT set "JARVIS_ENDPOINT=generativelanguage.googleapis.com:443"

if not exist "%JARVIS_EXE%" (
    echo EXE non trovato: %JARVIS_EXE%
    echo Imposta JARVIS_EXE oppure modifica il percorso predefinito nel launcher.
    pause
    exit /b 1
)

if not exist "%PYTHON%" (
    echo Virtualenv non trovato: %PYTHON%
    echo Crea il virtualenv e installa le dipendenze del progetto.
    pause
    exit /b 1
)

for %%I in ("%JARVIS_EXE%") do set "JARVIS_DIR=%%~dpI"
if not defined JARVIS_LOG set "JARVIS_LOG=%JARVIS_DIR%logs\jarvis.session.jsonl"

pushd "%ROOT%" || exit /b 2
"%PYTHON%" -m core.diagnostic_agent "%JARVIS_EXE%" ^
    --watch-log "%JARVIS_LOG%" ^
    --output-dir "%RECAP_DIR%" ^
    --endpoint "%JARVIS_ENDPOINT%"
set "AGENT_EXIT_CODE=%ERRORLEVEL%"
popd

if not "%AGENT_EXIT_CODE%"=="0" echo Agente terminato con codice %AGENT_EXIT_CODE%.
if not defined JARVIS_NO_PAUSE pause
exit /b %AGENT_EXIT_CODE%
