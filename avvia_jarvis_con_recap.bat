@echo off
setlocal

set "ROOT=%~dp0"
set "PYTHON=%ROOT%.venv\Scripts\python.exe"
set "JARVIS_ARGS="
set "JARVIS_CWD=%ROOT:~0,-1%"
set "USER_OVERRIDE_EXE=0"
if defined JARVIS_EXE set "USER_OVERRIDE_EXE=1"
if not defined JARVIS_EXE set "JARVIS_EXE=%ROOT%dist\JARVIS.exe"
if "%USER_OVERRIDE_EXE%"=="0" if not exist "%JARVIS_EXE%" if exist "%PYTHON%" if exist "%ROOT%main.py" (
    set "JARVIS_EXE=%PYTHON%"
    set "JARVIS_ARGS=--args "%ROOT%main.py""
    goto exe_found
)
if not exist "%JARVIS_EXE%" if exist "%USERPROFILE%\Desktop\J.A.R.V.I.S.lnk" set "JARVIS_EXE=%USERPROFILE%\Desktop\J.A.R.V.I.S.lnk"
if not defined RECAP_DIR set "RECAP_DIR=%USERPROFILE%\Desktop\jarvis recap"
if not defined JARVIS_ENDPOINT set "JARVIS_ENDPOINT=generativelanguage.googleapis.com:443"

if exist "%JARVIS_EXE%" goto exe_found
echo Percorso predefinito non trovato: %JARVIS_EXE%
set /p "JARVIS_EXE=Inserisci JARVIS.exe o un collegamento .lnk: "
set "JARVIS_EXE=%JARVIS_EXE:"=%"
if exist "%JARVIS_EXE%" goto exe_found
echo File non trovato: %JARVIS_EXE%
pause
exit /b 1

:exe_found
if not defined RECAP_DIR set "RECAP_DIR=%USERPROFILE%\Desktop\jarvis recap"
if not defined JARVIS_ENDPOINT set "JARVIS_ENDPOINT=generativelanguage.googleapis.com:443"
if not defined JARVIS_ARGS (
    for %%I in ("%JARVIS_EXE%") do if /I not "%%~xI"==".exe" if /I not "%%~xI"==".lnk" (
        echo Seleziona un file .exe o un collegamento .lnk: %JARVIS_EXE%
        pause
        exit /b 1
    )
)

if not exist "%PYTHON%" (
    echo Virtualenv non trovato: %PYTHON%
    echo Crea il virtualenv e installa le dipendenze del progetto.
    pause
    exit /b 1
)

if not defined JARVIS_LOG if exist "%ROOT%logs\jarvis.log" set "JARVIS_LOG=%ROOT%logs\jarvis.log"
set "WATCH_LOG_ARGS="
if defined JARVIS_LOG set "WATCH_LOG_ARGS=--watch-log "%JARVIS_LOG%""

pushd "%ROOT%" || exit /b 2
"%PYTHON%" -m core.diagnostic_agent "%JARVIS_EXE%" ^
    --cwd "%JARVIS_CWD%" ^
    %WATCH_LOG_ARGS% ^
    --output-dir "%RECAP_DIR%" ^
    --endpoint "%JARVIS_ENDPOINT%" ^
    %JARVIS_ARGS%
set "AGENT_EXIT_CODE=%ERRORLEVEL%"
popd

if not "%AGENT_EXIT_CODE%"=="0" echo Agente terminato con codice %AGENT_EXIT_CODE%.
if not defined JARVIS_NO_PAUSE pause
exit /b %AGENT_EXIT_CODE%
