"""Crea un documento della stampa unione in Word (.docx), con lo stesso testo e gli stessi dati del PDF.

Titoli, elenchi, tabelle e numeri di pagina sono quelli veri di Word, così il file si modifica come uno scritto a mano.
L'impaginazione è molto simile al PDF ma non identica: la decide Word.
"""

import re
from datetime import datetime, timezone
from io import BytesIO

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from .formati import ValoreTabella
from .lingue import t
from .stampa import SCALA_TITOLI, dimensioni_immagine, griglia, pesi_colonne, spezza, testo_semplice

# Caratteri che ci sono in ogni Word, con le stesse misure di quelli del PDF.
CARATTERI = {"sans": "Arial", "serif": "Times New Roman"}
ALLINEAMENTI = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT,
                "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}
TIPO_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
GRIGIO, FONDO = "8A949C", "EEF1F3"
MARGINE_CELLA = 6  # punti, come nel PDF


def crea_docx(documento, valori):
    """Restituisce il file Word. I dati non ancora inseriti restano vuoti."""
    return _Scrittore(documento, valori).crea()


def _elemento(nome, **attributi):
    elemento = OxmlElement(f"w:{nome}")
    for chiave, valore in attributi.items():
        elemento.set(qn(f"w:{chiave}"), str(valore))
    return elemento


class _Scrittore:
    def __init__(self, documento, valori):
        self.documento, self.valori = documento, valori
        self.corpo = documento.get("corpo", 11)
        self.file = Document()
        self.celle_vuote = []

    def crea(self):
        self.imposta_stili()
        larghezza = self.imposta_pagina()
        self.blocchi(self.file, self.documento["contenuto"].get("content", []), larghezza)
        proprieta = self.file.core_properties
        proprieta.title, proprieta.author, proprieta.comments, proprieta.language = self.documento["titolo"], "", "", "it-IT"
        proprieta.created = proprieta.modified = datetime.now(timezone.utc)
        uscita = BytesIO()
        self.file.save(uscita)
        return uscita.getvalue()

    # --- pagina e stili

    def imposta_stili(self):
        carattere = CARATTERI[self.documento.get("carattere", "sans")]
        for nome, scala in (("Normal", 1), *((f"Heading {n}", s) for n, s in SCALA_TITOLI.items())):
            stile = self.file.styles[nome]
            stile.font.name, stile.font.size = carattere, Pt(round(self.corpo * scala * 2) / 2)
            caratteri = stile.element.get_or_add_rPr().get_or_add_rFonts()
            for attributo in list(caratteri.attrib):  # quelli del tema avrebbero la precedenza
                del caratteri.attrib[attributo]
            for uso in ("ascii", "hAnsi", "cs", "eastAsia"):
                caratteri.set(qn(f"w:{uso}"), carattere)
            formato = stile.paragraph_format
            formato.space_after, formato.line_spacing = Pt(self.corpo * scala * 0.5), 1.15
            if nome != "Normal":
                stile.font.bold, stile.font.color.rgb = True, RGBColor(0, 0, 0)
                formato.space_before, formato.keep_with_next = Pt(self.corpo * 0.6), True
        proprieta = self.file.styles["Normal"].element.get_or_add_rPr()
        for lingua in self.file.styles.element.iter(qn("w:lang")):
            lingua.set(qn("w:val"), "it-IT")
        proprieta.append(_elemento("lang", val="it-IT"))
        # Nei testi giustificati una riga interrotta a mano non va allargata fino al margine.
        impostazioni = self.file.settings.element
        for ingrandimento in impostazioni.iter(qn("w:zoom")):  # al modello di python-docx manca un attributo obbligatorio
            ingrandimento.set(qn("w:percent"), "100")
        compatibilita = impostazioni.find(qn("w:compat"))
        if compatibilita is None:
            compatibilita = _elemento("compat")
            impostazioni.append(compatibilita)
        compatibilita.insert(0, _elemento("doNotExpandShiftReturn"))

    def imposta_pagina(self):
        d, sezione = self.documento, self.file.sections[0]
        margine = d.get("margine", 20)
        largo, alto = 210, 297
        if d.get("orientamento") == "orizzontale":
            largo, alto, sezione.orientation = alto, largo, WD_ORIENT.LANDSCAPE
        sezione.page_width, sezione.page_height = Mm(largo), Mm(alto)
        numeri = d.get("numeri", True)
        sezione.left_margin = sezione.right_margin = Mm(margine)
        sezione.top_margin = Mm(max(margine, 20) if d.get("intestazione") else margine)
        sezione.bottom_margin = Mm(max(margine, 20) if d.get("pie") or numeri else margine)
        sezione.header_distance = sezione.footer_distance = Mm(8)
        larghezza = Mm(largo - 2 * margine).pt
        if d.get("intestazione"):
            paragrafo = sezione.header.paragraphs[0]
            paragrafo.alignment = WD_ALIGN_PARAGRAPH.CENTER
            self.contorno(paragrafo, d["intestazione"])
        if d.get("pie") or numeri:
            paragrafo = sezione.footer.paragraphs[0]
            for tabulazione in list(paragrafo.style.paragraph_format.tab_stops):
                paragrafo.paragraph_format.tab_stops.add_tab_stop(tabulazione.position, WD_TAB_ALIGNMENT.CLEAR)
            paragrafo.paragraph_format.tab_stops.add_tab_stop(Pt(larghezza), WD_TAB_ALIGNMENT.RIGHT)
            pezzi = re.split(r"(\{n\}|\{totale\})", t("Pagina {n} di {totale}")) if numeri else [""]
            self.contorno(paragrafo, d.get("pie", "") + ("\t" if numeri else "") + pezzi[0])
            for pezzo in pezzi[1:]:
                if pezzo in ("{n}", "{totale}"):
                    self.numero(paragrafo, "PAGE" if pezzo == "{n}" else "NUMPAGES")
                elif pezzo:
                    self.contorno(paragrafo, pezzo)
        return larghezza

    def contorno(self, paragrafo, testo):
        pezzo = paragrafo.add_run(testo_semplice(testo, tabulazioni=False))
        pezzo.font.size, pezzo.font.color.rgb = Pt(8.5), RGBColor(0x4A, 0x54, 0x5C)
        return pezzo

    def numero(self, paragrafo, campo):
        """Un numero di pagina, che Word calcola da solo."""
        for tipo in ("begin", None, "separate", "1", "end"):
            pezzo = self.contorno(paragrafo, "1" if tipo == "1" else "")
            if tipo is None:
                istruzione = _elemento("instrText")
                istruzione.text = f" {campo} "
                pezzo._r.append(istruzione)
            elif tipo != "1":
                pezzo._r.append(_elemento("fldChar", fldCharType=tipo))

    # --- contenuto

    def blocchi(self, dove, nodi, larghezza, elenco=None):
        """Aggiunge i blocchi al documento o a una cella. `elenco` dà numero e livello al primo paragrafo di una voce."""
        for nodo in nodi:
            attributi, figli = nodo.get("attrs") or {}, nodo.get("content", [])
            match nodo["type"]:
                case "paragraph":
                    for pezzo in spezza(figli, self.valori):
                        if isinstance(pezzo, ValoreTabella):
                            self.tabella_compilata(dove, pezzo, larghezza)
                        else:
                            self.testo(self.paragrafo(dove, attributi, elenco), pezzo)
                            elenco = elenco and (*elenco[:2], False)
                case "heading":
                    paragrafo = self.paragrafo(dove, attributi, elenco, f"Heading {attributi['level']}")
                    self.testo(paragrafo, figli)
                    elenco = elenco and (*elenco[:2], False)
                case "bulletList" | "orderedList":
                    self.elenco(dove, nodo, larghezza, elenco[1] + 1 if elenco else 0)
                case "table":
                    self.tabella(dove, nodo, larghezza)
                case "horizontalRule":
                    self.linea(dove)
                case "interruzione":
                    paragrafo = self.paragrafo(dove)
                    self.basso(paragrafo, 1)
                    paragrafo.add_run().add_break(WD_BREAK.PAGE)
                case "immagine":
                    self.immagine(dove, attributi, larghezza)

    def paragrafo(self, dove, attributi=None, elenco=None, stile=None):
        # Una cella nasce con un paragrafo vuoto: il primo testo va lì.
        if dove in self.celle_vuote:
            self.celle_vuote.remove(dove)
            paragrafo = dove.paragraphs[0]
        else:
            paragrafo = dove.add_paragraph()
        if stile:
            paragrafo.style = stile
        allineamento = (attributi or {}).get("textAlign")
        if allineamento in ALLINEAMENTI:
            paragrafo.alignment = ALLINEAMENTI[allineamento]
        if elenco:
            numero, livello, primo_della_voce = elenco
            rientro = self.corpo * 1.8
            if primo_della_voce:
                proprieta = paragrafo._p.get_or_add_pPr().get_or_add_numPr()
                proprieta.get_or_add_ilvl().val, proprieta.get_or_add_numId().val = livello, numero
            else:
                paragrafo.paragraph_format.left_indent = Pt(rientro * (livello + 1))
        return paragrafo

    def testo(self, paragrafo, nodi, grassetto=False):
        for nodo in nodi:
            if nodo["type"] == "hardBreak":
                paragrafo.add_run().add_break()
                continue
            grezzo = nodo["text"] if nodo["type"] == "text" else self.valori.get(nodo["attrs"]["chiave"], "")
            pezzo = paragrafo.add_run(testo_semplice(grezzo))
            stili = {s["type"] for s in nodo.get("marks", [])}
            if grassetto or "bold" in stili:
                pezzo.bold = True
            if "italic" in stili:
                pezzo.italic = True
            if "underline" in stili:
                pezzo.underline = True

    def spazio(self, dove, altezza):
        """Un paragrafo basso dopo una tabella: Word lo vuole in fondo alle celle, e senza unirebbe due tabelle vicine."""
        # In una cella python-docx ha già aggiunto un paragrafo dopo la tabella.
        self.basso(dove.paragraphs[-1] if dove is not self.file else dove.add_paragraph(), altezza)

    def basso(self, paragrafo, altezza):
        formato = paragrafo.paragraph_format
        formato.space_after, formato.line_spacing_rule, formato.line_spacing = Pt(0), WD_LINE_SPACING.EXACTLY, Pt(altezza)

    def linea(self, dove):
        proprieta = self.paragrafo(dove)._p.get_or_add_pPr()
        bordi = _elemento("pBdr")
        bordi.append(_elemento("bottom", val="single", sz=5, space=1, color=GRIGIO))
        proprieta.insert_element_before(
            bordi, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:spacing", "w:ind", "w:jc", "w:rPr", "w:sectPr")

    def immagine(self, dove, attributi, larghezza):
        contenuto, largo, alto = dimensioni_immagine(attributi, larghezza)
        paragrafo = self.paragrafo(dove, attributi)
        paragrafo.add_run().add_picture(contenuto, width=Pt(largo), height=Pt(alto))

    # --- elenchi

    def elenco(self, dove, nodo, larghezza, livello):
        livello = min(livello, 8)  # Word ne ha nove
        inizio = (nodo.get("attrs") or {}).get("start")
        numero = self.numerazione(nodo["type"] == "orderedList", inizio if type(inizio) is int and inizio > 0 else 1, livello)
        for voce in nodo.get("content", []):
            self.blocchi(dove, voce.get("content", []), larghezza - self.corpo * 1.8, (numero, livello, True))

    def numerazione(self, numerato, inizio, livello):
        """Ogni elenco ha la sua numerazione, così riparte da capo."""
        radice = self.file.part.numbering_part.element
        codice = max((int(a.get(qn("w:abstractNumId"))) for a in radice.findall(qn("w:abstractNum"))), default=0) + 1
        astratto = _elemento("abstractNum", abstractNumId=codice)
        astratto.append(_elemento("multiLevelType", val="hybridMultilevel"))
        passo = self.corpo * 1.8 * 20  # ventesimi di punto
        for i in range(9):
            voce = _elemento("lvl", ilvl=i)
            voce.append(_elemento("start", val=min(inizio, 32767) if i == livello else 1))
            voce.append(_elemento("numFmt", val="decimal" if numerato else "bullet"))
            voce.append(_elemento("lvlText", val=f"%{i + 1}." if numerato else "•"))
            voce.append(_elemento("lvlJc", val="left"))
            formato = _elemento("pPr")
            formato.append(_elemento("ind", left=round(passo * (i + 1)), hanging=round(passo)))
            voce.append(formato)
            astratto.append(voce)
        numeri = radice.findall(qn("w:num"))
        numeri[0].addprevious(astratto) if numeri else radice.append(astratto)
        return radice.add_num(codice).numId

    # --- tabelle

    def nuova_tabella(self, dove, righe, larghezze, bordi):
        if dove in self.celle_vuote:
            self.basso(self.paragrafo(dove), 1)
        tabella = dove.add_table(righe, len(larghezze))
        tabella.autofit, tabella.alignment = False, WD_TABLE_ALIGNMENT.LEFT
        proprieta = tabella._tbl.tblPr
        for vecchio in proprieta.findall(qn("w:tblW")):
            proprieta.remove(vecchio)
        aggiunte = [_elemento("tblW", w=round(sum(larghezze) * 20), type="dxa"),
                    _elemento("tblInd", w=MARGINE_CELLA * 20, type="dxa")]  # altrimenti sporge a sinistra
        if bordi:
            riquadro = _elemento("tblBorders")
            for lato in ("top", "left", "bottom", "right", "insideH", "insideV"):
                riquadro.append(_elemento(lato, val="single", sz=5, space=0, color=GRIGIO))
            aggiunte.append(riquadro)
        margini = _elemento("tblCellMar")
        for lato, spazio in (("top", 3), ("left", MARGINE_CELLA), ("bottom", 3), ("right", MARGINE_CELLA)):
            margini.append(_elemento(lato, w=spazio * 20, type="dxa"))
        aggiunte.append(margini)
        ordine = ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize", "tblW", "jc",
                  "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook"]
        for elemento in aggiunte:
            proprieta.append(elemento)
        proprieta[:] = sorted(proprieta, key=lambda e: ordine.index(e.tag.partition("}")[2]))
        for colonna, larga in zip(tabella._tbl.tblGrid.gridCol_lst, larghezze):
            colonna.w = Pt(larga)
        celle = [riga.cells for riga in tabella.rows]
        for riga in celle:
            for cella, larga in zip(riga, larghezze):
                cella.width = Pt(larga)
        return tabella, celle

    def sfondo(self, cella):
        proprieta = cella._tc.get_or_add_tcPr()
        proprieta.insert_element_before(
            _elemento("shd", val="clear", color="auto", fill=FONDO),
            "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark")

    def ripeti_in_ogni_pagina(self, riga):
        riga._tr.get_or_add_trPr().append(_elemento("tblHeader"))

    def tabella_compilata(self, dove, valore, larghezza):
        if not valore.righe:
            return
        destra = [d for _, d in valore.colonne]
        righe = [[e for e, _ in valore.colonne], *valore.righe, *([valore.totali] if valore.totali else [])]
        pesi = pesi_colonne(righe)
        tabella, celle = self.nuova_tabella(dove, len(righe), [larghezza * p / sum(pesi) for p in pesi], True)
        for r, (riga, sue) in enumerate(zip(righe, celle)):
            grassetto = r == 0 or bool(valore.totali) and r == len(righe) - 1
            for testo, cella, a_destra in zip(riga, sue, destra):
                paragrafo = cella.paragraphs[0]
                paragrafo.paragraph_format.space_after = Pt(0)
                if a_destra:
                    paragrafo.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                self.testo(paragrafo, [{"type": "text", "text": testo}], grassetto)
                if r == 0:
                    self.sfondo(cella)
        self.ripeti_in_ogni_pagina(tabella.rows[0])
        self.spazio(dove, self.corpo * 0.6)

    def tabella(self, dove, nodo, larghezza):
        celle, pesi = griglia(nodo)
        larghezze = [larghezza * p / sum(pesi) for p in pesi]
        bordi = (nodo.get("attrs") or {}).get("bordi", True)
        tabella, caselle = self.nuova_tabella(dove, len(nodo["content"]), larghezze, bordi)
        for (r, c), (contenuto, largo, alto) in celle.items():
            cella = caselle[r][c]
            if largo > 1 or alto > 1:
                cella = cella.merge(caselle[r + alto - 1][c + largo - 1])
            if contenuto["type"] == "tableHeader":
                self.sfondo(cella)
            self.celle_vuote.append(cella)
            self.blocchi(cella, contenuto.get("content", []), sum(larghezze[c:c + largo]) - 2 * MARGINE_CELLA)
            cella.paragraphs[-1].paragraph_format.space_after = Pt(0)
        self.spazio(dove, self.corpo * 0.6)
