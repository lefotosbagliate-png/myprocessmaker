@echo off
rem Installa una nuova versione: trascina lo zip su questa icona. Prima ferma il programma.
rem aggiorna.bat indietro    rimette la versione precedente
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
set "PACCHETTO=%~f1"
if "%~1"=="" set "PACCHETTO="
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto mai_avviato
rem La riga seguente resta unica: l'aggiornamento sostituisce anche questo file mentre e' in uso.
".venv\Scripts\python.exe" aggiorna.py "%PACCHETTO%" & pause & exit /b

:mai_avviato
echo Qui il programma non e' mai stato avviato: usa la cartella che contiene i tuoi dati.
pause
exit /b 1
