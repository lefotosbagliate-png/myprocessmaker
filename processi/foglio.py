"""L'aspetto comune dei report in PDF: testata, riquadri, tabelle, grafici, il disegno di un processo, i numeri di pagina.

Qui non si leggono dati: `report.py` li prepara e li mette sul foglio.
"""

from io import BytesIO
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from lxml import etree
from PIL import Image as Figura
from PIL import ImageOps
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate, CondPageBreak, Flowable, Frame, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

from . import lingue
from .formati import giorno_ora
from .lingue import t
from .stampa import CARATTERI_DI_CONTROLLO, _carica_caratteri, _persona, pesi_colonne

NORMALE, GRASSETTO = "LiberationSans", "LiberationSans-Bold"
COLORI = {nome: colors.HexColor(codice) for nome, codice in {  # gli stessi delle pagine: vedi testata.css e stile.css
    "accento": "#0b5c6b", "testo": "#1c2329", "tenue": "#59646e", "linea": "#d5dade", "fondo": "#f3f6f7", "testata": "#e4eef0",
    "errore": "#a3261b", "errore_fondo": "#fbeae8", "bene": "#1c6b3c", "bene_fondo": "#e5f3ea", "attesa": "#7a5200", "attesa_fondo": "#fbf1da",
    "c1": "#257de0", "c2": "#f47230", "c3": "#00b894", "c4": "#f2a600", "c5": "#ee7fac", "altre": "#7b858d",
    "in_corso": "#257de0", "conclusa": "#008a17", "annullata": "#7b858d"}.items()}
MASSIMO_LATO = 1400  # punti dell'immagine: di più non si vedrebbe e il file peserebbe troppo


def pulito(testo):
    return CARATTERI_DI_CONTROLLO.sub("", str(testo).replace("\r\n", "\n").replace("\t", "    "))


def html(testo):
    return escape(pulito(testo)).replace("\n", "<br/>")


def stile(corpo=9.5, colore="testo", allineamento=TA_LEFT, grassetto=False, **altro):
    return ParagraphStyle("foglio", **{
        "fontName": GRASSETTO if grassetto else NORMALE, "fontSize": corpo, "leading": corpo * 1.32, "textColor": COLORI[colore],
        "alignment": allineamento, "splitLongWords": 1, **altro})


def paragrafo(testo, *args, **altro):
    return Paragraph(html(testo), stile(*args, **altro))


def accorcia(testo, carattere, corpo, larghezza):
    testo = pulito(testo).replace("\n", " ")
    if stringWidth(testo, carattere, corpo) <= larghezza:
        return testo
    while testo and stringWidth(testo + "…", carattere, corpo) > larghezza:
        testo = testo[:-1]
    return testo.rstrip() + "…"


class Stato(str):
    """Il testo di una cella con davanti un segno colorato: il colore non è mai l'unica indicazione."""

    def __new__(cls, testo, colore):
        nuovo = super().__new__(cls, testo)
        nuovo.colore = colore
        return nuovo


class Foglio:
    """Raccoglie i pezzi del report, dall'alto in basso, e ne fa un PDF."""

    def __init__(self, titolo, utente, sottotitolo="", filtri=(), orizzontale=False, grande=False):
        _carica_caratteri()
        self.titolo, self.utente = pulito(titolo), utente
        self.formato = landscape(A3) if grande else landscape(A4) if orizzontale else A4
        self.margine = 15 * mm
        self.larghezza = self.formato[0] - 2 * self.margine
        self.altezza = self.formato[1] - 32 * mm
        self.pezzi = [_Testata(self.titolo, pulito(sottotitolo), self.larghezza), Spacer(1, 8)]
        filtri = [(n, v) for n, v in filtri if v]
        if filtri:
            testo = " &nbsp;&nbsp;·&nbsp;&nbsp; ".join(f'<font color="#59646e">{html(n)}:</font> <b>{html(v)}</b>' for n, v in filtri)
            self.pezzi += [Paragraph(testo, stile(9)), Spacer(1, 6)]

    def aggiungi(self, *pezzi):
        self.pezzi += pezzi

    def sezione(self, titolo, nota="", spazio=70):
        """Il titolo resta attaccato a ciò che segue: se in fondo alla pagina non c'è posto si va alla successiva."""
        self.pezzi += [Spacer(1, 10), CondPageBreak(spazio), _Titolo(titolo, self.larghezza), Spacer(1, 5)]
        if nota:
            self.testo(nota)

    def testo(self, testo, **altro):
        self.pezzi += [paragrafo(testo, 9, "tenue", **altro), Spacer(1, 5)]

    def avviso(self, testo, tono="attesa"):
        tavola = Table([[paragrafo(testo, 9.5, tono)]], colWidths=[self.larghezza], style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), COLORI[f"{tono}_fondo"]), ("ROUNDEDCORNERS", [4] * 4), ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        self.pezzi += [tavola, Spacer(1, 7)]

    def disegno(self, titolo, bpmn, legenda, **altro):
        """Il disegno di un processo. Se in verticale le scritte sarebbero troppo piccole, prende una pagina orizzontale."""
        prova = Disegno(bpmn, self.larghezza, self.altezza * 0.45, **altro)
        if prova.scala < 0.6 and self.formato == A4:
            self.pezzi += [NextPageTemplate("girata"), PageBreak(), _Titolo(titolo, A4[1] - 2 * self.margine), Spacer(1, 5), paragrafo(legenda, 9, "tenue"),
                           Spacer(1, 10), Disegno(bpmn, A4[1] - 2 * self.margine, A4[0] - 60 * mm, **altro), NextPageTemplate("normale"), PageBreak()]
        else:
            self.sezione(titolo, legenda, prova.height + 70)
            self.pezzi += [prova, Spacer(1, 8)]

    def spazio(self, quanto):
        self.pezzi.append(Spacer(1, quanto))

    def titoletto(self, testo, spazio=60):
        self.pezzi += [CondPageBreak(spazio), paragrafo(testo, 9.5, grassetto=True), Spacer(1, 3)]

    def indicatori(self, voci):
        """Riquadri con un numero grande: (nome, valore, nota, tono)."""
        self.pezzi += [_Indicatori(voci, self.larghezza), Spacer(1, 8)]

    def dati(self, coppie):
        """Un elenco «nome: valore» su due colonne. I valori possono essere già pezzi da impaginare."""
        if not coppie:
            return
        nomi = min(48 * mm, self.larghezza * 0.3)
        righe = [[paragrafo(n, 9, "tenue"), v if isinstance(v, (Flowable, list)) else paragrafo(v, 9.5)] for n, v in coppie]
        self.pezzi += [Table(righe, colWidths=[nomi, self.larghezza - nomi], splitInRow=1, style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -2), 0.4, COLORI["linea"]), ("LEFTPADDING", (0, 0), (0, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)])), Spacer(1, 6)]

    def tabella(self, colonne, righe, pesi=None, vuota="", corpo=8.5, totali=None):
        """`colonne`: nomi, o coppie (nome, True) per allineare a destra."""
        if not righe:
            return self.testo(vuota or t("Nessuna riga da mostrare."))
        self.pezzi += [tabella(colonne, righe, self.larghezza, pesi, corpo, totali), Spacer(1, 8)]
        if len(righe) <= 25:
            self._unita()

    def _unita(self):
        """Una tabella breve non si divide fra due pagine, e nemmeno dal titolo e dal grafico che la precedono."""
        alto = 0
        for pezzo in reversed(self.pezzi[-9:]):
            if isinstance(pezzo, CondPageBreak):
                if alto < self.altezza * 0.7:
                    pezzo.height = max(pezzo.height, alto)
                return
            alto += pezzo.wrap(self.larghezza, 10**6)[1]

    def affianca(self, sinistra, destra):
        """Due grafici uno accanto all'altro. Ognuno è una funzione che riceve la larghezza."""
        spazio = 12
        meta = (self.larghezza - spazio) / 2
        coppia = sinistra(meta), destra(meta)
        for grafico in coppia:
            grafico.height = max(g.height for g in coppia)
        self.pezzi += [Table([[coppia[0], "", coppia[1]]], colWidths=[meta, spazio, meta], style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)])), Spacer(1, 10)]

    def grafico(self, disegna):
        self.pezzi += [disegna(self.larghezza), Spacer(1, 10)]

    def crea(self):
        uscita = BytesIO()
        modello = BaseDocTemplate(uscita, pagesize=self.formato, title=self.titolo, author="", creator="MyProcessMaker", lang=lingue.adesso().codice)
        modello.addPageTemplates([PageTemplate(nome, [Frame(
            self.margine - 6, 17 * mm, formato[0] - 2 * self.margine + 12, formato[1] - 32 * mm)], pagesize=formato)
            for nome, formato in (("normale", self.formato), ("girata", landscape(A4)))])
        while isinstance(self.pezzi[-1], (PageBreak, NextPageTemplate, Spacer)):  # niente pagina bianca in fondo
            self.pezzi.pop()
        modello.build(self.pezzi, canvasmaker=lambda *a, **k: _Pagine(self, *a, **k))
        return uscita.getvalue()


class _Pagine(Canvas):
    """Piè di pagina con chi ha stampato, quando e «Pagina N di M», che si conosce solo alla fine."""

    def __init__(self, foglio, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._foglio, self._pagine = foglio, []
        self._stampa = t("Stampato da {persona} il {quando}", persona=_persona(foglio.utente), quando=giorno_ora(timezone.localtime()))
        if settings.PROVA:
            self._stampa += " · " + t("Ambiente di prova")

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
        sinistra, destra = self._foglio.margine, larghezza - self._foglio.margine
        self.setStrokeColor(COLORI["linea"])
        self.setLineWidth(0.6)
        self.line(sinistra, 13 * mm, destra, 13 * mm)
        self.setFont(NORMALE, 8)
        self.setFillColor(COLORI["tenue"])
        self.drawString(sinistra, 8.5 * mm, accorcia(self._stampa, NORMALE, 8, destra - sinistra - 80))
        self.drawRightString(destra, 8.5 * mm, t("Pagina {n} di {totale}", n=self._pageNumber, totale=totale))
        if self._pageNumber > 1:
            self.drawString(sinistra, altezza - 10 * mm, accorcia(self._foglio.titolo, NORMALE, 8, destra - sinistra - 90))
            self.drawRightString(destra, altezza - 10 * mm, "MyProcessMaker")


# --- pezzi

class _Pezzo(Flowable):
    """Un disegno largo quanto gli viene detto, con l'origine in alto a sinistra e le y che scendono."""

    def __init__(self, larghezza, altezza):
        super().__init__()
        self.width, self.height = larghezza, altezza

    def wrap(self, *_):
        return self.width, self.height

    def y(self, alto):
        return self.height - alto

    def scrivi(self, x, alto, testo, corpo=9, colore="testo", grassetto=False, verso="", larghezza=None):
        carattere = GRASSETTO if grassetto else NORMALE
        self.canv.setFont(carattere, corpo)
        self.canv.setFillColor(COLORI[colore])
        testo = accorcia(testo, carattere, corpo, larghezza) if larghezza else pulito(testo)
        {"": self.canv.drawString, "destra": self.canv.drawRightString, "centro": self.canv.drawCentredString}[verso](x, self.y(alto), testo)

    def riquadro(self, x, alto, larghezza, altezza, fondo=None, bordo=None, raggio=5, spessore=0.7):
        if fondo:
            self.canv.setFillColor(COLORI[fondo])
        if bordo:
            self.canv.setStrokeColor(COLORI[bordo])
            self.canv.setLineWidth(spessore)
        self.canv.roundRect(x, self.y(alto + altezza), larghezza, altezza, raggio, fill=int(bool(fondo)), stroke=int(bool(bordo)))


class _Testata(_Pezzo):
    def __init__(self, titolo, sottotitolo, larghezza):
        self.righe = simpleSplit(titolo, GRASSETTO, 19, larghezza - 140)[:3]
        self.sotto = simpleSplit(sottotitolo, NORMALE, 10, larghezza - 36)[:3] if sottotitolo else []
        super().__init__(larghezza, 24 + 23 * len(self.righe) + 14 * len(self.sotto))

    def draw(self):
        self.riquadro(0, 0, self.width, self.height, "accento", raggio=7)
        self.canv.setFillColor(colors.white)
        self.canv.setFont(GRASSETTO, 9.5)
        self.canv.drawRightString(self.width - 16, self.y(25), "MyProcessMaker")
        alto = 30
        for riga in self.righe:
            self.canv.setFont(GRASSETTO, 19)
            self.canv.drawString(16, self.y(alto), riga)
            alto += 23
        alto -= 5
        for riga in self.sotto:
            self.canv.setFont(NORMALE, 10)
            self.canv.drawString(16, self.y(alto), riga)
            alto += 14


class _Titolo(_Pezzo):
    def __init__(self, titolo, larghezza):
        self.righe = simpleSplit(pulito(titolo), GRASSETTO, 12.5, larghezza - 12)
        super().__init__(larghezza, 16 * len(self.righe) + 4)

    def draw(self):
        self.canv.bookmarkPage(chiave := f"s{id(self)}")
        self.canv.addOutlineEntry(self.righe[0] if self.righe else "", chiave, 0)
        self.canv.setFillColor(COLORI["accento"])
        self.canv.rect(0, 3, 3, self.height - 5, fill=1, stroke=0)
        for i, riga in enumerate(self.righe):
            self.scrivi(10, 13 + 16 * i, riga, 12.5, grassetto=True)


class _Indicatori(_Pezzo):
    def __init__(self, voci, larghezza):
        super().__init__(larghezza, 62)
        self.voci = voci

    def draw(self):
        spazio = 8
        largo = (self.width - spazio * (len(self.voci) - 1)) / len(self.voci)
        for i, (nome, valore, nota, tono) in enumerate(self.voci):
            x = i * (largo + spazio)
            self.riquadro(x, 0, largo, self.height, f"{tono}_fondo" if tono else "fondo", tono or "linea")
            self.scrivi(x + 9, 14, nome, 8.5, "tenue", larghezza=largo - 14)
            corpo = 21
            while corpo > 11 and stringWidth(str(valore), GRASSETTO, corpo) > largo - 18:
                corpo -= 1
            self.scrivi(x + 9, 38, str(valore), corpo, tono or "testo", True, larghezza=largo - 14)
            self.scrivi(x + 9, 53, nota, 8, "tenue", larghezza=largo - 14)


def cella(valore, destra=False, corpo=8.5, grassetto=False, colore="testo"):
    if isinstance(valore, Flowable):
        return valore
    testo = html("" if valore is None else valore)
    if isinstance(valore, Stato):
        testo = f'<font color="{COLORI[valore.colore].hexval().replace("0x", "#")}">●</font> {testo}'
    return Paragraph(testo, stile(corpo, colore, TA_RIGHT if destra else TA_LEFT, grassetto))


def tabella(colonne, righe, larghezza, pesi=None, corpo=8.5, totali=None):
    colonne = [c if isinstance(c, tuple) else (c, False) for c in colonne]
    if pesi is None:
        pesi = pesi_colonne([[n for n, _ in colonne], *([str(v or "") for v in r] for r in righe[:300])])
    larghezze = [larghezza * p / sum(pesi) for p in pesi]
    corpo_tabella = [[cella(n, d, corpo, True, "accento") for n, d in colonne]]
    corpo_tabella += [[cella(v, d, corpo) for v, (_, d) in zip(riga, colonne)] for riga in righe]
    aspetto = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("VALIGN", (0, 0), (-1, 0), "BOTTOM"), ("BACKGROUND", (0, 0), (-1, 0), COLORI["testata"]),
               ("LINEBELOW", (0, 0), (-1, -1), 0.4, COLORI["linea"]), ("LINEBELOW", (0, 0), (-1, 0), 0.9, COLORI["accento"]),
               ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
               ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5)]
    if totali:
        corpo_tabella.append([cella(v, d, corpo, True) for v, (_, d) in zip(totali, colonne)])
        aspetto += [("BACKGROUND", (0, -1), (-1, -1), COLORI["fondo"]), ("LINEABOVE", (0, -1), (-1, -1), 0.9, COLORI["accento"])]
    return Table(corpo_tabella, colWidths=larghezze, repeatRows=1, splitInRow=1, style=TableStyle(aspetto))


def immagine(file, larghezza, altezza):
    """L'immagine ridotta per stare nello spazio dato, o None se non si legge."""
    try:
        with file.open("rb") as origine, Figura.open(origine) as figura:
            figura.draft("RGB", (MASSIMO_LATO, MASSIMO_LATO))
            figura = ImageOps.exif_transpose(figura)
            figura.thumbnail((MASSIMO_LATO, MASSIMO_LATO))
            if figura.mode != "RGB":  # lo sfondo trasparente diventa bianco
                figura = figura.convert("RGBA")
                bianco = Figura.new("RGBA", figura.size, "white")
                figura = Figura.alpha_composite(bianco, figura).convert("RGB")
            pronta = BytesIO()
            figura.save(pronta, "JPEG", quality=85)
            misure = figura.size
    except (OSError, ValueError, SyntaxError, Figura.DecompressionBombError):
        return None
    pronta.seek(0)
    scala = min(larghezza / misure[0], altezza / misure[1], 0.75)
    return _Figura(ImageReader(pronta), misure[0] * scala, misure[1] * scala)


class _Figura(_Pezzo):
    def __init__(self, lettore, larghezza, altezza):
        super().__init__(larghezza, altezza)
        self.lettore = lettore

    def draw(self):
        self.canv.drawImage(self.lettore, 0, 0, self.width, self.height)
        self.canv.setStrokeColor(COLORI["linea"])
        self.canv.rect(0, 0, self.width, self.height, fill=0, stroke=1)


# --- grafici

class _Grafico(_Pezzo):
    """Un riquadro con il titolo in alto."""

    CIMA = 30

    def __init__(self, titolo, larghezza, altezza):
        super().__init__(larghezza, altezza)
        self.titolo = titolo

    def draw(self):
        self.riquadro(0, 0, self.width, self.height, None, "linea")
        self.scrivi(11, 18, self.titolo, 10, grassetto=True, larghezza=self.width - 22)
        self.disegna()


class Torta(_Grafico):
    """`fette`: dizionari con nome, n e colore. Accanto alla torta, per ognuna, il numero e la percentuale."""

    def __init__(self, titolo, fette, larghezza):
        self.fette = [f for f in fette if f["n"]]
        self.nomi = [self._righe(f["nome"], larghezza - 105 - 13 - 66) for f in self.fette]
        super().__init__(titolo, larghezza, max(self.CIMA + 100, self.CIMA + 14 + sum(5 + 11 * len(n) for n in self.nomi)))

    @staticmethod
    def _righe(nome, larghezza):
        """Il nome su una o due righe."""
        righe = simpleSplit(pulito(nome), NORMALE, 9, larghezza)
        return righe if len(righe) < 3 else [righe[0], accorcia(" ".join(righe[1:]), NORMALE, 9, larghezza)]

    def disegna(self):
        totale = sum(f["n"] for f in self.fette)
        if not totale:
            return self.scrivi(11, self.CIMA + 20, t("Nessun dato in questo periodo."), 9, "tenue")
        raggio, inizio = 40, 90
        cx, cy = 14 + raggio, self.y(self.CIMA + 8 + raggio)
        self.canv.setStrokeColor(colors.white)
        self.canv.setLineWidth(1.4)
        for fetta in self.fette:
            angolo = 360 * fetta["n"] / totale
            self.canv.setFillColor(COLORI[fetta["colore"]])
            if len(self.fette) == 1:
                self.canv.circle(cx, cy, raggio, fill=1, stroke=0)
            else:
                self.canv.wedge(cx - raggio, cy - raggio, cx + raggio, cy + raggio, inizio, -angolo, fill=1, stroke=1)
            inizio -= angolo
        x, destra = cx + raggio + 14, self.width - 11
        alto = self.CIMA + 16
        for fetta, nome in zip(self.fette, self.nomi):
            self.canv.setFillColor(COLORI[fetta["colore"]])
            self.canv.roundRect(x, self.y(alto + 1), 8, 8, 2, fill=1, stroke=0)
            for i, riga in enumerate(nome):
                self.scrivi(x + 13, alto + 11 * i, riga, 9)
            self.scrivi(destra - 34, alto, str(fetta["n"]), 9, grassetto=True, verso="destra")
            self.scrivi(destra, alto, f"{round(100 * fetta['n'] / totale)}%", 9, "tenue", verso="destra")
            alto += 5 + 11 * len(nome)


class Barre(_Grafico):
    """Barre orizzontali: (nome, valore, testo accanto, tono)."""

    def __init__(self, titolo, voci, larghezza, colore="accento"):
        self.voci, self.colore = voci, colore
        super().__init__(titolo, larghezza, self.CIMA + 10 + 18 * max(len(voci), 1))

    def disegna(self):
        if not self.voci:
            return self.scrivi(11, self.CIMA + 12, t("Nessun dato in questo periodo."), 9, "tenue")
        nomi = min(max(stringWidth(pulito(v[0]), NORMALE, 9) for v in self.voci) + 4, self.width * 0.42)
        code = max(stringWidth(v[2], GRASSETTO, 9) for v in self.voci) + 8
        x, massimo = 11 + nomi + 6, max(v[1] for v in self.voci) or 1
        lungo = self.width - 11 - code - x
        for i, (nome, valore, testo, tono) in enumerate(self.voci):
            alto = self.CIMA + 4 + 18 * i
            self.scrivi(11, alto + 9, nome, 9, larghezza=nomi)
            misura = max(lungo * valore / massimo, 1.5 if valore else 0)
            self.canv.setFillColor(COLORI[tono or self.colore])
            if misura > 6:  # la base resta diritta, solo la punta è arrotondata
                self.canv.roundRect(x, self.y(alto + 11), misura, 10, 3, fill=1, stroke=0)
            self.canv.rect(x, self.y(alto + 11), min(misura, max(misura - 4, 1.5)), 10, fill=1, stroke=0)
            self.scrivi(x + misura + 5, alto + 9, testo, 9, grassetto=True)
        self.canv.setStrokeColor(COLORI["linea"])
        self.canv.line(x, self.y(self.CIMA + 1), x, self.y(self.height - 7))


class Colonne(_Grafico):
    """Colonne verticali affiancate, una serie per colore. `voci`: (nome, [valori]); `serie`: (nome, colore)."""

    def __init__(self, titolo, voci, serie, larghezza, altezza=165):
        self.voci, self.serie = voci, serie
        super().__init__(titolo, larghezza, altezza)

    def disegna(self):
        x = self.width - 11
        if len(self.serie) > 1:
            for nome, colore in reversed(self.serie):
                x -= stringWidth(nome, NORMALE, 9)
                self.scrivi(x, 18, nome, 9)
                x -= 13
                self.canv.setFillColor(COLORI[colore])
                self.canv.roundRect(x, self.y(19), 8, 8, 2, fill=1, stroke=0)
                x -= 12
        massimo = max((v for _, valori in self.voci for v in valori), default=0)
        if not massimo:
            return self.scrivi(11, self.CIMA + 12, t("Nessun dato in questo periodo."), 9, "tenue")
        base, alto_massimo = self.height - 24, self.height - self.CIMA - 24 - 16
        passo = (self.width - 22) / len(self.voci)
        largo = min(16, (passo - 6) / len(self.serie) - 2)
        for i, (nome, valori) in enumerate(self.voci):
            centro = 11 + passo * (i + 0.5)
            inizio = centro - (largo * len(valori) + 2 * (len(valori) - 1)) / 2
            for j, valore in enumerate(valori):
                sua, misura = inizio + j * (largo + 2), alto_massimo * valore / massimo
                self.canv.setFillColor(COLORI[self.serie[j][1]])
                if valore:
                    if misura > 6 and largo > 5:
                        self.canv.roundRect(sua, self.y(base), largo, misura, 2.5, fill=1, stroke=0)
                    self.canv.rect(sua, self.y(base), largo, min(misura, max(misura - 3, 1.5)), fill=1, stroke=0)
                    self.scrivi(sua + largo / 2, base - misura - 4, str(valore), 8 if largo > 9 else 6.5, grassetto=True, verso="centro")
            self.scrivi(centro, base + 13, nome, 8, "tenue", verso="centro", larghezza=passo + 2)
        self.canv.setStrokeColor(COLORI["linea"])
        self.canv.line(11, self.y(base), self.width - 11, self.y(base))


# --- il disegno del processo

BPMN = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
DI, DC, DD = ("{http://www.omg.org/spec/BPMN/20100524/DI}", "{http://www.omg.org/spec/DD/20100524/DC}", "{http://www.omg.org/spec/DD/20100524/DI}")
FATTO, QUI, FERMO = "bene", "accento", "errore"


class Disegno(_Pezzo):
    """Il BPMN com'è nell'editor, ridotto per stare nel foglio.

    `passi` colora gli elementi (id: FATTO, QUI o FERMO), `frecce` sono quelle percorse; se mancano è il disegno di una procedura.
    `chi` scrive sotto un'attività a chi va.
    """

    def __init__(self, bpmn, larghezza, altezza, passi=None, frecce=(), chi=None):
        self.passi, self.percorse, self.chi, self.seguito = passi or {}, set(frecce), chi or {}, passi is not None
        radice = etree.fromstring(bpmn.encode(), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, encoding="utf-8"))
        elementi = {e.get("id"): e for e in radice.iter(etree.Element) if e.tag.startswith(BPMN) and e.get("id")}
        self.figure, self.linee, punti = [], [], []
        for forma in radice.iter(f"{DI}BPMNShape"):
            elemento, posto = elementi.get(forma.get("bpmnElement")), self._posto(forma.find(f"{DC}Bounds"))
            if elemento is None or posto is None:
                continue
            etichetta = forma.find(f"{DI}BPMNLabel/{DC}Bounds")
            self.figure.append((etree.QName(elemento).localname, elemento, posto, self._posto(etichetta), forma.get("isHorizontal") != "false"))
            punti += [(posto[0], posto[1]), (posto[0] + posto[2], posto[1] + posto[3])]
            if self.figure[-1][3]:
                x, y, l, a = self.figure[-1][3]
                punti += [(x, y), (x + l, y + a)]
        for linea in radice.iter(f"{DI}BPMNEdge"):
            elemento = elementi.get(linea.get("bpmnElement"))
            passaggi = [(float(p.get("x")), float(p.get("y"))) for p in linea.iter(f"{DD}waypoint")]
            if elemento is not None and len(passaggi) > 1:
                self.linee.append((elemento, passaggi, self._posto(linea.find(f"{DI}BPMNLabel/{DC}Bounds"))))
                punti += passaggi
        predefinite = {e.get("default") for e in elementi.values()} - {None}
        self.predefinite = predefinite
        self.scala = 1
        if not punti:
            return super().__init__(larghezza, 0)
        self.x0, self.y0 = min(x for x, _ in punti) - 4, min(y for _, y in punti) - 10
        largo, alto = max(x for x, _ in punti) - self.x0 + 4, max(y for _, y in punti) - self.y0 + 8
        self.scala = min(larghezza / largo, altezza / alto, 0.85)
        super().__init__(largo * self.scala, alto * self.scala)
        self.hAlign = "CENTER"

    @staticmethod
    def _posto(bordi):
        return None if bordi is None else tuple(float(bordi.get(k)) for k in ("x", "y", "width", "height"))

    def draw(self):
        if not self.height:
            return
        c = self.canv
        c.saveState()
        c.scale(self.scala, self.scala)
        c.translate(-self.x0, self.height / self.scala + self.y0)
        self.scritte = []  # quelle fuori dalle figure vanno per ultime, sopra le frecce che le attraversano
        ordine = {"participant": 0, "lane": 1}
        for tipo, elemento, posto, etichetta, orizzontale in sorted(self.figure, key=lambda f: ordine.get(f[0], 2)):
            if tipo in ordine:
                self._corsia(elemento, posto, orizzontale)
        for elemento, passaggi, etichetta in self.linee:
            self._freccia(elemento, passaggi, etichetta)
        for tipo, elemento, posto, etichetta, _ in self.figure:
            if tipo not in ordine:
                self._nodo(tipo, elemento, posto, etichetta)
        for scritta in self.scritte:
            self._righe(*scritta, sfondo=True)
        c.restoreState()

    def _colori(self, codice):
        stato = self.passi.get(codice)
        if stato:
            return COLORI[stato], COLORI["testata" if stato == QUI else f"{stato}_fondo"], COLORI["testo"]
        if self.seguito:  # non ancora raggiunto
            return COLORI["altre"], colors.white, COLORI["tenue"]
        return COLORI["testo"], colors.white, COLORI["testo"]

    def _corsia(self, elemento, posto, orizzontale):
        x, y, largo, alto = posto
        c = self.canv
        c.setStrokeColor(COLORI["tenue"])
        c.setLineWidth(1)
        c.rect(x, -y - alto, largo, alto, fill=0, stroke=1)
        nome = pulito(elemento.get("name") or "")
        c.setFillColor(COLORI["testo"])
        c.setFont(NORMALE, 12)
        c.saveState()
        if orizzontale:
            c.line(x + 30, -y, x + 30, -y - alto) if elemento.tag == BPMN + "participant" else None
            c.translate(x + 19, -y - alto / 2)
            c.rotate(90)
            c.drawCentredString(0, 0, accorcia(nome, NORMALE, 12, alto - 8))
        else:
            c.drawCentredString(x + largo / 2, -y - 19, accorcia(nome, NORMALE, 12, largo - 8))
        c.restoreState()

    def _righe(self, testo, cx, cima, larghezza, corpo, massimo, colore, grassetto=False, centra=0, sfondo=False):
        carattere = GRASSETTO if grassetto else NORMALE
        righe = simpleSplit(pulito(testo), carattere, corpo, larghezza)
        if len(righe) > massimo:
            righe = [*righe[:massimo - 1], accorcia(" ".join(righe[massimo - 1:]), carattere, corpo, larghezza)]
        if centra:
            cima = centra - len(righe) * corpo * 0.6 - corpo * 0.1
        if sfondo:
            self.canv.setFillColor(colors.white)
            for i, riga in enumerate(righe):
                largo = stringWidth(riga, carattere, corpo) + 4
                self.canv.rect(cx - largo / 2, -(cima + corpo * (1.22 + 1.2 * i)), largo, corpo * 1.15, fill=1, stroke=0)
        self.canv.setFillColor(colore)
        self.canv.setFont(carattere, corpo)
        for i, riga in enumerate(righe):
            self.canv.drawCentredString(cx, -(cima + corpo * (1 + 1.2 * i)), riga)

    def _nodo(self, tipo, elemento, posto, etichetta):
        x, y, largo, alto = posto
        c, codice, nome = self.canv, elemento.get("id"), elemento.get("name") or ""
        bordo, fondo, scritta = self._colori(codice)
        c.setStrokeColor(bordo)
        c.setFillColor(fondo)
        evidenza = 1.2 if codice in self.passi else 0
        cx, cy = x + largo / 2, y + alto / 2
        if tipo.endswith("Task"):
            c.setLineWidth(1.6 + evidenza)
            c.roundRect(x, -y - alto, largo, alto, 9, fill=1, stroke=1)
            self._righe(nome, cx, 0, largo - 10, 12, 4 if alto > 65 else 3, scritta, centra=cy)
            if chi := self.chi.get(codice):
                chi = accorcia(chi, GRASSETTO, 11, largo + 16)
                lunga = stringWidth(chi, GRASSETTO, 11) + 14
                c.setFillColor(colors.white)
                c.setStrokeColor(COLORI["accento"])
                c.setLineWidth(1)
                c.roundRect(cx - lunga / 2, -y - alto - 9, lunga, 17, 8, fill=1, stroke=1)
                c.setFillColor(COLORI["accento"])
                c.setFont(GRASSETTO, 11)
                c.drawCentredString(cx, -y - alto - 4.5, chi)
            return
        if tipo.endswith("Gateway"):
            c.setLineWidth(1.6)
            forma = c.beginPath()
            forma.moveTo(cx, -y)
            for px, py in ((x + largo, cy), (cx, y + alto), (x, cy)):
                forma.lineTo(px, -py)
            forma.close()
            c.drawPath(forma, fill=1, stroke=1)
            c.setLineWidth(3.2)
            r = 8
            for dx1, dy1, dx2, dy2 in (((-r, -r, r, r), (-r, r, r, -r)) if tipo == "exclusiveGateway" else ((-11, 0, 11, 0), (0, -11, 0, 11))):
                c.line(cx + dx1, -(cy + dy1), cx + dx2, -(cy + dy2))
        else:
            c.setLineWidth(3.6 if tipo == "endEvent" else 1.6)
            c.circle(cx, -cy, min(largo, alto) / 2, fill=1, stroke=1)
        if nome:
            ex, ey, el, _ = etichetta or (cx - 45, y + alto + 4, 90, 14)
            self.scritte.append((nome, ex + el / 2, ey - 1, max(el, 90), 11, 3, scritta))

    def _freccia(self, elemento, passaggi, etichetta):
        c, percorsa = self.canv, elemento.get("id") in self.percorse
        colore = COLORI["bene"] if percorsa else COLORI["altre"] if self.seguito else COLORI["testo"]
        c.setStrokeColor(colore)
        c.setLineWidth(2.4 if percorsa else 1.4)
        (xa, ya), (xb, yb) = passaggi[-2:]
        lungo = ((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5 or 1
        ux, uy = (xb - xa) / lungo, (yb - ya) / lungo
        linea = c.beginPath()
        linea.moveTo(passaggi[0][0], -passaggi[0][1])
        for px, py in [*passaggi[1:-1], (xb - 7 * ux, yb - 7 * uy)]:
            linea.lineTo(px, -py)
        c.drawPath(linea, fill=0, stroke=1)
        c.setFillColor(colore)
        c.setLineWidth(0.5)
        punta = c.beginPath()
        punta.moveTo(xb, -yb)
        for lato in (1, -1):
            punta.lineTo(xb - 10 * ux - 5 * uy * lato, -(yb - 10 * uy + 5 * ux * lato))
        punta.close()
        c.drawPath(punta, fill=1, stroke=0)
        if elemento.get("id") in self.predefinite:  # il trattino della strada da seguire «in tutti gli altri casi»
            (x1, y1), (x2, y2) = passaggi[:2]
            d = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 or 1
            vx, vy = (x2 - x1) / d, (y2 - y1) / d
            mx, my = x1 + 13 * vx, y1 + 13 * vy
            c.setLineWidth(1.4)
            c.line(mx - 4 * vx - 5 * vy, -(my - 4 * vy + 5 * vx), mx + 4 * vx + 5 * vy, -(my + 4 * vy - 5 * vx))
        if nome := elemento.get("name"):
            if etichetta:
                ex, ey, el, _ = etichetta
            else:
                mezzo = len(passaggi) // 2
                (x1, y1), (x2, y2) = passaggi[mezzo - 1], passaggi[mezzo]
                ex, ey, el = (x1 + x2) / 2 - 45, (y1 + y2) / 2 - 16, 90
            self.scritte.append((nome, ex + el / 2, ey - 1, max(el, 60), 11, 2, COLORI["tenue"] if self.seguito and not percorsa else COLORI["testo"]))
