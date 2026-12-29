#!/bin/sh
# Mostra e cambia le porte di lavoro: ./porte.sh [programma pannello [prova]], per esempio ./porte.sh 8000 8008
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
if .venv/bin/python -c "" 2>/dev/null; then
    exec .venv/bin/python porte.py "$@"
fi
exec python3 porte.py "$@"
