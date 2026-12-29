# MyProcessMaker

[English](README.md) · **Italiano**

Gestione di processi d'ufficio in Python: si disegna una procedura, si preparano i moduli da compilare e il programma porta ogni richiesta alla persona giusta, fino alla conclusione. È pensato per uffici ed enti pubblici, con interfaccia in italiano e in inglese.

Funziona su **Windows e Linux** in un `venv`, senza Docker, con SQLite o PostgreSQL.

Le immagini mostrano l'interfaccia in inglese.

![La Dashboard, con le attività in attesa e i grafici](docs/immagini/cruscotto.png)

## Che cosa fa

- **Dashboard:** prima le attività da svolgere, poi i collegamenti rapidi secondo il ruolo e i grafici cliccabili, fra cui le richieste per stato e per procedura.
- **Editor dei processi:** disegno BPMN con corsie, attività e bivi. Le modifiche restano in bozza finché non si pubblicano.
- **Editor dei moduli:** testi, date, importi, scelte, tabelle con righe, campi calcolati, liste e allegati multipli.
- **A che punto è:** ogni richiesta mostra il disegno del processo, con i passaggi fatti e il punto in cui si trova adesso.
- **Documenti:** stampa unione con i dati della richiesta, in PDF e in Word, anche partendo da un file HTML.
- **Email:** avvisi automatici, con qualunque server SMTP.
- **Tabelle:** richieste e attività filtrabili, esportabili in Excel.
- **Amministrazione:** ruoli, elenchi e storico di ogni passaggio. L'amministratore può riassegnare un'attività, correggere i dati inseriti, cambiare gli allegati e riportare indietro una richiesta.
- **Pannello di controllo:** un programma separato che mostra se tutto funziona, avvia e ferma il programma, fa le copie di sicurezza, le ripristina, installa le nuove versioni e gestisce il certificato. Si può usare anche da un altro computer della rete.
- **Lingue:** italiano e inglese, scelte da ogni persona, con un editor dei testi e file di lingua da importare ed esportare. Date, numeri, valuta e unità di misura seguono la lingua.
- **Uso in rete:** HTTPS incluso, copie di sicurezza e aggiornamenti che controllano che nessun dato vada perso.

### A che punto è una richiesta

![Il disegno del processo, con i passaggi fatti in verde e il punto attuale](docs/immagini/disegno.png)

### Progettare processi e moduli

![L'editor dei processi](docs/immagini/editor_disegno.png)

![L'editor dei moduli](docs/immagini/editor_moduli.png)

### Tabelle da esportare in Excel

![Le richieste di acquisto in una tabella](docs/immagini/tabelle.png)

### Pannello di controllo

![Il pannello, con l'ambiente effettivo e quello di prova](docs/immagini/pannello.png)

## Provarlo

Serve Python 3.10 o successivo e, al primo avvio, internet.

1. Scarica il programma da [Releases](https://github.com/lefotosbagliate-png/myprocessmaker/releases), oppure da «Code», «Download ZIP», ed estrailo.
2. Avvia `prova.bat` su Windows o `./prova.sh` su Linux.
3. Si apre il browser su <http://127.0.0.1:8000/>, con quattro procedure pronte, utenti e richieste inventati.

Per lavorare con dati veri si usa `avvia.bat` o `./avvia.sh`, che parte da un archivio vuoto. Gli utenti di prova e la loro password esistono solo nell'ambiente di prova.

Il pannello di controllo si apre con `pannello.bat` o `./pannello.sh`. Le porte si cambiano con `porte.bat` o `./porte.sh`: all'inizio sono 8000 per il programma e 8008 per il pannello.

Per aggiornare una versione già installata scegli lo zip della nuova nel pannello di controllo, in «Aggiornamento». Dalle versioni precedenti alla 1.11.0 trascinalo invece su `aggiorna.bat`, oppure usa `./aggiorna.sh` su Linux. Prima di toccare i dati il programma ne fa una copia, poi controlla che non manchi niente.

La guida completa è in [LEGGIMI.md](LEGGIMI.md): uso in rete, copie, posta, aggiornamenti e progettazione dei processi. Nel programma si apre da «Aiuto».

## Stato del progetto

La versione attuale è la 1.13.0. Le novità di ogni versione sono in [CHANGELOG.it.md](CHANGELOG.it.md). Le prove automatiche passano su Linux, con SQLite e PostgreSQL. Su Windows non sono ancora state eseguite.

## Sviluppo

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py test
```

È basato su Django e SpiffWorkflow. La struttura del codice è descritta in fondo a [LEGGIMI.md](LEGGIMI.md).

## Licenza

[GNU AGPL v3](LICENSE.txt). Chi offre in rete una versione modificata deve metterne a disposizione il codice.

I componenti inclusi hanno licenze proprie, accanto ai loro file: [bpmn-js](https://github.com/bpmn-io/bpmn-js), il cui logo bpmn.io deve restare visibile, [TipTap](https://tiptap.dev) e i caratteri Liberation.

Il progetto si ispira a [ProcessMaker](https://github.com/ProcessMaker/processmaker), ma è riscritto da zero e non è collegato all'azienda ProcessMaker.
