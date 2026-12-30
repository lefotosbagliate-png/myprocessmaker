"""Le richieste o le attività di un processo in una tabella, con i campi scelti da chi guarda, anche in Excel."""

import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime
from io import BytesIO
from typing import Any, NamedTuple

import xlsxwriter
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Prefetch
from django.http import HttpResponse, QueryDict
from django.shortcuts import render
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.text import get_valid_filename
from django.views.decorators.http import require_GET

from .definizione import ALLEGATI, nomi_compiti, totali, voci_dati
from .formati import breve, breve_ora, con_unita, con_valuta, leggi_tabella, nome_persona
from .lingue import adesso, t, tl, unita
from .models import Allegato, Attivita, Processo, Richiesta

RICHIESTE, TUTTE = "richieste", "attivita"
PER_PAGINA = 50
CAMPI_INIZIALI = 5
MAX_TESTO_EXCEL = 32_767
MAX_NUMERO_EXCEL = 10**15  # oltre, Excel perde le ultime cifre
CONTROLLO = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
A_DESTRA = {"numero", "importo"}
STATI = {
    True: [("in_corso", tl("In corso")), ("conclusa", tl("Concluse")), ("annullata", tl("Annullate"))],
    False: [("da_fare", tl("Da fare")), ("completata", tl("Completate"))],
}


class Colonna(NamedTuple):
    chiave: str
    etichetta: str
    tipo: str
    gruppo: str
    valore: Callable[[Any], Any]
    unita: str = ""
    variabile: bool = False


# --- colonne

def _persona(utente):
    return utente.get_full_name() or utente.username if utente else ""


def _momento(valore):
    return timezone.localtime(valore).replace(tzinfo=None, second=0, microsecond=0) if valore else None


def _stato_attivita(a):
    if a.superata_da_id:
        return t("Annullata")
    if a.completata_il:
        return t("Completata")
    return t("Da fare") if a.richiesta.stato == Richiesta.Stato.IN_CORSO else t("Non svolta")


def _giorni(a):
    fine = a.completata_il or (a.superata_da.quando if a.superata_da_id else None) or (timezone.now() if a.richiesta.stato == Richiesta.Stato.IN_CORSO else a.richiesta.aggiornata)
    return max((timezone.localdate(fine) - timezone.localdate(a.creata)).days, 0)


def _colonne_fisse(vista):
    if vista == RICHIESTE:
        voci = [
            ("numero", t("N."), "numero", lambda r: r.pk),
            ("titolo", t("Oggetto"), "testo", lambda r: r.titolo),
            ("richiedente", t("Richiedente"), "testo", lambda r: _persona(r.richiedente)),
            ("stato", t("Stato"), "testo", lambda r: r.get_stato_display()),
            ("esito", t("Esito"), "testo", lambda r: r.esito),
            ("creata", t("Avviata il"), "momento", lambda r: _momento(r.creata)),
            ("aggiornata", t("Aggiornata il"), "momento", lambda r: _momento(r.aggiornata)),
            ("attesa", t("In attesa di"), "testo", lambda r: ", ".join(
                f"{a.nome} ({a.in_attesa_di()})" for a in r.aperte) if r.stato == Richiesta.Stato.IN_CORSO else ""),
        ]
    else:
        voci = [
            ("numero", t("N. richiesta"), "numero", lambda a: a.richiesta_id),
            ("titolo", t("Oggetto"), "testo", lambda a: a.richiesta.titolo),
            ("nome", t("Attività"), "testo", lambda a: a.nome),
            ("richiedente", t("Richiedente"), "testo", lambda a: _persona(a.richiesta.richiedente)),
            ("ruolo", t("Funzione"), "testo", lambda a: a.ruolo.name if a.ruolo else t("Variabile «{nome}»", nome=a.variabile) if a.variabile else t("Richiedente")),
            ("persona", t("Svolta da / affidata a"), "testo", lambda a: _persona(a.completata_da or a.assegnata_a)),
            ("stato", t("Stato"), "testo", _stato_attivita),
            ("esito", t("Esito"), "testo", lambda a: a.esito),
            ("creata", t("Arrivata il"), "momento", lambda a: _momento(a.creata)),
            ("completata", t("Completata il"), "momento", lambda a: _momento(a.completata_il)),
            ("giorni", t("Giorni"), "numero", _giorni),
        ]
    gruppo = t("Richiesta") if vista == RICHIESTE else t("Attività")
    return [Colonna(f"r:{nome}", etichetta, tipo, gruppo, valore) for nome, etichetta, tipo, valore in voci]


def _leggi(voce, valore, persone=None):
    """Il valore di un campo nel suo tipo. Se il campo in passato era di un altro tipo resta un testo."""
    if valore in (None, "", []):
        return None
    match voce["tipo"]:
        case "numero" | "importo" if isinstance(valore, int) and not isinstance(valore, bool):
            return valore
        case "data" if isinstance(valore, str):
            try:
                return date.fromisoformat(valore)
            except ValueError:
                return valore
        case "casella" if isinstance(valore, bool):
            return t("Sì") if valore else t("No")
        case "scelta" if isinstance(valore, str):
            return voce["scelte"].get(valore, valore)
        case "persona" if persone is not None and valore in persone:
            return persone[valore]
        case "persona":
            return nome_persona(valore)
        case "tabella" if isinstance(valore, list):
            return "\n".join(" · ".join(filter(None, riga)) for riga in leggi_tabella(voce, valore).righe)
    return str(valore)


class Definizioni:
    """Attività e campi del processo, compresi quelli che c'erano solo nelle versioni precedenti."""

    def __init__(self, processo):
        self.passi, self.campi = {}, {}
        versioni = [(processo.bpmn, processo.moduli), *processo.versioni.values_list("bpmn", "moduli")]
        for bpmn, moduli in versioni:
            for codice, nome in nomi_compiti(bpmn).items():
                self.passi.setdefault(codice, nome)
            for codice, scheda in moduli.get("attivita", {}).items():
                for voce in scheda.get("campi", []):
                    if voce["tipo"] in ("titolo", "testo_fisso"):
                        continue
                    voce = {**voce, "passo": codice}
                    if voce["tipo"] == "scelta":
                        voce["scelte"] = dict(voce["scelte"])
                    trovata = self.campi.setdefault(voce["nome"], voce)
                    if trovata is not voce and trovata["tipo"] == voce["tipo"] == "scelta":
                        trovata["scelte"] = voce["scelte"] | trovata["scelte"]  # le scelte tolte nel frattempo
                    for totale in totali(voce):
                        self.campi.setdefault(totale["nome"], {**totale, "passo": codice})
            for codice, scheda in moduli.get("attivita", {}).items():
                sue = {v["nome"] for v in scheda.get("variabili", [])}
                for nome, voce in voci_dati(moduli).items() if sue else ():
                    if nome in sue:
                        voce = {**voce, "passo": codice} | ({"scelte": dict(voce["scelte"])} if "scelte" in voce else {})
                        self.campi.setdefault(nome, voce)

    def colonne(self, vista, allegati):
        ordine = list(self.passi)
        persone = {}  # lette una volta sola, e solo se c'è una colonna che le usa
        if any(v["tipo"] == "persona" for v in self.campi.values()):
            persone = {p.pk: _persona(p) for p in get_user_model().objects.all()}
        if vista in self.passi:  # prima i campi dell'attività scelta
            ordine.sort(key=lambda codice: codice != vista)
        voci = sorted(self.campi.values(), key=lambda v: ordine.index(v["passo"]) if v["passo"] in ordine else len(ordine))
        return _colonne_fisse(vista) + [Colonna(
            f"c:{v['nome']}", v["etichetta"], v["tipo"], self.passi.get(v["passo"], v["passo"]),
            self._lettore(v, vista, allegati, persone), v.get("unita", ""), v.get("variabile", False)) for v in voci]

    @staticmethod
    def _lettore(voce, vista, allegati, persone):
        nome, sua = voce["nome"], voce["passo"] == vista
        if voce["tipo"] in ALLEGATI:
            def leggi(riga):
                chiave = ("r", riga.pk) if vista == RICHIESTE else ("a", riga.pk) if sua else ("r", riga.richiesta_id)
                return ", ".join(allegati.get((*chiave, nome), [])) or None
        elif sua or vista == RICHIESTE:  # di un'attività si mostra ciò che è stato scritto quella volta, anche se poi è cambiato
            def leggi(riga):
                return _leggi(voce, riga.dati.get(nome), persone)
        else:
            def leggi(riga):
                return _leggi(voce, riga.richiesta.dati.get(nome), persone)
        return leggi


# --- prospetto

def _data(testo):
    try:
        return date.fromisoformat(testo)
    except ValueError:
        return None


def testo(colonna, valore):
    """Il valore come si legge nella pagina."""
    if valore is None:
        return ""
    if isinstance(valore, datetime):
        return breve_ora(valore)
    if isinstance(valore, date):
        return breve(valore)
    if colonna.tipo == "importo" and isinstance(valore, int):
        return con_valuta(valore)
    if colonna.unita and isinstance(valore, int):
        return con_unita({"unita": colonna.unita}, valore)
    return str(valore)


class Prospetto:
    """Legge le scelte dall'indirizzo della pagina: così un prospetto si può salvare tra i preferiti."""

    def __init__(self, request):
        self.utente, scelte = request.user, request.GET
        self.richieste = Richiesta.objects.visibili_a(self.utente)
        self.processi = list(Processo.objects.all() if self.utente.has_perm("processi.view_richiesta")
                             else Processo.objects.filter(pk__in=self.richieste.order_by().values("processo")))
        self.processo = None
        if not self.processi:
            return
        ricordo = request.session.get("prospetti", {})
        voluto = scelte.get("processo") or str(ricordo.get("ultimo", ["", ""])[0])
        self.processo = next((p for p in self.processi if str(p.pk) == voluto), self.processi[0])
        self.definizioni = Definizioni(self.processo)
        vista = scelte.get("vista") or (ricordo["ultimo"][1] if "ultimo" in ricordo and not scelte.get("processo") else "")
        self.vista = vista if vista in (TUTTE, *self.definizioni.passi) else RICHIESTE
        self.allegati = {}
        self.colonne = self.definizioni.colonne(self.vista, self.allegati)
        self._scegli_campi(request, ricordo)
        self.stati = STATI[self.vista == RICHIESTE]
        self.stato = scelte.get("stato") if scelte.get("stato") in dict(self.stati) else ""
        self.dal, self.al = _data(scelte.get("dal", "")), _data(scelte.get("al", ""))
        self.cerca = scelte.get("cerca", "").strip()
        ordina = scelte.get("ordina", "")
        self.decrescente = ordina.startswith("-")
        self.ordine = next((c for c in self.scelte if c.chiave == ordina.removeprefix("-")), None)

    def _scegli_campi(self, request, ricordo):
        """I campi nell'indirizzo, se sono di questo elenco; altrimenti quelli usati l'ultima volta o i principali."""
        nome = f"{self.processo.pk}:{self.vista}"
        disponibili = {c.chiave for c in self.colonne}
        self.senza_campi = False
        if request.GET.get("per") == nome:
            chiavi = disponibili & set(request.GET.getlist("campo"))
            self.senza_campi = not chiavi
        else:
            chiavi = disponibili & set(ricordo.get(nome, []))
        chiavi = chiavi or self._iniziali()
        self.scelte = [c for c in self.colonne if c.chiave in chiavi]
        nuovo = {**ricordo, nome: [c.chiave for c in self.scelte], "ultimo": [self.processo.pk, self.vista]}
        if nuovo != ricordo:
            request.session["prospetti"] = nuovo

    def _iniziali(self):
        fisse = {"r:numero", "r:titolo", "r:richiedente", "r:stato", "r:creata"}
        if self.vista != RICHIESTE:
            fisse |= {"r:persona", "r:completata"} | ({"r:nome"} if self.vista == TUTTE else set())
        principali = [c.chiave for c in self.colonne if c.chiave.startswith("c:") and c.chiave != "c:oggetto" and not c.variabile
                      and c.tipo not in ("testo_lungo", "tabella", "allegato", "allegati", "casella")
                      and (self.vista not in self.definizioni.passi or c.gruppo == self.definizioni.passi[self.vista])]
        return fisse | set([] if self.vista == TUTTE else principali[:CAMPI_INIZIALI])

    @property
    def gruppi(self):
        """I campi tra cui scegliere, divisi per attività: (nome, [(colonna, è scelta)])."""
        scelte, gruppi = {c.chiave for c in self.scelte}, defaultdict(list)
        for colonna in self.colonne:
            gruppi[t("Dati generali") if colonna.chiave.startswith("r:") else colonna.gruppo].append((colonna, colonna.chiave in scelte))
        return list(gruppi.items())

    def indirizzo(self, **cambi):
        voci = QueryDict(mutable=True)
        voci.update({"processo": self.processo.pk, "vista": self.vista, "per": f"{self.processo.pk}:{self.vista}"})
        voci.setlist("campo", [c.chiave for c in self.scelte])
        altre = {"stato": self.stato, "dal": self.dal and self.dal.isoformat(), "al": self.al and self.al.isoformat(), "cerca": self.cerca,
                 "ordina": f"{'-' if self.decrescente else ''}{self.ordine.chiave}" if self.ordine else ""} | cambi
        voci.update({k: v for k, v in altre.items() if v})
        return "?" + voci.urlencode(safe=":")

    @property
    def senza_filtri(self):
        return self.indirizzo(stato="", dal="", al="", cerca="")

    @property
    def intestazioni(self):
        """(colonna, indirizzo per ordinare, valore di aria-sort)"""
        for c in self.scelte:
            attuale = c == self.ordine
            yield (c, self.indirizzo(ordina=f"-{c.chiave}" if attuale and not self.decrescente else c.chiave),
                   ("descending" if self.decrescente else "ascending") if attuale else "")

    def righe(self):
        """Coppie (numero della richiesta, valori delle colonne scelte)."""
        if self.vista == RICHIESTE:
            elenco = self.richieste.filter(processo=self.processo).select_related("richiedente").defer("moduli", "flusso").order_by("-pk")
            if self.stato:
                elenco = elenco.filter(stato=self.stato)
            if any(c.chiave == "r:attesa" for c in self.scelte):
                elenco = elenco.prefetch_related(Prefetch(
                    "attivita", Attivita.objects.filter(completata_il=None, superata_da=None).select_related("assegnata_a", "ruolo").defer("dati"),
                    to_attr="aperte"))
        else:
            elenco = Attivita.objects.filter(
                richiesta__in=self.richieste.filter(processo=self.processo).order_by().values("pk")).select_related(
                "richiesta__richiedente", "ruolo", "assegnata_a", "completata_da", "superata_da").defer(
                "richiesta__moduli", "richiesta__flusso").order_by("-creata", "-pk")
            if self.vista != TUTTE:
                elenco = elenco.filter(codice=self.vista)
            if self.stato == "da_fare":
                elenco = elenco.filter(completata_il=None, superata_da=None, richiesta__stato=Richiesta.Stato.IN_CORSO)
            elif self.stato:
                elenco = elenco.exclude(completata_il=None).filter(superata_da=None)
        if self.dal:
            elenco = elenco.filter(creata__date__gte=self.dal)
        if self.al:
            elenco = elenco.filter(creata__date__lte=self.al)
        self._leggi_allegati()
        righe = [(getattr(r, "richiesta_id", r.pk), [c.valore(r) for c in self.scelte]) for r in elenco]
        if self.cerca:
            parole = self.cerca.casefold().split()
            righe = [r for r in righe if self._contiene(r[1], parole)]
        if self.ordine:
            righe = self._ordina(righe, self.scelte.index(self.ordine))
        return righe

    def _leggi_allegati(self):
        campi = [c.chiave[2:] for c in self.scelte if c.tipo in ALLEGATI]
        self.allegati.clear()
        if campi:
            for attivita, richiesta, campo, nome in Allegato.objects.filter(
                    tolto_da=None, campo__in=campi, attivita__richiesta__in=self.richieste.filter(processo=self.processo).order_by().values("pk")
            ).order_by("pk").values_list("attivita", "attivita__richiesta", "campo", "nome"):
                self.allegati.setdefault(("a", attivita, campo), []).append(nome)
                self.allegati.setdefault(("r", richiesta, campo), []).append(nome)

    def _contiene(self, valori, parole):
        tutto = " ".join(testo(c, v) for c, v in zip(self.scelte, valori)).casefold()
        return all(p in tutto for p in parole)

    def _ordina(self, righe, posto):
        """Le celle vuote restano in fondo in entrambi i versi."""
        piene = [r for r in righe if r[1][posto] not in (None, "")]
        vuote = [r for r in righe if r[1][posto] in (None, "")]

        def chiave(riga):
            valore = riga[1][posto]
            return isinstance(valore, str), valore.casefold() if isinstance(valore, str) else valore
        return sorted(piene, key=chiave, reverse=self.decrescente) + vuote


# --- pagine

@require_GET
def tabella(request):
    prospetto = Prospetto(request)
    if prospetto.processo is None:
        return render(request, "processi/prospetto.html", {"prospetto": prospetto})
    if prospetto.senza_campi:
        messages.warning(request, t("Scegli almeno un campo. Intanto ecco quelli principali."))
    pagina = Paginator(prospetto.righe(), PER_PAGINA).get_page(request.GET.get("pagina"))
    righe = [(numero, [(testo(c, v), c.tipo) for c, v in zip(prospetto.scelte, valori)]) for numero, valori in pagina]
    return render(request, "processi/prospetto.html", {
        "prospetto": prospetto, "pagina": pagina, "righe": righe, "intestazioni": list(prospetto.intestazioni),
        "a_destra": A_DESTRA, "indirizzo": prospetto.indirizzo(),
        "filtrato": bool(prospetto.stato or prospetto.dal or prospetto.al or prospetto.cerca)})


@require_GET
def esporta(request):
    prospetto = Prospetto(request)
    if prospetto.processo is None:
        return render(request, "processi/prospetto.html", {"prospetto": prospetto})
    nome = prospetto.processo.nome
    if prospetto.vista != RICHIESTE:
        nome += " - " + prospetto.definizioni.passi.get(prospetto.vista, t("attività"))
    risposta = HttpResponse(crea_xlsx(prospetto.scelte, prospetto.righe(), t("Richieste") if prospetto.vista == RICHIESTE else t("Attività¦plurale")),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    risposta.headers["Content-Disposition"] = content_disposition_header(
        True, f"{get_valid_filename(nome)}_{timezone.localdate():%Y-%m-%d}.xlsx")
    return risposta


# --- Excel

def _data_excel(formato):
    """Il formato di una data scritto come lo vuole Excel."""
    lettere = {"d": "dd", "j": "d", "D": "ddd", "l": "dddd", "m": "mm", "n": "m", "M": "mmm", "b": "mmm", "N": "mmm", "F": "mmmm", "Y": "yyyy", "y": "yy",
               "H": "hh", "h": "hh", "G": "h", "g": "h", "i": "mm", "s": "ss", "A": "AM/PM", "a": "AM/PM", "P": "h:mm AM/PM", "S": ""}
    return "".join(lettere.get(p, p) if len(p) == 1 else f'"{p[1:]}"' for p in re.findall(r"\\.|.", formato))


def _valuta_excel():
    formati = adesso().formati
    valuta = f'"{formati["valuta"]}"'
    if not formati["valuta_prima"]:
        return f"#,##0.00 {valuta}"
    return valuta + " " * formati["valuta"][-1].isalpha() + "#,##0.00"


def crea_xlsx(colonne, righe, titolo):
    uscita = BytesIO()
    libro = xlsxwriter.Workbook(uscita, {"in_memory": True})
    foglio = libro.add_worksheet(titolo)
    base, lingua = {"valign": "top"}, adesso().formati
    formati = {
        "testata": libro.add_format({"bold": True, "bg_color": "#E4EEF0", "bottom": 1, "text_wrap": True, "valign": "vcenter"}),
        "testo": libro.add_format({**base, "text_wrap": True}),
        "numero": libro.add_format({**base, "num_format": "0"}),
        "importo": libro.add_format({**base, "num_format": _valuta_excel()}),
        "data": libro.add_format({**base, "num_format": _data_excel(lingua["data_breve"]), "align": "left"}),
        "momento": libro.add_format({**base, "num_format": _data_excel(f"{lingua['data_breve']} {lingua['ora']}"), "align": "left"}),
    }
    larghezze = [min(len(c.etichetta) + 4, 30) for c in colonne]
    for j, colonna in enumerate(colonne):
        foglio.write_string(0, j, _pulito(colonna.etichetta), formati["testata"])
    for i, (_, valori) in enumerate(righe, start=1):
        for j, (colonna, valore) in enumerate(zip(colonne, valori)):
            if valore in (None, ""):
                continue
            _scrivi(libro, foglio, i, j, colonna, valore, formati)
            larghezze[j] = max(larghezze[j], min(max(map(len, testo(colonna, valore).split("\n"))) + 2, 50))
    for j, larghezza in enumerate(larghezze):
        foglio.set_column(j, j, larghezza)
    foglio.freeze_panes(1, 0)
    foglio.autofilter(0, 0, max(len(righe), 1), len(colonne) - 1)
    libro.close()
    return uscita.getvalue()


def _scrivi(libro, foglio, i, j, colonna, valore, formati):
    if isinstance(valore, datetime):
        foglio.write_datetime(i, j, valore, formati["momento"])
    elif isinstance(valore, date) and valore.year >= 1900:
        foglio.write_datetime(i, j, valore, formati["data"])
    elif isinstance(valore, int) and abs(valore) < MAX_NUMERO_EXCEL:
        if colonna.tipo == "importo":
            foglio.write_number(i, j, valore / 100, formati["importo"])
        else:
            if colonna.unita and colonna.unita not in formati:
                formati[colonna.unita] = libro.add_format({"valign": "top", "num_format": f'0 "{unita(colonna.unita)}"'})
            foglio.write_number(i, j, valore, formati[colonna.unita or "numero"])
    else:  # sempre come testo: ciò che comincia con «=» non deve diventare una formula
        foglio.write_string(i, j, _pulito(testo(colonna, valore)), formati["testo"])


def _pulito(valore):
    return CONTROLLO.sub("", valore.replace("\r\n", "\n"))[:MAX_TESTO_EXCEL]
