# Before releasing a version

Versione italiana: [RILASCIO.md](RILASCIO.md)

1. Change the number in `processi/versione.py` and describe the version in `processi/novita.py`.
2. Update the help in `processi/templates/processi/aiuto/` and, if needed, `LEGGIMI.md` and `GUIDE.md`.
   If a text has changed: `manage.py testi`, then translate the new ones in `processi/traduzioni/en.json`. The tests fail if anything is missing.
3. Never touch migrations already released: add new ones. If one changes values already entered on purpose, declare it in
   `CAMBIATI_APPOSTA` (`processi/aggiornamento.py`) and explain it in the news; then empty it in the next version.
4. If a supplied process changes, add the fingerprint of the previous one to `VERSIONI_SUPERATE` in `prepara.py`.
5. Tests: `manage.py test` and `manage.py makemigrations --check`, on PostgreSQL too.
6. `python strumenti/crea_pacchetto.py <sources> versioni`
7. `python strumenti/prova_aggiornamento.py <venv python> versioni/<new>.zip versioni/<each previous>.zip`: it must succeed from all of them.
8. Copy the package as `myprocessmaker.zip` too. Do not delete the packages in `versioni/`: step 7 needs them.

From 1.11.0 the program can also be updated from the panel: the old version's panel installs the new version and starts it with `--riaperto`, passing it `dati/pannello/ripresa.json`. If you change that format or the names of the `manage.py` commands, try updating from the panel starting from 1.11.0, and going back.
