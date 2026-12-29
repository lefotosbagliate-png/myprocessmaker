"""Pannello di controllo: mostra lo stato del programma, lo avvia, lo ferma, lo aggiorna, fa le copie e le ripristina.

È un programma a parte e usa solo la libreria di base di Python, così funziona anche quando il resto è fermo, incompleto
o non parte. Si apre nel browser. Da questo computer entra chi conosce la firma creata a ogni avvio; dagli altri, solo se
qui si è scelta una password, chi la conosce. Con o senza certificato, come il programma: la password non viaggia mai in chiaro.
"""

import ast
import base64
import configparser
import hashlib
import hmac
import http.client
import ipaddress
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
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import aggiorna
from processi import impostazioni as scritte
from processi import in_funzione, lingue
from processi import novita as novita_attuali
from processi.lingue import t

CARTELLA = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
PYTHON = CARTELLA / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
MIO = CARTELLA / "dati" / "pannello.json"
RETE = CARTELLA / "dati" / "pannello"  # impostazioni, certificato e registro degli accessi dalla rete
RIPRESA = RETE / "ripresa.json"  # quello che il pannello lascia a sé stesso quando si riapre dopo un aggiornamento
PACCHETTO = RETE / "pacchetto.zip"  # l'ultimo scelto
PACCHETTO_MAX = 300 * 1024 ** 2
AMBIENTI = ("effettivo", "prova")
BENE, NOTA, ATTENZIONE, ERRORE = "bene", "nota", "attenzione", "errore"
NOME_VALIDO = re.compile(r"\.?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?")
NOMI_DI_ESEMPIO = ["server-ufficio", "192.168.1.10"]  # quelli di impostazioni.esempio.ini: chi ha copiato il file non li ha scelti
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


def nome_di(quale):
    return t("ambiente di prova") if quale == "prova" else t("ambiente effettivo")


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
    return impostazioni().get("server", "indirizzo", fallback="127.0.0.1"), porta_di("prova" if quale == "prova" else "programma")


def certificato_scelto():
    """La scelta vale per il programma e per il pannello."""
    try:
        return scritte.cifratura_scelta(impostazioni_o_vuote(), cartella("effettivo"))
    except scritte.ErroreImpostazioni:
        return False


def solo_locale(indirizzo):
    return indirizzo.strip() in ("127.0.0.1", "localhost", "::1")


def nomi_scritti(ini):
    return [n.strip() for n in ini.get("server", "nomi", fallback="").split(",") if n.strip()]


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
        riavviare = [t("La porta scelta adesso è {nuova}: riavvia per usarla.", nuova=nuova)] if nuova not in (0, info["porta"]) else []
        if rete_cambiata(info):
            riavviare.append(t("Le impostazioni di rete sono cambiate: riavvia perché valgano."))
        return {"stato": "avviato", "porta": info["porta"], "certificato": info.get("certificato", ""),
                "riavviare": " ".join(riavviare), "apri": info["apri"], "collegamento": info["collegamento"], "avviato": info["avviato"],
                "versione": info["versione"], "problema": "" if info["dati"] else t("È avviato, ma non riesce a leggere i dati.")}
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
    return {"stato": "occupata", "problema": (t("La porta {porta} è occupata, ma chi la usa non risponde al pannello. Se è MyProcessMaker, chiudi la sua finestra o termina il processo {pid}. "
              "Altrimenti chiudi l'altro programma o cambia porta con porte.bat o porte.sh.", porta=porta, pid=pid) if pid else
            t("La porta {porta} è occupata, ma chi la usa non risponde al pannello. Se è MyProcessMaker, chiudi la sua finestra. "
              "Altrimenti chiudi l'altro programma o cambia porta con porte.bat o porte.sh.", porta=porta))}


def avviati():
    """Gli ambienti che rispondono adesso, con le loro informazioni."""
    return {quale: info for quale in AMBIENTI if (info := risponde(quale))}


def rete_cambiata(info):
    """Vero se il programma è partito con un indirizzo, dei nomi o una cifratura diversi da quelli scritti adesso."""
    ini = impostazioni_o_vuote()
    return info["indirizzo"] != ini.get("server", "indirizzo", fallback="127.0.0.1") or info.get("nomi", nomi_scritti(ini)) != nomi_scritti(ini) \
        or info["https"] != cifrato(ini)


def cifrato(ini):
    """Come risponderà il programma: lo stesso conto di config/settings.py."""
    try:
        return scritte.cifrato(ini, cartella("effettivo"), not solo_locale(ini.get("server", "indirizzo", fallback="127.0.0.1")))
    except scritte.ErroreImpostazioni:
        return False


def apertura():
    """Chi può aprire il programma, secondo impostazioni.ini, e che cosa proporre a chi lo vuole cambiare."""
    ini, questo = impostazioni_o_vuote(), questo_computer()
    indirizzo, nomi = ini.get("server", "indirizzo", fallback="127.0.0.1").strip(), nomi_scritti(ini)
    aperto, computer = not solo_locale(indirizzo), [*questo["nomi"], *questo["indirizzi"]]
    note, sicuro = [], cifrato(ini)
    try:
        scelta = scritte.cifratura_scelta(ini, cartella("effettivo"))
    except scritte.ErroreImpostazioni as errore:
        scelta = False
        note.append(str(errore))
    if not (CARTELLA / scritte.FILE).exists() and (CARTELLA / f"{scritte.FILE}.txt").exists():
        note.append(t("Nella cartella c'è «{file}.txt», che il programma non legge: Windows ha aggiunto .txt al nome. Le scelte fatte qui funzionano "
                      "anche senza.", file=scritte.FILE))
    if aperto and not {n.lower() for n in nomi} & set(computer):
        note.append(t("Tra i nomi scritti non c'è quello di questo computer, che è {nomi}. Se i colleghi non riescono ad aprire il programma, "
                      "usa questi.", nomi=t(" o ").join(computer)))
    porta, attivi = porta_o_zero("programma"), avviati()
    porte = {quale: info["porta"] for quale, info in attivi.items()} or {"effettivo": porta}
    proposti = nomi if nomi and (aperto or nomi != NOMI_DI_ESEMPIO) else computer
    return {"aperto": aperto, "nomi": proposti, "computer": computer, "porte": sorted(set(porte.values())), "note": note, "cifrato": sicuro,
            "scelta": scelta, "indirizzi": [{"indirizzo": i, "prova": quale == "prova"} for quale, una in porte.items()
                                            for i in indirizzi_per_i_colleghi(nomi, una, sicuro)] if aperto else []}


def indirizzi_per_i_colleghi(nomi, porta, cifrato):
    return [f"http{'s' * cifrato}://{n}{'' if porta == (443 if cifrato else 80) else f':{porta}'}/" for n in nomi if n[0] not in "*."]


def prova_indirizzo(nome, porta, cifrato, propri, firma=""):
    """Apre quell'indirizzo come farebbe un collega e dice che cosa succede. Con la firma si controlla che risponda proprio il programma."""
    indirizzo = f"http{'s' * cifrato}://{nome}:{porta}/"
    try:
        trovato = socket.getaddrinfo(nome, porta, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except (OSError, UnicodeError):
        return indirizzo, ATTENZIONE, t("Il server non trova questo nome in rete: dai ai colleghi l'indirizzo con i numeri.")
    if trovato not in propri and not trovato.startswith("127."):
        return indirizzo, ATTENZIONE, t("Porta a {trovato}, che non è un indirizzo di questo computer: controlla che sia giusto.", trovato=trovato)
    if cifrato:
        contesto = ssl.create_default_context()
        contesto.check_hostname, contesto.verify_mode = False, ssl.CERT_NONE
        collegamento = http.client.HTTPSConnection(trovato, porta, timeout=4, context=contesto)
    else:
        collegamento = http.client.HTTPConnection(trovato, porta, timeout=4)
    try:
        collegamento.request("GET", "/in-funzione/" if firma else "/", headers={"Host": f"{nome}:{porta}", in_funzione.INTESTAZIONE: firma})
        risposta = collegamento.getresponse()
        risposta.read()
        if risposta.status == 200:
            return indirizzo, BENE, t("Risponde.")
        return indirizzo, ERRORE, t("Risponde con l'errore {numero}: forse su questa porta c'è un altro programma.", numero=risposta.status)
    except (OSError, http.client.HTTPException) as errore:
        return indirizzo, ERRORE, t("Non risponde, nemmeno dal server. {errore}", errore=errore)
    finally:
        collegamento.close()


def leggi_nomi(testo):
    """I nomi scritti da una persona, separati da virgole o spazi. Un errore se uno non può funzionare."""
    nomi = list(dict.fromkeys(n for n in re.split(r"[\s,;]+", testo) if n))
    if not nomi:
        raise Errore(t("Scrivi almeno un nome o un indirizzo del server."))
    for nome in nomi:
        valido = len(nome) <= 253 and NOME_VALIDO.fullmatch(nome)
        if valido and re.fullmatch(r"[\d.]+", nome):
            try:
                ipaddress.IPv4Address(nome)
            except ValueError:
                valido = False
        if not valido:
            raise Errore(t("«{nome}» non è un nome valido: scrivi solo il nome o l'indirizzo, senza https:// e senza porta.", nome=nome))
    return nomi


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
        raise Errore(t("Il controllo non ha risposto entro {attesa} secondi.", attesa=attesa)) from None
    except OSError as errore:
        raise Errore(t("Non riesco ad avviare Python. {errore}", errore=errore)) from errore
    righe = fatto.stdout.strip().splitlines()
    try:
        if fatto.returncode == 0:
            return json.loads(righe[-1])
    except (ValueError, IndexError):
        pass
    raise Errore((fatto.stderr.strip().splitlines() or righe or [t("Nessuna risposta.")])[-1].removeprefix("CommandError: "))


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
        self.rete = None  # lo dice lei, quando nasce
        self.occupato = threading.Lock()
        self.ultimo = None  # quello in corso o l'ultimo finito
        self.numero = 0
        self.controlli = None
        self.da_riprendere = None  # quello che servirà al pannello nuovo
        self.ripresa = None  # lo stesso, a lavoro finito: da qui in poi il pannello si può riaprire

    def avvia(self, titolo, quale, funzione, *argomenti, da="", righe=()):
        if not self.occupato.acquire(blocking=False):
            raise Errore(t("Sto ancora finendo l'operazione precedente: aspetta che termini."))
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
                self.scrivi(t("Errore imprevisto: {name}: {errore}", name=type(errore).__name__, errore=errore))
                esito = "fallito"
            if self.da_riprendere:
                self.ripresa = self.da_riprendere
                return  # finisce il pannello che si riapre: fino ad allora l'operazione è in corso
            if funzione not in (self.controlla, self.inizia):
                try:
                    self.controlla()
                except Exception as errore:
                    self.scrivi(t("Controllo non riuscito: {errore}", errore=errore))
            while self.lingua_dei_controlli != lingue.predefinita():  # cambiata durante l'operazione
                with suppress(Exception):
                    self.controlla()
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
                raise Errore(t("Il comando si è interrotto con il codice {returncode}.", returncode=comando.returncode))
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
        self.lingua_dei_controlli = lingue.predefinita()
        generali, librerie = self._programma()
        self.controlli = {"ora": time.time(), "librerie": librerie, "programma": generali, "certificato": self._certificato(librerie),
                          **(ambienti := {quale: self._ambiente(quale, librerie) for quale in AMBIENTI}), "precedente": precedente(ambienti), **self._indirizzi()}

    def _indirizzi(self):
        """Prova davvero ad aprire programma e pannello dagli indirizzi di rete. Il firewall non si vede: conta solo per chi arriva da fuori."""
        ini, propri = impostazioni_o_vuote(), in_funzione.indirizzi_propri()
        nomi = [n for n in nomi_scritti(ini) if n[0] not in "*."]
        del_programma = [(n, info) for info in avviati().values() if not solo_locale(info["indirizzo"]) for n in dict.fromkeys([*nomi, *propri])]
        server = self.rete and self.rete.server
        questo = nomi_del_server()
        del_pannello = list(dict.fromkeys([*questo["nomi"], *questo["indirizzi"], *propri])) if server and server.aperta else []
        with ThreadPoolExecutor(8) as insieme:
            programma = [insieme.submit(prova_indirizzo, n, info["porta"], info["https"], propri, info["firma"]) for n, info in del_programma]
            pannello = [insieme.submit(prova_indirizzo, n, server.server_address[1], server.cifrato, propri) for n in del_pannello]
            return {"prove_programma": [p.result() for p in programma], "prove_pannello": [p.result() for p in pannello]}

    def _programma(self):
        voci = []
        try:
            numero = aggiorna.versione((CARTELLA / aggiorna.FILE_VERSIONE).read_text(encoding="utf-8"))
            voci.append((t("Versione"), BENE, numero) if numero == VERSIONE else
                        (t("Versione"), ATTENZIONE, t("{numero}. Il programma è stato aggiornato: chiudi e riapri il pannello.", numero=numero)))
        except (OSError, aggiorna.Errore) as errore:
            voci.append((t("Versione"), ERRORE, t("I file del programma sono incompleti. {errore}", errore=errore)))
        try:
            esito = chiedi_json(["-c", CONTROLLO_LIBRERIE])
            librerie = not esito["problemi"]
            voci.append(("Python", BENE, esito["python"]))
            voci.append((t("Librerie"), BENE, t("Tutte presenti, nella versione giusta.")) if librerie else
                        (t("Librerie"), ERRORE, "; ".join(esito["problemi"]) + "."))
        except Errore as errore:
            librerie = False
            voci.append((t("Librerie"), ERRORE, t("Non utilizzabili. {errore}", errore=errore) if PYTHON.exists() else t("Non ancora installate.")))
        liberi = shutil.disk_usage(CARTELLA).free / 1024 ** 3
        voci.append((t("Spazio su disco"), ATTENZIONE if liberi < 1 else BENE, t("{quanti} GB liberi.", quanti=f"{liberi:.1f}".replace(".", lingue.adesso().formati["decimali"]))))
        return voci, librerie

    def _certificato(self, librerie):
        if not librerie:
            return {"errore": t("Prima vanno installate le librerie.")}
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
                voci.append((t("Dati"), NOTA, t("Archivio vuoto: si prepara al primo avvio.")))
            elif not librerie:
                voci.append((t("Dati"), ATTENZIONE, t("Non controllati: prima vanno installate le librerie.")))
            else:
                esito = chiedi_json(["manage.py", "stato"], quale)
                amministratore = esito["amministratore"]
                voci += [(v["nome"], v["esito"], v["testo"]) for v in esito["voci"]]
        except Errore as errore:
            voci.append((t("Dati"), ERRORE, t("Controllo non riuscito. {errore}", errore=errore)))
        copie, problema = elenco_copie(quale)
        if problema:
            voci.append((t("Copie di sicurezza"), ERRORE, problema))
        elif copie:
            giorni = (time.time() - datetime.fromisoformat(copie[0]["creata"]).timestamp()) / 86400
            voci.append((t("Copie di sicurezza"), ATTENZIONE if giorni > 7 and quale == "effettivo" else BENE, t("L'ultima ha meno di un giorno.") if giorni < 1 else
                         t("L'ultima è di ieri.") if giorni < 2 else t("L'ultima è di {giorni} giorni fa.", giorni=int(giorni))))
        else:
            voci.append((t("Copie di sicurezza"), NOTA if vuoto or quale == "prova" else ATTENZIONE, t("Ancora nessuna.")))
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
            self.scrivi(t("Preparo l'ambiente virtuale di Python..."))
            self.esegui(["-m", "venv", ".venv"], "effettivo", programma=sys.executable)
        self.scrivi(t("Installo le librerie: serve internet e può richiedere qualche minuto..."))
        self.esegui(["-m", "pip", "install", "--quiet", "--disable-pip-version-check", *(["--force-reinstall"] if nuovo else []),
                     "-r", "requirements.txt"], "effettivo")
        if problemi := chiedi_json(["-c", CONTROLLO_LIBRERIE])["problemi"]:
            raise Errore("; ".join(problemi))
        self.scrivi(t("Librerie installate."))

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
            self.scrivi(t("L'{quale} è già fermo.", quale=nome_di(quale)))
            return
        self.scrivi(t("Fermo l'{quale}...", quale=nome_di(quale)))
        processo = Processo(info["pid"])
        try:
            in_funzione.chiedi_arresto(cartella(quale), info["firma"])
            scadenza = time.time() + ATTESA_ARRESTO
            while time.time() < scadenza:
                if processo.finito() and not in_funzione.porta_occupata(info["indirizzo"], info["porta"], 0.5):
                    self.scrivi(t("Fermato."))
                    return
                time.sleep(0.3)
        finally:
            processo.chiudi()
        raise Errore(t("Dopo {attesa_arresto} secondi non si è ancora fermato. Se resta così, chiudi la sua finestra o termina "
                       "il processo {pid}.", attesa_arresto=ATTESA_ARRESTO, pid=info['pid']))

    def parti(self, quale, ferma_altro=False):
        if risponde(quale):
            self.scrivi(t("L'{quale} è già avviato.", quale=nome_di(quale)))
            return
        ora = situazione(quale)
        if ora.get("conflitto"):
            if not ferma_altro:
                raise Errore(t("L'{quale} usa la stessa porta: prima va fermato.", quale=nome_di(altro(quale))))
            self.ferma(altro(quale))
        elif ora["problema"]:
            raise Errore(ora["problema"])
        self._librerie_pronte()
        self.scrivi(t("Preparo i dati..."))
        self.esegui(["manage.py", "prepara", "--senza-amministratore"], quale)
        if quale == "prova":
            self.esegui(["manage.py", "dati_prova"], quale, zitto=True)
        elif chiedi_json(["manage.py", "stato"], quale)["amministratore"] is False:
            raise Errore(t("Manca l'amministratore: crealo nel riquadro dell'ambiente effettivo, poi avvia."))
        self.scrivi(t("Avvio l'{quale}...", quale=nome_di(quale)))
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
                self.scrivi(t("Avviato: risponde regolarmente."))
                return
            if programma.poll() is not None:
                with open(registro, "rb") as uscita:
                    uscita.seek(inizio)
                    self.scrivi(uscita.read().decode("utf-8", "replace"))
                raise Errore(t("Il programma si è fermato subito dopo l'avvio: il motivo è scritto qui sopra."))
            time.sleep(0.4)
        raise Errore(t("Dopo {attesa_avvio} secondi non risponde ancora. Guarda il registro {registro}.", attesa_avvio=ATTESA_AVVIO, registro=registro))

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
                self.scrivi(t("Riavvio il programma com'era..."))
                self.parti(quale)
                raise Errore(str(errore)) from errore  # ripetuto alla fine, dopo i messaggi dell'avvio
            raise
        if era_avviato:
            self.parti(quale)

    def aggiorna(self, sigla):
        if impronta_del_file(PACCHETTO) != sigla:
            raise Errore(t("Lo zip è cambiato: sceglilo di nuovo."))
        self._cambia_versione([PACCHETTO])

    def torna_indietro(self, copie):
        self._cambia_versione(["indietro", "--copie", *(f"{'1' if quale == 'prova' else '0'}={file}" for quale, file in copie.items())])

    def _cambia_versione(self, argomenti):
        """Fa lavorare aggiorna.py a programma fermo. Poi si riapre anche il pannello, che riavvia ciò che era avviato."""
        self.ultimo["riapre"] = True
        avviati, problema = [], None
        try:
            for quale in [q for q in AMBIENTI if risponde(q)]:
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
                    self.scrivi(t("Non riesco a riavviare l'{quale}. {errore}", quale=nome_di(quale), errore=errore))
                problema = problema or errore
        if problema:
            raise Errore(str(problema)) from problema  # ripetuto alla fine, dopo i messaggi dell'avvio

    def _prepara_ripresa(self, avviati):
        if aggiorna.versione((CARTELLA / aggiorna.FILE_VERSIONE).read_text(encoding="utf-8")) == VERSIONE:
            return
        try:
            chiedi_json(["-c", "import pannello; print(1)"])
        except Errore as errore:
            self.scrivi(t("Il pannello non si riapre da solo: chiudilo e riaprilo. {errore}", errore=errore))
            return
        self.scrivi(t("Riapro il pannello..."))
        # Le versioni fino alla 1.10.1 non sanno riprendere: si aprono da capo, in una scheda nuova.
        self.da_riprendere = {"riprende": '"--riaperto"' in (CARTELLA / "pannello.py").read_text(encoding="utf-8"), "avvia": avviati}

    def amministratore(self, dati):
        self._librerie_pronte()
        self.scrivi(t("Preparo i dati..."))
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
        return [], t("Non riesco a leggere la cartella delle copie. {errore}", errore=errore)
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


def _in_iso(data):
    try:
        return novita_attuali.giorno(data).isoformat()
    except (ValueError, TypeError):
        return data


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
            tradotte = f"{aggiorna.RADICE}/processi/traduzioni/{lingue.adesso().codice}.json"
            tradotte = json.loads(z.read(tradotte))["testi"] if tradotte in z.namelist() else {}
        elenco = next(ast.literal_eval(n.value) for n in albero.body if isinstance(n, ast.Assign) and n.targets[0].id == "NOVITA")
        novita = [{"versione": str(v), "data": _in_iso(str(d)), "voci": [str(tradotte.get(x) or x) for x in voci]} for v, d, voci in elenco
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
        esito["problema"] = t("La versione {vecchia} non ha il pannello: per tornarci chiudi il pannello e usa «aggiorna.bat indietro».", vecchia=vecchia)
    for quale, ambiente in ambienti.items():
        dati = ambiente["versione"]
        if ambiente["vuoto"] or (dati and aggiorna.numeri(dati) <= aggiorna.numeri(vecchia)):
            continue
        copia = next((c for c in ambiente["copie"] if c.get("versione") == vecchia), None)
        if copia:
            esito["copie"][quale] = {**copia, "adesso": ambiente["richieste"]}
        elif not esito["problema"]:
            esito["problema"] = (t("Per tornare alla versione {vecchia} serve una copia dei dati fatta con quella versione, ma per l'{quale} "
                                   "non c'è nella cartella delle copie.", vecchia=vecchia, quale=nome_di(quale)))
    return esito


# --- uso dalla rete

class Guardia:
    """Riconosce chi entra dalla rete e rallenta chi prova a indovinare la password."""

    TENTATIVI, TENTATIVI_DI_TUTTI = 5, 50
    DURATA = 2 * 3600  # secondi dall'ultimo comando

    def __init__(self):
        self.blocco = threading.Lock()  # un tentativo alla volta: provarne tanti insieme non aiuta
        self.falliti, self.recenti, self.segreto = {}, [], secrets.token_bytes(32)
        self.entrati, self.chiavi = {}, {}  # quando scade ogni accesso, e la chiave con cui firma i comandi
        self.usate, self.usati = {}, {}  # domande già servite e firme già viste: nessuna vale due volte

    def domanda(self):
        """Quella a cui deve rispondere chi entra. La password non viaggia mai: senza certificato, chi ascolta la rete la leggerebbe."""
        testo = f"{int(time.time())}.{secrets.token_hex(16)}"
        return f"{testo}.{firma_di(self.segreto, testo)}"

    def verifica(self, chi, domanda, risposta, scelte):
        with self.blocco:
            adesso = time.time()
            self.recenti = [q for q in self.recenti if q > adesso - 3600]
            quanti, fino = self.falliti.get(chi, (0, 0))
            if fino > adesso:
                raise Errore(t("Troppi tentativi. Riprova tra {minuti} minuti.", minuti=int((fino - adesso) / 60) + 1))
            if len(self.recenti) >= self.TENTATIVI_DI_TUTTI:
                raise Errore(t("Troppi tentativi sbagliati nell'ultima ora: per ora si entra solo dal server."))
            testo, _, sigillo = domanda.rpartition(".")
            self.usate = {d: q for d, q in self.usate.items() if q > adesso - 300}
            if not secrets.compare_digest(sigillo, firma_di(self.segreto, testo)) or int(testo.split(".")[0]) < adesso - 120 or domanda in self.usate:
                raise Errore(t("È passato troppo tempo: riprova."))
            self.usate[domanda] = adesso
            if not secrets.compare_digest(risposta, firma_di(scelte["impronta"].encode(), f"entra {domanda}")):
                quanti += 1
                self.recenti.append(adesso)
                self.falliti[chi] = quanti, adesso + min(60 * 2 ** (quanti - self.TENTATIVI), 3600) if quanti >= self.TENTATIVI else 0
                annota(chi, "password sbagliata")
                raise Errore(t("Password sbagliata."))
            self.falliti.pop(chi, None)

    def accesso(self, chi, domanda, risposta, scelte):
        self.verifica(chi, domanda, risposta, scelte)
        with self.blocco:
            adesso = time.time()
            for nome in [n for n, q in self.entrati.items() if q <= adesso]:
                self.esce(nome)
            nome = secrets.token_urlsafe(24)
            self.chiavi[nome] = firma_di(scelte["impronta"].encode(), f"sessione {domanda}")
            self.entrati[nome] = adesso + self.DURATA
            annota(chi, "entrato")
            return nome

    def esce(self, nome):
        for elenco in (self.entrati, self.chiavi, self.usati):
            elenco.pop(nome, None)

    def ammette(self, intestazione, metodo, percorso, corpo):
        """Ogni richiesta è firmata, e la firma vale una volta: chi ascolta la rete non può né mandarne altre né ripetere quelle viste."""
        nome, _, resto = intestazione.partition(":")
        numero, _, firma = resto.partition(":")
        if self.entrati.get(nome, 0) < time.time() or nome not in self.chiavi or not firma.isascii():
            return False
        testo = f"{metodo} {percorso} {numero} {hashlib.sha256(corpo).hexdigest()}"
        if not secrets.compare_digest(firma, firma_di(self.chiavi[nome].encode(), testo)):
            return False
        with self.blocco:
            visti = self.usati.setdefault(nome, set())
            if numero in visti:
                return False
            visti.add(numero)
            if metodo == "POST":
                self.entrati[nome] = time.time() + self.DURATA
        return True


def firma_di(chiave, testo):
    return hmac.new(chiave, testo.encode(), "sha256").hexdigest()


def impronta(password, sale):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(sale), n=2 ** 15, r=8, p=1, maxmem=2 ** 26).hex()


def annota(chi, che_cosa):
    RETE.mkdir(parents=True, exist_ok=True)
    with open(RETE / "accessi.log", "a", encoding="utf-8") as registro:
        registro.write(f"{datetime.now():%d/%m/%Y %H:%M:%S} {chi} {che_cosa}\n")


def questo_computer():
    """Il nome di questo computer e il suo indirizzo nella rete."""
    nome, indirizzi = socket.gethostname().lower(), in_funzione.indirizzi_propri()[:1]
    return {"nomi": [nome] if NOME_VALIDO.fullmatch(nome) or not indirizzi else [], "indirizzi": indirizzi}


def nomi_del_server():
    """I nomi scritti in impostazioni.ini, oppure quello del computer, e l'indirizzo nella rete."""
    questo = questo_computer()
    nomi = [n for n in nomi_scritti(impostazioni_o_vuote()) if n not in questo["indirizzi"] and n[0] not in "*."]
    return {**questo, "nomi": nomi or questo["nomi"]}


class Rete:
    """La porta del pannello. Da questo computer si entra con la firma; dagli altri, se qui si è scelta una password, con quella."""

    def __init__(self, lavori, ripresa=None):
        # Dopo un aggiornamento restano validi la firma, la porta e chi era entrato: le pagine aperte si ricollegano da sole.
        ripresa = ripresa or {"firma": secrets.token_urlsafe(24), "porta": 0, "entrati": {}}
        lavori.rete = self
        self.lavori, self.firma, self.riserva = lavori, ripresa["firma"], ripresa["porta"]
        self.server, self.problema, self.guardia = None, "", Guardia()
        self.guardia.entrati, self.guardia.chiavi = ripresa["entrati"], ripresa.get("chiavi", {})
        try:
            self.scelte = json.loads((RETE / "rete.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.scelte = {}
        self.nota = ""
        vecchia = self.scelte.get("porta")  # fino alla 1.7.0 stava qui, e quella iniziale era 8001
        if vecchia and vecchia != 8001 and not impostazioni_o_vuote().has_option("pannello", "porta"):
            scritte.cambia(CARTELLA, {("pannello", "porta"): vecchia})
        elif vecchia and self.scelte.get("attiva"):
            self.nota = (t("La porta del pannello era 8001, adesso è {porta}: cambia l'indirizzo salvato sugli altri computer e "
                           "l'eventuale regola del firewall."))

    # --- ascolto

    def apri(self, tentativi=2):
        """Apre la porta. Se non si può, il pannello funziona comunque da questo computer, su un'altra."""
        self.problema, numero = "", 0
        try:
            numero = porta_di("pannello")
            if numero in (porta_di("programma"), porta_di("prova")):
                self.problema, numero = t("La porta {numero} serve al programma: scegline un'altra con porte.bat o porte.sh.", numero=numero), 0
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
                    self.problema = t("Non riesco a usare la porta {numero}, forse la usa un altro programma: scegline un'altra con porte.bat o "
                                      "porte.sh. ({errore})", numero=numero, errore=errore)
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
            sicuro = certificato_scelto()
            try:
                if sicuro or any((cartella("effettivo") / uno / "certificato.crt").exists() for uno in ("https", "pannello")):
                    self.server.tls = self._cifratura()  # se non è la scelta attuale, serve a rimandare chi apre ancora l'indirizzo con https
            except Errore as errore:
                if sicuro:
                    self.problema = str(errore)
                    return
            self.server.cifrato, self.server.aperta = sicuro, True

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
                raise Errore(t("Non riesco a usare il certificato. {motivo}", motivo=motivo)) from motivo
            try:
                tls.load_cert_chain(RETE / "certificato.crt", RETE / "chiave.pem")
            except OSError:
                raise Errore(t("Non riesco a preparare il certificato. {motivo}", motivo=motivo)) from motivo
        return tls

    # --- accesso dagli altri computer

    @property
    def indirizzo(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/#{self.firma}"

    def stato(self):
        server = self.server
        attiva, porta, nota = bool(server and server.aperta), server.server_address[1] if server else 0, self.nota.format(porta=porta_o_zero("pannello"))
        if porta_o_zero("pannello") not in (0, porta) and not self.problema:
            nota = t("La porta scelta adesso è {porta}: chiudi e riapri il pannello per usarla.", porta=porta_o_zero("pannello"))
        if attiva and server.cifrato != certificato_scelto():
            nota = t("La cifratura è stata cambiata in impostazioni.ini: chiudi e riapri il pannello per usarla.")
        nomi, schema = nomi_del_server(), "https" if attiva and server.cifrato else "http"
        return {"attiva": attiva, "cifrato": schema == "https", "porta": porta, "problema": self.problema, "nota": nota, "sbagliati": len(self.guardia.recenti),
                "scelta": bool(self.scelte.get("impronta")),
                "indirizzi": [f"{schema}://{n}:{porta}/" for n in [*nomi["nomi"], *nomi["indirizzi"]]] if attiva else []}

    def attiva(self, password):
        self.lavori._librerie_pronte()
        scelte = {**self.scelte, "attiva": True}
        if password:
            sale = secrets.token_hex(16)
            scelte.update(sale=sale, impronta=impronta(password, sale))
            self.guardia = Guardia()  # chi era entrato con la password di prima deve rientrare
        self._salva(scelte)
        if not self.server.aperta:
            self.riapri()
        if self.problema:
            raise Errore(self.problema)
        self.lavori.scrivi(t("Il pannello adesso si apre anche dagli altri computer, con la password scelta."))

    def disattiva(self):
        self.guardia = Guardia()
        self._salva({**self.scelte, "attiva": False})
        self.riapri()
        self.lavori.scrivi(t("Il pannello adesso si apre solo da questo computer."))

    def _salva(self, scelte):
        scelte.pop("porta", None)
        self.nota = ""
        RETE.mkdir(parents=True, exist_ok=True)
        in_funzione.scrivi(RETE / "rete.json", json.dumps(scelte))
        self.scelte = scelte

    # --- chi può aprire il programma

    def apri_programma(self, aperto, nomi, riavvia):
        """Scrive indirizzo e nomi in impostazioni.ini. Se il programma con quelli non parte, tornano quelli di prima."""
        self.lavori._librerie_pronte()
        ini, valori = impostazioni(), {}
        if solo_locale(ini.get("server", "indirizzo", fallback="127.0.0.1")) == aperto:  # un indirizzo preciso scritto a mano resta
            valori["server", "indirizzo"] = "0.0.0.0" if aperto else "127.0.0.1"
        if aperto and nomi != nomi_scritti(ini):
            valori["server", "nomi"] = ", ".join(nomi)
        self._applica(valori, riavvia)
        self._racconta(aperto)
        if valori and (collegamento := ini.get("server", "collegamento", fallback="").strip()):
            self._ricorda(collegamento)

    def cifratura(self, attiva, riavvia, dal_server):
        """Con o senza certificato. La prima volta si sceglie dal server: da lì in poi anche dal pannello usato in rete."""
        self.lavori._librerie_pronte()
        ini, valori = impostazioni(), {}
        try:
            attuale = scritte.cifratura_scelta(ini, cartella("effettivo"))
        except scritte.ErroreImpostazioni:
            attuale = None
        if attuale != attiva or cifrato(ini) != attiva or not ini.get("server", "https", fallback="").strip():
            valori["server", "https"] = "yes" if attiva else "no"
        collegamento = ini.get("server", "collegamento", fallback="").strip()
        nostro = re.fullmatch(r"https?://([^/:]+)(:\d+/?)", collegamento)
        if nostro and nostro[1] in nomi_scritti(ini) and int(nostro[2].strip(":/")) == porta_o_zero("programma"):
            nuovo = f"http{'s' * attiva}://{nostro[1]}{nostro[2]}"  # l'indirizzo scritto nelle email è proprio questo: segue la scelta
            if nuovo != collegamento:
                valori["server", "collegamento"] = nuovo
            collegamento = ""
        self._applica(valori, riavvia)
        if dal_server and not self.scelte.get("cifratura_scelta"):
            self._salva({**self.scelte, "cifratura_scelta": True})
        self.lavori.scrivi(t("Il collegamento al programma è con certificato.") if attiva else t("Il collegamento al programma è senza certificato."))
        self._racconta(apertura()["aperto"])
        if collegamento and valori:
            self._ricorda(collegamento)

    def _applica(self, valori, riavvia):
        """Scrive i valori e, se serve, riavvia. Se qualcosa non riesce rimette quelli di prima, e il programma riparte come prima."""
        prima = scritte.cambia(CARTELLA, valori) if valori else None
        self.lavori.scrivi(t("Impostazioni salvate in impostazioni.ini.") if valori else t("Le impostazioni erano già queste."))
        prima_avviati, tls = avviati(), None
        try:
            sicuro = certificato_scelto()
            if sicuro or self.server.tls:  # con nomi nuovi ne serve uno nuovo; quello dell'ente viene controllato
                tls = self._cifratura(ripiego=not sicuro)
            if riavvia:
                for quale in prima_avviati:
                    self.lavori.riavvia(quale)
        except Errore as errore:
            if not valori:
                raise
            if not isinstance(errore, Fallito):
                self.lavori.scrivi(str(errore))
            scritte.rimetti(CARTELLA, prima)
            self.lavori.scrivi(t("Rimetto le impostazioni di prima."))
            for quale in prima_avviati:
                if not (adesso := risponde(quale)):
                    self.lavori.parti(quale)
                elif riavvia and rete_cambiata(adesso):  # era già ripartito con le impostazioni nuove
                    self.lavori.riavvia(quale)
            raise Errore(t("Non è cambiato niente: il programma si apre come prima.")) from errore
        if self.server.aperta:  # il pannello segue la stessa scelta e usa lo stesso certificato, così sui PC se ne installa uno solo
            self.server.tls, self.server.cifrato = tls, sicuro

    def _racconta(self, aperto):
        adesso = avviati()
        if not adesso:
            self.lavori.scrivi(t("Il programma è fermo: valgono da quando lo avvii."))
        elif any(rete_cambiata(info) for info in adesso.values()):
            self.lavori.scrivi(t("Valgono dopo un riavvio del programma."))
        if aperto:
            self.lavori.scrivi(t("Indirizzo da dare ai colleghi:") + "\n" + "\n".join(i["indirizzo"] + (f" ({nome_di('prova')})" if i["prova"] else "") for i in apertura()["indirizzi"]))
        else:
            self.lavori.scrivi(t("Il programma si apre solo da questo computer."))

    def _ricorda(self, collegamento):
        self.lavori.scrivi(t("Controlla anche «collegamento» in impostazioni.ini, l'indirizzo scritto nelle email: adesso è "
                             "{collegamento}", collegamento=collegamento))

    # --- certificati

    def certificato(self, azione, dati):
        """Carica quello dell'ente, torna a quello del programma o ne crea uno nuovo. Se qualcosa non riesce, resta quello di prima."""
        self.lavori._librerie_pronte()
        ini, valori = impostazioni(), {}
        if azione == "carica":
            self.lavori.scrivi(t("Controllo il certificato..."))
            percorsi = chiedi_json(["manage.py", "certificati"], ingresso={**dati, "azione": "carica"})
            valori = {("server", "certificato"): percorsi["certificato"], ("server", "chiave"): percorsi["chiave"]}
            tolti = ["password_certificato"]
        else:
            tolti = ["certificato", "chiave", "password_certificato"]
        valori.update({("server", n): "" for n in tolti if ini.get("server", n, fallback="").strip()})
        if azione == "crea":
            valori["server", "nomi"] = ", ".join(dati["nomi"])
        if not ini.get("server", "https", fallback="").strip():  # caricare o togliere un certificato non accende né spegne la cifratura
            if cifrato(ini) or not scritte.cifratura_scelta(ini, cartella("effettivo")):
                valori["server", "https"] = "yes" if cifrato(ini) else "no"
        prima, cambiate = scritte.cambia(CARTELLA, valori) if valori else None, bool(valori)
        try:
            if azione == "crea":
                self.lavori.scrivi(t("Creo il certificato..."))
                chiedi_json(["manage.py", "certificati"], ingresso={**nomi_del_server(), "azione": "crea"})
            tls = self._cifratura(ripiego=False)
        except Errore:
            if cambiate:
                scritte.rimetti(CARTELLA, prima)
            raise
        if self.server.tls:
            self.server.tls = tls
            self.lavori.scrivi(t("Il pannello usa già il certificato nuovo: sugli altri computer ricarica la pagina."))
        else:
            self.lavori.scrivi(t("Certificato pronto."))
        if any(info["https"] for info in avviati().values()):
            self.lavori.scrivi(t("Il programma userà quello nuovo dopo un riavvio."))
        elif not cifrato(impostazioni()):
            self.lavori.scrivi(t("Il programma lo userà quando scegli «Con certificato»."))


# --- pagina

class Risposte(BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "Pannello", "", 30

    def log_message(self, *argomenti):
        pass

    @property
    def remoto(self):
        return isinstance(self.connection, ssl.SSLSocket) or not di_casa(self.connection, self.client_address)

    def rispondi(self, stato, corpo, tipo="application/json", **altre):
        dati = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
        self.send_response(stato)
        for nome, valore in {"Content-Type": f"{tipo}; charset=utf-8", "Content-Length": len(dati), "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", **altre}.items():
            self.send_header(nome, str(valore))
        self.end_headers()
        self.wfile.write(dati)

    def altrove(self):
        """Chi apre l'indirizzo con https quando non c'è il certificato, o il contrario, viene portato a quello giusto."""
        schema, nome = "https" if self.server.cifrato else "http", self.headers.get("Host", "")
        if self.path == "/" and re.fullmatch(r"[\w.\-:]+", nome):
            # Fino alla 1.14.0 il rimando a https era definitivo e i browser se lo ricordano: con l'aggiunta non girano in tondo.
            return self.rispondi(302, b"", "text/plain", Location=f"{schema}://{nome}/{'' if self.server.cifrato else '?senza-https'}")
        self.rispondi(421, {"vai": schema, "errore": t("L'indirizzo del pannello adesso inizia con {schema}://.", schema=schema)})

    def ammesso(self, corpo=b""):
        """Il nome chiesto protegge dai siti che si fingono questo computer, la firma dagli altri utenti e programmi."""
        porta, data = self.server.server_address[1], self.headers.get(in_funzione.INTESTAZIONE, "")
        if self.remoto:
            if isinstance(self.connection, ssl.SSLSocket) != self.server.cifrato:
                return self.altrove()
            if self.path in ("/", "/domanda", "/accedi") or self.server.rete.guardia.ammette(data, self.command, self.path, corpo):
                return True
            return self.rispondi(401, {"errore": t("Scrivi la password del pannello.")})
        if self.headers.get("Host") not in (f"127.0.0.1:{porta}", f"localhost:{porta}"):
            self.rispondi(403, {"errore": t("Il pannello risponde solo da questo computer.")})
        elif self.path != "/" and not secrets.compare_digest(data.encode(), self.server.rete.firma.encode()):
            self.rispondi(403, {"errore": t("Questa pagina non è più valida: riapri il pannello con pannello.bat o pannello.sh.")})
        else:
            return True

    def do_GET(self):
        if self.path.startswith("/?"):
            self.path = "/"
        if not self.ammesso():
            return
        lavori = self.server.lavori
        if self.path == "/":
            sigla = secrets.token_urlsafe(12)
            pagina = (CARTELLA / "pannello.html").read_text(encoding="utf-8")
            adesso = lingue.adesso()
            pagina = lingue.traduci_modello(pagina, adesso)
            testi = {x: adesso.testi[x] for x in lingue.elenco_testi().get("pannello", []) if x in adesso.testi}
            per_gli_script = json.dumps({"codice": adesso.codice, "formati": {n: adesso.formati[n] for n in ("decimali", "data_lunga", "ora", "mesi_minuscoli")}, "testi": testi}, ensure_ascii=False).replace("<", "\\u003c")
            pagina = pagina.replace("%LINGUA%", per_gli_script).replace("%CODICE%", adesso.codice).replace("%SIGLA%", sigla).replace(
                "%DOVE%", "rete" if self.remoto else "server").replace("%VERSIONE%", VERSIONE)
            self.rispondi(200, pagina.encode(), "text/html", **{"Content-Security-Policy": f"default-src 'none'; img-src data:; connect-src 'self'; "
                          f"script-src 'nonce-{sigla}'; style-src 'nonce-{sigla}'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})
        elif self.path == "/domanda":
            self.rispondi(200, {"domanda": self.server.rete.guardia.domanda(), "sale": self.server.rete.scelte.get("sale", "")})
        elif self.path == "/stato":
            ambienti = {quale: situazione(quale) for quale in AMBIENTI}
            lavoro = lavori.ultimo and dict(lavori.ultimo)  # copiato prima dei controlli: se risulta finito, quelli sono già nuovi
            controlli = lavori.controlli
            scelto = ((controlli or {}).get("certificato") or {}).get("impronta")
            for uno in ambienti.values():
                if uno.get("certificato") and scelto and uno["certificato"] != scelto:
                    uno["riavviare"] += " " + t("Il certificato è cambiato: riavvia per usare quello nuovo.")
            self.rispondi(200, {"programma": "pannello", "versione": VERSIONE, "lavoro": lavoro, "controlli": controlli, "cartella": str(CARTELLA),
                                "lingue": [{"codice": x.codice, "nome": x.nome} for x in lingue.attive()],
                                "rete": None if self.remoto else self.server.rete.stato(), "apertura": apertura(),
                                "cifratura_da_qui": not self.remoto or bool(self.server.rete.scelte.get("cifratura_scelta")), "ambienti": ambienti})
        else:
            self.rispondi(404, {"errore": t("Pagina inesistente.")})

    def do_POST(self):
        if self.path == "/pacchetto":
            return self.ricevi_pacchetto()
        # Si legge sempre tutto prima di rispondere: altrimenti chi viene rifiutato vede solo un collegamento interrotto.
        lunghezza = self.headers.get("Content-Length") or "0"
        corpo = self.rfile.read(min(int(lunghezza), 1_000_000)) if lunghezza.isdecimal() else b""
        if not self.ammesso(corpo):
            return
        try:
            dati = json.loads(corpo or b"{}")
            self.rispondi(200, self.comanda(self.path.strip("/"), dati) or {})
        except Errore as errore:
            self.rispondi(409, {"errore": str(errore)})
        except (ValueError, KeyError, TypeError, AttributeError):
            self.rispondi(400, {"errore": t("Richiesta non valida.")})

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
                raise Errore(t("Il file è vuoto o troppo grande per essere una versione del programma."))
            if self.server.lavori.occupato.locked():
                raise Errore(t("Sto ancora finendo l'operazione precedente: aspetta che termini."))
            RETE.mkdir(parents=True, exist_ok=True)
            descrittore, provvisorio = tempfile.mkstemp(dir=RETE, suffix=".in-arrivo")
            try:
                with os.fdopen(descrittore, "wb") as f:
                    while manca and (pezzo := self.rfile.read(min(manca, 1 << 20))):
                        manca -= len(pezzo)
                        f.write(pezzo)
                if manca:
                    raise Errore(t("Il file non è arrivato per intero: riprova."))
                esito = esamina(provvisorio)
                if self.server.lavori.occupato.locked():
                    raise Errore(t("Nel frattempo è iniziata un'altra operazione: aspetta che termini e riprova."))
                os.replace(provvisorio, PACCHETTO)
            finally:
                Path(provvisorio).unlink(missing_ok=True)
            self.rispondi(200, esito)
        except Errore as errore:
            self.rispondi(409, {"errore": str(errore)})
        except OSError as errore:
            self.rispondi(409, {"errore": t("Non riesco a salvare il file. {errore}", errore=errore)})

    def cambia_lingua(self, codice, chi):
        """La lingua predefinita sta in impostazioni.ini: il programma la rilegge da solo, senza riavvio."""
        if codice not in [x.codice for x in lingue.attive()]:
            raise Errore(t("Questa lingua non c'è."))
        try:
            scritte.cambia(CARTELLA, {("lingua", "predefinita"): codice})
        except (scritte.ErroreImpostazioni, OSError) as errore:
            raise Errore(str(errore)) from errore
        with suppress(Errore):  # i controlli si rifanno nella lingua nuova; se c'è già un'operazione in corso, li rifà lei alla fine
            self.server.lavori.avvia("Controllo", "", self.server.lavori.controlla, da=chi)

    def comanda(self, azione, dati):
        lavori, rete = self.server.lavori, self.server.rete
        chi = self.client_address[0] if self.remoto else ""
        if self.remoto:
            if azione == "accedi":
                if "password" in dati:  # la pagina è di una versione precedente
                    raise Errore(t("Il pannello è stato aggiornato: ricarica la pagina (F5)."))
                return {"nome": rete.guardia.accesso(chi, str(dati["domanda"]), str(dati["risposta"]), rete.scelte)}
            if azione == "esci":
                rete.guardia.esce(self.headers[in_funzione.INTESTAZIONE].partition(":")[0])
                return None
            if azione in ("rete", "disattiva"):
                raise Errore(t("L'accesso dalla rete si cambia solo dal server."))
        elif azione == "disattiva":
            return lavori.avvia(t("Accesso dagli altri computer"), "", rete.disattiva)
        elif azione == "rete":
            return self.attiva_rete(str(dati["password"]))
        if azione == "controlla":
            return lavori.avvia("Controllo", "", lavori.controlla, da=chi)
        if azione == "lingua":
            return self.cambia_lingua(str(dati["lingua"]), chi)
        if azione == "installa":
            return lavori.avvia(t("Installazione delle librerie"), "", lavori.installa, da=chi)
        if azione == "amministratore":
            campi = {nome: str(dati[nome]) for nome in ("nome", "email", "password")}
            return lavori.avvia(t("Creazione dell'amministratore"), "effettivo", lavori.amministratore, campi, da=chi)
        if azione == "certificato":
            return self.certificato(dati, chi)
        if azione == "apertura":
            aperto = dati["aperto"] is True
            nomi = leggi_nomi(str(dati["nomi"])) if aperto else []
            if any(n == "0.0.0.0" or n.lower() == "localhost" or n.startswith("127.") for n in nomi):
                raise Errore(t("Con localhost, 0.0.0.0 o un indirizzo che inizia per 127 i colleghi non arrivano al server: scrivi il suo nome o il suo indirizzo nella rete."))
            if chi:
                annota(chi, f"apre il programma a tutta la rete: {', '.join(nomi)}" if aperto else "limita il programma al solo server")
            return lavori.avvia(t("Chi può aprire il programma"), "effettivo", rete.apri_programma, aperto, nomi, dati["riavvia"] is True, da=chi)
        if azione == "cifratura":
            attiva = dati["attiva"] is True
            if self.remoto and not rete.scelte.get("cifratura_scelta"):
                raise Errore(t("La prima volta questa scelta si fa dal pannello aperto sul server. Poi si può cambiare anche da qui."))
            if chi:
                annota(chi, "sceglie il collegamento " + ("con certificato" if attiva else "senza certificato"))
            return lavori.avvia(t("Cifratura del collegamento"), "effettivo", rete.cifratura, attiva, dati["riavvia"] is True, not self.remoto, da=chi)
        if azione in ("aggiorna", "indietro"):
            return self.cambia_versione(azione, dati, chi)
        quale = dati["ambiente"]
        if quale not in AMBIENTI:
            raise ValueError
        nome = nome_di(quale)
        if azione == "avvia":
            lavori.avvia(t("Avvio: {nome}", nome=nome), quale, lavori.parti, quale, dati.get("ferma_altro") is True, da=chi)
        elif azione == "ferma":
            lavori.avvia(t("Arresto: {nome}", nome=nome), quale, lavori.ferma, quale, da=chi)
        elif azione == "riavvia":
            lavori.avvia(t("Riavvio: {nome}", nome=nome), quale, lavori.riavvia, quale, da=chi)
        elif azione == "copia":
            lavori.avvia(t("Copia di sicurezza: {nome}", nome=nome), quale, lavori.copia, quale, da=chi)
        elif azione == "ripristina":
            file = Path(str(dati["file"]).strip().strip('"'))
            if not file.is_absolute() or not file.is_file():
                raise Errore(t("Non trovo il file. Scrivi il percorso completo della copia."))
            lavori.avvia(t("Ripristino: {nome}", nome=nome), quale, lavori.ripristina, quale, file, da=chi)
        else:
            raise ValueError

    def cambia_versione(self, azione, dati, chi):
        """Dagli altri computer serve di nuovo la password: installare uno zip vuol dire eseguire sul server quello che contiene."""
        lavori, rete = self.server.lavori, self.server.rete
        if self.remoto:
            rete.guardia.verifica(chi, str(dati["domanda"]), str(dati["risposta"]), rete.scelte)
        if not PYTHON.exists():
            raise Errore(t("Prima installa le librerie."))
        if azione == "aggiorna":
            esito = esamina(PACCHETTO)
            if esito["impronta"] != dati["impronta"]:
                raise Errore(t("Lo zip è cambiato: sceglilo di nuovo."))
            if esito["confronto"] <= 0:
                raise Errore(t("Lo zip contiene la versione {versione}, e adesso c'è la {versione2}.", versione=esito['versione'], versione2=VERSIONE))
            if chi:
                annota(chi, f"installa la versione {esito['versione']}, impronta {esito['impronta']}")
            return lavori.avvia(t("Aggiornamento alla versione {versione}", versione=esito['versione']), "", lavori.aggiorna, esito["impronta"], da=chi)
        prima = (lavori.controlli or {}).get("precedente")
        if not prima or prima["versione"] != dati["versione"]:
            raise Errore(t("Non trovo la versione precedente: premi «Ricontrolla» e riprova."))
        if prima["problema"]:
            raise Errore(prima["problema"])
        copie = {quale: copia["file"] for quale, copia in prima["copie"].items()}
        if copie != dati["copie"]:
            raise Errore(t("Le copie sono cambiate: ricontrolla che cosa si perde e riprova."))
        if chi:
            annota(chi, f"torna alla versione {prima['versione']}")
        lavori.avvia(t("Ritorno alla versione {versione}", versione=prima['versione']), "", lavori.torna_indietro, copie, da=chi)

    def certificato(self, dati, chi):
        rete, azione = self.server.rete, dati["azione"]
        if azione == "carica":
            campi = {nome: str(dati[nome]) for nome in ("certificato", "chiave", "password")}
            for nome in ("certificato", "chiave"):
                base64.b64decode(campi[nome], validate=True)
            if not campi["certificato"]:
                raise Errore(t("Scegli il file del certificato."))
            titolo = t("Certificato dell'ente")
        elif azione == "crea":
            campi = {"nomi": leggi_nomi(str(dati["nomi"]))}
            titolo = t("Certificato nuovo")
        elif azione == "programma":
            campi, titolo = {}, t("Certificato del programma")
        else:
            raise ValueError
        self.server.lavori.avvia(titolo, "", rete.certificato, azione, campi, da=chi)

    def attiva_rete(self, password):
        rete = self.server.rete
        if not password and not rete.scelte.get("impronta"):
            raise Errore(t("Scegli una password."))
        if password and (len(password) < 10 or len(set(password)) < 5 or password == "Password123!"):
            raise Errore(t("Scegli una password di almeno 10 caratteri, diversa da quella di prova: chi la conosce può fermare il "
                           "programma e sostituire i dati."))
        self.server.lavori.avvia(t("Accesso dagli altri computer"), "", rete.attiva, password)


def di_casa(presa, chi):
    """Vero se il collegamento nasce e finisce su questo computer, senza passare dalla rete."""
    return chi[0].startswith("127.") and presa.getsockname()[0].startswith("127.")


class Server(ThreadingHTTPServer):
    """Una porta sola: da questo computer si entra con la firma; dalla rete, quando è `aperta`, con la password, e con https se è `cifrato`."""

    daemon_threads = True
    allow_reuse_address = not WINDOWS

    def __init__(self, indirizzo, porta, rete):
        super().__init__((indirizzo, porta), Risposte)
        self.rete, self.lavori, self.tls, self.cifrato, self.aperta = rete, rete.lavori, None, False, False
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
        if primo and primo != b"\x16" and di_casa(request, client_address):
            return super().finish_request(request, client_address)
        if not primo or not self.aperta or (self.solo and request.getsockname()[0] not in (self.solo, "127.0.0.1")):
            return
        if primo != b"\x16":
            return super().finish_request(request, client_address)
        if not self.tls:
            return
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
        print(t("Il pannello è già aperto in un'altra finestra: lo mostro nel browser."))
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
    print(t("Pannello di controllo di MyProcessMaker {versione}", versione=VERSIONE) + "\n\n" + t("Se il browser non si apre, copia questo indirizzo:") + f"\n{rete.indirizzo}\n")
    if rete.problema:
        print(f"{rete.problema}\n")
    print(t("Tieni aperta questa finestra finché usi il pannello. Chiuderla non ferma il programma, ma chiude il "
            "pannello anche per chi lo usa dagli altri computer."), flush=True)
    if apri:
        threading.Timer(0.5, webbrowser.open, [rete.indirizzo]).start()
    try:
        while not lavori.ripresa:
            time.sleep(0.3)
    except KeyboardInterrupt:
        if lavori.occupato.locked():
            print(t("Finisco l'operazione in corso, poi chiudo..."))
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
        in_funzione.scrivi(RIPRESA, json.dumps({**lavori.ripresa, "quando": time.time(), "firma": rete.firma, "entrati": rete.guardia.entrati, "chiavi": rete.guardia.chiavi,
                                                "porta": rete.server.server_address[1], "lavoro": lavori.ultimo}))
        comando.append("--riaperto")
    elif "--non-aprire" in sys.argv:
        comando.append("--non-aprire")
    rete.chiudi()
    print("\n" + t("Riapro il pannello con la versione installata...") + "\n", flush=True)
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
