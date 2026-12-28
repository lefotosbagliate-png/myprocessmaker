#!/bin/sh
# Copia di sicurezza di tutti i dati. Con «prova» copia quelli di prova. Il programma può restare in uso.
if [ "$1" = "prova" ]; then
    export MPM_PROVA=1
    shift
fi
MPM_COMANDO=backup exec "$(dirname "$0")/avvia.sh" "$@"
