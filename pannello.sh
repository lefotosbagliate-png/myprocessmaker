#!/bin/sh
# Pannello di controllo: stato, avvio, arresto, copie di sicurezza e ripristini.
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
if .venv/bin/python -c "" 2>/dev/null; then
    exec .venv/bin/python pannello.py "$@"
fi
exec python3 pannello.py "$@"
