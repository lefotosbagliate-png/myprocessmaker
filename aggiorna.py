"""Aggiorna il programma da un pacchetto zip: aggiorna.py myprocessmaker-1.1.0.zip

Con «aggiorna.py indietro» rimette i file della versione precedente. Il pannello di controllo indica anche le copie da ripristinare.

Mette da parte i file del programma attuale, copia quelli nuovi, installa le librerie e aggiorna i dati. Se un passaggio
non riesce rimette la versione di prima. Non tocca mai dati, copie e impostazioni.
Usa solo la libreria di base di Python, perché su Windows le librerie in uso non si possono sostituire.
"""

import configparser
import os
import re
import shutil
import socket
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from processi import in_funzione
from processi.lingue import t

CARTELLA = Path(__file__).resolve().parent
RADICE = "myprocessmaker"
MAI_TOCCATI = {"dati", "dati-prova", "backup", "impostazioni.ini", ".venv", "versioni-precedenti"}
FILE_VERSIONE = "processi/versione.py"
CAMBIATI = "file-cambiati.txt"  # tutti i file toccati da un aggiornamento


class Errore(Exception):
    pass


def versione(testo):
    trovata = re.search(r'^VERSIONE = "(\d+(?:\.\d+)*)"', testo, re.MULTILINE)
    if not trovata:
        raise Errore(t("Non trovo il numero di versione."))
    return trovata[1]


def numeri(numero):
    return tuple(int(n) for n in numero.split("."))


def leggi(pacchetto):
    """Controlla il pacchetto e restituisce la sua versione e i file, per percorso."""
    try:
        with zipfile.ZipFile(pacchetto) as z:
            nomi = [v.filename for v in z.infolist() if not v.is_dir()]
            if "info.json" in nomi:
                raise Errore(t("Questo zip è una copia di sicurezza o un processo esportato, non una versione del programma."))
            if f"{RADICE}/{FILE_VERSIONE}" not in nomi or f"{RADICE}/manage.py" not in nomi:
                raise Errore(t("Questo zip non è un pacchetto di MyProcessMaker con numero di versione."))
            if rovinato := z.testzip():
                raise Errore(t("Il pacchetto è rovinato: non riesco a leggere {rovinato}. Scaricalo di nuovo.", rovinato=rovinato))
            nuova = versione(z.read(f"{RADICE}/{FILE_VERSIONE}").decode())
    except (OSError, zipfile.BadZipFile, EOFError) as errore:
        raise Errore(t("Non riesco a leggere il pacchetto: {errore}", errore=errore)) from errore
    file = {}
    for nome in nomi:
        parti = PurePosixPath(nome).parts
        if len(parti) < 2 or parti[0] != RADICE or ".." in parti or "\\" in nome or ":" in nome or parti[1].lower() in MAI_TOCCATI:
            raise Errore(t("Il pacchetto contiene un file che non dovrebbe esserci: {nome}", nome=nome))
        file["/".join(parti[1:])] = nome
    return nuova, file


def impostazioni():
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(CARTELLA / "impostazioni.ini", encoding="utf-8-sig")
    return ini


def in_uso():
    for cartella in ("dati", "dati-prova"):  # anche se dopo l'avvio qualcuno ha cambiato la porta nelle impostazioni
        info = in_funzione.leggi(CARTELLA / cartella)
        if info and in_funzione.interroga(info):
            return True
    ini = impostazioni()
    indirizzo = ini.get("server", "indirizzo", fallback="127.0.0.1")
    porte = {("127.0.0.1" if indirizzo in ("0.0.0.0", "::") else indirizzo, ini.getint("server", "porta", fallback=8000))}
    if (CARTELLA / "dati-prova" / "archivio.sqlite3").exists():
        porte.add(("127.0.0.1", ini.getint("prova", "porta", fallback=8000)))
    for dove in porte:
        try:
            socket.create_connection(dove, 2).close()
            return True
        except OSError:
            pass
    return False


def archivi():
    """Gli ambienti che contengono dati: prima quelli veri, poi quelli di prova."""
    postgres = impostazioni().get("database", "tipo", fallback="sqlite").strip().lower() == "postgresql"
    if postgres or (CARTELLA / "dati" / "archivio.sqlite3").exists():
        yield "dati", "0"
    if (CARTELLA / "dati-prova" / "archivio.sqlite3").exists():
        yield t("dati di prova"), "1"


def esegui(*argomenti, prova="0"):
    ambiente = {**os.environ, "MPM_PROVA": prova, "PYTHONUTF8": "1"}
    ambiente.pop("MPM_COMANDO", None)
    return subprocess.run([sys.executable, *argomenti], cwd=CARTELLA, env=ambiente, stdin=subprocess.DEVNULL).returncode == 0


def librerie():
    return esegui("-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", "requirements.txt")


def metti(pacchetto, file, da_parte):
    """Copia i file nuovi al loro posto. Quelli sostituiti finiscono in `da_parte`."""
    with zipfile.ZipFile(pacchetto) as z:
        for percorso in file:
            attuale = CARTELLA / percorso
            if attuale.exists():
                (da_parte / percorso).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(attuale, da_parte / percorso)
        for percorso, nome in file.items():
            meta = CARTELLA / percorso
            meta.parent.mkdir(parents=True, exist_ok=True)
            provvisorio = meta.with_name(f"{meta.name}.nuovo")
            with z.open(nome) as da, open(provvisorio, "wb") as a:
                shutil.copyfileobj(da, a)
            if modo := z.getinfo(nome).external_attr >> 16 & 0o777:
                provvisorio.chmod(modo)
            os.replace(provvisorio, meta)


def rimetti(da_parte, file):
    """Torna alla versione di prima. I file che prima non c'erano si mettono da parte, non si cancellano."""
    for percorso in file:
        vecchio, attuale = da_parte / percorso, CARTELLA / percorso
        if vecchio.exists():
            provvisorio = attuale.with_name(f"{attuale.name}.nuovo")
            shutil.copy2(vecchio, provvisorio)
            os.replace(provvisorio, attuale)
        elif attuale.exists():
            scartato = da_parte / "non-riuscito" / percorso
            scartato.parent.mkdir(parents=True, exist_ok=True)
            os.replace(attuale, scartato)


def aggiorna(pacchetto):
    nuova, file = leggi(pacchetto)
    attuale = versione((CARTELLA / FILE_VERSIONE).read_text(encoding="utf-8"))
    if numeri(nuova) == numeri(attuale):
        print(t("La versione {attuale} è già installata: non c'è niente da fare.", attuale=attuale))
        return
    if numeri(nuova) < numeri(attuale):
        raise Errore(t("Il pacchetto contiene la versione {nuova}, più vecchia di quella installata, la {attuale}.", nuova=nuova, attuale=attuale))
    if in_uso():
        raise Errore(t("Il programma è avviato: fermalo con Ctrl+C e riprova."))
    da_parte = CARTELLA / "versioni-precedenti" / f"{attuale}-{datetime.now():%Y-%m-%d-%H%M%S}"
    da_parte.mkdir(parents=True)
    (da_parte / CAMBIATI).write_text("\n".join(file), encoding="utf-8")
    print(t("Aggiorno dalla versione {attuale} alla {nuova}.", attuale=attuale, nuova=nuova))
    try:
        metti(pacchetto, file, da_parte)
        print(t("Controllo le librerie..."))
        if not librerie():
            raise Errore(t("Non riesco a installare le librerie: serve internet."))
        for numero, (nome, prova) in enumerate(archivi()):
            print(("\n" + t("Controllo i {nome}...", nome=nome)), flush=True)
            if esegui("manage.py", "prepara", "--senza-amministratore", prova=prova):
                continue
            if numero == 0:  # nessun archivio è ancora passato alla versione nuova: si può tornare indietro
                raise Errore(t("Non riesco ad aggiornare i {nome}.", nome=nome))
            print(t("I dati di prova non si sono aggiornati e sono rimasti com'erano. Quelli veri sono a posto."))
    except BaseException as errore:
        print(("\n" + t("Qualcosa non è riuscito: rimetto la versione di prima...")))
        rimetti(da_parte, file)
        librerie()
        if isinstance(errore, (Errore, OSError, zipfile.BadZipFile)):
            raise Errore(t("Aggiornamento annullato, resta la versione {attuale} con i suoi dati. {errore}", attuale=attuale, errore=errore)) from errore
        raise
    print(("\n" + t("Versione {nuova} installata. I file della {attuale} sono in {da_parte}", nuova=nuova, attuale=attuale, da_parte=da_parte)))
    if sys.stdout.isatty():
        print(t("Ora puoi avviare il programma come sempre."))


def precedente():
    """La versione a cui si può tornare e la cartella con i suoi file."""
    precedenti = CARTELLA / "versioni-precedenti"
    attuale = versione((CARTELLA / FILE_VERSIONE).read_text(encoding="utf-8"))
    possibili = [d for d in precedenti.iterdir() if (d / CAMBIATI).is_file() and (d / FILE_VERSIONE).is_file()] if precedenti.is_dir() else []
    possibili = [(versione((d / FILE_VERSIONE).read_text(encoding="utf-8")), d) for d in possibili]
    possibili = [(numeri(v), d.name, v, d) for v, d in possibili if numeri(v) < numeri(attuale)]
    if not possibili:
        raise Errore(t("Non c'è una versione precedente a cui tornare."))
    _, _, vecchia, da_parte = max(possibili)
    return attuale, vecchia, da_parte


def indietro(copie=None):
    """Rimette il programma com'era prima dell'ultimo aggiornamento.

    `copie` dice quale copia ripristinare per ogni ambiente, «0» quello effettivo e «1» quello di prova. Senza, i dati non
    si toccano e la copia va ripristinata dopo.
    """
    attuale, vecchia, da_parte = precedente()
    if in_uso():
        raise Errore(t("Il programma è avviato: fermalo con Ctrl+C e riprova."))
    file = (da_parte / CAMBIATI).read_text(encoding="utf-8").splitlines()
    tolta = da_parte.parent / f"tolta-{attuale}-{datetime.now():%Y-%m-%d-%H%M%S}"  # senza CAMBIATI: non è una versione a cui tornare
    for percorso in [f for f in file if (CARTELLA / f).exists()]:
        (tolta / percorso).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CARTELLA / percorso, tolta / percorso)
    if copie is not None:
        return _indietro_con_i_dati(attuale, vecchia, da_parte, tolta, file, copie)
    rimetti(da_parte, file)
    if not librerie():
        print(t("Non sono riuscito a controllare le librerie: lo farà il prossimo avvio, serve internet."))
    print(("\n" + t("Ho rimesso la versione {vecchia}. I dati sono ancora quelli usati con la {attuale}, che la {vecchia} non "
            "apre:", vecchia=vecchia, attuale=attuale)))
    print(t("avvia ripristina.bat e scegli la copia fatta prima dell'aggiornamento."))


def _indietro_con_i_dati(attuale, vecchia, da_parte, tolta, file, copie):
    """File e dati tornano insieme, oppure resta tutto com'è."""
    for prova in copie:  # con questa copia si può tornare ai dati di adesso, dopo aver installato di nuovo la versione attuale
        print(t("Copio i dati attuali..."), flush=True)
        if not esegui("manage.py", "backup", prova=prova):
            print(t("Copia non riuscita: i dati attuali restano comunque da parte, nella loro cartella."))
    print(t("Rimetto la versione {vecchia}.", vecchia=vecchia), flush=True)
    try:
        rimetti(da_parte, file)
        if not librerie():
            raise Errore(t("Non riesco a installare le librerie: serve internet."))
        for numero, (prova, copia) in enumerate(sorted(copie.items())):
            if esegui("manage.py", "ripristina", "--si", copia, prova=prova):
                continue
            if numero == 0:
                raise Errore(t("Non riesco a ripristinare la copia."))
            print(t("I dati di prova non si sono ripristinati. Quelli veri sono a posto."))
    except BaseException as errore:
        print(("\n" + t("Qualcosa non è riuscito: rimetto la versione {attuale}...", attuale=attuale)))
        rimetti(tolta, file)
        librerie()
        if isinstance(errore, (Errore, OSError)):
            raise Errore(t("Resta la versione {attuale} con i suoi dati. {errore}", attuale=attuale, errore=errore)) from errore
        raise
    print(("\n" + t("Ho rimesso la versione {vecchia}. I file della {attuale} sono in {tolta}", vecchia=vecchia, attuale=attuale, tolta=tolta)))


if __name__ == "__main__":
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        sys.exit(t("Trascina lo zip della nuova versione sull'icona di aggiorna.bat, oppure scrivi: ./aggiorna.sh pacchetto.zip"))
    try:
        scelto = Path(sys.argv[1]).resolve()
        if scelto.name == "indietro" and not scelto.exists():
            indietro(dict(a.split("=", 1) for a in sys.argv[3:]) if sys.argv[2:3] == ["--copie"] else None)
        else:
            aggiorna(scelto)
    except Errore as errore:
        sys.exit(f"\n{errore}")
