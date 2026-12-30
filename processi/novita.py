"""Che cosa cambia in ogni versione, dalla più recente. Si legge nell'aiuto."""

from datetime import date

NOVITA = [
    ("1.20.0", "30 dicembre 2026", [
        "Nuova pagina «Report»: stampe in PDF con filtri e anteprima. Per tutti ci sono il fascicolo di una richiesta, l'elenco delle richieste, le attività di una persona e un riepilogo con grafici. Ognuno stampa solo le richieste che può già aprire.",
        "Per chi amministra ci sono anche i tempi delle procedure, le attività ferme, il carico di lavoro, la scheda di una procedura, il registro degli interventi e l'elenco di persone e gruppi.",
        "Il fascicolo può unire in un solo PDF i dati, le immagini, lo storico, il disegno con il punto raggiunto, i documenti creati e gli allegati in PDF. Si apre anche dalla pagina della richiesta, con «Stampa il fascicolo».",
        "In «Tabelle» c'è «Esporta in PDF», con i campi, i filtri e l'ordine scelti nella pagina.",
    ]),
    ("1.19.0", "30 dicembre 2026", [
        "Un'attività si può assegnare anche a un altro gruppo o a un utente preciso, al posto del ruolo della corsia. Si sceglie in Progettazione, «Moduli», nella sezione «Chi la svolge», fra tutti i gruppi e tutti gli utenti attivi.",
        "Nel disegno, sotto ogni attività che non va al ruolo della corsia, si legge a chi va: sia in Progettazione sia nelle richieste.",
        "Se l'utente scelto non è più attivo, o se nel gruppo non c'è nessuna persona attiva, l'attività compare agli amministratori fra quelle da assegnare. Vale anche per i ruoli delle corsie rimasti senza persone.",
        "Gruppi e utenti si possono rinominare senza cambiare il processo. Quelli a cui un processo pubblicato assegna un'attività non si possono eliminare.",
        "Importando un processo, gruppi e utenti si cercano per nome. Quelli che mancano vengono segnalati e vanno scelti prima di pubblicare.",
    ]),
    ("1.18.1", "30 dicembre 2026", [
        "I campi aggiunti o cambiati in un modulo si vedono anche nelle richieste già avviate, in tutti i passaggi non ancora completati. Vale subito dopo la pubblicazione, anche per le attività già aperte.",
        "I passaggi completati restano com'erano, con i loro dati. Se la richiesta viene riportata indietro, il passaggio da rifare usa il modulo nuovo; nello storico quello di prima si legge ancora com'era.",
        "Un campo tolto resta nelle richieste in corso solo se serve ancora: a un bivio, a una formula o a un'email di quella richiesta, oppure se contiene già un dato.",
        "Se il modulo cambia mentre qualcuno lo sta compilando, al momento dell'invio un avviso lo dice e quello che ha scritto resta nella pagina.",
    ]),
    ("1.18.0", "30 dicembre 2026", [
        "Nei moduli c'è il campo «Immagine»: chi compila carica la propria immagine, per esempio un documento di identità, e la vede subito, ridotta per stare nel modulo. Con un clic si apre a dimensione reale.",
        "L'immagine appartiene alla richiesta: si vede nella sua pagina, nello storico e nei passaggi successivi. La apre solo chi può già leggere quella richiesta.",
        "Il campo si aggiunge in Progettazione, «Moduli». Come gli altri campi, compare nelle richieste avviate dopo la pubblicazione.",
        "Tra gli allegati si possono caricare anche file GIF e WebP.",
    ]),
    ("1.17.1", "30 dicembre 2026", [
        "Le variabili e «Chi la svolge» valgono anche per le richieste già avviate, dalla prossima attività che si apre dopo la pubblicazione. Prima una richiesta in corso continuava ad assegnare le attività come quando era partita.",
        "Se il passaggio che imposta una variabile era già stato completato, il valore si ricava da ciò che la richiesta ha registrato, per esempio chi l'ha compilato.",
        "Le attività già aperte restano a chi le ha. Per cambiarle si usa «Riassegna», oppure si riporta la richiesta al passaggio precedente.",
    ]),
    ("1.17.0", "30 dicembre 2026", [
        "Ogni modulo può memorizzare delle variabili, che prendono il valore da sole quando viene inviato: un valore fisso, un campo già compilato, la persona che ha compilato con id, nome, cognome ed email, la data e l'ora. Si definiscono in Progettazione, «Moduli», nelle impostazioni dell'attività.",
        "Un'attività si può assegnare alla persona memorizzata in una variabile, per esempio per ridarla a chi ha svolto un passaggio precedente. La persona si riconosce dal suo id: se cambia nome non succede niente.",
        "Se la variabile è vuota o l'utente non è più attivo, l'attività va all'amministratore: la trova nella Dashboard, sotto «Da assegnare», con il motivo.",
        "Le variabili si usano nei bivi, nei documenti, nelle email, nei campi calcolati e nelle Tabelle. Valgono per le richieste avviate dopo la pubblicazione del processo.",
        "Tra le attività «Da assegnare» compaiono anche quelle affidate a una persona che nel frattempo è stata disattivata.",
    ]),
    ("1.16.0", "29 dicembre 2026", [
        "Anche l'ambiente di prova si apre dai PC della rete: segue le stesse scelte dell'ambiente effettivo per chi può entrare, nomi e certificato, anche se lo avvii con prova.bat. I dati restano separati e in alto in ogni pagina c'è scritto «Ambiente di prova».",
        "Attenzione: se il programma è già aperto alla rete, dopo l'aggiornamento lo è anche l'ambiente di prova quando lo avvii. Ci entra chiunque, perché la password è scritta nella pagina di accesso: non metterci dati veri.",
        "Il pannello di controllo prova ad aprire programma e pannello da ogni indirizzo di rete e dice che cosa non risponde.",
        "Corretto: il programma rifiutava un indirizzo del server che non era scritto tra i nomi, per esempio con più schede di rete o dopo un cambio di indirizzo. Adesso accetta tutti quelli del computer; per un nome sconosciuto spiega che cosa fare.",
    ]),
    ("1.15.0", "29 dicembre 2026", [
        "Il programma e il pannello di controllo si usano senza certificato, anche in rete: l'indirizzo inizia con http:// e il browser non mostra avvisi. Password e dati però passano in chiaro nella rete dell'ufficio.",
        "Nel pannello di controllo, in «Cifratura e certificato», si passa al collegamento cifrato e si torna indietro. La prima volta si sceglie dal server, poi anche dal pannello usato da un altro PC.",
        "Chi usava già il collegamento cifrato resta cifrato dopo l'aggiornamento, finché non sceglie diversamente.",
        "Quando si cambia modo, chi apre l'indirizzo di prima viene portato a quello nuovo e può dover accedere di nuovo. La password del pannello non viaggia mai in chiaro, nemmeno senza certificato.",
    ]),
    ("1.14.0", "29 dicembre 2026", [
        "Dal pannello di controllo si decide chi può aprire il programma, solo il server o tutta la rete, senza modificare impostazioni.ini a mano. Il pannello propone il nome e l'indirizzo del server, crea il certificato, riavvia e mostra l'indirizzo da dare ai colleghi.",
        "Se con le scelte nuove il programma non riparte, il pannello rimette quelle di prima e lo riavvia.",
        "Il riquadro «Uso dagli altri computer», che riguarda solo il pannello, adesso si chiama «Usare questo pannello da un altro PC».",
    ]),
    ("1.13.0", "29 dicembre 2026", [
        "«Da fare» adesso si chiama Dashboard ed è più ricca: grafici a torta delle richieste per stato e per procedura, e le richieste avviate negli ultimi 6 mesi. Scegliendo una fetta o una colonna si apre l'elenco corrispondente.",
        "I «Collegamenti rapidi» portano alle azioni più usate, secondo il tuo ruolo. Chi vede tutte le richieste trova anche quelle ferme da oltre 7 giorni.",
        "L'Amministrazione ha lo stesso aspetto e lo stesso menu del resto del programma. Le funzioni non cambiano.",
        "Il tema è sempre chiaro, anche se il computer è impostato su quello scuro.",
    ]),
    ("1.12.1", "29 dicembre 2026", [
        "Corretto: scegliendo l'inglese come lingua predefinita prima del primo avvio, l'ambiente di prova restava senza le richieste di esempio. Se mancano, si aggiungono al prossimo avvio.",
    ]),
    ("1.12.0", "29 dicembre 2026", [
        "Il programma è in italiano e in inglese. Ognuno sceglie la sua lingua dal menu in alto; quella predefinita si imposta dal pannello di controllo, e all'inizio è l'italiano.",
        "I testi scritti da voi non vengono tradotti: nomi di procedure, campi, documenti, email e dati restano come sono.",
        "In Amministrazione, «Lingue», l'amministratore cambia i testi, aggiunge lingue, importa ed esporta i file di lingua.",
        "Date, numeri, valuta e unità di misura seguono la lingua di chi guarda. Cambia solo il modo di scriverli: nessun valore viene convertito.",
        "In Progettazione, ai campi numerici si può dare un'unità di misura, per esempio giorni o km.",
    ]),
    ("1.11.0", "29 dicembre 2026", [
        "Una nuova versione si installa dal pannello di controllo: scegli lo zip, leggi che cosa cambia e confermi. Il pannello ferma il programma, lo aggiorna con gli stessi controlli di aggiorna.bat e riavvia ciò che era avviato.",
        "Dal pannello si torna anche alla versione precedente, con i dati di allora. Prima di confermare vedi che cosa si perde; i dati di adesso restano in una copia.",
        "Da un altro computer della rete, per installare una versione o tornare indietro, serve di nuovo la password del pannello.",
        "aggiorna.bat e aggiorna.sh restano, e servono ancora per passare a questa versione.",
    ]),
    ("1.10.1", "29 dicembre 2026", [
        "Corretto: un documento aggiunto o modificato e poi pubblicato non veniva creato nelle richieste già avviate. Adesso vale anche per loro, dal passaggio successivo.",
        "Se il passaggio era già stato completato, l'amministratore trova il documento in «Documenti che mancano», nella pagina della richiesta, e lo crea con «Crea adesso».",
        "Nell'editor si legge «Bozza salvata, da pubblicare», per ricordare che le modifiche valgono solo dopo «Pubblica».",
    ]),
    ("1.10.0", "29 dicembre 2026", [
        "L'amministratore riassegna un'attività direttamente dalla pagina della richiesta, con il pulsante «Riassegna». Le regole sono le stesse di Amministrazione, «Attività».",
        "Accanto all'attività in corso si legge anche chi l'ha assegnata.",
    ]),
    ("1.9.0", "29 dicembre 2026", [
        "Nella pagina di ogni richiesta c'è il disegno del processo, con i passaggi fatti, la strada percorsa e il punto in cui si trova adesso.",
        "Lo stesso disegno si apre dalla pagina dell'attività che stai svolgendo.",
        "Vale anche per le richieste già in corso o concluse: si vede il disegno con cui sono partite, non quello pubblicato dopo.",
    ]),
    ("1.8.0", "29 dicembre 2026", [
        "Nel pannello di controllo si gestisce il certificato di cifratura: scadenza, certificato nuovo, certificato dell'ente, file per i PC.",
        "Le porte di lavoro si cambiano con porte.bat o porte.sh: quella del programma, del pannello e dell'ambiente di prova.",
        "Attenzione: la porta iniziale del pannello passa da 8001 a 8008. Cambia l'indirizzo salvato sugli altri computer e l'eventuale regola del firewall.",
    ]),
    ("1.7.0", "29 dicembre 2026", [
        "Il pannello di controllo si può usare anche da un altro computer della rete, con una password propria e un collegamento cifrato.",
        "L'uso dalla rete si attiva dal server, nel riquadro «Uso dagli altri computer»: finché non scegli la password resta spento.",
        "Dopo cinque password sbagliate il pannello blocca per un po' quel computer, e annota ogni accesso.",
    ]),
    ("1.6.0", "29 dicembre 2026", [
        "Pannello di controllo separato: si avvia con pannello.bat o pannello.sh e funziona anche se il programma è fermo.",
        "Mostra se librerie, archivio, allegati, certificato e copie sono a posto, per l'ambiente effettivo e per quello di prova.",
        "Avvia, ferma e riavvia ognuno dei due ambienti, fa le copie di sicurezza e le ripristina.",
    ]),
    ("1.5.0", "29 dicembre 2026", [
        "Per ogni modulo si sceglie tra larghezza normale e tutto lo schermo, in Progettazione, «Moduli».",
    ]),
    ("1.4.0", "29 dicembre 2026", [
        "L'amministratore può aggiungere e togliere allegati in ogni passaggio completato, anche dove il modulo non li prevede.",
        "I file tolti non si vedono più, ma l'amministratore può rimetterli.",
    ]),
    ("1.3.0", "29 dicembre 2026", [
        "L'amministratore può riportare una richiesta a un passaggio precedente, anche se è conclusa: il processo riparte da lì.",
        "L'amministratore può correggere in ogni momento i dati inseriti da chiunque nei passaggi completati.",
        "Lo storico riporta chi è intervenuto, quando, il motivo e i valori prima e dopo.",
    ]),
    ("1.2.0", "29 dicembre 2026", [
        "Chi apre un'attività trova in alto tutti i documenti generati nei passaggi precedenti, anche per le richieste già in corso.",
        "«Visualizza» apre il documento sopra la pagina, senza perdere i dati che si stanno inserendo.",
    ]),
    ("1.1.0", "29 dicembre 2026", [
        "I documenti della stampa unione si creano anche in Word: nella richiesta, accanto a «Scarica PDF», c'è «Scarica Word».",
        "Anche dall'anteprima dell'editor si scarica il file Word.",
        "I documenti già creati restano solo in PDF, e le email continuano ad allegare il PDF.",
    ]),
    ("1.0.1", "28 dicembre 2026", [
        "È cambiata la password degli utenti di prova: si legge nella pagina di accesso di prova.bat. Gli utenti veri non cambiano.",
    ]),
    ("1.0.0", "28 dicembre 2026", [
        "Prima versione numerata: il numero si legge in fondo a ogni pagina e nelle copie di sicurezza.",
        "Aiuto in linea, con una guida per ogni pagina e la ricerca.",
        "Aggiornamento guidato con aggiorna.bat. Prima di aggiornare i dati il programma ne fa sempre una copia, e poi controlla che non manchi niente.",
        "Nuovi campi nei moduli: campo calcolato, lista da un elenco e allegati multipli.",
    ]),
]

MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()


def giorno(data):
    """«29 dicembre 2026» come data, per scriverla nella lingua di chi legge."""
    numero, mese, anno = data.split()
    return date(int(anno), MESI.index(mese) + 1, int(numero))
