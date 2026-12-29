@echo off
rem Mostra e cambia le porte di lavoro del programma e del pannello di controllo.
rem porte.bat              le chiede una per una
rem porte.bat 8000 8008    imposta programma e pannello; un terzo numero cambia l'ambiente di prova
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto senza_venv
".venv\Scripts\python.exe" -c "" >nul 2>nul
if errorlevel 1 goto senza_venv
".venv\Scripts\python.exe" porte.py %*
goto fine

:senza_venv
where py >nul 2>nul
if errorlevel 1 goto usa_python
py -3 porte.py %*
goto fine
:usa_python
python -c "" >nul 2>nul
if errorlevel 1 goto manca_python
python porte.py %*

:fine
set ESITO=%errorlevel%
if "%~1"=="" pause
exit /b %ESITO%

:manca_python
echo Serve Python 3.10 o successivo: https://www.python.org/downloads/
pause
exit /b 1
