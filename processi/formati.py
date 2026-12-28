"""Come si leggono e si scrivono i dati. Gli importi si conservano in centesimi."""

import re
from datetime import date
from typing import NamedTuple

FORMATO_IMPORTO = re.compile(r"(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?$|(\d+)\.(\d{1,2})$")


def leggi_importo(testo):
    """Converte «1.234,56» in 123456. Solleva ValueError se non è chiaro."""
    trovato = FORMATO_IMPORTO.match(re.sub(r"[\s€]", "", testo))
    if not trovato:
        raise ValueError(testo)
    interi = (trovato[1] or trovato[3]).replace(".", "")
    decimali = (trovato[2] or trovato[4] or "").ljust(2, "0")
    return int(interi) * 100 + int(decimali)


def scrivi_importo(centesimi):
    interi, decimali = divmod(abs(centesimi), 100)
    return "-" * (centesimi < 0) + f"{interi:,}".replace(",", ".") + f",{decimali:02d}"


def leggibile(voce, valore):
    """Il valore di un campo come lo legge una persona."""
    if valore in (None, ""):
        return ""
    match voce["tipo"]:
        case "importo":
            return f"{scrivi_importo(valore)} €"
        case "data":
            return date.fromisoformat(valore).strftime("%d/%m/%Y")
        case "scelta":
            return dict(voce["scelte"]).get(valore, valore)
        case "casella":
            return "Sì" if valore else "No"
    return str(valore)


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
