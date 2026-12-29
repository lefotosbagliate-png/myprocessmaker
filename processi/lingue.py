"""Le lingue del programma: testi, date, numeri, valuta e unità di misura.

I testi si scrivono in italiano nel codice e si traducono cercandoli in una tabella. Quelle fornite sono in `traduzioni/`; le
modifiche fatte in Amministrazione stanno nella cartella dei dati, in `lingue/`, così un aggiornamento non le tocca e finiscono
nelle copie di sicurezza. Dove manca la traduzione resta l'italiano.

Una traduzione può arrivare da un file scritto da altri. Per questo deve contenere gli stessi segnaposto e gli stessi tag HTML
del testo italiano, e niente altro che somigli a codice: chi non rispetta la regola viene ignorato.

Usa solo la libreria di base di Python, perché serve anche al pannello di controllo.
"""

import configparser
import hashlib
import html
import json
import os
import re
import threading
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import in_funzione

BASE = Path(__file__).resolve().parent.parent
FORNITE = Path(__file__).resolve().parent / "traduzioni"
ITALIANO = "it"
FORMATI = {  # quelli italiani; le date hanno la forma dei template di Django
    "data_breve": "d/m/Y", "data_lunga": "j F Y", "ora": "H:i", "mesi_minuscoli": True,
    "decimali": ",", "migliaia": ".", "valuta": "€", "valuta_prima": False,
    # Codice che resta nei moduli -> come si scrive. La barra divide singolare e plurale.
    "unita": {
        "giorni": "giorno|giorni", "ore": "ora|ore", "minuti": "minuto|minuti", "settimane": "settimana|settimane", "mesi": "mese|mesi",
        "anni": "anno|anni", "pezzi": "pezzo|pezzi", "persone": "persona|persone", "copie": "copia|copie", "pagine": "pagina|pagine",
        "km": "km", "m": "m", "cm": "cm", "mm": "mm", "m2": "m²", "m3": "m³", "ha": "ha", "l": "l", "kg": "kg", "g": "g", "t": "t",
        "kwh": "kWh", "percento": "%",
    },
}
CODICE = re.compile(r"[a-z]{2,3}(-([a-z]{2}|[a-z]{4}|[0-9]{3}))?")  # it, en, pt-br
SEGNO = re.compile(r"\{\w+\}|%\(\w+\)s|%[A-Z]+%|</?\w+>")
UNITA = re.compile(r"[a-z0-9_]{1,20}")
SCRITTA = re.compile(r"[^<>&\"{}|\[\];]{1,20}(\|[^<>&\"{}|\[\];]{1,20})?")
MASSIMO = 20000  # caratteri di una traduzione

_mio = threading.local()
_carte = {}  # (cartella, codice) -> (che cosa si è letto, Lingua)


class LinguaNonValida(Exception):
    """Il messaggio si traduce quando si legge, perché può nascere mentre una lingua si sta ancora caricando."""

    def __init__(self, testo, **valori):
        super().__init__(testo)
        self.testo, self.valori = testo, valori

    def __str__(self):
        return t(self.testo, **self.valori)


# --- segnaposto

def segni(testo):
    return Counter(SEGNO.findall(testo))


def difetto(originale, traduzione):
    """Perché questa traduzione non si può usare, come LinguaNonValida; None se va bene."""
    if not isinstance(traduzione, str) or len(traduzione) > MASSIMO:
        return LinguaNonValida("Non è un testo, o è troppo lungo.")
    attesi, trovati = segni(originale), segni(traduzione)
    if attesi != trovati:
        return LinguaNonValida("Deve contenere gli stessi segnaposto dell'originale. Controlla: {segni}",
                               segni=" ".join([*(attesi - trovati), *(trovati - attesi)]))
    aperti = []
    for tag in re.findall(r"</?\w+>", traduzione):
        if tag[1] != "/":
            aperti.append(tag[1:])
        elif not aperti or aperti.pop() != tag[2:]:
            return LinguaNonValida("I tag come <1> e </1> si aprono e si chiudono nell'ordine giusto.")
    resto, resto_originale = SEGNO.sub("", traduzione), SEGNO.sub("", originale)
    for segno in "<>{}":
        if segno in resto and segno not in resto_originale:
            return LinguaNonValida("Contiene «{segno}», che nell'originale non c'è.", segno=segno)
    return None


def con_gli_spazi(originale, traduzione):
    """Gli spazi all'inizio e alla fine uniscono due pezzi di frase: restano quelli dell'originale."""
    corpo = originale.strip()
    return originale.replace(corpo, "\0", 1).replace("\0", traduzione.strip()) if corpo else traduzione


def controlla_formati(formati):
    """I formati riconosciuti e corretti. Solleva LinguaNonValida."""
    if not isinstance(formati, dict):
        raise LinguaNonValida("I formati non sono validi.")
    puliti = {}
    for nome, valore in formati.items():
        if nome not in FORMATI:
            raise LinguaNonValida("Formato sconosciuto: {nome}", nome=str(nome)[:50])
        if type(valore) is not type(FORMATI[nome]):
            raise LinguaNonValida("Il formato «{nome}» non è valido.", nome=nome)
        if nome in ("data_breve", "data_lunga", "ora"):
            # Lettere dei template di Django ammesse: giorno, mese e anno, ore e minuti.
            giuste = "HGhgisAaP" if nome == "ora" else "djDlmnbMFNyYS"
            lettere = set(re.findall(r"[A-Za-z]", re.sub(r"\\.", "", valore)))
            if not 0 < len(valore) <= 30 or lettere - set(giuste) or not lettere or re.search(r"[<>&\"'{}]", valore):
                raise LinguaNonValida("Il formato «{nome}» può usare solo queste lettere: {lettere}", nome=nome, lettere=" ".join(giuste))
            if nome != "ora" and not (lettere & set("yY") and lettere & set("dj") and lettere & set("mnbMFN")):
                raise LinguaNonValida("Il formato «{nome}» deve contenere giorno, mese e anno.", nome=nome)
        if nome in ("decimali", "migliaia") and valore not in ((",", ".") if nome == "decimali" else (",", ".", " ", "'", "’", "")):
            raise LinguaNonValida("Decimali: virgola o punto. Migliaia: virgola, punto, spazio, apostrofo o niente.")
        if nome == "valuta":
            valore = valore.strip()
            if not 0 < len(valore) <= 8 or re.search(r"[<>&\"{}\d.,\-\[\];]", valore):
                raise LinguaNonValida("La valuta è un simbolo o una sigla, al massimo 8 caratteri, senza numeri e punteggiatura.")
        if nome == "unita":
            valore = {str(c).strip(): v.strip() if isinstance(v, str) else v for c, v in valore.items()}
            for codice, scritta in valore.items():
                if not isinstance(scritta, str) or not UNITA.fullmatch(codice) or not SCRITTA.fullmatch(scritta):
                    raise LinguaNonValida("L'unità «{codice}» non è valida: il codice ha solo lettere minuscole e numeri, la scritta al massimo "
                                          "20 caratteri per il singolare e 20 per il plurale.", codice=codice[:20])
        puliti[nome] = valore
    insieme = {**FORMATI, **puliti}
    if insieme["decimali"] == insieme["migliaia"]:
        raise LinguaNonValida("Il segno dei decimali e quello delle migliaia devono essere diversi.")
    return puliti


# --- caricamento

class Lingua:
    def __init__(self, codice, nome, formati, testi, attiva=True, fornita=False, modifiche=None):
        self.codice, self.nome, self.testi, self.attiva, self.fornita = codice, nome, testi, attiva, fornita
        self.formati = {**FORMATI, **formati, "unita": {**FORMATI["unita"], **formati.get("unita", {})}}
        self.modifiche = modifiche or {}  # quello che è scritto nella cartella dei dati
        self.modelli = {}  # i modelli HTML già tradotti

    def cerca(self, testo):
        """Dopo «¦» c'è una nota per chi traduce, quando la stessa parola italiana ha più traduzioni: «attività¦plurale»."""
        return self.testi.get(testo) or testo.partition("¦")[0]


def cartella_dei_dati():
    if "DJANGO_SETTINGS_MODULE" in os.environ:
        from django.conf import settings
        if settings.configured:  # non lo è mentre si leggono le impostazioni
            return Path(settings.DATI_DIR)
    return BASE / "dati"


def _leggi(file):
    try:
        dati = json.loads(file.read_text(encoding="utf-8-sig"))
        return dati if isinstance(dati, dict) else {}
    except (OSError, ValueError):
        return {}


def _data(file):
    try:
        stato = file.stat()
        return stato.st_mtime_ns, stato.st_size
    except OSError:
        return None


def lingua(codice, cartella=None):
    """La lingua con quel codice, oppure None. Si rilegge da sola quando i file cambiano."""
    if not isinstance(codice, str) or not CODICE.fullmatch(codice):
        return None
    cartella = Path(cartella or cartella_dei_dati()) / "lingue"
    di_serie, nostra = FORNITE / f"{codice}.json", cartella / f"{codice}.json"
    segno = _data(di_serie), _data(nostra)
    pronta = _carte.get((cartella, codice))
    if pronta and pronta[0] == segno:
        return pronta[1]
    if segno == (None, None) and codice != ITALIANO:
        return None
    base, sopra = _leggi(di_serie), _leggi(nostra)
    testi = {}
    for origine in (base, sopra):
        for originale, traduzione in (origine.get("testi") or {}).items():
            if traduzione and not difetto(originale, traduzione):
                testi[originale] = con_gli_spazi(originale, traduzione)
    formati = {}
    for origine in (base, sopra):
        try:
            nuovi = controlla_formati({**formati, **(origine.get("formati") or {})})
            nuovi["unita"] = {**formati.get("unita", {}), **nuovi.get("unita", {})}
            formati = nuovi
        except LinguaNonValida:
            pass
    nome = str(sopra.get("nome") or base.get("nome") or ("Italiano" if codice == ITALIANO else codice))[:50]
    esito = Lingua(codice, nome, formati, testi, sopra.get("attiva", True) is not False or codice == ITALIANO, bool(base) or codice == ITALIANO, sopra)
    _carte[cartella, codice] = segno, esito
    return esito


def impronta(codice):
    """Cambia quando cambiano i testi o i formati di quella lingua, o la lingua predefinita."""
    parti = [_carte.get((cartella_dei_dati() / "lingue", c), ("",))[0] for c in (codice, predefinita())]
    return hashlib.sha256(repr((parti, predefinita())).encode()).hexdigest()[:12]


def elenco_testi():
    """I testi italiani da tradurre, per parte del programma. L'elenco lo scrive `manage.py testi`."""
    segno = _data(FORNITE / "testi.json")
    if _carte.get("testi", (None,))[0] != segno:
        _carte["testi"] = segno, _leggi(FORNITE / "testi.json")
    return _carte["testi"][1]


def tutte(cartella=None):
    """Tutte le lingue, l'italiano per primo."""
    qui = Path(cartella or cartella_dei_dati()) / "lingue"
    codici = {f.stem for d in (FORNITE, qui) if d.is_dir() for f in d.glob("*.json") if CODICE.fullmatch(f.stem)} - {ITALIANO, "testi"}
    trovate = [lingua(c, cartella) for c in (ITALIANO, *sorted(codici))]
    return [x for x in trovate if x]


def attive(cartella=None):
    return [x for x in tutte(cartella) if x.attiva]


def predefinita(cartella=None):
    """Il codice scelto dal pannello di controllo, scritto in impostazioni.ini."""
    file = BASE / "impostazioni.ini"
    segno = _data(file)
    if _carte.get("predefinita", (None,))[0] != (segno,):
        ini = configparser.ConfigParser(interpolation=None)
        try:
            ini.read(file, encoding="utf-8-sig")
            codice = ini.get("lingua", "predefinita", fallback=ITALIANO).strip().lower()
        except (configparser.Error, OSError, ValueError):
            codice = ITALIANO
        _carte["predefinita"] = (segno,), codice
    scelta = lingua(_carte["predefinita"][1], cartella)
    return scelta.codice if scelta and scelta.attiva else ITALIANO


# --- modifiche fatte da chi amministra
#
# Nella cartella dei dati si scrive solo ciò che è diverso da quello fornito: così le traduzioni migliorate da un aggiornamento arrivano
# anche a chi ne ha cambiate altre.

_una_alla_volta = threading.RLock()


def fornite(codice):
    """Le traduzioni che arrivano con il programma."""
    return _leggi(FORNITE / f"{codice}.json").get("testi") or {}


def tutti_i_testi():
    return list(dict.fromkeys(x for parte in elenco_testi().values() for x in parte))


def salva(codice, nome=None, attiva=None, formati=None, testi=None):
    """Aggiunge modifiche a una lingua, o la crea. Un testo vuoto, o uguale a quello fornito, torna quello fornito."""
    if not CODICE.fullmatch(codice) or codice == "testi":
        raise LinguaNonValida("Il codice della lingua non è valido: scrivi per esempio fr, de oppure pt-br.")
    if attiva is False and codice in (ITALIANO, predefinita()):
        raise LinguaNonValida("L'italiano e la lingua predefinita restano sempre attivi.")
    if nome is not None:
        nome = " ".join(nome.split())[:50]
        if not nome or re.search(r"[<>&\"{}]", nome):
            raise LinguaNonValida("Scrivi il nome della lingua, per esempio Français.")
    for originale, traduzione in (testi or {}).items():
        if traduzione and (problema := difetto(originale, traduzione)):
            raise problema
    with _una_alla_volta:
        file, fornita = cartella_dei_dati() / "lingue" / f"{codice}.json", _leggi(FORNITE / f"{codice}.json")
        nostra = _leggi(file)
        nostra = {"programma": "MyProcessMaker", "tipo": "lingua", "codice": codice, "nome": nostra.get("nome") or fornita.get("nome") or ("Italiano" if codice == ITALIANO else codice),
                  "attiva": nostra.get("attiva", True), "formati": nostra.get("formati") or {}, "testi": nostra.get("testi") or {}}
        if nome is not None:
            nostra["nome"] = nome
        if attiva is not None:
            nostra["attiva"] = attiva
        if formati is not None:
            di_partenza = {**FORMATI, **(fornita.get("formati") or {})}
            puliti = controlla_formati({**di_partenza, **formati})
            unita_note = {**FORMATI["unita"], **di_partenza["unita"]}
            diverse = {c: v for c, v in puliti.pop("unita").items() if unita_note.get(c) != v}
            nostra["formati"] = {n: v for n, v in puliti.items() if di_partenza[n] != v} | ({"unita": diverse} if diverse else {})
        for originale, traduzione in (testi or {}).items():
            traduzione = con_gli_spazi(originale, traduzione) if traduzione.strip() else ""
            if traduzione and traduzione != ((fornita.get("testi") or {}).get(originale) or (originale if codice == ITALIANO else None)):
                nostra["testi"][originale] = traduzione
            else:
                nostra["testi"].pop(originale, None)
        file.parent.mkdir(parents=True, exist_ok=True)
        in_funzione.scrivi(file, json.dumps(nostra, ensure_ascii=False, indent=1) + "\n")
        _carte.pop((file.parent, codice), None)
        return lingua(codice)


def da_esportare(scelta):
    """Il file completo di una lingua. I testi che mancano sono vuoti: basta riempirli e importarlo di nuovo."""
    return {"programma": "MyProcessMaker", "tipo": "lingua", "codice": scelta.codice, "nome": scelta.nome, "formati": scelta.formati,
            "testi": {x: scelta.testi.get(x, "") for x in tutti_i_testi()}}


def importa(contenuto):
    """Importa un file di lingua. Restituisce la lingua, quanti testi sono entrati, quelli scartati con il motivo e quanti non servono."""
    try:
        dati = json.loads(contenuto.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise LinguaNonValida("Il file non è un file di lingua: deve essere in formato JSON.") from None
    if not isinstance(dati, dict) or dati.get("tipo") != "lingua" or not isinstance(dati.get("codice"), str) \
            or not isinstance(dati.get("testi", {}), dict) or not isinstance(dati.get("nome", ""), str):
        raise LinguaNonValida("Il file non è un file di lingua di MyProcessMaker. Per averne uno di partenza usa «Esporta».")
    noti, buoni, scartati, estranei = set(tutti_i_testi()), {}, [], 0
    for originale, traduzione in dati.get("testi", {}).items():
        if originale not in noti:
            estranei += 1
        elif problema := difetto(originale, traduzione):
            scartati += [(originale, problema)] if traduzione else []
        elif traduzione:
            buoni[originale] = traduzione
    with _una_alla_volta:
        prima = cartella_dei_dati() / "lingue" / f"{dati['codice']}.json"
        if CODICE.fullmatch(dati["codice"]) and prima.is_file():  # l'importazione può cambiare molto lavoro già fatto
            in_funzione.scrivi(prima.with_name(f"{dati['codice']}-fino-al-{datetime.now():%Y-%m-%d-%H%M%S}.json"), prima.read_text(encoding="utf-8-sig"))
        nuova = salva(dati["codice"], nome=dati.get("nome") or None, formati=controlla_formati(dati.get("formati", {})), testi=buoni)
    return nuova, len(buoni), scartati, estranei


# --- lingua in uso

def adesso():
    """La lingua di chi sta usando il programma; fuori da una pagina, quella predefinita."""
    return getattr(_mio, "lingua", None) or lingua(predefinita())


def usa(codice):
    """Da qui in poi, in questo filo, si parla questa lingua. Con None torna quella predefinita."""
    scelta = lingua(codice) if codice else None
    _mio.lingua = scelta
    if "DJANGO_SETTINGS_MODULE" in os.environ:
        from django.utils import translation
        translation.activate((scelta or lingua(predefinita())).codice)


def scrittura():
    """La lingua in cui sono scritti i numeri che arrivano da un modulo: quella con cui è stato mostrato."""
    return getattr(_mio, "scrittura", None) or adesso()


@contextmanager
def scritto_in(codice):
    _mio.scrittura = lingua(codice)
    try:
        yield
    finally:
        _mio.scrittura = None


def scritta_intera(codice):
    """«giorno|giorni»: nella lingua in uso, altrimenti in quella predefinita, in italiano o com'è."""
    if not codice:
        return ""
    return next((x.formati["unita"][codice] for x in (adesso(), lingua(predefinita()), lingua(ITALIANO)) if codice in x.formati["unita"]), codice)


def unita(codice, quante=2):
    uno, _, tanti = scritta_intera(codice).partition("|")
    return uno if quante in (1, -1) else tanti or uno


def tutte_le_unita():
    """Quelle da proporre a chi disegna un modulo, con il plurale della lingua in uso."""
    codici = dict.fromkeys(c for x in (lingua(ITALIANO), lingua(predefinita()), adesso()) for c in x.formati["unita"])
    return [(c, unita(c)) for c in codici]


@contextmanager
def in_lingua(codice=None):
    """Per ciò che resta scritto, come documenti ed email: di solito nella lingua predefinita, non in quella di chi preme il pulsante."""
    prima = getattr(_mio, "lingua", None)
    usa(codice or predefinita())
    try:
        yield
    finally:
        usa(prima.codice if prima else None)


def t(testo, **valori):
    """Traduce un testo italiano e ci mette i valori: t("Mancano {n} file", n=3)."""
    tradotto = adesso().cerca(testo)
    if valori:
        tradotto = re.sub(r"\{(\w+)\}", lambda m: str(valori[m[1]]) if m[1] in valori else m[0], tradotto)
    return tradotto


def da_tradurre(testo):
    """Segnala un testo che si traduce più tardi, dove si mostra."""
    return testo


def tl(testo):
    """Come `t`, ma traduce solo quando il testo si legge: per i modelli e per tutto ciò che nasce all'avvio."""
    from django.utils.functional import lazy
    return lazy(t, str)(testo)


# --- modelli HTML
#
# Un modello HTML si traduce prima di compilarlo, frase per frase. Nella frase che legge chi traduce, i valori diventano {nome} e i
# tag con attributi <1>…</1>: nessun pezzo di codice passa per un file di lingua.

IN_LINEA = set("a abbr b code em i kbd strong small span".split())
ATTRIBUTI = re.compile(r'(?<=[\s"\'}])(aria-label|title|placeholder|alt|data-testo)="([^"]*)"')
_CODICE, _VALORE = r"\{% block classe %\}.*?\{% endblock %\}|\{%.*?%\}|\{#.*?#\}", r"\{\{.*?\}\}"
_TAG = (r"<!--.*?-->|<!DOCTYPE[^>]*>|<script\b.*?</script>|<style\b.*?</style>"
        rf"|</?[a-zA-Z](?:{_CODICE}|{_VALORE}|[^<>])*>")
_PEZZI = re.compile(f"({_CODICE}|{_VALORE}|{_TAG})", re.DOTALL | re.IGNORECASE)
_LETTERE = re.compile(r"[^\W\d_]{2}")


class _Nodo:
    """Un elemento in linea con quello che contiene; un testo o un valore se `tag` è vuoto."""

    def __init__(self, tag="", testo=""):
        self.tag, self.testo, self.figli, self.fine = tag, testo, [], ""

    def intero(self):
        return self.tag + self.testo + "".join(f.intero() for f in self.figli) + self.fine


def _in_nodi(pezzi):
    """I pezzi di una frase, annidati. Un tag aperto o chiuso altrove divide la frase: se ne fanno più gruppi."""
    gruppi, aperti = [[]], []

    def dentro():
        return aperti[-1].figli if aperti else gruppi[-1]
    for pezzo in pezzi:
        if pezzo.startswith("</"):
            if aperti:
                aperti.pop().fine = pezzo
            else:
                gruppi += [pezzo, []]
        elif pezzo.startswith("<"):
            nodo = _Nodo(pezzo)
            dentro().append(nodo)
            aperti.append(nodo)
        elif pezzo:
            dentro().append(_Nodo(testo=pezzo))
    if aperti:  # non si chiude qui: il tag resta fuori, e quello che contiene è un'altra frase
        orfano = aperti[0]
        gruppi[-1].remove(orfano)
        resto = [orfano.tag, *_in_nodi_di(orfano.figli)]
        gruppi += resto
    return gruppi


def _in_nodi_di(figli):
    pezzi = [p for f in figli for p in _PEZZI.split(f.intero())]
    return _in_nodi(pezzi)


def _forma(nodi, segnaposto):
    """La frase da tradurre. In `segnaposto` finisce il codice che sta dietro a ogni segno."""
    esito = []
    for nodo in nodi:
        if not nodo.tag:
            if nodo.testo.startswith("{{"):
                nome = re.match(r"\{\{\s*([\w.]+)", nodo.testo)
                base = nome = (nome[1].split(".")[-1] if nome else "valore")
                n = 1
                while segnaposto.get("{%s}" % nome, nodo.testo) != nodo.testo:
                    n += 1
                    nome = f"{base}{n}"
                segnaposto["{%s}" % nome] = nodo.testo
                esito.append("{%s}" % nome)
            else:
                esito.append(re.sub(r"\s*\n\s*", " ", html.unescape(nodo.testo)))
            continue
        semplice = re.fullmatch(r"<(\w+)>", nodo.tag)
        nome = semplice[1] if semplice else str(1 + sum(k[1:-1].isdigit() for k in segnaposto if k[0] == "<" and k[1] != "/"))
        segnaposto[f"<{nome}>"], segnaposto[f"</{nome}>"] = nodo.tag, nodo.fine
        esito += [f"<{nome}>", _forma(nodo.figli, segnaposto), f"</{nome}>"]
    return "".join(esito)


def _nell_html(testo, segnaposto, nell_attributo=False):
    """Una traduzione, pronta per il modello: fuori dai segnaposto non resta niente che si possa eseguire."""
    pezzi = re.split(r"(\{\w+\}|</?\w+>)", testo)
    return "".join(segnaposto.get(p, "") if n % 2 else html.escape(p, quote=nell_attributo) for n, p in enumerate(pezzi))


def attraversa(sorgente, traduci):
    """Riscrive un modello HTML passando a `traduci` ogni frase e ogni attributo che si legge; None lascia quello che c'è."""
    def attributi(tag):
        def uno(trovato):
            if "{%" in trovato[2] or not _LETTERE.search(re.sub(_VALORE, "", trovato[2])):
                return trovato[0]
            segnaposto = {}
            forma = _forma([_Nodo(testo=p) for p in re.split(f"({_VALORE})", trovato[2]) if p], segnaposto)
            nuovo = traduci(forma)
            return trovato[0] if nuovo is None else f'{trovato[1]}="{_nell_html(nuovo, segnaposto, True)}"'
        return tag if re.match(r"<(script|style|!)", tag, re.IGNORECASE) else ATTRIBUTI.sub(uno, tag)

    def con_attributi(nodi):
        for nodo in nodi:
            nodo.tag = nodo.tag and attributi(nodo.tag)
            con_attributi(nodo.figli)

    def frase(nodi):
        while nodi and not nodi[0].tag and not nodi[0].testo.strip():
            return nodi[0].testo + frase(nodi[1:])
        fine = ""
        while nodi and not nodi[-1].tag and not nodi[-1].testo.strip():
            fine, nodi = nodi[-1].testo + fine, nodi[:-1]
        if not nodi:
            return fine
        if not any(not n.tag and not n.testo.startswith("{{") and _LETTERE.search(html.unescape(n.testo)) for n in nodi):
            return "".join(n.tag + frase(n.figli) + n.fine if n.tag else n.testo for n in nodi) + fine
        prima = dopo = ""
        if not nodi[0].tag:
            testo = nodi[0].testo
            prima, nodi[0].testo = testo[:len(testo) - len(testo.lstrip())], testo.lstrip()
        if not nodi[-1].tag:
            testo = nodi[-1].testo
            dopo, nodi[-1].testo = testo[len(testo.rstrip()):], testo.rstrip()
        segnaposto = {}
        forma = _forma(nodi, segnaposto)
        nuovo = traduci(forma)
        return prima + ("".join(n.intero() for n in nodi) if nuovo is None else _nell_html(nuovo, segnaposto)) + dopo + fine

    esito, in_corso = [], []

    def chiudi():
        for gruppo in _in_nodi(in_corso):
            if isinstance(gruppo, str):
                esito.append(attributi(gruppo))
            else:
                con_attributi(gruppo)
                esito.append(frase(gruppo))
        in_corso.clear()
    for pezzo in _PEZZI.split(sorgente):
        nome = re.match(r"</?(\w+)", pezzo)
        if pezzo.startswith(("{%", "{#", "<!")) or (nome and nome[1].lower() not in IN_LINEA):
            chiudi()
            esito.append(attributi(pezzo) if nome else pezzo)
        else:
            in_corso.append(pezzo)
    chiudi()
    return "".join(esito)


def traduci_modello(sorgente, scelta=None):
    scelta = scelta or adesso()
    return attraversa(sorgente, scelta.testi.get) if scelta.testi else sorgente


def frasi(sorgente):
    """Le frasi da tradurre di un modello HTML."""
    trovate = []
    attraversa(sorgente, trovate.append)
    return trovate
