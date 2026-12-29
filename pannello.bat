@echo off
rem Pannello di controllo: stato, avvio, arresto, copie di sicurezza e ripristini.
rem Funziona anche se il programma e' fermo o non parte. Risponde solo da questo computer.
setlocal
chcp 65001 >nul
title Pannello di controllo di MyProcessMaker
set PYTHONUTF8=1
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto senza_venv
".venv\Scripts\python.exe" -c "" >nul 2>nul
if errorlevel 1 goto senza_venv
".venv\Scripts\python.exe" pannello.py
goto fine

:senza_venv
where py >nul 2>nul
if errorlevel 1 goto usa_python
py -3 pannello.py
goto fine
:usa_python
python -c "" >nul 2>nul
if errorlevel 1 goto manca_python
python pannello.py

:fine
if errorlevel 1 goto errore
exit /b 0

:manca_python
echo Serve Python 3.10 o successivo: https://www.python.org/downloads/
pause
exit /b 1

:errore
echo.
echo Il pannello si e' fermato per un errore, descritto qui sopra.
pause
exit /b 1
