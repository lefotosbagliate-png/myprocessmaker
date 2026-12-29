"""Che cosa sta girando: il programma lo scrive nella cartella dei dati, il pannello di controllo lo legge.

Usa solo la libreria di base di Python, perché serve anche al pannello, che deve funzionare senza le altre librerie.
"""

import http.client
import json
import os
import secrets
import socket
import ssl
import time
from pathlib import Path

FILE, ARRESTO = "in-funzione.json", "richiesta-di-arresto.txt"
INTESTAZIONE = "X-Firma"  # solo chi può leggere la cartella dei dati conosce la firma
firma = ""  # quella di questo programma, se è avviato


def _insisti(operazione, *argomenti):
    """Su Windows un file non si sostituisce mentre un altro programma lo sta leggendo: dura un attimo, si riprova."""
    for _ in range(40):
        try:
            return operazione(*argomenti)
        except PermissionError:
            time.sleep(0.05)
    return operazione(*argomenti)


def scrivi(file, testo):
    """Sostituisce il file in un colpo solo. Lo può leggere solo questo utente."""
    provvisorio = file.with_name(f"{file.name}.{secrets.token_hex(4)}")
    with open(os.open(provvisorio, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(testo)
    _insisti(os.replace, provvisorio, file)


def leggi(cartella):
    try:
        dati = json.loads((Path(cartella) / FILE).read_text(encoding="utf-8"))
        return dati if isinstance(dati, dict) and {"firma", "indirizzo", "porta", "https"} <= dati.keys() else None
    except (OSError, ValueError):
        return None


def segna_avvio(cartella, **dati):
    global firma
    firma = secrets.token_urlsafe(24)
    scrivi(Path(cartella) / FILE, json.dumps({**dati, "firma": firma, "pid": os.getpid()}))


def segna_arresto(cartella):
    """Toglie i propri segni; quelli di un altro programma avviato nel frattempo restano."""
    if (leggi(cartella) or {}).get("firma") == firma:
        _insisti((Path(cartella) / FILE).unlink, True)
    if arresto_chiesto(cartella):
        _insisti((Path(cartella) / ARRESTO).unlink, True)


def chiedi_arresto(cartella, sua):
    scrivi(Path(cartella) / ARRESTO, sua)


def arresto_chiesto(cartella):
    try:
        return bool(firma) and (Path(cartella) / ARRESTO).read_text(encoding="utf-8") == firma
    except OSError:
        return False


def locale(indirizzo):
    return "127.0.0.1" if indirizzo in ("0.0.0.0", "", "localhost") else "::1" if indirizzo == "::" else indirizzo


def porta_occupata(indirizzo, porta, attesa=1.5):
    try:
        socket.create_connection((locale(indirizzo), porta), attesa).close()
        return True
    except OSError:
        return False


def pannello_aperto(cartella):
    """Porta e firma del pannello di controllo avviato da quella cartella, se risponde."""
    try:
        dati = json.loads((Path(cartella) / "dati" / "pannello.json").read_text(encoding="utf-8"))
        collegamento = http.client.HTTPConnection("127.0.0.1", dati["porta"], timeout=15)
        try:
            collegamento.request("GET", "/stato", headers={INTESTAZIONE: dati["firma"]})
            risposta = json.loads(collegamento.getresponse().read())
        finally:
            collegamento.close()
        if risposta.get("programma") == "pannello" and risposta["cartella"] == str(cartella):
            return dati
    except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
        pass


def interroga(info, attesa=3):
    """Chiede al programma avviato chi è. None se non risponde o se su quella porta c'è altro."""
    dove = locale(info["indirizzo"]), info["porta"]
    if info["https"]:
        # Il certificato è spesso quello proprio del programma: chi risponde si riconosce dalla firma.
        contesto = ssl.create_default_context()
        contesto.check_hostname, contesto.verify_mode = False, ssl.CERT_NONE
        collegamento = http.client.HTTPSConnection(*dove, timeout=attesa, context=contesto)
    else:
        collegamento = http.client.HTTPConnection(*dove, timeout=attesa)
    try:
        collegamento.request("GET", "/in-funzione/", headers={INTESTAZIONE: info["firma"], "Host": "127.0.0.1"})
        risposta = collegamento.getresponse()
        dati = json.loads(risposta.read(10000)) if risposta.status == 200 else None
        return dati if isinstance(dati, dict) and dati.get("programma") == "myprocessmaker" else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        collegamento.close()
