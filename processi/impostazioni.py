"""Legge e cambia impostazioni.ini senza toccare il resto del file: commenti, ordine e valori scritti a mano restano.

Usa solo la libreria di base di Python: serve a porte.py e al pannello di controllo, che funzionano senza le altre librerie.
"""

import configparser
import os
import re
import secrets
import socket
from datetime import datetime
from pathlib import Path

from . import in_funzione

from processi.lingue import t

FILE = "impostazioni.ini"
PORTE = {"programma": ("server", 8000), "pannello": ("pannello", 8008), "prova": ("prova", 8000)}  # sezione e valore iniziale
# Porte su cui i browser si rifiutano di aprire una pagina (https://fetch.spec.whatwg.org/#port-blocking).
VIETATE = {
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119,
    123, 135, 137, 139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563, 587, 601, 636, 989, 990,
    993, 995, 1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080}


class ErroreImpostazioni(Exception):
    pass


def _analizza(testo):
    ini = configparser.ConfigParser(interpolation=None)
    try:
        ini.read_string(testo)
    except configparser.Error as errore:
        raise ErroreImpostazioni(t("Non riesco a leggere {file}. {errore}", file=FILE, errore=errore)) from errore
    return ini


def leggi(cartella):
    file = Path(cartella) / FILE
    try:
        return _analizza(file.read_text(encoding="utf-8-sig") if file.exists() else "")
    except (OSError, UnicodeDecodeError) as errore:
        raise ErroreImpostazioni(t("Non riesco a leggere {file}. {errore}", file=FILE, errore=errore)) from errore


def _con(testo, sezione, chiave, valore):
    """Il testo con quel valore cambiato, o aggiunto se non c'era."""
    righe, dentro, inizio = testo.splitlines(), False, None
    for i, riga in enumerate(righe):
        if titolo := re.match(r"\[([^]]+)\]", riga.strip()):
            dentro = titolo[1] == sezione
            if dentro and inizio is None:
                inizio = i
        elif dentro and re.match(rf"{re.escape(chiave)}\s*[=:]", riga, re.IGNORECASE):
            fine = i + 1  # un valore può continuare sulle righe rientrate che seguono
            while fine < len(righe) and righe[fine][:1] in (" ", "\t") and righe[fine].strip():
                fine += 1
            righe[i:fine] = [f"{chiave} = {valore}"]
            break
    else:
        if inizio is None:
            righe += ([""] if righe and righe[-1].strip() else []) + [f"[{sezione}]"]
            inizio = len(righe) - 1
        righe.insert(inizio + 1, f"{chiave} = {valore}")
    return "\n".join(righe) + "\n"


def cambia(cartella, valori):
    """Scrive {(sezione, chiave): valore}. Il file di prima resta nella cartella dei dati. Restituisce il testo di prima, None se non c'era."""
    file = Path(cartella) / FILE
    leggi(cartella)
    prima = file.read_bytes() if file.exists() else None
    vecchio = prima.decode("utf-8-sig") if prima else ""
    nuovo = vecchio
    for (sezione, chiave), valore in valori.items():
        if "\n" in str(valore) or "\r" in str(valore):
            raise ErroreImpostazioni(t("Un valore non può andare a capo."))
        nuovo = _con(nuovo, sezione, chiave, valore)
    atteso = _analizza(vecchio)
    for (sezione, chiave), valore in valori.items():
        if not atteso.has_section(sezione):
            atteso.add_section(sezione)
        atteso.set(sezione, chiave, str(valore))
    letto = _analizza(nuovo)
    if {s: dict(letto[s]) for s in letto} != {s: dict(atteso[s]) for s in atteso}:
        raise ErroreImpostazioni(t("Non riesco a cambiare {file} in modo sicuro: modificalo a mano.", file=FILE))
    if prima is not None:
        dati = Path(cartella) / "dati"
        dati.mkdir(exist_ok=True)
        in_funzione.scrivi(dati / f"impostazioni-fino-al-{datetime.now():%Y-%m-%d-%H%M%S}-{secrets.token_hex(2)}.ini", vecchio)
    _sostituisci(file, ("\ufeff" if prima and prima.startswith(b"\xef\xbb\xbf") else "") + nuovo)
    return prima


def rimetti(cartella, prima):
    """Annulla `cambia`."""
    file = Path(cartella) / FILE
    if prima is None:
        _sostituisci(file, "")
    else:
        _sostituisci(file, prima.decode("utf-8"))


def _sostituisci(file, testo):
    modo = file.stat().st_mode & 0o777 if file.exists() else 0o600  # può contenere la password dell'archivio
    in_funzione.scrivi(file, testo)
    os.chmod(file, modo)


# --- cifratura

def cifratura_scelta(ini, dati):
    """Vero se si è scelta la modalità con certificato, per il programma e per il pannello. Senza una scelta non lo è nessuno dei due.

    Fino alla 1.14.0 in rete lo era sempre, senza scriverlo: chi ha già un certificato resta cifrato anche dopo l'aggiornamento.
    """
    scritto = ini.get("server", "https", fallback="").strip().lower()
    if not scritto:
        return bool(ini.get("server", "certificato", fallback="").strip()) or any(
            (Path(dati) / uno / "certificato.crt").exists() for uno in ("https", "pannello"))
    if scritto in ("yes", "true", "on", "1", "si", "sì"):
        return True
    if scritto in ("no", "false", "off", "0"):
        return False
    raise ErroreImpostazioni(t("In {file}, nella sezione [server], «https» può valere solo yes oppure no.", file=FILE))


def cifrato(ini, dati, in_rete):
    """Come risponderà il programma. Se non è una scelta scritta, vale solo quando è aperto alla rete, come prima."""
    return cifratura_scelta(ini, dati) and (in_rete or bool(ini.get("server", "https", fallback="").strip()))


# --- porte

def porta(ini, quale):
    sezione, predefinita = PORTE[quale]
    scritta = ini.get(sezione, "porta", fallback=str(predefinita))
    if not scritta.strip().isdecimal() or not 0 < int(scritta) < 65536:
        raise ErroreImpostazioni(t("In {file}, nella sezione [{sezione}], la porta «{scritta}» non è valida: correggila con porte.bat o "
                                   "porte.sh.", file=FILE, sezione=sezione, scritta=scritta))
    return int(scritta)


def problema(numero):
    """Perché quella porta non si può usare su questo computer, o una stringa vuota."""
    if numero in VIETATE:
        return t("I browser non aprono pagine sulla porta {numero}: scegline un'altra.", numero=numero)
    if in_funzione.porta_occupata("127.0.0.1", numero, 0.5):
        return t("La porta {numero} è già usata da un altro programma.", numero=numero)
    try:
        with socket.socket() as presa:
            if os.name == "nt":  # altrimenti Windows permette di dividerla con chi la usa già
                presa.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                presa.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            presa.bind(("0.0.0.0", numero))
    except PermissionError:
        return t("Il sistema non permette di usare la porta {numero}: scegline un'altra.", numero=numero)
    except OSError:
        return t("La porta {numero} è già usata da un altro programma.", numero=numero)
    return ""


def controlla(nuove, attuali, in_corso=()):
    """Il motivo per cui le porte scelte non vanno bene, o una stringa vuota. `in_corso`: quelle che i nostri programmi usano adesso."""
    for numero in nuove.values():
        if not 0 < numero < 65536:
            return t("Una porta è un numero tra 1 e 65535.")
    if nuove["pannello"] in (nuove["programma"], nuove["prova"]):
        return t("Il pannello non può usare la porta {pannello}, che serve al programma: devono essere diverse.", pannello=nuove['pannello'])
    for quale, numero in nuove.items():
        if numero != attuali.get(quale) and numero not in in_corso and (motivo := problema(numero)):
            return motivo
    return ""
