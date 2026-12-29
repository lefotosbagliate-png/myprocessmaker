# Prima di consegnare una versione

1. Cambia il numero in `processi/versione.py` e descrivi la versione in `processi/novita.py`.
2. Aggiorna l'aiuto in `processi/templates/processi/aiuto/` e, se serve, `LEGGIMI.md` e `GUIDE.md`.
   Se è cambiato un testo: `manage.py testi`, poi traduci quelli nuovi in `processi/traduzioni/en.json`. Le prove si fermano se manca qualcosa.
3. Le migrazioni già consegnate non si toccano: se ne aggiungono di nuove. Se una cambia apposta valori già inseriti, dichiaralo in
   `CAMBIATI_APPOSTA` (`processi/aggiornamento.py`) e spiegalo nelle novità; poi svuotalo nella versione seguente.
4. Se cambia un processo fornito, aggiungi l'impronta di quello precedente a `VERSIONI_SUPERATE` in `prepara.py`.
5. Prove: `manage.py test` e `manage.py makemigrations --check`, anche su PostgreSQL.
6. `python strumenti/crea_pacchetto.py <sorgenti> versioni`
7. `python strumenti/prova_aggiornamento.py <python del venv> versioni/<nuovo>.zip versioni/<ogni precedente>.zip`: deve riuscire da tutte.
8. Copia il pacchetto anche come `myprocessmaker.zip`. Non cancellare i pacchetti in `versioni/`: servono al passo 7.

Dalla 1.11.0 si aggiorna anche dal pannello: quello della versione vecchia installa la nuova e la avvia con `--riaperto`, passandole `dati/pannello/ripresa.json`. Se cambi quel formato o i nomi dei comandi di `manage.py`, prova l'aggiornamento dal pannello partendo dalla 1.11.0 e il ritorno indietro.
