"""Esportare un processo in un solo file e importarlo, anche da un altro programma.

Il file è uno zip con il disegno (processo.bpmn), i moduli (moduli.json), le immagini dei documenti e info.json.
Si importano anche un BPMN da solo o insieme al suo file dei moduli.
"""

import io
import json
import re
import zipfile
from pathlib import Path

from lxml import etree

from .definizione import BPMN, DISEGNO, ELEMENTI, DefinizioneNonValida, elenchi_usati
from .destinatari import aggiorna_nomi, ritrova
from .lingue import t
from .models import AccountPosta, Elenco, ImmagineDocumento

FORMATO = 1
MASSIMO = 50 * 1024 * 1024  # byte, una volta estratto
XSI = "{http://www.w3.org/2001/XMLSchema-instance}"
CODICE = re.compile(r"[A-Za-z_][\w.\-]{0,99}", re.ASCII)


def _nodi(valore):
    """Tutti gli elementi dei testi (documenti ed email), a qualunque profondità."""
    da_vedere = [valore]
    while da_vedere:
        uno = da_vedere.pop()
        if isinstance(uno, dict):
            yield uno
            da_vedere += uno.values()
        elif isinstance(uno, list):
            da_vedere += uno


def _immagini(moduli):
    return [n["attrs"] for n in _nodi(moduli.get("documenti", []))
            if n.get("type") == "immagine" and isinstance(n.get("attrs"), dict)]


# --- esportazione

def esporta(nome, descrizione, bpmn, moduli):
    moduli = aggiorna_nomi(moduli)
    usate = {a.get("id") for a in _immagini(moduli)}
    account = {e["da"] for e in moduli.get("email", []) if "da" in e}
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as pacchetto:
        pacchetto.writestr("processo.bpmn", bpmn)
        pacchetto.writestr("moduli.json", json.dumps(moduli, ensure_ascii=False, indent=2))
        for immagine in ImmagineDocumento.objects.filter(pk__in=[u for u in usate if type(u) is int]):
            with immagine.file.open("rb") as origine:
                pacchetto.writestr(f"immagini/{immagine.pk}{Path(immagine.file.name).suffix}", origine.read())
        pacchetto.writestr("info.json", json.dumps({
            "programma": "myprocessmaker", "formato": FORMATO, "nome": nome, "descrizione": descrizione,
            # Solo l'indirizzo, per ritrovare lo stesso account dove si importa: la password non esce mai.
            "mittenti": {str(a.pk): a.indirizzo for a in AccountPosta.objects.filter(pk__in=account)},
            "elenchi": {e.codice: {"nome": e.nome, "voci": e.voci} for e in Elenco.objects.filter(codice__in=elenchi_usati(moduli))},
        }, ensure_ascii=False, indent=2))
    return file.getvalue()


# --- importazione

class Importato:
    def __init__(self):
        self.nome = self.descrizione = self.bpmn = self.codice = ""
        self.moduli, self.immagini, self.mittenti, self.elenchi, self.avvisi = {"parametri": [], "attivita": {}}, {}, {}, {}, []


def leggi(file_caricati):
    """Legge i file scelti: un pacchetto .zip, oppure un .bpmn con o senza il suo .json."""
    per_tipo = {}
    for file in file_caricati:
        tipo = {".xml": ".bpmn"}.get(Path(file.name).suffix.lower(), Path(file.name).suffix.lower())
        if tipo not in (".zip", ".bpmn", ".json") or tipo in per_tipo:
            raise DefinizioneNonValida(t("Scegli un file .zip esportato da qui, oppure un file .bpmn e, se c'è, il suo .json."))
        if file.size > MASSIMO:
            raise DefinizioneNonValida(t("Il file è troppo grande."))
        per_tipo[tipo] = file
    letto = Importato()
    if ".zip" in per_tipo:
        if len(per_tipo) > 1:
            raise DefinizioneNonValida(t("Il file .zip contiene già tutto: caricalo da solo."))
        disegno, moduli = _leggi_pacchetto(per_tipo[".zip"], letto)
    elif ".bpmn" in per_tipo:
        disegno = per_tipo[".bpmn"].read()
        moduli = per_tipo[".json"].read() if ".json" in per_tipo else None
    else:
        raise DefinizioneNonValida(t("Manca il disegno: aggiungi il file .bpmn. Per cambiare solo i moduli di un processo aprilo in "
                                     "Progettazione e usa «Carica i moduli», in «File e versioni»."))
    _leggi_disegno(disegno, letto)
    letto.nome = letto.nome or Path(next(iter(per_tipo.values())).name).stem[:200]
    if moduli is not None:
        letto.moduli = _leggi_moduli(moduli)
    _adatta(letto)
    return letto


def _leggi_pacchetto(file, letto):
    try:
        with zipfile.ZipFile(file) as pacchetto:
            if sum(v.file_size for v in pacchetto.infolist()) > MASSIMO:
                raise DefinizioneNonValida(t("Il file è troppo grande."))
            info = json.loads(pacchetto.read("info.json"))
            if info["programma"] != "myprocessmaker" or info["formato"] > FORMATO:
                raise ValueError
            letto.nome, letto.descrizione = str(info["nome"])[:200], str(info["descrizione"])
            letto.mittenti = dict(info["mittenti"])
            letto.elenchi = {str(c): (str(e["nome"])[:100], [str(v)[:200] for v in e["voci"]]) for c, e in info.get("elenchi", {}).items()}
            for nome in pacchetto.namelist():
                if immagine := re.fullmatch(r"immagini/(\d{1,15})\.(png|jpe?g)", nome):
                    letto.immagini[int(immagine[1])] = (Path(nome).name, pacchetto.read(nome))
            return pacchetto.read("processo.bpmn"), pacchetto.read("moduli.json")
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError, RuntimeError) as errore:
        raise DefinizioneNonValida(t("Il file .zip non è un processo esportato da MyProcessMaker.")) from errore


def _leggi_disegno(xml, letto):
    """Accetta anche i BPMN di altri programmi: toglie le loro aggiunte e avvisa di ciò che qui non si usa."""
    try:
        radice = etree.fromstring(xml, etree.XMLParser(
            resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True, remove_pis=True))
    except (etree.XMLSyntaxError, ValueError) as errore:
        raise DefinizioneNonValida(t("Il file BPMN non è un XML valido: {errore}", errore=errore)) from errore
    if radice.getroottree().docinfo.doctype or radice.tag != BPMN + "definitions":
        raise DefinizioneNonValida(t("Il file non è un BPMN 2.0."))
    for elemento in list(radice.iter(etree.Element)):
        estraneo = not elemento.tag.startswith((BPMN, *DISEGNO)) or elemento.tag == BPMN + "extensionElements"
        if estraneo and elemento.getparent() is not None:
            elemento.getparent().remove(elemento)
            continue
        for nome in elemento.attrib:
            if nome.startswith("{") and not nome.startswith(XSI):
                del elemento.attrib[nome]
        if elemento.tag == BPMN + "task":  # un'attività generica qui la svolge sempre una persona
            elemento.tag = BPMN + "userTask"
    etree.cleanup_namespaces(radice, keep_ns_prefixes=["bpmn", "xsi"])
    processi = list(radice.iter(BPMN + "process"))
    if len(processi) != 1:
        raise DefinizioneNonValida(t("Il file deve contenere un solo processo."))
    if next(radice.iter(DISEGNO[0] + "BPMNShape"), None) is None:
        raise DefinizioneNonValida(t("Il file descrive il processo ma non contiene il disegno: esportalo di nuovo con il diagramma."))
    altri = {etree.QName(e).localname for e in radice.iter(etree.Element) if e.tag.startswith(BPMN)} - ELEMENTI
    if altri:
        letto.avvisi.append(t("Il disegno contiene elementi che qui non si usano: {altri}. Sostituiscili prima di pubblicare.", altri=', '.join(sorted(altri))))
    letto.codice = processi[0].get("id") or ""
    letto.nome = letto.nome or (processi[0].get("name") or "").strip()[:200]
    letto.bpmn = etree.tostring(radice, encoding="UTF-8", xml_declaration=True).decode()


def cambia_codice(xml, vecchio, nuovo):
    """Cambia l'id del processo ovunque sia richiamato."""
    radice = etree.fromstring(xml.encode(), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    for elemento in radice.iter(etree.Element):
        for nome in ("id",) if elemento.tag == BPMN + "process" else ("processRef", "bpmnElement"):
            if elemento.get(nome) == vecchio:
                elemento.set(nome, nuovo)
    return etree.tostring(radice, encoding="UTF-8", xml_declaration=True).decode()


def _leggi_moduli(contenuto):
    """Controlla solo la forma: il resto si corregge nell'editor, che lo segnala con «Controlla»."""
    try:
        moduli = json.loads(contenuto)
        attivita = moduli.setdefault("attivita", {})
        elenchi = [moduli.setdefault("parametri", []), moduli.get("documenti", []), moduli.get("email", []),
                   *(s.setdefault("campi", []) for s in attivita.values())]
        voci = [v for e in elenchi for v in e]
        giusto = all(isinstance(e, list) for e in elenchi) and all(isinstance(v, dict) for v in voci) and all(
            isinstance(d.get("contenuto"), dict) for d in [*moduli.get("documenti", []), *moduli.get("email", [])])
    except (ValueError, AttributeError, TypeError, RecursionError):
        giusto = False
    if not giusto or set(moduli) - {"parametri", "attivita", "documenti", "email"}:
        raise DefinizioneNonValida(t("Il file dei moduli non è valido: usa quello scaricato da MyProcessMaker."))
    return moduli


def _adatta(letto):
    """Toglie i riferimenti che valgono solo dove il processo è stato esportato."""
    trovati, mancano = ritrova(letto.moduli)
    if trovati:
        letto.avvisi.append(t("Alcune attività sono assegnate a gruppi o utenti scelti per nome: {trovati}. Controlla in «Chi la svolge» che "
                              "qui siano le persone giuste.", trovati=", ".join(trovati)))
    if mancano:
        letto.avvisi.append(t("Alcune attività erano assegnate a gruppi o utenti che qui non ci sono: {mancano}. Scegline altri in «Chi la "
                              "svolge» prima di pubblicare.", mancano=", ".join(mancano)))
    senza = 0
    for email in letto.moduli.get("email", []):
        if "da" in email:
            indirizzo = letto.mittenti.get(str(email.pop("da")))
            trovato = AccountPosta.objects.filter(attivo=True, indirizzo__iexact=indirizzo).first() if indirizzo else None
            if trovato:
                email["da"] = trovato.pk
            else:
                senza += 1
    if senza:
        letto.avvisi.append(t("Alcune email usavano un account di posta che qui non c'è: ora partono da quello predefinito."))
    perse = 0
    for contenitore in _nodi(letto.moduli.get("documenti", [])):
        figli = contenitore.get("content")
        if isinstance(figli, list):
            restano = [f for f in figli if not (isinstance(f, dict) and f.get("type") == "immagine"
                                               and (f.get("attrs") or {}).get("id") not in letto.immagini)]
            perse += len(figli) - len(restano)
            contenitore["content"] = restano
    if perse:
        letto.avvisi.append(t("Il file non contiene le immagini dei documenti: caricale di nuovo."))


def metti_immagini(letto, salva):
    """Salva le immagini con `salva(nome, contenuto)`, che ne restituisce il nuovo id, e aggiorna i documenti."""
    nuove = {}
    for attributi in _immagini(letto.moduli):
        vecchia = attributi["id"]
        if vecchia not in nuove:
            nuove[vecchia] = salva(*letto.immagini[vecchia])
        attributi["id"] = nuove[vecchia]


def crea_elenchi(letto, permesso):
    """Crea gli elenchi che qui mancano, se chi importa può farlo. Quelli che ci sono già non cambiano. Restituisce gli avvisi."""
    try:
        usati = {c for c in elenchi_usati(letto.moduli) if isinstance(c, str) and c}
    except (AttributeError, TypeError):  # moduli incompleti: lo dirà «Controlla»
        return []
    presenti = set(Elenco.objects.filter(codice__in=usati).values_list("codice", flat=True))
    creati, mancano = [], []
    for codice in sorted(usati - presenti):
        nome, voci = letto.elenchi.get(codice, (codice, None))
        if voci is None or not permesso or not re.fullmatch(r"[a-z0-9_]{1,100}", codice) or Elenco.objects.filter(nome=nome).exists():
            mancano.append(nome)
        else:
            Elenco.objects.create(codice=codice, nome=nome, voci=voci)
            creati.append(nome)
    avvisi = []
    if creati:
        avvisi.append(t("Ho creato anche gli elenchi che usa: {creati}.", creati=', '.join(creati)))
    if mancano:
        avvisi.append(t("Il processo usa elenchi che qui non ci sono: {mancano}. Chiedi all'amministratore di crearli e poi "
                        "scegli quello giusto in ogni campo «Lista».", mancano=', '.join(mancano)))
    return avvisi
