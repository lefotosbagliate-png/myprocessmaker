# MyProcessMaker

[English](README.md) · **Italiano**

Gestione di processi d'ufficio in Python: si disegna una procedura, si preparano i moduli da compilare e il programma porta ogni richiesta alla persona giusta, fino alla conclusione. È pensato per uffici ed enti pubblici, con interfaccia in italiano e in inglese.

Funziona su **Windows e Linux** in un `venv`, senza Docker, con SQLite o PostgreSQL.

**Hai fretta?** Vai a [Come iniziare](#come-iniziare). Per prepararlo per il tuo ufficio vedi [Usarlo con i dati veri](#usarlo-con-i-dati-veri).

Le immagini mostrano l'interfaccia in inglese.

![La Dashboard, con le attività in attesa e i grafici](docs/immagini/cruscotto.png)

## Come iniziare

Il modo più rapido per vedere il programma è l'**ambiente di prova**: ha persone e richieste inventate e non tocca mai i dati veri. Bastano circa cinque minuti.

### 1. Installa Python

Serve Python 3.10 o successivo, e internet solo per il primo avvio.

- **Windows:** installa Python da [python.org/downloads](https://www.python.org/downloads/). Per controllare apri il Prompt dei comandi, scrivi `py` e premi Invio: quando compare `>>>`, Python è pronto. Chiudi quella finestra.
- **Linux:** di solito Python c'è già. Su Debian e Ubuntu esegui anche `sudo apt install python3-venv`.

### 2. Scarica il programma

1. In questa pagina premi il pulsante verde **Code**, poi **Download ZIP**.
2. Estrai lo zip in una cartella tua, per esempio `C:\MyProcessMaker`. Su Windows premi lo zip con il tasto destro e scegli «Estrai tutto»: non avviare il programma da dentro lo zip.

### 3. Avvia l'ambiente di prova

1. Apri la cartella estratta e fai doppio clic su **`prova.bat`**. Su Linux scrivi `./prova.sh` in un terminale.
2. Aspetta. La prima volta scarica ciò che serve e può impiegare qualche minuto. Se Windows avvisa che il file è sconosciuto, scegli «Ulteriori informazioni», poi «Esegui comunque».
3. Il browser si apre da solo su <http://127.0.0.1:8000/>. Se non si apre, scrivi tu quell'indirizzo.

Tieni aperta la finestra nera finché usi il programma. Per fermarlo premi Ctrl+C in quella finestra, oppure chiudila.

![La pagina di accesso dell'ambiente di prova, con l'elenco degli utenti](docs/immagini/accesso_prova.png)

### 4. Segui una richiesta dall'inizio alla fine

La password è `Password123!` per tutti.

| | Entra come | Che cosa fare |
| --- | --- | --- |
| 1 | `sara.bellini` (una dipendente) | In «Collegamenti rapidi» scegli **Richiesta di acquisto**. Compila oggetto, motivazione, quantità e un importo come `300`, poi premi **Completa**. |
| 2 | `ragioneria` | Accanto a «Verifica la copertura» premi **Prendi in carico**, scegli **Presente**, poi **Completa**. |
| 3 | `responsabile` | Premi **Prendi in carico**, scegli **Approva**, poi **Completa**. |
| 4 | `admin` (amministratore) | Apri **Richieste** e la richiesta nuova: il disegno mostra i passaggi fatti e il punto in cui si trova. |

Per cambiare persona premi **Esci** in alto a destra. Come `admin` guarda anche **Progettazione**, dove si disegnano processi e moduli.

## Usarlo con i dati veri

L'**ambiente effettivo** è separato e parte vuoto. Il modo più semplice per prepararlo è il pannello di controllo.

### 1. Apri il pannello di controllo

Ferma l'ambiente di prova, poi fai doppio clic su **`pannello.bat`** (su Linux `./pannello.sh`). Il pannello si apre nel browser. Tieni aperta la sua finestra finché lo usi.

### 2. Fai le prime impostazioni

1. **Lingua.** In fondo al riquadro «Programma», in «Lingua predefinita del programma», scegli quella dell'ufficio. All'inizio è l'italiano.
2. **Librerie.** Se non hai mai usato l'ambiente di prova, nello stesso riquadro premi **Installa le librerie** e aspetta che finisca.
3. **Amministratore.** Nel riquadro «Ambiente effettivo» compila «Crea l'amministratore»: nome utente e una password di almeno 8 caratteri, non troppo comune. Annotala: è il primo utente, quello che crea tutti gli altri.
4. **Avvio.** Premi **Avvia**, poi **Apri**, ed entra con quell'utente.

![L'ambiente effettivo prima del primo avvio: si crea l'amministratore](docs/immagini/pannello_primo_avvio.png)

### 3. Prepara il programma

Entrato come amministratore:

1. **Aggiungi una procedura.** In **Progettazione** scegli «Crea processo» per disegnarne una tua. Per partire da una già pronta scegli «Importa un processo» e seleziona insieme i due file con lo stesso nome nella cartella `processi/definizioni`, per esempio `richiesta_acquisto.bpmn` e `richiesta_acquisto.json`. Premi «Importa in una bozza», poi **Pubblica**.
2. **Crea le persone.** In **Amministrazione**, «Utenti», premi «Aggiungi», scrivi nome utente e password e premi «Salva e continua le modifiche». Lì aggiungi anche nome ed email.
3. **Assegna i ruoli.** Nella stessa pagina, in «Gruppi», sposta a destra i ruoli di quella persona, poi salva. Sono quelli usati nelle procedure: senza un ruolo una persona non ha niente da fare. Chi chiede e chi approva devono essere due persone diverse, perché nessuno può approvare una propria richiesta.
4. **Email, se vuoi gli avvisi.** In **Amministrazione**, «Account di posta», aggiungi la casella da cui il programma invia.

### 4. Aprilo ai colleghi

All'inizio il programma si apre solo dal computer su cui si trova.

1. Nel pannello di controllo vai ad **Aprire il programma ai colleghi**, scegli **Tutta la rete dell'ufficio** e premi **Salva**. Nome e indirizzo del computer sono già scritti.
2. Il pannello riavvia il programma, prova ogni indirizzo e mostra quelli da dare ai colleghi, per esempio `http://server-ufficio:8000/`. Va scritto per intero, con `http://` e la porta.
3. Se Windows lo chiede, permetti a Python le reti private o del dominio, non quelle pubbliche.

![Il riquadro che apre il programma alla rete, con gli indirizzi provati](docs/immagini/pannello_rete.png)

Due cose da sapere:

- **All'inizio password e dati non sono cifrati.** Per l'uso vero scegli **Con certificato** in «Cifratura e certificato», nello stesso pannello, e installa il certificato sui PC come spiegato lì.
- **La stessa scelta apre anche l'ambiente di prova.** Ci entra chiunque sia nella rete, perché la password è scritta nella pagina di accesso: non metterci mai dati veri.

### 5. Cura i dati

Nel pannello di controllo premi ogni tanto **Fai una copia adesso** e tieni una copia su un altro computer. Le nuove versioni si installano dallo stesso pannello, in «Aggiornamento»: prima il programma fa una copia, poi controlla che non manchi niente. Dopo aver spento il computer, riavvia il programma dal pannello.

### Se qualcosa non funziona

| Che cosa vedi | Che cosa fare |
| --- | --- |
| Python non si trova | Installalo da [python.org/downloads](https://www.python.org/downloads/), poi riprova. |
| Le librerie non si installano | Controlla il collegamento a internet. Se l'ufficio usa un proxy, chiedi a chi gestisce la rete. |
| La porta 8000 è già occupata | La usa qualcos'altro, forse l'altro ambiente. Fermalo, oppure cambia porta con `porte.bat` o `./porte.sh`. |
| «Permission denied» su Linux | Esegui `chmod +x *.sh` nella cartella del programma. |
| Si apre sul server ma non da un altro PC | Nel pannello apri «Se dai PC dei colleghi non si apre»: c'è il comando per il firewall e una prova da fare sull'altro PC. |

La guida completa è in [LEGGIMI.md](LEGGIMI.md): copie, posta, aggiornamenti, certificati e progettazione dei processi. Nel programma si apre da «Aiuto».

## Che cosa fa

- **Dashboard:** prima le attività da svolgere, poi i collegamenti rapidi secondo il ruolo e i grafici cliccabili, fra cui le richieste per stato e per procedura.
- **Editor dei processi:** disegno BPMN con corsie, attività e bivi. Le modifiche restano in bozza finché non si pubblicano.
- **Editor dei moduli:** testi, date, importi, scelte, tabelle con righe, campi calcolati, liste, immagini e allegati multipli.
- **Chi svolge ogni attività:** chi ha il ruolo della corsia, un altro gruppo, un utente preciso, chi ha avviato la richiesta o la persona memorizzata in una variabile, per esempio chi ha compilato un modulo precedente.
- **A che punto è:** ogni richiesta mostra il disegno del processo, con i passaggi fatti e il punto in cui si trova adesso.
- **Documenti:** stampa unione con i dati della richiesta, in PDF e in Word, anche partendo da un file HTML.
- **Email:** avvisi automatici, con qualunque server SMTP.
- **Tabelle:** richieste e attività filtrabili, esportabili in Excel o in PDF.
- **Report:** stampe in PDF già pronte, con filtri e anteprima. Tutti hanno il fascicolo di una richiesta, l'elenco delle richieste, le proprie attività e un riepilogo con grafici. Gli amministratori hanno anche i tempi delle procedure, le attività ferme, il carico di lavoro, la scheda di una procedura, il registro degli interventi, le persone e i gruppi.
- **Amministrazione:** ruoli, elenchi e storico di ogni passaggio. L'amministratore può riassegnare un'attività, correggere i dati inseriti, cambiare gli allegati e riportare indietro una richiesta.
- **Pannello di controllo:** un programma separato che mostra se tutto funziona, avvia e ferma il programma, lo apre alla rete, fa le copie di sicurezza, le ripristina, installa le nuove versioni e gestisce il certificato. Si può usare anche da un altro computer della rete.
- **Lingue:** italiano e inglese, scelte da ogni persona, con un editor dei testi e file di lingua da importare ed esportare. Date, numeri, valuta e unità di misura seguono la lingua.
- **Uso in rete:** si apre ai colleghi dal pannello di controllo, con o senza certificato di cifratura; copie di sicurezza e aggiornamenti che controllano che nessun dato vada perso.

### A che punto è una richiesta

![Il disegno del processo, con i passaggi fatti in verde e il punto attuale](docs/immagini/disegno.png)

### Progettare processi e moduli

![L'editor dei processi](docs/immagini/editor_disegno.png)

![L'editor dei moduli](docs/immagini/editor_moduli.png)

Un'attività assegnata alla persona memorizzata in una variabile:

![Le impostazioni dell'attività, con «Chi la svolge» su una variabile](docs/immagini/variabili.png)

### Report e stampe

![La pagina Report, con le stampe per tutti e per gli amministratori](docs/immagini/report.png)

![Due stampe: il riepilogo con grafici e il fascicolo di una richiesta](docs/immagini/stampe.png)

### Tabelle da esportare in Excel o in PDF

![Le richieste di acquisto in una tabella](docs/immagini/tabelle.png)

### Pannello di controllo

![Il pannello, con l'ambiente effettivo e quello di prova](docs/immagini/pannello.png)

## Stato del progetto

La versione attuale è la 1.20.0. Le novità di ogni versione sono in [CHANGELOG.it.md](CHANGELOG.it.md). Le prove automatiche passano su Linux, con SQLite e PostgreSQL. Su Windows non sono ancora state eseguite: se lì qualcosa non funziona, apri una [segnalazione](https://github.com/lefotosbagliate-png/myprocessmaker/issues).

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
