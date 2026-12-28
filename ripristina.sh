#!/bin/sh
# Ripristina una copia di sicurezza: ./ripristina.sh [prova] [copia.zip]. Prima ferma il programma.
if [ "$1" = "prova" ]; then
    export MPM_PROVA=1
    shift
fi
[ -n "$1" ] && set -- "$(realpath "$1")"
MPM_COMANDO=ripristina exec "$(dirname "$0")/avvia.sh" "$@"
