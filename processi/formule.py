"""Formule dei campi calcolati, come «quantita * prezzo» o «al - dal + 1».

Una formula diventa un albero di dizionari che calcolano allo stesso modo questo modulo, quando si salva, e
`calcoli.js`, mentre si compila. Non si esegue mai codice: si accettano solo campi, valori, + - * / e parentesi.

Ogni valore ha un genere: n numero, e euro, d data (in giorni dal 1970), t testo.
"""

import ast
import re
from datetime import date, timedelta
from fractions import Fraction
from math import floor

from .formati import breve, con_valuta, leggibile
from .lingue import adesso, in_lingua, t

GENERI = {"numero": "n", "importo": "e", "data": "d", "testo": "t", "testo_lungo": "t", "email": "t", "lista": "t", "scelta": "t", "persona": "t"}
RISULTATI = {"numero": "ne", "importo": "ne", "data": "d", "testo": "nedt"}
SEGNI = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}
INIZIO = date(1970, 1, 1)
MASSIMO = 10**15
TRA_VIRGOLETTE = re.compile(r"""("[^"]*"|'[^']*')""")


class FormulaNonValida(ValueError):
    pass


class RisultatoTroppoGrande(ValueError):
    pass


def _normale(testo):
    """Accetta anche la scrittura comune: 0,22 oppure 22%, ×, ÷ e €."""
    parti = TRA_VIRGOLETTE.split(testo)
    for i in range(0, len(parti), 2):
        parte = parti[i].translate({ord("×"): "*", ord("÷"): "/", ord("−"): "-", ord("–"): "-", ord("€"): " ", ord("\n"): " "})
        parte = re.sub(r"(?<![\w.,])(\d+),(\d+)(?![\w.,])", r"\1.\2", parte)
        parti[i] = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)\s*%(?!\s*[\w(])", r"(\1/100)", parte)
    return "".join(parti).strip()


def _leggi(testo):
    if not isinstance(testo, str) or not testo.strip():
        raise FormulaNonValida(t("manca la formula"))
    if len(testo) > 500:
        raise FormulaNonValida(t("la formula è troppo lunga"))
    try:
        return ast.parse(_normale(testo), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise FormulaNonValida(t("la formula non è completa o contiene un errore di scrittura")) from None


def nomi(testo):
    """I campi usati. Una formula non valida non ne ha."""
    try:
        return {n.id for n in ast.walk(_leggi(testo)) if isinstance(n, ast.Name)}
    except FormulaNonValida:
        return set()


def cambia_nomi(testo, nuovi):
    """La stessa formula con altri nomi al posto di alcuni. Le parti tra virgolette restano com'erano."""
    parti = TRA_VIRGOLETTE.split(testo)
    for i in range(0, len(parti), 2):
        parti[i] = re.sub(r"[A-Za-z_]\w*", lambda m: nuovi.get(m[0], m[0]), parti[i])
    return "".join(parti)


def albero(testo, voci, valori=None):
    """Controlla la formula. `voci` sono i campi per nome; quelli in `valori` diventano valori fissi."""
    return _nodo(_leggi(testo), voci, valori or {})


def _nodo(nodo, voci, valori):
    if isinstance(nodo, ast.Name):
        voce = voci.get(nodo.id)
        if voce is None:
            raise FormulaNonValida(t("«{id}» non è il nome di un campo che si può usare qui", id=nodo.id))
        genere = GENERI.get(voce["tipo"])
        if genere is None:
            raise FormulaNonValida(t("«{etichetta}» non si può usare in una formula", etichetta=voce['etichetta']) + (
                t(": usa il totale di una sua colonna") if voce["tipo"] == "tabella" else ""))
        if nodo.id in valori:
            valore = _entra(voce, valori[nodo.id])
            return {"v": str(valore) if isinstance(valore, Fraction) else valore, "k": genere}
        return {"c": nodo.id, "k": genere}
    if isinstance(nodo, ast.Constant) and type(nodo.value) in (int, float):
        if not nodo.value < MASSIMO:
            raise FormulaNonValida(t("un numero è troppo grande"))
        return {"v": repr(nodo.value), "k": "n"}
    if isinstance(nodo, ast.Constant) and type(nodo.value) is str:
        return {"v": nodo.value, "k": "t"}
    if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.op, ast.USub):
        nodo = ast.BinOp(ast.Constant(0), ast.Sub(), nodo.operand)
    if not isinstance(nodo, ast.BinOp) or type(nodo.op) not in SEGNI:
        raise FormulaNonValida(t("sono permessi solo campi, valori, + - * / e parentesi"))
    segno, a, b = SEGNI[type(nodo.op)], _nodo(nodo.left, voci, valori), _nodo(nodo.right, voci, valori)
    return {"o": segno, "a": a, "b": b, "k": _genere(segno, a["k"], b["k"])}


def _genere(segno, a, b):
    due = a + b
    if segno == "+" and "t" in due:
        return "t"
    if "t" in due:
        raise FormulaNonValida(t("con i testi si può usare solo +"))
    if "d" in due:
        if due == "dd" and segno == "-":
            return "n"
        if (due == "dn" and segno in "+-") or (due == "nd" and segno == "+"):
            return "d"
        raise FormulaNonValida(t("con le date si può solo fare la differenza, oppure aggiungere o togliere giorni"))
    if segno == "/" and due == "ee":
        return "n"
    return "e" if "e" in due else "n"


def controlla(voce, voci):
    """Restituisce True se il risultato c'è sempre, qualunque cosa si compili."""
    trovato = albero(voce["formula"], voci)
    if trovato["k"] not in RISULTATI[voce["tipo"]]:
        raise FormulaNonValida((t("la formula dà") + " ") + {"n": t("un numero"), "e": t("un importo"), "d": t("una data"), "t": t("un testo")}[trovato["k"]]
                               + t(", ma il risultato scelto è di un altro tipo"))
    return voce["tipo"] != "testo" and _sempre(trovato, voci)


def _sempre(nodo, voci):
    if "c" in nodo:
        voce = voci[nodo["c"]]
        if "formula" in voce:
            return _sempre(albero(voce["formula"], voci), voci)
        return nodo["k"] != "d" or bool(voce.get("obbligatorio"))
    if "o" not in nodo:
        return True
    divisore = nodo["o"] != "/" or ("v" in nodo["b"] and Fraction(nodo["b"]["v"]) != 0)
    return divisore and _sempre(nodo["a"], voci) and _sempre(nodo["b"], voci)


# --- calcolo

def _entra(voce, valore):
    """Un dato della richiesta nella forma usata dai calcoli. I numeri mancanti valgono zero."""
    genere = GENERI[voce["tipo"]]
    if genere == "t":
        return leggibile(voce, valore)
    if genere == "d":
        try:
            giorno = date.fromisoformat(valore) if isinstance(valore, str) else valore
            return (giorno - INIZIO).days if giorno else None
        except ValueError:
            return None
    if not isinstance(valore, int):
        return Fraction(0)
    return Fraction(valore, 100 if genere == "e" else 1)


def calcola(voce, voci, valori):
    """Il valore del campo calcolato, come se l'avesse scritto una persona; None se manca un dato indispensabile."""
    with in_lingua():  # un testo resta nei dati e può servire a una condizione: non dipende da chi compila
        genere, valore = _valuta(albero(voce["formula"], voci), voci, valori)
        if voce["tipo"] == "testo":
            return _testo(genere, valore).strip()[:5000] or None
    if valore is None:
        return None
    if voce["tipo"] == "data":
        try:
            return INIZIO + timedelta(days=floor(valore))
        except OverflowError:
            return None
    valore = _arrotonda(valore * (100 if voce["tipo"] == "importo" else 1))
    if abs(valore) >= MASSIMO:
        raise RisultatoTroppoGrande
    return valore


def _arrotonda(valore):
    intero = floor(abs(valore) + Fraction(1, 2))
    return -intero if valore < 0 else intero


def _testo(genere, valore):
    if valore is None:
        return ""
    if genere == "t":
        return valore
    if genere == "d":
        try:
            return breve(INIZIO + timedelta(days=floor(valore)))
        except OverflowError:
            return ""
    centesimi = _arrotonda(valore * 100)
    if genere == "e":
        return con_valuta(centesimi)
    interi, resto = divmod(abs(centesimi), 100)
    return "-" * (centesimi < 0) + str(interi) + (f"{adesso().formati['decimali']}{resto:02d}".rstrip("0") if resto else "")


def _valuta(nodo, voci, valori):
    """Coppia (genere, valore)."""
    genere = nodo["k"]
    if "c" in nodo:
        return genere, _entra(voci[nodo["c"]], valori.get(nodo["c"]))
    if "v" in nodo:
        return genere, nodo["v"] if genere == "t" else Fraction(nodo["v"])
    a, b = _valuta(nodo["a"], voci, valori), _valuta(nodo["b"], voci, valori)
    if genere == "t":
        return genere, _testo(*a) + _testo(*b)
    if a[1] is None or b[1] is None or (nodo["o"] == "/" and b[1] == 0):
        return genere, None
    match nodo["o"]:
        case "+":
            return genere, a[1] + b[1]
        case "-":
            return genere, a[1] - b[1]
        case "*":
            return genere, a[1] * b[1]
    return genere, Fraction(a[1]) / b[1]
