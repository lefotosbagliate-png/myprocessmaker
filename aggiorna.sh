#!/bin/sh
# Installa una nuova versione: ./aggiorna.sh myprocessmaker-1.1.0.zip. Prima ferma il programma.
# ./aggiorna.sh indietro rimette la versione precedente.
[ -n "$1" ] && [ "$1" != indietro ] && set -- "$(realpath "$1")"
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
    echo "Qui il programma non è mai stato avviato: usa la cartella che contiene i tuoi dati."
    exit 1
fi
exec .venv/bin/python aggiorna.py "$@"
