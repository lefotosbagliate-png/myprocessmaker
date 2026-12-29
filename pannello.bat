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
set PYTHON_USATO=".venv\Scripts\python.exe"
goto avvia

:senza_venv
set PYTHON_USATO=py -3
where py >nul 2>nul
if not errorlevel 1 goto avvia
set PYTHON_USATO=python
python -c "" >nul 2>nul
if errorlevel 1 goto manca_python

:avvia
rem La riga seguente resta unica: un aggiornamento fatto dal pannello sostituisce anche questo file mentre e' in uso.
%PYTHON_USATO% pannello.py && exit /b 0 || (echo. & echo Il pannello si e' fermato per un errore, descritto qui sopra. & pause & exit /b 1)

:manca_python
echo Serve Python 3.10 o successivo: https://www.python.org/downloads/
pause
exit /b 1
