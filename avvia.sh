#!/bin/sh
# Prepara il venv e avvia il programma.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    echo "Creo l'ambiente virtuale..."
    python3 -m venv .venv
fi
echo "Controllo le librerie..."
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt
if [ -n "$MPM_COMANDO" ]; then
    exec .venv/bin/python manage.py "$MPM_COMANDO" "$@"
fi
if [ "$MPM_PROVA" = "1" ]; then
    .venv/bin/python manage.py prepara --senza-amministratore
    .venv/bin/python manage.py dati_prova
    exec .venv/bin/python manage.py avvia --apri
fi
.venv/bin/python manage.py prepara
exec .venv/bin/python manage.py avvia
