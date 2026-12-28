@echo off
rem Copia di sicurezza di tutti i dati. Il programma puo' restare in uso.
rem backup.bat          copia i dati reali
rem backup.bat prova    copia i dati di prova
rem backup.bat auto     come il primo, senza aspettare un tasto: per l'Utilita' di pianificazione
setlocal
if /i "%~1"=="prova" set MPM_PROVA=1
set MPM_COMANDO=backup
call "%~dp0avvia.bat"
set ESITO=%errorlevel%
if /i not "%~1"=="auto" pause
exit /b %ESITO%
