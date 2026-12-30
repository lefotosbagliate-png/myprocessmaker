# MyProcessMaker

Gestione di processi d'ufficio in Python, ispirata a [ProcessMaker](https://github.com/ProcessMaker/processmaker).
Funziona su Windows e Linux in un `venv`, senza Docker. Serve Python 3.10 o successivo e, al primo avvio, internet.

La guida all'uso è dentro il programma: premi **Aiuto**, in alto a destra. Il numero di versione è in fondo a ogni pagina.

## Provarlo

Avvia `prova.bat` (Windows) o `./prova.sh` (Linux). Si apre il browser su <http://127.0.0.1:8000/>.
Le persone sono inventate, la password è `Password123!` per tutte e i dati stanno nella cartella `dati-prova`.

| Utente | Funzione |
| --- | --- |
| richiedente | Richiedente |
| ragioneria | Ragioneria |
| responsabile | Responsabile |
| seconda_firma | Seconda firma |
| ufficio_acquisti | Ufficio acquisti |
| ufficio_personale | Ufficio personale |
| redattore | Redattore |
| revisore | Revisore |
| validatore | Validatore |
| protocollo | Protocollo |
| progettazione_dei_processi | Progettazione dei processi |
| admin | Amministrazione |

Ogni funzione ha il suo utente, anche quelle che aggiungi tu nei processi: l'utente nasce al riavvio di `prova.bat`. Le persone già presenti
restano come sono. Con `avvia.bat`, dove stanno i dati veri, questi utenti non ci sono: le persone si creano in **Amministrazione**.

Al primo avvio trovi anche 14 richieste inventate, a punti diversi del percorso: 3 di ferie, 4 di rimborso spese, 5 di acquisto di cancelleria e
2 documenti da validare. Le hanno avviate tre dipendenti inventati (`giulia.marchetti`, `marco.fontana`, `sara.bellini`, stessa password) e il
redattore. Si aggiungono una sola volta e non inviano email.

Ci sono quattro processi pronti, che puoi modificare o disattivare. Ecco chi li percorre:

- **Richiesta di acquisto:** richiedente, ragioneria, responsabile, seconda_firma (solo oltre la soglia), ufficio_acquisti, di nuovo richiedente.
- **Richiesta di ferie:** richiedente, ufficio_personale, responsabile, ufficio_personale.
- **Rimborso spese:** richiedente, ragioneria, responsabile, ragioneria.
- **Validazione di un documento:** redattore, revisore, validatore, protocollo.

## Leggere la Dashboard

In alto ci sono i numeri, poi le attività da svolgere con i collegamenti rapidi, e sotto i grafici: richieste per stato, per procedura e per mese,
da quanto aspettano le attività e dove si trovano le richieste in corso. Un clic su una fetta, una colonna o un nome apre l'elenco.
Il giallo indica un'attesa di 4 giorni o più, il rosso di oltre 7. Ognuno vede solo le proprie attività e le richieste che può consultare.

## Usarlo

Avvia `avvia.bat` o `./avvia.sh`. Al primo avvio chiede nome e password di chi amministra. I dati stanno nella cartella `dati`.
Questo ambiente parte vuoto: nessuna richiesta, nessun utente oltre all'amministratore e nessuna procedura. Per portarci una procedura provata,
apri `prova.bat` e in **Progettazione** premi «Esporta»; poi avvia `avvia.bat` e in **Progettazione** usa «Importa un processo» e pubblicala.
Le funzioni che usa si creano da sole: assegnale alle persone in **Amministrazione**.

Da **Amministrazione**:

- **Utenti:** crea le persone e assegna i ruoli, che qui si chiamano gruppi.
- **Processi:** imposta la soglia della seconda firma, oppure disattiva un processo.
- **Attività:** passa un'attività aperta a un'altra persona, per esempio in caso di assenza. Chi la riceve può svolgerla anche senza
  avere il ruolo, ma restano vietate le combinazioni escluse dal processo, come approvare una propria richiesta.
  Per superarle spunta «Forza l'assegnazione»: lo storico riporta chi l'ha fatto e quale regola ha ignorato.

La pagina di ogni richiesta, e quella dell'attività che si sta svolgendo, mostrano il disegno del processo con i passaggi fatti, la strada
percorsa e il punto in cui la richiesta si trova adesso. È il disegno con cui la richiesta è partita, anche se poi il processo è cambiato.

Lo stesso si fa con **Riassegna**, che solo l'amministratore vede nella pagina della richiesta, accanto a ogni attività ancora da svolgere.

Nella pagina di una richiesta, sotto ogni passaggio dello storico, l'amministratore trova tre pulsanti, anche se la richiesta è conclusa o annullata:

- **Correggi i dati:** cambia i dati inseriti in quel passaggio, da chiunque, senza spostare la richiesta. Aggiorna i campi calcolati e, se
  vuoi, crea di nuovo i documenti. Le scelte già fatte dal processo non cambiano: se ne avrebbe fatta un'altra, un avviso lo dice.
- **Allegati:** aggiunge e toglie file, anche dove il modulo non li prevede. Un file tolto non si può più scaricare, ma resta
  nell'archivio: l'amministratore può rimetterlo.
- **Riporta qui:** il passaggio torna da svolgere, con i dati di prima già scritti, e il processo riparte da lì.

Niente viene cancellato: lo storico riporta chi è intervenuto, quando, il motivo e i valori prima e dopo.

## Pannello di controllo

Avvia `pannello.bat` o `./pannello.sh`: è un programma a parte, funziona anche se MyProcessMaker è fermo o non parte. Per l'ambiente effettivo e per quello di prova:

- controlla librerie, archivio, allegati, email, certificato e copie;
- avvia, ferma e riavvia, anche ciò che è stato aperto con `avvia.bat` o `prova.bat`;
- fa le copie di sicurezza e le ripristina, dopo una conferma e mettendo da parte i dati attuali;
- installa una nuova versione del programma e torna alla precedente: vedi «Aggiornarlo».

Per aprire MyProcessMaker ai colleghi vedi «Usarlo in rete». Per usare da un altro PC il pannello stesso, che è una scelta separata:

1. Sul server, nel riquadro «Usare questo pannello da un altro PC», scegli una password di almeno 10 caratteri e premi «Attiva». È separata da quelle di
   MyProcessMaker. Senza password il pannello resta raggiungibile solo dal server.
2. Permetti a Python di ricevere collegamenti dalla rete privata o del dominio, se Windows lo chiede. Se non lo chiede e il pannello non si
   apre, da un Prompt dei comandi aperto come amministratore scrivi:
   `netsh advfirewall firewall add rule name="Pannello MyProcessMaker" dir=in action=allow protocol=TCP localport=8008 profile=domain,private`
3. Dall'altro PC apri l'indirizzo scritto nel riquadro, per esempio `http://server-ufficio:8008/`.

Il pannello è cifrato solo se lo è il programma: la scelta è una sola, vedi «Usarlo in rete». La sua password non viaggia mai in chiaro, nemmeno
senza certificato. Dopo cinque password sbagliate quel PC viene bloccato per un
minuto, poi sempre più a lungo. Accessi ed errori sono in `dati/pannello/accessi.log`. Se dimentichi la password, scegline un'altra dal server.
Non aprire questa porta verso internet.

La finestra del pannello sul server deve restare aperta. Chiuderla non ferma MyProcessMaker. I messaggi restano in `pannello.log` e `avvio.log`, nella cartella dei dati.

**Cifratura e certificato.** Dal pannello scegli se il programma si usa con o senza certificato: vedi «Usarlo in rete». Del certificato vedi quello in uso e la scadenza, ne crei uno nuovo, carichi quello dell'ente (`.pfx`, oppure `.crt`,
`.cer` o `.pem` con la chiave) e scarichi il file da installare sui PC. Il pannello lo usa subito, il programma dopo un riavvio. I certificati
caricati stanno in `dati/certificati`, non nelle copie di sicurezza: conserva il file originale.

## Lingue

Il programma è in italiano e in inglese. Ognuno sceglie la sua lingua dal menu in alto; quella predefinita, all'inizio l'italiano, si imposta dal
pannello di controllo o in `impostazioni.ini` (`[lingua]`, `predefinita`) e vale per la pagina di accesso, i documenti e le email.

In **Amministrazione**, «Lingue», l'amministratore cambia i testi, aggiunge altre lingue, importa ed esporta i file di lingua e imposta date, numeri,
valuta e unità di misura. Cambia solo il modo di scrivere: nessun valore viene convertito. Le modifiche stanno in `dati/lingue`, entrano nelle copie
di sicurezza e restano dopo un aggiornamento.

I testi scritti da voi, come nomi di procedure, campi, documenti ed email, non vengono tradotti. Restano in italiano questa guida, i file `.bat` e
`.sh`, `impostazioni.ini` e i nomi dei ruoli forniti.

## Porte di lavoro

All'inizio il programma e l'ambiente di prova usano la porta 8000, il pannello di controllo la 8008. Per cambiarle avvia `porte.bat` o
`./porte.sh`, oppure scrivi tutto in un comando: `porte.bat 8000 8008` (un terzo numero cambia l'ambiente di prova). Lo script salva i valori in
`impostazioni.ini` senza toccare il resto e rifiuta le porte occupate, quelle che i browser non aprono e due porte uguali per programma e pannello.

Le porte nuove valgono dopo aver riavviato il programma e riaperto il pannello. Se il firewall ha regole per numero di porta, vanno aggiornate:
lo script scrive il comando. Avvisa i colleghi: gli indirizzi salvati e quelli nelle email già inviate hanno la porta di prima.

Fino alla 1.7.0 la porta iniziale del pannello era 8001.

## Tabelle ed Excel

La pagina **Tabelle** elenca in una sola tabella tutte le richieste di un processo, oppure le sue attività, anche di un solo passaggio.

- **Campi da mostrare:** scegli tra i dati generali e i campi di ogni modulo. Il programma ricorda l'ultima scelta fatta per ogni elenco.
- **Filtri e ordine:** filtra per stato, periodo e testo; per ordinare fai clic sul nome di una colonna.
- **Esporta in Excel:** scarica un file `.xlsx` con tutte le righe trovate, gli stessi campi e lo stesso ordine. Date e importi sono valori veri,
  pronti per somme e filtri.
- **Esporta in PDF:** la stessa tabella, pronta da stampare.

Ognuno vede ed esporta solo le richieste che può già consultare; l'amministratore le vede tutte. Le tabelle compilate nei moduli occupano una
cella, una riga di testo per voce; i loro totali sono campi a parte.

## Report e stampe

La pagina **Report** prepara stampe in PDF, con filtri e anteprima.

- **Per tutti:** fascicolo di una richiesta (dati, immagini, storico, disegno con il punto raggiunto e, in fondo, i documenti e gli allegati in PDF),
  elenco delle richieste, attività di una persona, riepilogo con grafici.
- **Per chi amministra:** tempi delle procedure, attività ferme, carico di lavoro, scheda di una procedura, registro degli interventi, persone e gruppi.

Ognuno stampa solo ciò che può già consultare. Ogni foglio riporta i filtri usati, chi l'ha stampato e quando.

## Usarlo in rete

1. Sul server avvia `pannello.bat` o `./pannello.sh`. In «Aprire il programma ai colleghi» scegli «Tutta la rete dell'ufficio»: nome e indirizzo
   del server sono già proposti. Premi «Salva».
2. Il pannello riavvia il programma e mostra l'indirizzo da dare ai colleghi, per esempio `http://nome-del-server:8000/`.
3. Se Windows lo chiede, permetti a Python di ricevere collegamenti dalla rete privata o del dominio, non da quella pubblica. Se non lo chiede e
   dai PC non si apre, usa il comando per il firewall scritto in fondo al riquadro.

Il pannello prova da solo ogni indirizzo e scrive quali rispondono. Scrivi l'indirizzo per intero, con `http://` e la porta.

La scelta vale anche per l'ambiente di prova, pure se lo avvii con `prova.bat`: stessi nomi e stesso certificato, dati sempre separati. In alto in ogni
pagina c'è scritto «Ambiente di prova». In rete ci entra chiunque, perché la password è scritta nella pagina di accesso: non metterci dati veri.

Si può fare anche a mano: in `impostazioni.ini`, nella sezione `[server]`, scrivi `indirizzo = 0.0.0.0` e in `nomi` i nomi o gli indirizzi del
server, poi riavvia. Se il file non c'è, copia `impostazioni.esempio.ini`.

**Cifratura.** All'inizio il programma e il pannello si usano senza certificato: il browser non mostra avvisi, ma password e dati passano in chiaro nella rete.
Per cifrare il collegamento scegli «Con certificato» nel pannello, in «Cifratura e certificato»: la prima volta dal server, poi anche dal pannello
usato da un altro PC. Il programma si riavvia, gli indirizzi iniziano con `https://` e può servire accedere di nuovo; chi apre quello di prima viene
portato a quello nuovo. Allo stesso modo si torna senza certificato. In `impostazioni.ini` corrisponde a `https = yes` o `https = no`.
Chi usava già il collegamento cifrato con la 1.14.0 o una versione precedente resta cifrato finché non sceglie diversamente.

**Certificato.** Se l'ente ne ha uno per il server, caricalo dal pannello: è la scelta migliore, perché i browser lo riconoscono subito.
Altrimenti il programma ne crea uno, `dati/https/certificato.crt`, che dura cinque anni. Finché non lo installi sui computer dei colleghi il
browser mostra un avviso. Per installarlo in Windows apri il file, scegli «Installa certificato», «Computer locale» e l'archivio «Autorità di
certificazione radice attendibili»; chi gestisce il dominio può distribuirlo a tutti con i criteri di gruppo. Non copiare mai `chiave.pem`.
Se cambi i `nomi` il programma cifrato crea un certificato nuovo, da installare di nuovo.

La cartella del programma contiene dati e chiavi: sul server lasciala aprire solo a chi lo amministra.
Per PostgreSQL vedi la sezione `[database]` dello stesso file.

## Copie di sicurezza

- **Copia:** `backup.bat` o `./backup.sh`, anche con il programma in uso. Crea uno zip nella cartella `backup`, o in quella scritta in
  `impostazioni.ini`, con archivio, allegati, documenti, impostazioni e chiavi. Tienilo in un posto protetto, meglio se su un altro computer.
- **Ogni notte, su Windows:** nell'Utilità di pianificazione crea un'attività che avvia `backup.bat` con argomento `auto`. Le copie vecchie non
  vengono mai cancellate: ogni tanto togli quelle che non servono.
- **Ripristino:** ferma il programma e avvia `ripristina.bat` o `./ripristina.sh`, poi scegli la copia dall'elenco. Puoi anche trascinare uno zip
  sull'icona di `ripristina.bat`. I dati attuali non si perdono: finiscono in `dati/prima-del-ripristino-...`.
- **Su un altro computer:** estrai il programma, avvia `ripristina.bat` con la copia e poi `avvia.bat`. Così si passa anche da SQLite a PostgreSQL.
- **Dati di prova:** `backup.bat prova` e `ripristina.bat prova`.

Dopo un ripristino tutti devono accedere di nuovo. Le email che erano in partenza non si ripetono da sole: le trovi nel registro **Email**.

## Posta

L'amministratore aggiunge le caselle da **Amministrazione**, **Account di posta**. Va bene qualunque server SMTP, anche interno:
porta, cifratura e nome utente si scelgono; per un server con un certificato proprio spunta «Fidati del certificato di questo server».
Il server IMAP è facoltativo e serve solo a salvare una copia nella posta inviata. «Invia un'email di prova a» controlla che tutto funzioni.

Le persone ricevono le email all'indirizzo scritto nei loro dati, in **Utenti**. Il registro **Email** mostra che cosa è partito e perché
qualcosa non è partito; da lì si può inviare di nuovo. Se il server non risponde, il programma riprova da solo quattro volte in circa due ore e mezza.
Le password sono cifrate con la chiave in `dati/chiave-segreta.txt`: conservala con le copie di sicurezza e non darla a nessuno.
Perché i collegamenti nelle email si aprano dagli altri computer, imposta `nomi` o `collegamento` in `impostazioni.ini`.

## Aggiornarlo

**Dal pannello di controllo:** in «Aggiornamento» scegli lo zip, leggi che cosa cambia e conferma. Il pannello ferma il programma, lo aggiorna,
riavvia ciò che era avviato e si riapre da solo. Da un altro PC chiede di nuovo la password. Usa solo zip ricevuti da chi distribuisce il
programma: installarne uno vuol dire eseguire sul server quello che contiene.

**Senza pannello, o da una versione precedente alla 1.11.0:**

1. Ferma il programma e chiudi il pannello.
2. Trascina lo zip della nuova versione sull'icona di `aggiorna.bat`, nella cartella che contiene i tuoi dati. Su Linux: `./aggiorna.sh nuovo.zip`.
3. Quando leggi «Versione … installata», avvia il programma come sempre.

**Solo da una versione senza numero**, che non ha ancora `aggiorna.bat`, estrai lo zip sopra la cartella esistente e avvia il programma.
I dati si aggiornano comunque con gli stessi controlli.

Il programma protegge i dati a ogni aggiornamento, dati di prova compresi:

- prima fa una copia di sicurezza nella cartella `backup`; se non ci riesce, non aggiorna niente;
- aggiorna un duplicato (con PostgreSQL, un'unica transazione) e confronta ogni riga e ogni allegato con quelli di prima. I dati aggiornati prendono il
  posto dei vecchi solo se non manca niente;
- se un passaggio non riesce, rimette la versione di prima con i suoi dati;
- non apre dati già usati con una versione più recente.

I file della versione sostituita restano in `versioni-precedenti`. Per tornare indietro usa «Torna alla versione…» nel pannello, che
rimette anche i dati di allora e tiene una copia di quelli attuali. Senza pannello ferma il programma, scrivi `aggiorna.bat indietro` nel
Prompt dei comandi, poi avvia `ripristina.bat` e scegli la copia fatta prima dell'aggiornamento.

## Progettare processi e moduli

Da **Progettazione** si creano e si modificano i processi. La vedono l'amministratore e chi è nel gruppo «Progettazione dei processi».

- **Disegno:** le corsie sono i ruoli, i rettangoli le attività, i rombi i bivi. Un'attività va a chi ha il ruolo della corsia, oppure a un altro gruppo o a un utente preciso scelto in «Moduli», «Chi la svolge». Seleziona un elemento per vederne le proprietà a destra.
- **Moduli:** campi, testi e pulsante di ogni attività, e chi può svolgerla. Si aggiungono con un clic o trascinandoli. Ogni attività può
  anche correggere i dati inseriti in quelle precedenti, se li scegli nelle sue impostazioni.
- **Larghezza del modulo:** nelle impostazioni di ogni attività, normale oppure tutto lo schermo, con i dati già inseriti e lo storico sotto il modulo.
- **Tabelle nei moduli:** il campo «Tabella con righe» ha le colonne che scegli, e chi compila aggiunge le righe che servono, fino a 200.
  I totali delle colonne si possono usare nelle condizioni e nei documenti.
- **Campo calcolato:** si ricava da altri campi e si aggiorna mentre si compila; chi compila non può modificarlo. Nella formula si usano i nomi
  dei campi, che si scelgono da un menu, con `+ - * /` e le parentesi: `quantita * prezzo`, `imponibile * 22%`, `al - dal + 1` per i giorni,
  `consegna + 7` per una data, `nome + " " + cognome` per un testo. Può usare i dati delle attività precedenti, i totali delle tabelle e i valori
  da impostare. In una colonna di tabella usa le altre colonne della stessa riga. I numeri vuoti valgono zero; se manca una data il risultato resta vuoto.
- **Variabili:** dati che si memorizzano da soli quando un modulo viene inviato: un valore fisso, un campo, chi ha compilato (persona, id, nome utente, nome,
  cognome, email), la data e l'ora. Si usano poi nei bivi, nei documenti, nelle email, nei campi calcolati e nelle Tabelle.
- **Attività assegnata a una variabile:** in «Chi la svolge» si sceglie «La persona in una variabile», per ridare un passaggio a chi ne ha svolto uno
  precedente. Se la variabile è vuota o l'utente non è più attivo, l'attività va all'amministratore, che la trova nella Dashboard sotto «Da assegnare».
- **Lista da un elenco:** chi compila sceglie un valore da un elenco, come i fornitori o le sedi. Gli elenchi li crea e li modifica solo
  l'amministratore, in Amministrazione, «Elenchi», un valore per riga. Le modifiche valgono subito in tutti i moduli, senza ripubblicare i processi, e non
  toccano i valori già scelti. Lo stesso elenco serve più moduli; si può eliminare solo se non lo usa nessuno.
- **Allegati multipli:** più file nello stesso campo, scelti anche in più volte: fino a 20, ognuno di 10 MB al massimo e 50 MB in tutto il modulo.
- **Immagine:** chi compila carica la propria immagine (PNG, JPEG, GIF o WebP, fino a 10 MB), per esempio un documento di identità. Si vede ridotta nel modulo,
  nella pagina della richiesta e nei passaggi successivi, e con un clic si apre a dimensione reale. La apre solo chi può leggere quella richiesta.
- **Documenti:** testi di stampa unione, con parti fisse e dati presi dalla richiesta. Per ognuno si sceglie dopo quale
  attività crearlo. Il documento si apre dalla pagina della richiesta e da
  quella di ogni attività successiva, insieme a tutti quelli generati prima. Si scarica in PDF o in Word e non cambia più, anche se i dati vengono corretti.
  «Nuovo da HTML» e «HTML» importano un file o del codice; si può anche incollare da Word o da una pagina web. I campi nel file
  si scrivono `{{oggetto}}` o `{{Importo stimato}}`. Restano testo, titoli, elenchi, tabelle e immagini incluse, non i colori.
- **Email:** avvisi che partono quando un'attività è da svolgere o completata, o quando la richiesta si conclude o viene annullata.
  Per ognuna si sceglie chi la invia, a chi, il testo, fisso o con i dati della richiesta, e i PDF da allegare.
- **Esportare e importare:** «Esporta» scarica in un solo zip disegno, moduli, documenti, email, immagini ed elenchi usati. «Importa un processo» accetta quello zip
  oppure un file BPMN, anche di un altro programma, da solo o con il suo file dei moduli. Il risultato è una bozza, da controllare e pubblicare.
  BPMN e moduli si scaricano e si caricano anche separati, in «File e versioni».
- **Valori da impostare:** valori come una soglia di spesa, che poi si cambiano dall'amministrazione.
- **File e versioni:** scarica o carica il BPMN e riprende una versione precedente.

Le modifiche si salvano da sole in una bozza. **Pubblica** le controlla e le rende attive. Le richieste già avviate proseguono con il disegno e le email di partenza, ma usano i moduli nuovi nei passaggi non ancora completati; un campo tolto resta solo se serve ancora o se contiene già un dato. Valgono anche per loro i documenti da creare, la larghezza dei moduli, le variabili e chi svolge le prossime attività; quelle già aperte restano a chi le ha.
**Elimina bozza**, in Progettazione, toglie una bozza dopo una conferma: il processo pubblicato resta com'è.

## Per chi sviluppa

- `processi/progettazione.py` e `processi/static/processi/editor/` contengono gli editor.
- `processi/motore.py` collega SpiffWorkflow al database; `processi/definizione.py` controlla i file caricati.
- `processi/percorso.py` ricava dal motore il punto in cui si trova una richiesta; `static/processi/percorso.js` lo mostra sul disegno.
- `processi/destinatari.py` gestisce gruppi e utenti a cui un processo assegna un'attività.
- `processi/unione.py` aggiorna i moduli delle richieste già avviate dopo una pubblicazione.
- `processi/variabili.py` calcola le variabili dei moduli; le stesse voci sono in `static/processi/editor/variabili.js`.
- `processi/formule.py` calcola i campi calcolati; `static/processi/calcoli.js` fa lo stesso mentre si compila.
- `processi/stampa.py` crea i PDF e `processi/word.py` i file Word; i caratteri dei PDF sono in `processi/caratteri/`.
- `processi/posta.py` prepara e invia le email.
- `processi/prospetti.py` prepara le tabelle e i file Excel.
- `processi/report.py` ha il catalogo delle stampe, con i filtri e i dati di ognuna; `processi/foglio.py` ne cura l'aspetto, i grafici e il disegno BPMN.
- `processi/versione.py` ha il numero di versione, `processi/novita.py` le novità e `processi/templates/processi/aiuto/` i testi dell'aiuto: vanno aggiornati a ogni versione.
- `aggiorna.py` sostituisce i file del programma; `processi/aggiornamento.py` aggiorna i dati e li confronta con quelli di prima. Se una versione cambia
  apposta dei valori già inseriti, va dichiarato in `CAMBIATI_APPOSTA`.
- `pannello.py` e `pannello.html` sono il pannello di controllo, che usa solo la libreria di base di Python; `processi/in_funzione.py` è il modo in
  cui riconosce e ferma il programma avviato, `manage.py stato` controlla un ambiente. Dopo un aggiornamento il pannello si riapre
  con `--riaperto` e legge da `dati/pannello/ripresa.json` come continuare: chi cambia quel formato pensi al pannello della versione precedente.
- `processi/lingue.py` cerca i testi e i formati di ogni lingua; `processi/caricatore.py` traduce le pagine prima di compilarle. Nel codice i testi si
  scrivono in italiano dentro `t("…")`. Dopo averne cambiato uno avvia `manage.py testi`, che aggiorna `processi/traduzioni/testi.json`, e
  traducilo in `processi/traduzioni/en.json`: le prove automatiche controllano che non manchi niente.
- `porte.py` cambia le porte; `processi/impostazioni.py` scrive in `impostazioni.ini` senza perdere commenti e valori; `processi/certificati.py`
  descrive e controlla i certificati.
- `processi/https.py` è il server web con il certificato; `processi/backup.py` fa copie e ripristini; `processi/scambio.py` esporta e importa.
- `processi/definizioni/` e `processi/esempi.py` contengono le procedure e le richieste dell'ambiente di prova.
- Prove: `.venv/bin/python manage.py test` (su Windows `.venv\Scripts\python manage.py test`).

Licenza: AGPL v3 (`LICENSE.txt`). L'editor dei disegni e il disegno nelle richieste usano [bpmn-js](https://github.com/bpmn-io/bpmn-js), con una licenza propria in
`processi/static/processi/vendor/bpmn-js/LICENSE`: il logo bpmn.io nell'angolo del disegno deve restare visibile.
L'editor dei documenti usa [TipTap](https://tiptap.dev) (MIT) e i PDF i caratteri Liberation (OFL): le licenze sono accanto ai file.
