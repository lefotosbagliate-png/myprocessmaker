"""Come si leggono e si scrivono i dati, nella lingua di chi guarda. Gli importi si conservano in centesimi e le date in ISO."""

import re
from datetime import date, datetime
from functools import lru_cache
from typing import NamedTuple

from django.contrib.auth import get_user_model
from django.utils.dateformat import format as scrivi_data

from . import lingue
from .lingue import t


@lru_cache(maxsize=32)
def _forma_importo(decimali, migliaia):
    """Gli interi con o senza separatore, poi i decimali. Il punto e la virgola valgono comunque da decimali se non c'è ambiguità."""
    altro = "." if decimali == "," else ","
    gruppi = rf"\d{{1,3}}(?:{re.escape(migliaia)}\d{{3}})+|" if migliaia.strip() else ""
    return re.compile(rf"({gruppi}\d+)(?:{re.escape(decimali)}(\d{{1,2}}))?$|(\d+){re.escape(altro)}(\d{{1,2}})$")


def leggi_importo(testo):
    """Converte «1.234,56» in 123456, con i segni della lingua in cui è stato scritto. Solleva ValueError se non è chiaro."""
    formati = lingue.scrittura().formati
    trovato = _forma_importo(formati["decimali"], formati["migliaia"]).match(
        re.sub(r"\s", "", testo).replace(formati["valuta"].strip(), "").replace("€", ""))
    if not trovato:
        raise ValueError(testo)
    interi = re.sub(r"\D", "", trovato[1] or trovato[3])
    decimali = (trovato[2] or trovato[4] or "").ljust(2, "0")
    return int(interi) * 100 + int(decimali)


def scrivi_importo(centesimi):
    formati = lingue.adesso().formati
    interi, decimali = divmod(abs(centesimi), 100)
    return "-" * (centesimi < 0) + f"{interi:,}".replace(",", formati["migliaia"]) + f"{formati['decimali']}{decimali:02d}"


def con_valuta(centesimi):
    formati = lingue.adesso().formati
    if not formati["valuta_prima"]:
        return f"{scrivi_importo(centesimi)} {formati['valuta']}"
    spazio = " " * formati["valuta"][-1].isalpha()
    return "-" * (centesimi < 0) + formati["valuta"] + spazio + scrivi_importo(abs(centesimi))


def con_unita(voce, valore):
    """«3 giorni»: il numero resta quello, cambia solo il modo di scrivere l'unità."""
    return f"{valore} {lingue.unita(voce['unita'], valore)}" if voce.get("unita") else str(valore)


# --- date

def breve(giorno):
    return scrivi_data(giorno, lingue.adesso().formati["data_breve"])


def ora(momento):
    return scrivi_data(momento, lingue.adesso().formati["ora"])


def giorno(quando):
    formati = lingue.adesso().formati
    esteso = scrivi_data(quando, formati["data_lunga"])
    return esteso.lower() if formati["mesi_minuscoli"] else esteso


def giorno_ora(quando):
    return f"{giorno(quando)}, {ora(quando)}"


def breve_ora(quando):
    return f"{breve(quando)} {ora(quando)}"


# --- dati delle richieste

def leggibile(voce, valore):
    """Il valore di un campo come lo legge una persona."""
    if valore in (None, ""):
        return ""
    match voce["tipo"]:
        case "importo":
            return con_valuta(valore)
        case "numero":
            return con_unita(voce, valore)
        case "data":
            return breve(date.fromisoformat(valore))
        case "scelta":
            return dict(voce["scelte"]).get(valore, valore)
        case "casella":
            return t("Sì") if valore else t("No")
        case "persona":
            return nome_persona(valore)
    return str(valore)


def nome_persona(valore):
    """Di una persona nei dati c'è solo l'id: il nome è sempre quello di adesso."""
    trovata = get_user_model().objects.filter(pk=valore).first() if type(valore) is int else None
    return (trovata.get_full_name() or trovata.username) if trovata else t("(utente {valore}, non esiste più)", valore=valore)


def come_si_legge(valore):
    """Una data o un momento già letti dall'archivio."""
    return breve_ora(valore) if isinstance(valore, datetime) else breve(valore)


class ValoreTabella(NamedTuple):
    """Una tabella compilata, già in forma di testo."""

    colonne: list  # coppie (etichetta, va allineata a destra)
    righe: list
    totali: list  # vuoto se nessuna colonna ha il totale


def leggi_tabella(voce, righe):
    colonne = voce["colonne"]
    totali = []
    if any(c.get("totale") and c["tipo"] in ("numero", "importo") for c in colonne):
        totali = [leggibile(c, somma(c, righe)) if c.get("totale") and c["tipo"] in ("numero", "importo") else ""
                  for c in colonne]
    return ValoreTabella(
        [(c["etichetta"], c["tipo"] in ("numero", "importo")) for c in colonne],
        [[leggibile(c, riga.get(c["nome"])) for c in colonne] for riga in righe or []], totali)


def somma(colonna, righe):
    return sum(riga.get(colonna["nome"]) or 0 for riga in righe or [])
