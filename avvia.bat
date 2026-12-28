@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto installa
echo Creo l'ambiente virtuale...
where py >nul 2>nul
if errorlevel 1 goto usa_python
py -3 -m venv .venv
goto controlla
:usa_python
python -m venv .venv
:controlla
if errorlevel 1 goto manca_python

:installa
echo Controllo le librerie...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto errore
if defined MPM_COMANDO goto comando
if "%MPM_PROVA%"=="1" goto prova

".venv\Scripts\python.exe" manage.py prepara
if errorlevel 1 goto errore
".venv\Scripts\python.exe" manage.py avvia
if errorlevel 1 goto errore
exit /b 0

:prova
".venv\Scripts\python.exe" manage.py prepara --senza-amministratore
if errorlevel 1 goto errore
".venv\Scripts\python.exe" manage.py dati_prova
if errorlevel 1 goto errore
".venv\Scripts\python.exe" manage.py avvia --apri
if errorlevel 1 goto errore
exit /b 0

:comando
if defined MPM_FILE goto comando_file
".venv\Scripts\python.exe" manage.py %MPM_COMANDO%
exit /b %errorlevel%
:comando_file
".venv\Scripts\python.exe" manage.py %MPM_COMANDO% "%MPM_FILE%"
exit /b %errorlevel%

:manca_python
echo Non riesco a creare l'ambiente virtuale. Serve Python 3.10 o successivo: https://www.python.org/downloads/
if not defined MPM_COMANDO pause
exit /b 1

:errore
echo.
echo Il programma si è fermato per un errore, descritto qui sopra.
if not defined MPM_COMANDO pause
exit /b 1
