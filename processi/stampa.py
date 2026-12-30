"""Stampa unione: unisce un documento ai dati della richiesta e ne crea il PDF. Da qui parte anche `word.py`."""

import re
from functools import cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.fonts import addMapping
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    HRFlowable, Image, ListFlowable, ListItem, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from .definizione import totali, voci_dati
from .formati import ValoreTabella, breve, con_valuta, giorno, leggi_tabella, leggibile, ora
from .lingue import t
from .models import ImmagineDocumento

CARATTERI = {"sans": "LiberationSans", "serif": "LiberationSerif"}
ALLINEAMENTI = {"left": TA_LEFT, "center": TA_CENTER, "right": TA_RIGHT, "justify": TA_JUSTIFY}
STILI = {"bold": "b", "italic": "i", "underline": "u"}
SCALA_TITOLI = {1: 1.6, 2: 1.3, 3: 1.1}
CARATTERI_DI_CONTROLLO = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
GRIGIO = colors.HexColor("#8a949c")


@cache
def _carica_caratteri():
    cartella = Path(__file__).parent / "caratteri"
    for famiglia in CARATTERI.values():
        for grassetto, corsivo, variante in ((0, 0, "Regular"), (1, 0, "Bold"), (0, 1, "Italic"), (1, 1, "BoldItalic")):
            nome = famiglia if variante == "Regular" else f"{famiglia}-{variante}"
            pdfmetrics.registerFont(TTFont(nome, cartella / f"{famiglia}-{variante}.ttf"))
            addMapping(famiglia, grassetto, corsivo, nome)


# --- dati

def _persona(utente):
    return utente.get_full_name() or utente.username


def valori_richiesta(richiesta, dati, fino_a=None):
    """I testi da mettere al posto di ogni dato richiamato nei documenti.

    Con `fino_a` ignora le attività completate dopo quel momento.
    """
    adesso, moduli = timezone.localtime(), richiesta.moduli
    valori = {
        "richiesta:numero": str(richiesta.pk),
        "richiesta:titolo": richiesta.titolo,
        "richiesta:processo": richiesta.processo.nome,
        "richiesta:data": breve(timezone.localtime(richiesta.creata)),
        "richiedente:nome": _persona(richiesta.richiedente),
        "richiedente:email": richiesta.richiedente.email,
        "oggi:data": breve(adesso),
        "oggi:esteso": giorno(adesso),
    }
    for voce in moduli.get("parametri", []):
        valore = dati.get(voce["nome"])
        valori[f"valore:{voce['nome']}"] = (
            con_valuta(valore) if voce["tipo"] == "importo" and valore is not None else str(valore or ""))
    for scheda in moduli.get("attivita", {}).values():
        for voce in scheda.get("campi", []):
            valore = dati.get(voce["nome"])
            valori[f"campo:{voce['nome']}"] = (
                leggi_tabella(voce, valore) if voce["tipo"] == "tabella" else leggibile(voce, valore))
            for totale in totali(voce):
                valori[f"campo:{totale['nome']}"] = leggibile(totale, dati.get(totale["nome"]))
    for nome, voce in voci_dati(moduli).items():
        if voce.get("variabile"):
            valori[f"campo:{nome}"] = leggibile(voce, dati.get(nome))
    # In ordine di completamento: se un'attività è stata ripetuta vale l'ultima volta.
    fatte = richiesta.attivita.exclude(completata_il=None).filter(superata_da=None)
    for fatta in (fatte.filter(completata_il__lte=fino_a) if fino_a else fatte).select_related("completata_da").order_by("completata_il"):
        quando, prefisso = timezone.localtime(fatta.completata_il), f"attivita:{fatta.codice}"
        valori[f"{prefisso}:persona"] = _persona(fatta.completata_da)
        valori[f"{prefisso}:data"] = breve(quando)
        valori[f"{prefisso}:ora"] = ora(quando)
        valori[f"{prefisso}:esito"] = fatta.esito
    return valori


class ogni_valore(dict):
    """Per l'anteprima: al posto di ogni dato mostra la sua etichetta."""

    def get(self, chiave, _=None):
        valore = self[chiave] if chiave in self else chiave
        if isinstance(valore, list):  # una tabella: nomi delle colonne
            return ValoreTabella([(str(c), False) for c in valore], [[f"[{c}]" for c in valore]], [])
        return f"[{valore}]"


# --- impaginazione, comune a PDF e Word

def testo_semplice(valore, tabulazioni=True):
    if isinstance(valore, ValoreTabella):  # in un titolo una tabella non ci sta
        valore = "; ".join(", ".join(r) for r in valore.righe)
    valore = valore.replace("\r\n", "\n")
    return CARATTERI_DI_CONTROLLO.sub("", valore.replace("\t", "    ") if tabulazioni else valore)


def spezza(nodi, valori):
    """Divide un paragrafo dove richiama una tabella compilata: restituisce gruppi di nodi e tabelle."""
    def tabella(nodo):
        valore = valori.get(nodo["attrs"]["chiave"], "") if nodo["type"] == "campo" else None
        return valore if isinstance(valore, ValoreTabella) else None

    if not any(tabella(n) for n in nodi):
        return [nodi]
    pezzi, testo = [], []
    for nodo in [*nodi, None]:
        trovata = nodo and tabella(nodo)
        if nodo and trovata is None:
            testo.append(nodo)
            continue
        if any(n["type"] != "text" or n["text"].strip() for n in testo):
            pezzi.append(testo)
        testo = []
        if trovata:
            pezzi.append(trovata)
    return pezzi


def pesi_colonne(righe):
    """Colonne larghe in proporzione al contenuto, senza che una sola le schiacci tutte."""
    return [min(40, max(8, *(len(riga[i]) for riga in righe))) for i in range(len(righe[0]))]


def griglia(nodo):
    """Le celle di una tabella, per riga e colonna, con quante ne occupano, e il peso di ogni colonna."""
    celle, occupate, misure, righe = {}, set(), {}, nodo["content"]
    for r, riga in enumerate(righe):
        c = 0
        for cella in riga["content"]:
            while (r, c) in occupate:
                c += 1
            attributi = cella.get("attrs") or {}
            largo, alto = attributi.get("colspan", 1), min(attributi.get("rowspan", 1), len(righe) - r)
            occupate |= {(r + i, c + j) for i in range(alto) for j in range(largo)}
            for j, misura in enumerate((attributi.get("colwidth") or [])[:largo]):
                if misura:
                    misure[c + j] = misura
            celle[r, c] = cella, largo, alto
            c += largo
    media = sum(misure.values()) / len(misure) if misure else 1
    return celle, [max(misure.get(c, media), media / 10) for c in range(1 + max(c for _, c in occupate))]


def dimensioni_immagine(attributi, larghezza):
    """Il file dell'immagine, la larghezza e l'altezza in punti."""
    immagine = ImmagineDocumento.objects.get(pk=attributi["id"])
    largo = larghezza * attributi["larghezza"] / 100
    alto = largo * immagine.altezza / immagine.larghezza
    if alto > 200 * mm / 1.6:  # non deve mai superare la pagina, nemmeno in orizzontale
        largo, alto = largo * (200 * mm / 1.6) / alto, 200 * mm / 1.6
    with immagine.file.open("rb") as file:
        return BytesIO(file.read()), largo, alto


# --- PDF

def crea_pdf(documento, valori):
    """Restituisce il PDF. I dati non ancora inseriti restano vuoti."""
    _carica_caratteri()
    margine = documento.get("margine", 20) * mm
    formato = landscape(A4) if documento.get("orientamento") == "orizzontale" else A4
    # Intestazione e piè di pagina hanno bisogno di spazio anche con margini stretti.
    sopra = max(margine, 20 * mm) if documento.get("intestazione") else margine
    sotto = max(margine, 20 * mm) if documento.get("pie") or documento.get("numeri", True) else margine
    uscita = BytesIO()
    modello = SimpleDocTemplate(
        uscita, pagesize=formato, leftMargin=margine, rightMargin=margine, topMargin=sopra, bottomMargin=sotto,
        title=documento["titolo"], author="", lang="it")
    larghezza = modello.width - 12  # il riquadro del testo ha 6 punti di margine interno per lato
    blocchi = _Impaginatore(documento, valori).blocchi(documento["contenuto"].get("content", []), larghezza)
    modello.build(blocchi or [Spacer(1, 1)], canvasmaker=lambda *a, **k: _Pagine(documento, margine, *a, **k))
    return uscita.getvalue()


class _Pagine(Canvas):
    """Aggiunge intestazione, piè di pagina e «Pagina N di M», che si conosce solo alla fine."""

    def __init__(self, documento, margine, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._documento, self._margine, self._pagine = documento, margine, []

    def showPage(self):
        self._pagine.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for pagina in self._pagine:
            self.__dict__.update(pagina)
            self._contorno(len(self._pagine))
            super().showPage()
        super().save()

    def _contorno(self, totale):
        larghezza, altezza = self._pagesize
        carattere = CARATTERI[self._documento.get("carattere", "sans")]
        self.setFont(carattere, 8.5)
        self.setFillColor(colors.HexColor("#4a545c"))
        utile = larghezza - 2 * self._margine - 12

        def righe(testo, spazio):
            return simpleSplit(CARATTERI_DI_CONTROLLO.sub("", testo), carattere, 8.5, spazio)[:2]

        for i, riga in enumerate(righe(self._documento.get("intestazione", ""), utile)):
            self.drawCentredString(larghezza / 2, altezza - 10 * mm - i * 11, riga)
        numeri = self._documento.get("numeri", True)
        for i, riga in enumerate(righe(self._documento.get("pie", ""), utile - (80 if numeri else 0))):
            self.drawString(self._margine + 6, 11 * mm - i * 11, riga)
        if numeri:
            self.drawRightString(larghezza - self._margine - 6, 11 * mm, t("Pagina {n} di {totale}", n=self._pageNumber, totale=totale))


class _Impaginatore:
    def __init__(self, documento, valori):
        self.valori = valori
        self.corpo = documento.get("corpo", 11)
        self.carattere = CARATTERI[documento.get("carattere", "sans")]

    def stile(self, allineamento="left", scala=1, **altro):
        corpo = self.corpo * scala
        opzioni = {"fontName": self.carattere, "fontSize": corpo, "leading": corpo * 1.35, "spaceAfter": corpo * 0.5,
                   "alignment": ALLINEAMENTI.get(allineamento, TA_LEFT), "splitLongWords": 1, **altro}
        return ParagraphStyle("testo", **opzioni)

    def testo(self, nodi):
        pezzi = []
        for nodo in nodi:
            if nodo["type"] == "hardBreak":
                pezzi.append("<br/>")
                continue
            grezzo = nodo["text"] if nodo["type"] == "text" else self.valori.get(nodo["attrs"]["chiave"], "")
            pezzo = escape(testo_semplice(grezzo)).replace("  ", "\u00a0 ").replace("\n", "<br/>")
            for stile in nodo.get("marks", []):
                pezzo = f"<{STILI[stile['type']]}>{pezzo}</{STILI[stile['type']]}>"
            pezzi.append(pezzo)
        return "".join(pezzi)

    def blocchi(self, nodi, larghezza):
        return [flusso for nodo in nodi for flusso in self.blocco(nodo, larghezza)]

    def blocco(self, nodo, larghezza):
        attributi, figli = nodo.get("attrs") or {}, nodo.get("content", [])
        match nodo["type"]:
            case "paragraph" if (pezzi := spezza(figli, self.valori)) != [figli]:
                return self.paragrafo_con_tabelle(nodo, pezzi, larghezza)
            case "paragraph":
                testo = self.testo(figli) or "\u00a0"  # un paragrafo vuoto lascia una riga bianca
                return [Paragraph(testo, self.stile(attributi.get("textAlign")))]
            case "heading":
                scala = SCALA_TITOLI[attributi["level"]]
                testo = self.testo(figli)
                # Un titolo resta attaccato a ciò che segue, ma se è più lungo di una pagina ReportLab non finirebbe mai.
                stile = self.stile(attributi.get("textAlign"), scala, spaceBefore=self.corpo * 0.6,
                                   keepWithNext=int(len(testo) < 300 and testo.count("<br/>") < 5))
                return [Paragraph(f"<b>{testo}</b>", stile)]
            case "bulletList" | "orderedList":
                return [self.elenco(nodo, larghezza), Spacer(1, self.corpo * 0.3)]
            case "table":
                return [self.tabella(nodo, larghezza), Spacer(1, self.corpo * 0.6)]
            case "horizontalRule":
                return [HRFlowable(width="100%", thickness=0.6, color=GRIGIO, spaceBefore=4, spaceAfter=8)]
            case "interruzione":
                return [PageBreak()]
            case "immagine":
                return self.immagine(attributi, larghezza)

    def paragrafo_con_tabelle(self, nodo, pezzi, larghezza):
        """Una tabella compilata interrompe il paragrafo che la richiama."""
        flussi = []
        for pezzo in pezzi:
            if not isinstance(pezzo, ValoreTabella):
                flussi += self.blocco({**nodo, "content": pezzo}, larghezza)
            elif pezzo.righe:
                flussi += [self.tabella_compilata(pezzo, larghezza), Spacer(1, self.corpo * 0.6)]
        return flussi or [Spacer(1, self.corpo)]

    def tabella_compilata(self, tabella, larghezza):
        def cella(valore, destra, grassetto=False):
            testo = self.testo([{"type": "text", "text": valore, "marks": [{"type": "bold"}] if grassetto else []}])
            return Paragraph(testo, self.stile("right" if destra else "left", spaceAfter=0))

        colonne, destra = [e for e, _ in tabella.colonne], [d for _, d in tabella.colonne]
        righe = [colonne, *tabella.righe, *([tabella.totali] if tabella.totali else [])]
        pesi = pesi_colonne(righe)
        contenuto = [[cella(v, d, r == 0 or bool(tabella.totali) and r == len(righe) - 1) for v, d in zip(riga, destra)]
                     for r, riga in enumerate(righe)]
        stile = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.6, GRIGIO),
                 ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f3"))]
        return Table(contenuto, colWidths=[larghezza * p / sum(pesi) for p in pesi], style=TableStyle(stile),
                     repeatRows=1, splitInRow=1)

    def elenco(self, nodo, larghezza):
        numerato, rientro = nodo["type"] == "orderedList", self.corpo * 1.8
        voci = [ListItem(self.blocchi(v.get("content", []), larghezza - rientro)) for v in nodo.get("content", [])]
        inizio = (nodo.get("attrs") or {}).get("start")
        return ListFlowable(
            voci, bulletType="1" if numerato else "bullet", bulletFormat="%s." if numerato else None,
            start=(inizio if type(inizio) is int and inizio > 0 else 1) if numerato else "•", leftIndent=rientro,
            bulletFontName=self.carattere, bulletFontSize=self.corpo)

    def immagine(self, attributi, larghezza):
        contenuto, largo, alto = dimensioni_immagine(attributi, larghezza)
        posizione = {"center": "CENTER", "right": "RIGHT"}.get(attributi.get("textAlign"), "LEFT")
        return [Image(contenuto, width=largo, height=alto, hAlign=posizione), Spacer(1, self.corpo * 0.6)]

    def tabella(self, nodo, larghezza):
        celle, pesi = griglia(nodo)
        larghezze = [larghezza * peso / sum(pesi) for peso in pesi]
        stile, contenuto = [("VALIGN", (0, 0), (-1, -1), "TOP")], [[""] * len(pesi) for _ in nodo["content"]]
        for (r, c), (cella, largo, alto) in celle.items():
            if largo > 1 or alto > 1:
                stile.append(("SPAN", (c, r), (c + largo - 1, r + alto - 1)))
            if cella["type"] == "tableHeader":
                stile.append(("BACKGROUND", (c, r), (c + largo - 1, r + alto - 1), colors.HexColor("#eef1f3")))
            contenuto[r][c] = self.blocchi(cella.get("content", []), sum(larghezze[c:c + largo]) - 12)
        if (nodo.get("attrs") or {}).get("bordi", True):
            stile.append(("GRID", (0, 0), (-1, -1), 0.6, GRIGIO))
        return Table(contenuto, colWidths=larghezze, style=TableStyle(stile), splitInRow=1)
