"""Pannello di controllo: mostra lo stato del programma, lo avvia, lo ferma, lo aggiorna, fa le copie e le ripristina.

È un programma a parte e usa solo la libreria di base di Python, così funziona anche quando il resto è fermo, incompleto
o non parte. Si apre nel browser. Da questo computer entra chi conosce la firma creata a ogni avvio; dagli altri, solo se
qui si è scelta una password, chi la conosce, con un collegamento cifrato.
"""

import ast
import base64
import configparser
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import aggiorna
from processi import impostazioni as scritte
from processi import in_funzione

CARTELLA = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
PYTHON = CARTELLA / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
MIO = CARTELLA / "dati" / "pannello.json"
RETE = CARTELLA / "dati" / "pannello"  # impostazioni, certificato e registro degli accessi dalla rete
RIPRESA = RETE / "ripresa.json"  # quello che il pannello lascia a sé stesso quando si riapre dopo un aggiornamento
PACCHETTO = RETE / "pacchetto.zip"  # l'ultimo scelto
PACCHETTO_MAX = 300 * 1024 ** 2
NOMI = {"effettivo": "ambiente effettivo", "prova": "ambiente di prova"}
BENE, NOTA, ATTENZIONE, ERRORE = "bene", "nota", "attenzione", "errore"
ATTESA_AVVIO, ATTESA_ARRESTO = 90, 40  # secondi
# Eseguito dal Python del venv: dice quali librerie mancano, sono di un'altra versione o non si caricano.
CONTROLLO_LIBRERIE = """
import importlib, importlib.metadata as m, json, re, sys
problemi = []
for riga in open("requirements.txt", encoding="utf-8"):
    if trovata := re.match(r"([\\w.-]+)(?:\\[.*\\])?==(\\S+)", riga):
        nome, attesa = trovata.groups()
        try:
            presente = m.version(nome)
        except m.PackageNotFoundError:
            problemi.append("manca " + nome)
            continue
        if presente != attesa:
            problemi.append(f"{nome} {presente} invece di {attesa}")
if not problemi:
    for modulo in "django cheroot.ssl.builtin SpiffWorkflow.bpmn lxml.etree cryptography.x509 psycopg PIL.Image docx reportlab.pdfgen whitenoise xlsxwriter".split():
        try:
            importlib.import_module(modulo)
        except Exception as errore:
            problemi.append(f"{modulo} non si carica ({errore})")
print(json.dumps({"python": sys.version.split()[0], "problemi": problemi}))
"""


class Errore(Exception):
    pass


class Fallito(Errore):
    """Un comando non è riuscito: il motivo è già tra le righe mostrate."""


# --- ambienti

def cartella(quale):
    return CARTELLA / ("dati-prova" if quale == "prova" else "dati")


def altro(quale):
    return "effettivo" if quale == "prova" else "prova"


def impostazioni():
    try:
        return scritte.leggi(CARTELLA)
    except scritte.ErroreImpostazioni as errore:
        raise Errore(str(errore)) from errore


def impostazioni_o_vuote():
    try:
        return impostazioni()
    except Errore:
        return configparser.ConfigParser()


def porta_di(quale):
    try:
        return scritte.porta(impostazioni(), quale)
    except scritte.ErroreImpostazioni as errore:
        raise Errore(str(errore)) from errore


def porta_o_zero(quale):
    try:
        return porta_di(quale)
    except Errore:
        return 0


def dove(quale):
    """Indirizzo e porta su cui risponderà l'ambiente: gli stessi di config/settings.py."""
    if quale == "prova":
        return "127.0.0.1", porta_di("prova")
    return impostazioni().get("server", "indirizzo", fallback="127.0.0.1"), porta_di("programma")


def con_postgres(quale):
    return quale == "effettivo" and impostazioni().get("database", "tipo", fallback="sqlite").strip().lower() == "postgresql"


def mai_usato(quale):
    return not con_postgres(quale) and not (cartella(quale) / "archivio.sqlite3").exists()


def risponde(quale):
    """Le informazioni sul programma avviato in quell'ambiente, se risponde davvero lui."""
    info = in_funzione.leggi(cartella(quale))
    risposta = in_funzione.interroga(info) if info else None
    return {**info, **risposta} if risposta and risposta.get("prova") == (quale == "prova") else None


def situazione(quale):
    """Avviato, fermo, oppure porta occupata da altro. Veloce: si ripete di continuo."""
    if info := risponde(quale):
        nuova = porta_o_zero("prova" if quale == "prova" else "programma")
        return {"stato": "avviato", "porta": info["porta"], "certificato": info.get("certificato", ""),
                "riavviare": f"La porta scelta adesso è {nuova}: riavvia per usarla." if nuova not in (0, info["porta"]) else "", "apri": info["apri"], "collegamento": info["collegamento"], "avviato": info["avviato"],
                "versione": info["versione"], "problema": "" if info["dati"] else "È avviato, ma non riesce a leggere i dati."}
    try:
        indirizzo, porta = dove(quale)
    except Errore as errore:
        return {"stato": "errore", "problema": str(errore)}
    if not in_funzione.porta_occupata(indirizzo, porta):
        return {"stato": "fermo", "problema": ""}
    vicino = risponde(altro(quale))
    if vicino and vicino["porta"] == porta:
        return {"stato": "fermo", "problema": "", "conflitto": True}
    pid = (in_funzione.leggi(cartella(quale)) or {}).get("pid")
    return {"stato": "occupata", "problema": f"La porta {porta} è occupata, ma chi la usa non risponde al pannello. Se è MyProcessMaker, "
            "chiudi la sua finestra" + (f" o termina il processo {pid}" if pid else "") + ". Altrimenti chiudi l'altro programma o cambia porta con porte.bat o porte.sh."}


# --- comandi

def ambiente_di(quale):
    tolte = ("MPM_COMANDO", "MPM_FILE", "MPM_PROVA")
    return {**{k: v for k, v in os.environ.items() if k not in tolte}, "MPM_PROVA": "1" if quale == "prova" else "0",
            "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}


def staccato():
    """Il comando non dipende dalla finestra del pannello: chiuderla non lo interrompe."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def chiedi_json(argomenti, quale="effettivo", attesa=90, ingresso=None):
    """Esegue un controllo e legge il JSON che scrive nell'ultima riga."""
    try:
        fatto = subprocess.run([PYTHON, *argomenti], cwd=CARTELLA, env=ambiente_di(quale), capture_output=True,
                               **({"stdin": subprocess.DEVNULL} if ingresso is None else {"input": json.dumps(ingresso)}), encoding="utf-8", errors="replace", timeout=attesa, **staccato())
    except subprocess.TimeoutExpired:
        raise Errore(f"Il controllo non ha risposto entro {attesa} secondi.") from None
    except OSError as errore:
        raise Errore(f"Non riesco ad avviare Python. {errore}") from errore
    righe = fatto.stdout.strip().splitlines()
    try:
        if fatto.returncode == 0:
            return json.loads(righe[-1])
    except (ValueError, IndexError):
        pass
    raise Errore((fatto.stderr.strip().splitlines() or righe or ["Nessuna risposta."])[-1].removeprefix("CommandError: "))


class Processo:
    """Un programma avviato, per sapere quando è finito davvero: solo allora i suoi file sono liberi."""

    def __init__(self, pid):
        self.pid, self.maniglia = pid, None
        if WINDOWS:  # la maniglia si apre prima di fermarlo: dopo, lo stesso numero può passare a un altro programma
            import ctypes
            from ctypes import wintypes
            self.sistema = ctypes.WinDLL("kernel32", use_last_error=True)
            self.sistema.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            self.sistema.OpenProcess.restype = wintypes.HANDLE
            self.sistema.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            self.sistema.WaitForSingleObject.restype = wintypes.DWORD
            self.sistema.CloseHandle.argtypes = [wintypes.HANDLE]
            self.maniglia = self.sistema.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE: permette solo di aspettarlo

    def finito(self):
        if WINDOWS:
            return not self.maniglia or self.sistema.WaitForSingleObject(self.maniglia, 0) == 0
        try:
            os.kill(self.pid, 0)  # non lo ferma: chiede solo se esiste
            # Su Linux un processo finito resta in elenco, con stato Z, finché chi l'ha avviato non se ne accorge.
            return Path(f"/proc/{self.pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z"
        except ProcessLookupError:
            return True
        except (OSError, IndexError):
            return False

    def chiudi(self):
        if self.maniglia:
            self.sistema.CloseHandle(self.maniglia)


class Lavori:
    """Un lavoro alla volta: copie, ripristini, avvii e controlli non si sovrappongono mai."""

    def __init__(self):
        self.occupato = threading.Lock()
        self.ultimo = None  # quello in corso o l'ultimo finito
        self.numero = 0
        self.controlli = None
        self.da_riprendere = None  # quello che servirà al pannello nuovo
        self.ripresa = None  # lo stesso, a lavoro finito: da qui in poi il pannello si può riaprire

    def avvia(self, titolo, quale, funzione, *argomenti, da="", righe=()):
        if not self.occupato.acquire(blocking=False):
            raise Errore("Sto ancora finendo l'operazione precedente: aspetta che termini.")
        self.numero += 1
        self.ultimo = {"numero": self.numero, "titolo": titolo, "ambiente": quale, "da": da, "righe": list(righe), "esito": None}
        threading.Thread(target=self._esegui, args=[funzione, *argomenti], daemon=True).start()

    def _esegui(self, funzione, *argomenti):
        lavoro = self.ultimo
        try:
            try:
                funzione(*argomenti)
                esito = "riuscito"
            except Errore as errore:
                if not isinstance(errore, Fallito):
                    self.scrivi(str(errore))
                esito = "fallito"
            except Exception as errore:
                self.scrivi(f"Errore imprevisto: {type(errore).__name__}: {errore}")
                esito = "fallito"
            if self.da_riprendere:
                self.ripresa = self.da_riprendere
                return  # finisce il pannello che si riapre: fino ad allora l'operazione è in corso
            if funzione not in (self.controlla, self.inizia):
                try:
                    self.controlla()
                except Exception as errore:
                    self.scrivi(f"Controllo non riuscito: {errore}")
            lavoro["esito"] = esito
        finally:
            if not self.ripresa:
                self.occupato.release()

    def scrivi(self, testo):
        self.ultimo["righe"] += [r for r in testo.splitlines() if r.strip()]

    def esegui(self, argomenti, quale, ingresso=None, programma=None, zitto=False):
        """Esegue un comando e ne riporta l'uscita. Passa da un file: se il pannello si chiude, il comando finisce comunque."""
        cartella(quale).mkdir(exist_ok=True)
        registro = cartella(quale) / "pannello.log"
        with open(registro, "ab") as uscita:
            uscita.write(f"\n--- {datetime.now():%d/%m/%Y %H:%M:%S} {self.ultimo['titolo']}"
                         f"{', da ' + self.ultimo['da'] if self.ultimo['da'] else ''}\n".encode())
            uscita.flush()
            letto = uscita.tell()
            comando = subprocess.Popen([programma or PYTHON, *map(str, argomenti)], cwd=CARTELLA, env=ambiente_di(quale), stdout=uscita,
                                       stderr=subprocess.STDOUT, stdin=subprocess.PIPE if ingresso else subprocess.DEVNULL, **staccato())
        if ingresso:
            try:
                with comando.stdin:
                    comando.stdin.write(ingresso.encode())
            except OSError:
                pass  # si è fermato prima di leggere: lo dice la sua uscita
        righe = []
        with open(registro, "rb") as uscita:
            uscita.seek(letto)
            resto = b""
            while True:
                finito = comando.poll() is not None
                *nuove, resto = (resto + uscita.read() + (b"\n" if finito else b"")).split(b"\n")
                nuove = [r for n in nuove if (r := n.decode("utf-8", "replace").rstrip().removeprefix("CommandError: "))]
                righe += nuove
                if not zitto:
                    self.ultimo["righe"] += nuove
                if finito:
                    break
                time.sleep(0.2)
        if comando.returncode:
            if zitto:
                self.ultimo["righe"] += righe
            if not righe:
                raise Errore(f"Il comando si è interrotto con il codice {comando.returncode}.")
            raise Fallito(righe[-1])

    # --- controlli

    def inizia(self, rete, da_avviare=()):
        """All'apertura del pannello: se era raggiungibile dalla rete, torna a esserlo. Dopo un aggiornamento riavvia ciò che era avviato."""
        rete.cifra()
        try:
            for quale in da_avviare:
                self.parti(quale)
        finally:
            self.controlla()

    def controlla(self):
        generali, librerie = self._programma()
        self.controlli = {"ora": time.time(), "librerie": librerie, "programma": generali, "certificato": self._certificato(librerie),
                          **(ambienti := {quale: self._ambiente(quale, librerie) for quale in NOMI}), "precedente": precedente(ambienti)}

    def _programma(self):
        voci = []
        try:
            numero = aggiorna.versione((CARTELLA / aggiorna.FILE_VERSIONE).read_text(encoding="utf-8"))
            voci.append(("Versione", BENE, numero) if numero == VERSIONE else
                        ("Versione", ATTENZIONE, f"{numero}. Il programma è stato aggiornato: chiudi e riapri il pannello."))
        except (OSError, aggiorna.Errore) as errore:
            voci.append(("Versione", ERRORE, f"I file del programma sono incompleti. {errore}"))
        try:
            esito = chiedi_json(["-c", CONTROLLO_LIBRERIE])
            librerie = not esito["problemi"]
            voci.append(("Python", BENE, esito["python"]))
            voci.append(("Librerie", BENE, "Tutte presenti, nella versione giusta.") if librerie else
                        ("Librerie", ERRORE, "; ".join(esito["problemi"]) + "."))
        except Errore as errore:
            librerie = False
            voci.append(("Librerie", ERRORE, f"Non utilizzabili. {errore}" if PYTHON.exists() else "Non ancora installate."))
        liberi = shutil.disk_usage(CARTELLA).free / 1024 ** 3
        voci.append(("Spazio su disco", ATTENZIONE if liberi < 1 else BENE, f"{liberi:.1f} GB liberi.".replace(".", ",", 1)))
        return voci, librerie

    def _certificato(self, librerie):
        if not librerie:
            return {"errore": "Prima vanno installate le librerie."}
        nomi = nomi_del_server()
        scelti = [n.strip() for n in impostazioni_o_vuote().get("server", "nomi", fallback="").split(",") if n.strip()]
        try:
            return {**chiedi_json(["manage.py", "certificati"], ingresso={"nomi": [n for n in scelti if n[0] not in "*."] or nomi["nomi"], "azione": "mostra"}),
                    "scelti": scelti or [*nomi["nomi"], *nomi["indirizzi"]]}
        except Errore as errore:
            return {"errore": str(errore), "scelti": scelti}

    def _ambiente(self, quale, librerie):
        voci, amministratore, vuoto, esito = [], None, False, {}
        try:
            vuoto = mai_usato(quale)
            if vuoto:
                amministratore = False
                voci.append(("Dati", NOTA, "Archivio vuoto: si prepara al primo avvio."))
            elif not librerie:
                voci.append(("Dati", ATTENZIONE, "Non controllati: prima vanno installate le librerie."))
            else:
                esito = chiedi_json(["manage.py", "stato"], quale)
                amministratore = esito["amministratore"]
                voci += [(v["nome"], v["esito"], v["testo"]) for v in esito["voci"]]
        except Errore as errore:
            voci.append(("Dati", ERRORE, f"Controllo non riuscito. {errore}"))
        copie, problema = elenco_copie(quale)
        if problema:
            voci.append(("Copie di sicurezza", ERRORE, problema))
        elif copie:
            giorni = (time.time() - datetime.fromisoformat(copie[0]["creata"]).timestamp()) / 86400
            quando = "oggi" if giorni < 1 else "ieri" if giorni < 2 else f"{int(giorni)} giorni fa"
            voci.append(("Copie di sicurezza", ATTENZIONE if giorni > 7 and quale == "effettivo" else BENE, f"L'ultima è di {quando}."
                         if giorni >= 1 else "L'ultima ha meno di un giorno."))
        else:
            voci.append(("Copie di sicurezza", NOTA if vuoto or quale == "prova" else ATTENZIONE, "Ancora nessuna."))
        return {"voci": voci, "manca_amministratore": quale == "effettivo" and amministratore is False, "vuoto": vuoto, "copie": copie,
                "versione": esito.get("versione"), "richieste": esito.get("richieste")}

    # --- operazioni

    def installa(self):
        """Crea il venv se manca o se non funziona più, per esempio perché è cambiato il Python del computer."""
        nuovo = False
        try:
            chiedi_json(["-c", "print(1)"])
        except Errore:
            nuovo = PYTHON.exists()
            self.scrivi("Preparo l'ambiente virtuale di Python...")
            self.esegui(["-m", "venv", ".venv"], "effettivo", programma=sys.executable)
        self.scrivi("Installo le librerie: serve internet e può richiedere qualche minuto...")
        self.esegui(["-m", "pip", "install", "--quiet", "--disable-pip-version-check", *(["--force-reinstall"] if nuovo else []),
                     "-r", "requirements.txt"], "effettivo")
        if problemi := chiedi_json(["-c", CONTROLLO_LIBRERIE])["problemi"]:
            raise Errore("; ".join(problemi))
        self.scrivi("Librerie installate.")

    def _librerie_pronte(self):
        try:
            if not chiedi_json(["-c", CONTROLLO_LIBRERIE])["problemi"]:
                return
        except Errore:
            pass
        self.installa()

    def ferma(self, quale):
        info = risponde(quale)
        if not info:
            if situazione(quale)["stato"] == "occupata":
                raise Errore(situazione(quale)["problema"])
            self.scrivi(f"L'{NOMI[quale]} è già fermo.")
            return
        self.scrivi(f"Fermo l'{NOMI[quale]}...")
        processo = Processo(info["pid"])
        try:
            in_funzione.chiedi_arresto(cartella(quale), info["firma"])
            scadenza = time.time() + ATTESA_ARRESTO
            while time.time() < scadenza:
                if processo.finito() and not in_funzione.porta_occupata(info["indirizzo"], info["porta"], 0.5):
                    self.scrivi("Fermato.")
                    return
                time.sleep(0.3)
        finally:
            processo.chiudi()
        raise Errore(f"Dopo {ATTESA_ARRESTO} secondi non si è ancora fermato. Se resta così, chiudi la sua finestra o termina il "
                     f"processo {info['pid']}.")

    def parti(self, quale, ferma_altro=False):
        if risponde(quale):
            self.scrivi(f"L'{NOMI[quale]} è già avviato.")
            return
        ora = situazione(quale)
        if ora.get("conflitto"):
            if not ferma_altro:
                raise Errore(f"L'{NOMI[altro(quale)]} usa la stessa porta: prima va fermato.")
            self.ferma(altro(quale))
        elif ora["problema"]:
            raise Errore(ora["problema"])
        self._librerie_pronte()
        self.scrivi("Preparo i dati...")
        self.esegui(["manage.py", "prepara", "--senza-amministratore"], quale)
        if quale == "prova":
            self.esegui(["manage.py", "dati_prova"], quale, zitto=True)
        elif chiedi_json(["manage.py", "stato"], quale)["amministratore"] is False:
            raise Errore("Manca l'amministratore: crealo nel riquadro dell'ambiente effettivo, poi avvia.")
        self.scrivi(f"Avvio l'{NOMI[quale]}...")
        registro = cartella(quale) / "avvio.log"
        with open(registro, "ab") as uscita:
            uscita.write(f"\n--- {datetime.now():%d/%m/%Y %H:%M:%S} avviato dal pannello\n".encode())
            uscita.flush()
            inizio = uscita.tell()
            programma = subprocess.Popen([PYTHON, "manage.py", "avvia"], cwd=CARTELLA, env=ambiente_di(quale), stdin=subprocess.DEVNULL,
                                         stdout=uscita, stderr=subprocess.STDOUT, **staccato())
        scadenza = time.time() + ATTESA_AVVIO
        while time.time() < scadenza:
            if risponde(quale):
                threading.Thread(target=programma.wait, daemon=True).start()
                self.scrivi("Avviato: risponde regolarmente.")
                return
            if programma.poll() is not None:
                with open(registro, "rb") as uscita:
                    uscita.seek(inizio)
                    self.scrivi(uscita.read().decode("utf-8", "replace"))
                raise Errore("Il programma si è fermato subito dopo l'avvio: il motivo è scritto qui sopra.")
            time.sleep(0.4)
        raise Errore(f"Dopo {ATTESA_AVVIO} secondi non risponde ancora. Guarda il registro {registro}.")

    def riavvia(self, quale):
        self.ferma(quale)
        self.parti(quale)

    def copia(self, quale):
        self.esegui(["manage.py", "backup"], quale)

    def ripristina(self, quale, file):
        """Ferma il programma, ripristina e lo riavvia se era avviato, anche quando il ripristino non riesce."""
        self._librerie_pronte()
        era_avviato = bool(risponde(quale))
        if era_avviato:
            self.ferma(quale)
        try:
            self.esegui(["manage.py", "ripristina", "--si", file], quale)
        except Errore as errore:
            if era_avviato:
                self.scrivi("Riavvio il programma com'era...")
                self.parti(quale)
                raise Errore(str(errore)) from errore  # ripetuto alla fine, dopo i messaggi dell'avvio
            raise
        if era_avviato:
            self.parti(quale)

    def aggiorna(self, sigla):
        if impronta_del_file(PACCHETTO) != sigla:
            raise Errore("Lo zip è cambiato: sceglilo di nuovo.")
        self._cambia_versione([PACCHETTO])

    def torna_indietro(self, copie):
        self._cambia_versione(["indietro", "--copie", *(f"{'1' if quale == 'prova' else '0'}={file}" for quale, file in copie.items())])

    def _cambia_versione(self, argomenti):
        """Fa lavorare aggiorna.py a programma fermo. Poi si riapre anche il pannello, che riavvia ciò che era avviato."""
        self.ultimo["riapre"] = True
        avviati, problema = [], None
        try:
            for quale in [q for q in NOMI if risponde(q)]:
                self.ferma(quale)
                avviati.append(quale)
            self.esegui(["aggiorna.py", *argomenti], "effettivo")
            self._prepara_ripresa(avviati)
        except Errore as errore:
            problema = errore
        if self.da_riprendere and self.da_riprendere["riprende"]:
            return
        for quale in avviati:
            try:
                self.parti(quale)
            except Errore as errore:
                if problema:
                    self.scrivi(f"Non riesco a riavviare l'{NOMI[quale]}. {errore}")
                problema = problema or errore
        if problema:
            raise Errore(str(problema)) from problema  # ripetuto alla fine, dopo i messaggi dell'avvio

    def _prepara_ripresa(self, avviati):
        if aggiorna.versione((CARTELLA / aggiorna.FILE_VERSIONE).read_text(encoding="utf-8")) == VERSIONE:
            return
        try:
            chiedi_json(["-c", "import pannello; print(1)"])
        except Errore as errore:
            self.scrivi(f"Il pannello non si riapre da solo: chiudilo e riaprilo. {errore}")
            return
        self.scrivi("Riapro il pannello...")
        # Le versioni fino alla 1.10.1 non sanno riprendere: si aprono da capo, in una scheda nuova.
        self.da_riprendere = {"riprende": '"--riaperto"' in (CARTELLA / "pannello.py").read_text(encoding="utf-8"), "avvia": avviati}

    def amministratore(self, dati):
        self._librerie_pronte()
        self.scrivi("Preparo i dati...")
        self.esegui(["manage.py", "prepara", "--senza-amministratore"], "effettivo")
        self.esegui(["manage.py", "crea_amministratore"], "effettivo", ingresso=json.dumps(dati))


# --- copie

def elenco_copie(quale):
    """Le copie dell'ambiente, dalla più recente, e l'eventuale problema della cartella."""
    try:
        scelta = "" if quale == "prova" else impostazioni().get("backup", "cartella", fallback="").strip()
        qui = CARTELLA / (scelta or "backup")
        forma = re.compile(("myprocessmaker-prova-" if quale == "prova" else "myprocessmaker-") + r"\d{4}-\d\d-\d\d-\d{6}\.zip")
        file = sorted((f for f in qui.iterdir() if forma.fullmatch(f.name)), reverse=True) if qui.is_dir() else []
    except (Errore, OSError) as errore:
        return [], f"Non riesco a leggere la cartella delle copie. {errore}"
    copie = []
    for f in file:
        copia = {"nome": f.name, "file": str(f), "creata": datetime.strptime(f.stem[-17:], "%Y-%m-%d-%H%M%S").isoformat()}
        try:
            copia["mb"] = round(f.stat().st_size / 1024 ** 2, 1)
            with zipfile.ZipFile(f) as z:
                info = json.loads(z.read("info.json"))
            copia.update(versione=info.get("versione"), richieste=info["righe"].get("processi.Richiesta", 0),
                         utenti=info["righe"].get("auth.User", 0))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            copia["rovinata"] = True
        copie.append(copia)
    return copie, ""


# --- versioni

def impronta_del_file(file):
    try:
        with open(file, "rb") as f:
            calcolo = hashlib.sha256()
            while pezzo := f.read(1 << 20):
                calcolo.update(pezzo)
            return calcolo.hexdigest()
    except OSError:
        return ""


def esamina(file):
    """Che versione c'è nello zip e che cosa cambia. Il pacchetto si legge soltanto: niente di quello che contiene viene eseguito."""
    try:
        nuova, _ = aggiorna.leggi(file)
    except aggiorna.Errore as errore:
        raise Errore(str(errore)) from errore
    confronto = (aggiorna.numeri(nuova) > aggiorna.numeri(VERSIONE)) - (aggiorna.numeri(nuova) < aggiorna.numeri(VERSIONE))
    novita = []
    try:
        with zipfile.ZipFile(file) as z:
            albero = ast.parse(z.read(f"{aggiorna.RADICE}/processi/novita.py"))
        elenco = next(ast.literal_eval(n.value) for n in albero.body if isinstance(n, ast.Assign) and n.targets[0].id == "NOVITA")
        novita = [{"versione": str(v), "data": str(d), "voci": [str(x) for x in voci]} for v, d, voci in elenco
                  if aggiorna.numeri(VERSIONE) < aggiorna.numeri(v) <= aggiorna.numeri(nuova)]
    except (KeyError, ValueError, TypeError, SyntaxError, AttributeError, StopIteration):
        pass  # si installa comunque: manca solo l'elenco
    return {"versione": nuova, "attuale": VERSIONE, "confronto": confronto, "novita": novita, "impronta": impronta_del_file(file)}


def precedente(ambienti):
    """La versione a cui si può tornare, con le copie da ripristinare. Senza `file` i dati di quell'ambiente vanno già bene."""
    try:
        _, vecchia, cartella_vecchia = aggiorna.precedente()
    except (aggiorna.Errore, OSError):
        return None
    esito = {"versione": vecchia, "problema": "", "copie": {}}
    if not (cartella_vecchia / "pannello.py").is_file():
        esito["problema"] = f"La versione {vecchia} non ha il pannello: per tornarci chiudi il pannello e usa «aggiorna.bat indietro»."
    for quale, ambiente in ambienti.items():
        dati = ambiente["versione"]
        if ambiente["vuoto"] or (dati and aggiorna.numeri(dati) <= aggiorna.numeri(vecchia)):
            continue
        copia = next((c for c in ambiente["copie"] if c.get("versione") == vecchia), None)
        if copia:
            esito["copie"][quale] = {**copia, "adesso": ambiente["richieste"]}
        elif not esito["problema"]:
            esito["problema"] = (f"Per tornare alla versione {vecchia} serve una copia dei dati fatta con quella versione, ma per l'{NOMI[quale]} "
                                 "non c'è nella cartella delle copie.")
    return esito


# --- uso dalla rete

class Guardia:
    """Riconosce chi entra dalla rete e rallenta chi prova a indovinare la password."""

    TENTATIVI, TENTATIVI_DI_TUTTI = 5, 50
    DURATA = 2 * 3600  # secondi dall'ultimo comando

    def __init__(self):
        self.blocco = threading.Lock()  # un tentativo alla volta: provarne tanti insieme non aiuta
        self.falliti, self.recenti, self.entrati = {}, [], {}

    def verifica(self, chi, password, scelte):
        with self.blocco:
            adesso = time.time()
            self.recenti = [q for q in self.recenti if q > adesso - 3600]
            quanti, fino = self.falliti.get(chi, (0, 0))
            if fino > adesso:
                raise Errore(f"Troppi tentativi. Riprova tra {int((fino - adesso) / 60) + 1} minuti.")
            if len(self.recenti) >= self.TENTATIVI_DI_TUTTI:
                raise Errore("Troppi tentativi sbagliati nell'ultima ora: per ora si entra solo dal server.")
            if not secrets.compare_digest(impronta(password, scelte["sale"]), scelte["impronta"]):
                quanti += 1
                self.recenti.append(adesso)
                self.falliti[chi] = quanti, adesso + min(60 * 2 ** (quanti - self.TENTATIVI), 3600) if quanti >= self.TENTATIVI else 0
                annota(chi, "password sbagliata")
                raise Errore("Password sbagliata.")
            self.falliti.pop(chi, None)

    def accesso(self, chi, password, scelte):
        self.verifica(chi, password, scelte)
        with self.blocco:
            adesso = time.time()
            self.entrati = {f: q for f, q in self.entrati.items() if q > adesso}
            firma = secrets.token_urlsafe(24)
            self.entrati[firma] = adesso + self.DURATA
            annota(chi, "entrato")
            return firma

    def ammette(self, firma, comando):
        scade = self.entrati.get(firma, 0)
        if scade < time.time():
            return False
        if comando:
            self.entrati[firma] = time.time() + self.DURATA
        return True


def impronta(password, sale):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(sale), n=2 ** 15, r=8, p=1, maxmem=2 ** 26).hex()


def annota(chi, che_cosa):
    RETE.mkdir(parents=True, exist_ok=True)
    with open(RETE / "accessi.log", "a", encoding="utf-8") as registro:
        registro.write(f"{datetime.now():%d/%m/%Y %H:%M:%S} {chi} {che_cosa}\n")


def nomi_del_server():
    """I nomi scritti in impostazioni.ini, oppure quello del computer, e l'indirizzo nella rete."""
    try:
        nomi = [n.strip() for n in impostazioni().get("server", "nomi", fallback="").split(",") if n.strip()]
    except Errore:
        nomi = []
    indirizzi = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as presa:
        try:
            presa.connect(("192.0.2.1", 9))  # non manda niente: serve solo a sapere quale indirizzo si userebbe
            indirizzi = [i for i in [presa.getsockname()[0]] if not i.startswith("127.")]
        except OSError:
            pass
    nomi = [n for n in nomi if n not in indirizzi and n[0] not in "*."] or [socket.gethostname().lower()]
    return {"nomi": nomi, "indirizzi": indirizzi}


class Rete:
    """La porta del pannello. Da questo computer si entra con la firma; dagli altri, se qui si è scelta una password, con quella."""

    def __init__(self, lavori, ripresa=None):
        # Dopo un aggiornamento restano validi la firma, la porta e chi era entrato: le pagine aperte si ricollegano da sole.
        ripresa = ripresa or {"firma": secrets.token_urlsafe(24), "porta": 0, "entrati": {}}
        self.lavori, self.firma, self.riserva = lavori, ripresa["firma"], ripresa["porta"]
        self.server, self.problema, self.guardia = None, "", Guardia()
        self.guardia.entrati = ripresa["entrati"]
        try:
            self.scelte = json.loads((RETE / "rete.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.scelte = {}
        self.nota = ""
        vecchia = self.scelte.get("porta")  # fino alla 1.7.0 stava qui, e quella iniziale era 8001
        if vecchia and vecchia != 8001 and not impostazioni_o_vuote().has_option("pannello", "porta"):
            scritte.cambia(CARTELLA, {("pannello", "porta"): vecchia})
        elif vecchia and self.scelte.get("attiva"):
            self.nota = ("La porta del pannello era 8001, adesso è {porta}: cambia l'indirizzo salvato sugli altri computer e l'eventuale regola "
                         "del firewall.")

    # --- ascolto

    def apri(self, tentativi=2):
        """Apre la porta. Se non si può, il pannello funziona comunque da questo computer, su un'altra."""
        self.problema, numero = "", 0
        try:
            numero = porta_di("pannello")
            if numero in (porta_di("programma"), porta_di("prova")):
                self.problema, numero = f"La porta {numero} serve al programma: scegline un'altra con porte.bat o porte.sh.", 0
        except Errore as errore:
            self.problema = str(errore)
        indirizzo = "0.0.0.0" if self.scelte.get("attiva") else "127.0.0.1"
        while numero and not self.server:
            tentativi -= 1
            try:
                if in_funzione.porta_occupata("127.0.0.1", numero, 0.5):
                    raise OSError("in uso")
                self.server = Server(indirizzo, numero, self)
            except OSError as errore:
                if not tentativi:
                    self.problema = f"Non riesco a usare la porta {numero}, forse la usa un altro programma: scegline un'altra con porte.bat o porte.sh. ({errore})"
                    break
                time.sleep(0.5)
        if not self.server:
            try:
                self.server = Server("127.0.0.1", self.riserva, self)
            except OSError:
                self.server = Server("127.0.0.1", 0, self)
        MIO.parent.mkdir(exist_ok=True)
        in_funzione.scrivi(MIO, json.dumps({"porta": self.server.server_address[1], "firma": self.firma}))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def chiudi(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def riapri(self):
        self.chiudi()
        self.apri(tentativi=10)
        self.cifra()

    def cifra(self):
        """Da qui in poi risponde anche alla rete, se l'accesso è attivo e la porta è quella giusta."""
        if self.scelte.get("attiva") and not self.problema:
            try:
                self.server.tls = self._cifratura()
            except Errore as errore:
                self.problema = str(errore)

    def _cifratura(self, ripiego=True):
        """Il certificato della suite, o quello del pannello se la suite non è cifrata o non funziona."""
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            pem = chiedi_json(["manage.py", "certificato_pannello"], ingresso=nomi_del_server())["pem"]
            descrittore, provvisorio = tempfile.mkstemp(suffix=".pem")  # ssl legge solo da file; questo lo apre solo l'utente attuale
            try:
                with os.fdopen(descrittore, "w", encoding="ascii") as f:
                    f.write(pem)
                tls.load_cert_chain(provvisorio)
            finally:
                os.unlink(provvisorio)
        except (Errore, ssl.SSLError) as motivo:
            if not ripiego:
                raise Errore(f"Non riesco a usare il certificato. {motivo}") from motivo
            try:
                tls.load_cert_chain(RETE / "certificato.crt", RETE / "chiave.pem")
            except OSError:
                raise Errore(f"Non riesco a preparare il certificato. {motivo}") from motivo
        return tls

    # --- accesso dagli altri computer

    @property
    def indirizzo(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/#{self.firma}"

    def stato(self):
        server = self.server
        attiva, porta, nota = bool(server and server.tls), server.server_address[1] if server else 0, self.nota.format(porta=porta_o_zero("pannello"))
        if porta_o_zero("pannello") not in (0, porta) and not self.problema:
            nota = f"La porta scelta adesso è {porta_o_zero('pannello')}: chiudi e riapri il pannello per usarla."
        nomi = nomi_del_server()
        return {"attiva": attiva, "porta": porta, "problema": self.problema, "nota": nota, "sbagliati": len(self.guardia.recenti),
                "scelta": bool(self.scelte.get("impronta")),
                "indirizzi": [f"https://{n}:{porta}/" for n in [*nomi["nomi"], *nomi["indirizzi"]]] if attiva else []}

    def attiva(self, password):
        self.lavori._librerie_pronte()
        scelte = {**self.scelte, "attiva": True}
        if password:
            sale = secrets.token_hex(16)
            scelte.update(sale=sale, impronta=impronta(password, sale))
            self.guardia = Guardia()  # chi era entrato con la password di prima deve rientrare
        self._salva(scelte)
        if not self.server.tls:
            self.riapri()
        if self.problema:
            raise Errore(self.problema)
        self.lavori.scrivi("Il pannello adesso si apre anche dagli altri computer, con la password scelta.")

    def disattiva(self):
        self.guardia = Guardia()
        self._salva({**self.scelte, "attiva": False})
        self.riapri()
        self.lavori.scrivi("Il pannello adesso si apre solo da questo computer.")

    def _salva(self, scelte):
        scelte.pop("porta", None)
        self.nota = ""
        RETE.mkdir(parents=True, exist_ok=True)
        in_funzione.scrivi(RETE / "rete.json", json.dumps(scelte))
        self.scelte = scelte

    # --- certificati

    def certificato(self, azione, dati):
        """Carica quello dell'ente, torna a quello del programma o ne crea uno nuovo. Se qualcosa non riesce, resta quello di prima."""
        self.lavori._librerie_pronte()
        ini, valori = impostazioni(), {}
        if azione == "carica":
            self.lavori.scrivi("Controllo il certificato...")
            percorsi = chiedi_json(["manage.py", "certificati"], ingresso={**dati, "azione": "carica"})
            valori = {("server", "certificato"): percorsi["certificato"], ("server", "chiave"): percorsi["chiave"]}
            tolti = ["password_certificato"]
        else:
            tolti = ["certificato", "chiave", "password_certificato"]
        valori.update({("server", n): "" for n in tolti if ini.get("server", n, fallback="").strip()})
        if azione == "crea":
            valori["server", "nomi"] = ", ".join(dati["nomi"])
        prima, cambiate = scritte.cambia(CARTELLA, valori) if valori else None, bool(valori)
        try:
            if azione == "crea":
                self.lavori.scrivi("Creo il certificato...")
                chiedi_json(["manage.py", "certificati"], ingresso={**nomi_del_server(), "azione": "crea"})
            tls = self._cifratura(ripiego=False)
        except Errore:
            if cambiate:
                scritte.rimetti(CARTELLA, prima)
            raise
        if self.server.tls:
            self.server.tls = tls
            self.lavori.scrivi("Il pannello usa già il certificato nuovo: sugli altri computer ricarica la pagina.")
        else:
            self.lavori.scrivi("Certificato pronto.")
        if (info := risponde("effettivo")) and info["https"]:
            self.lavori.scrivi("Il programma userà quello nuovo dopo un riavvio dell'ambiente effettivo.")


# --- pagina

class Risposte(BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "Pannello", "", 30

    def log_message(self, *argomenti):
        pass

    @property
    def remoto(self):
        return isinstance(self.connection, ssl.SSLSocket)

    def rispondi(self, stato, corpo, tipo="application/json", **altre):
        dati = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
        self.send_response(stato)
        for nome, valore in {"Content-Type": f"{tipo}; charset=utf-8", "Content-Length": len(dati), "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", **altre}.items():
            self.send_header(nome, str(valore))
        self.end_headers()
        self.wfile.write(dati)

    def ammesso(self):
        """Il nome chiesto protegge dai siti che si fingono questo computer, la firma dagli altri utenti e programmi."""
        porta, data = self.server.server_address[1], self.headers.get(in_funzione.INTESTAZIONE, "")
        if self.remoto:
            if self.path in ("/", "/accedi") or self.server.rete.guardia.ammette(data, self.command == "POST"):
                return True
            return self.rispondi(401, {"errore": "Scrivi la password del pannello."})
        if self.headers.get("Host") not in (f"127.0.0.1:{porta}", f"localhost:{porta}"):
            self.rispondi(403, {"errore": "Il pannello risponde solo da questo computer."})
        elif self.path != "/" and not secrets.compare_digest(data.encode(), self.server.rete.firma.encode()):
            self.rispondi(403, {"errore": "Questa pagina non è più valida: riapri il pannello con pannello.bat o pannello.sh."})
        else:
            return True

    def do_GET(self):
        if not self.ammesso():
            return
        lavori = self.server.lavori
        if self.path == "/":
            sigla = secrets.token_urlsafe(12)
            pagina = (CARTELLA / "pannello.html").read_text(encoding="utf-8").replace("%SIGLA%", sigla).replace(
                "%DOVE%", "rete" if self.remoto else "server").replace("%VERSIONE%", VERSIONE)
            self.rispondi(200, pagina.encode(), "text/html", **{"Content-Security-Policy": f"default-src 'none'; img-src data:; connect-src 'self'; "
                          f"script-src 'nonce-{sigla}'; style-src 'nonce-{sigla}'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})
        elif self.path == "/stato":
            ambienti = {quale: situazione(quale) for quale in NOMI}
            lavoro = lavori.ultimo and dict(lavori.ultimo)  # copiato prima dei controlli: se risulta finito, quelli sono già nuovi
            controlli = lavori.controlli
            usato, scelto = ambienti["effettivo"].get("certificato"), ((controlli or {}).get("certificato") or {}).get("impronta")
            if usato and scelto and usato != scelto:
                ambienti["effettivo"]["riavviare"] += " Il certificato è cambiato: riavvia per usare quello nuovo."
            self.rispondi(200, {"programma": "pannello", "versione": VERSIONE, "lavoro": lavoro, "controlli": controlli, "cartella": str(CARTELLA),
                                "rete": None if self.remoto else self.server.rete.stato(), "ambienti": ambienti})
        else:
            self.rispondi(404, {"errore": "Pagina inesistente."})

    def do_POST(self):
        if self.path == "/pacchetto":
            return self.ricevi_pacchetto()
        # Si legge sempre tutto prima di rispondere: altrimenti chi viene rifiutato vede solo un collegamento interrotto.
        lunghezza = self.headers.get("Content-Length") or "0"
        corpo = self.rfile.read(min(int(lunghezza), 1_000_000)) if lunghezza.isdecimal() else b""
        if not self.ammesso():
            return
        try:
            dati = json.loads(corpo or b"{}")
            self.rispondi(200, self.comanda(self.path.strip("/"), dati) or {})
        except Errore as errore:
            self.rispondi(409, {"errore": str(errore)})
        except (ValueError, KeyError, TypeError, AttributeError):
            self.rispondi(400, {"errore": "Richiesta non valida."})

    def ricevi_pacchetto(self):
        """Lo zip arriva così com'è, e va su disco a pezzi. Qui viene solo esaminato: per installarlo serve un altro comando."""
        lunghezza = self.headers.get("Content-Length") or ""
        manca = int(lunghezza) if lunghezza.isdecimal() else 0
        self.close_connection = True
        if not self.ammesso():
            for _ in range(20):  # chi viene rifiutato legge il motivo solo se prima si riceve quello che sta mandando
                if manca <= 0 or not (pezzo := self.rfile.read(min(manca, 1 << 20))):
                    break
                manca -= len(pezzo)
            return
        try:
            if not 0 < manca <= PACCHETTO_MAX:
                raise Errore("Il file è vuoto o troppo grande per essere una versione del programma.")
            if self.server.lavori.occupato.locked():
                raise Errore("Sto ancora finendo l'operazione precedente: aspetta che termini.")
            RETE.mkdir(parents=True, exist_ok=True)
            descrittore, provvisorio = tempfile.mkstemp(dir=RETE, suffix=".in-arrivo")
            try:
                with os.fdopen(descrittore, "wb") as f:
                    while manca and (pezzo := self.rfile.read(min(manca, 1 << 20))):
                        manca -= len(pezzo)
                        f.write(pezzo)
                if manca:
                    raise Errore("Il file non è arrivato per intero: riprova.")
                esito = esamina(provvisorio)
                if self.server.lavori.occupato.locked():
                    raise Errore("Nel frattempo è iniziata un'altra operazione: aspetta che termini e riprova.")
                os.replace(provvisorio, PACCHETTO)
            finally:
                Path(provvisorio).unlink(missing_ok=True)
            self.rispondi(200, esito)
        except Errore as errore:
            self.rispondi(409, {"errore": str(errore)})
        except OSError as errore:
            self.rispondi(409, {"errore": f"Non riesco a salvare il file. {errore}"})

    def comanda(self, azione, dati):
        lavori, rete = self.server.lavori, self.server.rete
        chi = self.client_address[0] if self.remoto else ""
        if self.remoto:
            if azione == "accedi":
                return {"firma": rete.guardia.accesso(chi, str(dati["password"]), rete.scelte)}
            if azione == "esci":
                rete.guardia.entrati.pop(self.headers[in_funzione.INTESTAZIONE], None)
                return None
            if azione in ("rete", "disattiva"):
                raise Errore("L'accesso dalla rete si cambia solo dal server.")
        elif azione == "disattiva":
            return lavori.avvia("Accesso dagli altri computer", "", rete.disattiva)
        elif azione == "rete":
            return self.attiva_rete(str(dati["password"]))
        if azione == "controlla":
            return lavori.avvia("Controllo", "", lavori.controlla, da=chi)
        if azione == "installa":
            return lavori.avvia("Installazione delle librerie", "", lavori.installa, da=chi)
        if azione == "amministratore":
            campi = {nome: str(dati[nome]) for nome in ("nome", "email", "password")}
            return lavori.avvia("Creazione dell'amministratore", "effettivo", lavori.amministratore, campi, da=chi)
        if azione == "certificato":
            return self.certificato(dati, chi)
        if azione in ("aggiorna", "indietro"):
            return self.cambia_versione(azione, dati, chi)
        quale = dati["ambiente"]
        if quale not in NOMI:
            raise ValueError
        nome = NOMI[quale]
        if azione == "avvia":
            lavori.avvia(f"Avvio: {nome}", quale, lavori.parti, quale, dati.get("ferma_altro") is True, da=chi)
        elif azione == "ferma":
            lavori.avvia(f"Arresto: {nome}", quale, lavori.ferma, quale, da=chi)
        elif azione == "riavvia":
            lavori.avvia(f"Riavvio: {nome}", quale, lavori.riavvia, quale, da=chi)
        elif azione == "copia":
            lavori.avvia(f"Copia di sicurezza: {nome}", quale, lavori.copia, quale, da=chi)
        elif azione == "ripristina":
            file = Path(str(dati["file"]).strip().strip('"'))
            if not file.is_absolute() or not file.is_file():
                raise Errore("Non trovo il file. Scrivi il percorso completo della copia.")
            lavori.avvia(f"Ripristino: {nome}", quale, lavori.ripristina, quale, file, da=chi)
        else:
            raise ValueError

    def cambia_versione(self, azione, dati, chi):
        """Dagli altri computer serve di nuovo la password: installare uno zip vuol dire eseguire sul server quello che contiene."""
        lavori, rete = self.server.lavori, self.server.rete
        if self.remoto:
            rete.guardia.verifica(chi, str(dati["password"]), rete.scelte)
        if not PYTHON.exists():
            raise Errore("Prima installa le librerie.")
        if azione == "aggiorna":
            esito = esamina(PACCHETTO)
            if esito["impronta"] != dati["impronta"]:
                raise Errore("Lo zip è cambiato: sceglilo di nuovo.")
            if esito["confronto"] <= 0:
                raise Errore(f"Lo zip contiene la versione {esito['versione']}, e adesso c'è la {VERSIONE}.")
            if chi:
                annota(chi, f"installa la versione {esito['versione']}, impronta {esito['impronta']}")
            return lavori.avvia(f"Aggiornamento alla versione {esito['versione']}", "", lavori.aggiorna, esito["impronta"], da=chi)
        prima = (lavori.controlli or {}).get("precedente")
        if not prima or prima["versione"] != dati["versione"]:
            raise Errore("Non trovo la versione precedente: premi «Ricontrolla» e riprova.")
        if prima["problema"]:
            raise Errore(prima["problema"])
        copie = {quale: copia["file"] for quale, copia in prima["copie"].items()}
        if copie != dati["copie"]:
            raise Errore("Le copie sono cambiate: ricontrolla che cosa si perde e riprova.")
        if chi:
            annota(chi, f"torna alla versione {prima['versione']}")
        lavori.avvia(f"Ritorno alla versione {prima['versione']}", "", lavori.torna_indietro, copie, da=chi)

    def certificato(self, dati, chi):
        rete, azione = self.server.rete, dati["azione"]
        if azione == "carica":
            campi = {nome: str(dati[nome]) for nome in ("certificato", "chiave", "password")}
            for nome in ("certificato", "chiave"):
                base64.b64decode(campi[nome], validate=True)
            if not campi["certificato"]:
                raise Errore("Scegli il file del certificato.")
            titolo = "Certificato dell'ente"
        elif azione == "crea":
            campi = {"nomi": [n for n in re.split(r"[\s,;]+", str(dati["nomi"])) if n]}
            if not campi["nomi"]:
                raise Errore("Scrivi almeno un nome o un indirizzo del server.")
            for nome in campi["nomi"]:
                if len(nome) > 253 or not re.fullmatch(r"\.?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?", nome):
                    raise Errore(f"«{nome}» non è un nome valido: scrivi solo il nome o l'indirizzo, senza https:// e senza porta.")
            titolo = "Certificato nuovo"
        elif azione == "programma":
            campi, titolo = {}, "Certificato del programma"
        else:
            raise ValueError
        self.server.lavori.avvia(titolo, "", rete.certificato, azione, campi, da=chi)

    def attiva_rete(self, password):
        rete = self.server.rete
        if not password and not rete.scelte.get("impronta"):
            raise Errore("Scegli una password.")
        if password and (len(password) < 10 or len(set(password)) < 5 or password == "Password123!"):
            raise Errore("Scegli una password di almeno 10 caratteri, diversa da quella di prova: chi la conosce può fermare il programma e "
                         "sostituire i dati.")
        self.server.lavori.avvia("Accesso dagli altri computer", "", rete.attiva, password)


class Server(ThreadingHTTPServer):
    """Una porta sola: in chiaro da questo computer, con la firma; cifrata, quando c'è `tls`, dalla rete, con la password."""

    daemon_threads = True
    allow_reuse_address = not WINDOWS

    def __init__(self, indirizzo, porta, rete):
        super().__init__((indirizzo, porta), Risposte)
        self.rete, self.lavori, self.tls = rete, rete.lavori, None
        self.posti = threading.BoundedSemaphore(60)  # chi apre troppi collegamenti non blocca il computer
        scelto = impostazioni_o_vuote().get("server", "indirizzo", fallback="")
        self.solo = scelto if re.fullmatch(r"\d+(\.\d+){3}", scelto) and not scelto.startswith(("127.", "0.")) else ""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)  # senza cercare il nome del computer, che in certe reti è lento
        self.server_name, self.server_port = self.server_address

    def process_request(self, request, client_address):
        if not self.posti.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.posti.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.posti.release()

    def finish_request(self, request, client_address):
        """La cifratura si negozia nel filo di ogni collegamento: uno lento non ferma gli altri."""
        request.settimeout(15)
        primo = request.recv(1, socket.MSG_PEEK)
        if primo and primo != b"\x16" and client_address[0].startswith("127."):
            return super().finish_request(request, client_address)
        if not primo or not self.tls or (self.solo and request.getsockname()[0] not in (self.solo, "127.0.0.1")):
            return
        if primo != b"\x16":  # ha scritto http:// al posto di https://
            nome = re.search(rb"\r\nHost: *([\w.\-:]+)\r\n", request.recv(8192), re.IGNORECASE)
            return request.sendall(b"HTTP/1.1 301 Moved Permanently\r\nLocation: https://" + nome[1] + b"/\r\nContent-Length: 0\r\n"
                                   b"Connection: close\r\n\r\n" if nome else b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
        with self.tls.wrap_socket(request, server_side=True) as cifrata:
            super().finish_request(cifrata, client_address)

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (OSError, ValueError)):  # collegamenti interrotti: capita di continuo
            super().handle_error(request, client_address)


try:
    VERSIONE = aggiorna.versione((CARTELLA / aggiorna.FILE_VERSIONE).read_text(encoding="utf-8"))
except (OSError, aggiorna.Errore):
    VERSIONE = ""


def principale():
    ripresa = leggi_ripresa() if "--riaperto" in sys.argv else None
    apri = "--non-aprire" not in sys.argv and not ripresa
    if not ripresa and (pronto := in_funzione.pannello_aperto(CARTELLA)):
        print("Il pannello è già aperto in un'altra finestra: lo mostro nel browser.")
        if apri:
            webbrowser.open(f"http://127.0.0.1:{pronto['porta']}/#{pronto['firma']}")
        return
    lavori = Lavori()
    rete = Rete(lavori, ripresa)
    rete.apri(tentativi=20 if ripresa else 2)
    if ripresa:
        vecchio = ripresa["lavoro"]
        lavori.numero = vecchio["numero"]
        lavori.avvia(vecchio["titolo"], "", lavori.inizia, rete, ripresa["avvia"], da=vecchio["da"], righe=vecchio["righe"])
    else:
        lavori.avvia("Controllo", "", lavori.inizia, rete)
    print(f"Pannello di controllo di MyProcessMaker {VERSIONE}\n\nSe il browser non si apre, copia questo indirizzo:\n{rete.indirizzo}\n")
    if rete.problema:
        print(f"{rete.problema}\n")
    print("Tieni aperta questa finestra finché usi il pannello. Chiuderla non ferma il programma, ma "
          "chiude il pannello anche per chi lo usa dagli altri computer.", flush=True)
    if apri:
        threading.Timer(0.5, webbrowser.open, [rete.indirizzo]).start()
    try:
        while not lavori.ripresa:
            time.sleep(0.3)
    except KeyboardInterrupt:
        if lavori.occupato.locked():
            print("Finisco l'operazione in corso, poi chiudo...")
        while not lavori.occupato.acquire(timeout=0.3):
            if lavori.ripresa:
                break
        else:
            return
    riparti(lavori, rete)


def leggi_ripresa():
    """Quello che ha lasciato il pannello di prima. Vale una volta sola."""
    try:
        ripresa = json.loads(RIPRESA.read_text(encoding="utf-8"))
        in_funzione.scrivi(RIPRESA, "null")
        return ripresa if ripresa and ripresa["quando"] > time.time() - 300 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def riparti(lavori, rete):
    """Dopo un cambio di versione il pannello si riapre con i file nuovi, nella stessa finestra."""
    comando = [sys.executable, str(CARTELLA / "pannello.py")]
    if lavori.ripresa["riprende"]:
        in_funzione.scrivi(RIPRESA, json.dumps({**lavori.ripresa, "quando": time.time(), "firma": rete.firma, "entrati": rete.guardia.entrati,
                                                "porta": rete.server.server_address[1], "lavoro": lavori.ultimo}))
        comando.append("--riaperto")
    elif "--non-aprire" in sys.argv:
        comando.append("--non-aprire")
    rete.chiudi()
    print("\nRiapro il pannello con la versione installata...\n", flush=True)
    if not WINDOWS:
        os.execv(comando[0], comando)
    # Su Windows un programma non può prendere il posto di un altro: questo resta ad aspettare, così la finestra non si chiude.
    nuovo = subprocess.Popen(comando, cwd=CARTELLA)
    while True:
        try:
            sys.exit(nuovo.wait())
        except KeyboardInterrupt:
            pass  # arriva anche al pannello nuovo, che finisce e si chiude da sé


if __name__ == "__main__":
    principale()
