@echo off
rem Ripristina una copia di sicurezza. Prima ferma il programma.
rem ripristina.bat              sceglie da un elenco
rem ripristina.bat copia.zip    usa quel file: lo puoi anche trascinare su questa icona
rem ripristina.bat prova        come il primo, per i dati di prova
setlocal
if /i "%~1"=="prova" goto prova
if not "%~1"=="" set "MPM_FILE=%~f1"
goto avvia
:prova
set MPM_PROVA=1
if not "%~2"=="" set "MPM_FILE=%~f2"
:avvia
set MPM_COMANDO=ripristina
call "%~dp0avvia.bat"
set ESITO=%errorlevel%
pause
exit /b %ESITO%
