@echo off
rem ============================================================
rem  One-command startup for the AI Tech Consultant (Windows CMD)
rem    run.bat           start all three services
rem    run.bat status    health of each service
rem    run.bat stop      stop them
rem  Requires: Python 3.11+, Node 20+, and one-time setup:
rem    pip install -r task1-knowledge-brain\requirements.txt -r task3-meeting-to-scope\requirements.txt
rem    cd task2-inbox-agent && npm install && cd ..
rem ============================================================
setlocal
cd /d "%~dp0"
set "RUNDIR=%CD%\.run"
if not exist "%RUNDIR%" mkdir "%RUNDIR%"

set "KB_PORT=8000"
set "INBOX_PORT=3000"
set "MTS_PORT=8010"
rem 127.0.0.1 (not localhost) avoids IPv6 resolution hangs.
set "KNOWLEDGE_BRAIN_URL=http://127.0.0.1:8000"

rem Mock mode auto-activates when no ANTHROPIC_API_KEY is configured.
if exist ".env" (
  findstr /b /c:"ANTHROPIC_API_KEY=" ".env" >nul 2>&1
  if not errorlevel 1 goto :keyed
)
set "KB_LLM_MOCK=1"
set "KB_EMBEDDER=hash"
set "INBOX_MOCK_LLM=1"
set "MTS_MOCK_LLM=1"
echo [info] no ANTHROPIC_API_KEY found - starting in mock mode
:keyed

if "%~1"=="stop" goto :stop
if "%~1"=="status" goto :status
if not "%~1"=="" goto :usage

echo == AI Tech Consultant ==
call :health %KB_PORT% KBST
if not "%KBST%"=="down" goto :kb_ok
echo [1/3] Knowledge Brain  :%KB_PORT% ...
start "KB :8000" /min cmd /c "cd task1-knowledge-brain && python -m uvicorn app.main:app --host 0.0.0.0 --port %KB_PORT% > ..\.run\kb.log 2>&1"
:kb_ok

call :health %INBOX_PORT% INST
if not "%INST%"=="down" goto :inbox_ok
echo [2/3] Inbox Agent      :%INBOX_PORT% ...
start "Inbox :3000" /min cmd /c "cd task2-inbox-agent && npx tsx src/server.ts > ..\.run\inbox.log 2>&1"
:inbox_ok

call :health %MTS_PORT% MST
if not "%MST%"=="down" goto :mts_ok
echo [3/3] Meeting to Scope :%MTS_PORT% ...
start "MTS :8010" /min cmd /c "cd task3-meeting-to-scope && python -m uvicorn app.main:app --host 0.0.0.0 --port %MTS_PORT% > ..\.run\mts.log 2>&1"
:mts_ok

timeout /t 6 /nobreak >nul
goto :status

:status
call :health %KB_PORT% KBST
call :health %INBOX_PORT% INST
call :health %MTS_PORT% MST
echo.
echo   Knowledge Brain   http://127.0.0.1:%KB_PORT%  (docs: /docs)  [%KBST%]
echo   Inbox Agent       http://127.0.0.1:%INBOX_PORT%               [%INST%]
echo   Meeting to Scope  http://127.0.0.1:%MTS_PORT%                 [%MST%]
echo.
exit /b 0

:stop
echo Stopping services...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r ":%KB_PORT% .*LISTENING"') do taskkill /f /pid %%p >nul 2>&1
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r ":%INBOX_PORT% .*LISTENING"') do taskkill /f /pid %%p >nul 2>&1
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r ":%MTS_PORT% .*LISTENING"') do taskkill /f /pid %%p >nul 2>&1
echo Done. Use 'run.bat' to start again.
exit /b 0

:usage
echo usage: run.bat [stop ^| status]
exit /b 1

:health
curl -sf -m 3 "http://127.0.0.1:%~1/health" >nul 2>&1
if errorlevel 1 (set "%~2=down") else (set "%~2=up")
exit /b 0
