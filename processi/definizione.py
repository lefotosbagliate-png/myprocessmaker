"""Controllo delle definizioni di processo: il file BPMN e i moduli in JSON.

Il motore valuta come Python le condizioni scritte nel BPMN. Per questo si
accettano solo gli elementi elencati qui sotto e confronti tra campi e valori:
un file caricato non può eseguire codice.
"""

import ast
import keyword
from dataclasses import dataclass
from datetime import date

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from lxml import etree

from SpiffWorkflow.bpmn.parser import BpmnParser
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.util.task import TaskState

from . import formule
from . import variabili as memoria
from .lingue import UNITA, t

BPMN = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
DISEGNO = ("{http://www.omg.org/spec/BPMN/20100524/DI}", "{http://www.omg.org/spec/DD/20100524/")
ELEMENTI = {
    "definitions", "collaboration", "participant", "process", "laneSet", "lane", "childLaneSet", "flowNodeRef",
    "startEvent", "endEvent", "userTask", "manualTask", "exclusiveGateway", "parallelGateway",
    "sequenceFlow", "conditionExpression", "incoming", "outgoing", "documentation",
    "textAnnotation", "text", "association",
}
COMPITI = {"userTask", "manualTask"}
BIVI = {"exclusiveGateway", "parallelGateway"}
NODI = {"startEvent", "endEvent", *COMPITI, *BIVI}
ORDINE = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
NODI_AMMESSI = (
    ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.Compare,
    ast.Eq, ast.NotEq, *ORDINE, ast.In, ast.NotIn,
    ast.Name, ast.Load, ast.Constant, ast.Tuple, ast.List,
)
TIPI_DATO = {"testo", "testo_lungo", "numero", "importo", "data", "scelta", "casella", "allegato", "allegati", "immagine", "tabella", "email", "lista"}
ALLEGATI = {"allegato", "allegati", "immagine"}  # non sono dati: i file stanno a parte
TIPI_COLONNA = {"testo", "numero", "importo", "data", "scelta", "casella", "lista"}
TIPI_CAMPO = TIPI_DATO | {"titolo", "testo_fisso"}
TIPI_PARAMETRO = {"testo", "numero", "importo"}
CHIAVI_ATTIVITA = {
    "campi", "al_richiedente", "non_richiedente", "diverso_da", "annullabile", "ripropone", "campo_esito",
    "istruzioni", "pulsante", "dati_visibili", "modificabili", "larghezza",
    "variabili", "assegnata_a_variabile", "assegnata_a_gruppo", "assegnata_a_utente",
}
SCELTI = ("assegnata_a_gruppo", "assegnata_a_utente")  # {"id", "nome"}: vedi destinatari.py
CORREGGIBILI = set(TIPI_DATO) - ALLEGATI  # un allegato si aggiunge, non si corregge
DATI_FISSI = {
    "richiesta:numero", "richiesta:titolo", "richiesta:processo", "richiesta:data", "richiedente:nome",
    "richiedente:email", "oggi:data", "oggi:esteso",
}
DATI_EMAIL = {
    "richiesta:collegamento", "richiesta:esito", "destinatario:nome", "questa:attivita", "questa:persona", "questa:esito",
}
MOMENTI = {"completata", "attivata", "conclusa", "annullata"}
CHIAVI_EMAIL = {
    "nome", "titolo", "quando", "attivita", "solo_se", "da", "rispondi_a", "a", "oggetto", "contenuto", "allega",
}
DATI_ATTIVITA = ("persona", "data", "ora", "esito")
CHIAVI_DOCUMENTO = {
    "nome", "titolo", "dopo", "solo_se", "carattere", "corpo", "orientamento", "margine", "intestazione", "pie",
    "numeri", "contenuto",
}
TESTO_IN_RIGA = {"text", "campo", "hardBreak"}
BLOCCHI = {
    "paragraph", "heading", "bulletList", "orderedList", "table", "horizontalRule", "immagine", "interruzione",
}
# Che cosa può contenere ogni elemento di un documento.
CONTENUTI = {
    "doc": BLOCCHI, "paragraph": TESTO_IN_RIGA, "heading": TESTO_IN_RIGA,
    "bulletList": {"listItem"}, "orderedList": {"listItem"}, "listItem": {"paragraph", "bulletList", "orderedList"},
    "table": {"tableRow"}, "tableRow": {"tableCell", "tableHeader"},
    "tableCell": BLOCCHI - {"table", "interruzione"}, "tableHeader": BLOCCHI - {"table", "interruzione"},
}
STILI = {"bold", "italic", "underline"}
CHIAVI_CAMPO = {
    "unita",
    "nome", "etichetta", "tipo", "obbligatorio", "obbligatorio_se", "scelte", "aiuto", "larghezza", "aspetto", "colonne", "elenco",
    "formula",
}
CHIAVI_COLONNA = {"nome", "etichetta", "tipo", "obbligatorio", "scelte", "totale", "elenco", "formula", "unita"}
MAX_COLONNE = 10


class DefinizioneNonValida(Exception):
    """`elemento` è l'id del BPMN da mostrare a chi disegna, se si conosce."""

    def __init__(self, messaggio, elemento=None):
        super().__init__(messaggio)
        self.elemento = elemento


@dataclass
class Campo:
    tipo: str
    obbligatorio: bool = False
    scelte: tuple = ()


@dataclass
class Esame:
    codice: str
    ruoli: list
    ruolo_avvio: str


def _errore(messaggio, elemento=None):
    raise DefinizioneNonValida(messaggio, elemento)


def _apri(xml):
    """Legge l'XML e accetta solo gli elementi ammessi."""
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    try:
        radice = etree.fromstring(
            xml, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, encoding="utf-8"))
    except etree.XMLSyntaxError as errore:
        _errore(t("Il file BPMN non è un XML valido: {errore}", errore=errore))
    if radice.getroottree().docinfo.doctype:
        _errore(t("Il file BPMN non può contenere una dichiarazione DOCTYPE."))
    if radice.tag != BPMN + "definitions":
        _errore(t("Il file non è un BPMN 2.0."))
    for elemento in radice.iter(etree.Element):
        if elemento.tag.startswith(DISEGNO):
            continue
        if not elemento.tag.startswith(BPMN) or elemento.tag[len(BPMN):] not in ELEMENTI:
            _errore(t("Elemento non ammesso nel BPMN: {localname}.", localname=etree.QName(elemento).localname), elemento.get("id"))
    for flusso in radice.iter(BPMN + "sequenceFlow"):
        for condizione in flusso.iter(BPMN + "conditionExpression"):
            _albero(condizione.text or "", flusso.get("id"))
    processi = [p.get("id") for p in radice.iter(BPMN + "process")]
    if len(processi) != 1 or not processi[0]:
        _errore(t("Il file deve contenere un solo processo, con un id."))
    return processi[0], radice


def leggi_bpmn(xml):
    """Restituisce la specifica che il motore esegue, o solleva DefinizioneNonValida."""
    codice, radice = _apri(xml)
    return _specifica(codice, radice)


def _specifica(codice, radice):
    try:
        parser = BpmnParser()
        parser.add_bpmn_xml(radice)
        return parser.get_spec(codice)
    except Exception as errore:  # la libreria usa tipi di errore diversi
        _errore(t("Il motore non riesce a leggere il processo: {errore}", errore=errore))


def _albero(testo, flusso):
    try:
        albero = ast.parse(testo.strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        _errore(t("Condizione non valida: {quale}", quale=testo), flusso)
    for nodo in ast.walk(albero):
        if not isinstance(nodo, NODI_AMMESSI):
            _errore(t("Condizione non ammessa: {quale}. Sono permessi solo confronti tra campi e valori.", quale=testo), flusso)
    return albero


def attivita_del_disegno(xml):
    """Id delle attività presenti nel BPMN."""
    _, radice = _apri(xml)
    return {c.get("id") for tipo in COMPITI for c in radice.iter(BPMN + tipo)}


def condizioni_del_disegno(xml):
    """I testi delle condizioni sulle frecce."""
    _, radice = _apri(xml)
    return {(c.text or "").strip() for c in radice.iter(BPMN + "conditionExpression")}


def esamina(xml, moduli):
    """Controlla che disegno e moduli formino un processo eseguibile."""
    codice, radice = _apri(xml)
    nodi = {n.get("id"): n for tipo in NODI for n in radice.iter(BPMN + tipo)}
    flussi = list(radice.iter(BPMN + "sequenceFlow"))
    compiti = [n for i, n in nodi.items() if _tipo(n) in COMPITI]
    corsie = {}
    for corsia in radice.iter(BPMN + "lane"):  # le corsie interne vengono dopo e prevalgono
        for riferimento in corsia.iter(BPMN + "flowNodeRef"):
            corsie[(riferimento.text or "").strip()] = (corsia.get("name") or "").strip()
    if not compiti:
        _errore(t("Il processo non contiene attività."))
    for compito in compiti:
        nome, identificativo = (compito.get("name") or "").strip(), compito.get("id")
        if not nome:
            _errore(t("Un'attività non ha un nome."), identificativo)
        if len(nome) > 200:
            _errore(t("Il nome dell'attività è troppo lungo."), identificativo)
        if not corsie.get(identificativo):
            _errore(t("L'attività «{nome}» non è in una corsia con un nome: serve per sapere chi la svolge.", nome=nome), identificativo)
        if len(corsie[identificativo]) > 150:
            _errore(t("Il nome della corsia è troppo lungo."), identificativo)
    variabili = controlla_moduli(moduli, {c.get("id") for c in compiti})
    controlla_documenti(moduli, variabili, {c.get("id") for c in compiti})
    controlla_email(moduli, variabili, {c.get("id") for c in compiti})
    _controlla_percorsi(nodi, flussi)
    _controlla_condizioni(nodi, flussi, moduli, variabili)
    _controlla_dati_delle_formule(nodi, flussi, moduli, variabili)
    _controlla_assegnazioni(flussi, moduli)
    try:
        flusso = BpmnWorkflow(_specifica(codice, radice))
        flusso.do_engine_steps()
        prime = flusso.get_tasks(state=TaskState.READY, manual=True)
    except DefinizioneNonValida:
        raise
    except Exception as errore:
        _errore(t("Il processo non parte: {errore}", errore=errore))
    if len(prime) != 1:
        _errore(t("Il processo deve iniziare con una sola attività."))
    prima = prime[0].task_spec.bpmn_id
    if "assegnata_a_variabile" in moduli.get("attivita", {}).get(prima, {}):
        _errore(t("La prima attività non può essere assegnata a una variabile: nessuna ha ancora un valore."), prima)
    if any(chiave in moduli.get("attivita", {}).get(prima, {}) for chiave in SCELTI):
        _errore(t("La prima attività la svolge chi avvia la richiesta: per decidere chi può avviarla cambia il ruolo della sua corsia."), prima)
    return Esame(codice, list(dict.fromkeys(corsie[c.get("id")] for c in compiti)), prime[0].task_spec.lane)


def _tipo(nodo):
    return etree.QName(nodo).localname


def _nome(nodo):
    return nodo.get("name") or {
        "startEvent": t("Inizio"), "endEvent": t("Fine"), "exclusiveGateway": t("Bivio"), "parallelGateway": t("Passaggio parallelo"),
    }.get(_tipo(nodo), nodo.get("id"))


def _controlla_percorsi(nodi, flussi):
    inizi = [i for i, n in nodi.items() if _tipo(n) == "startEvent"]
    if len(inizi) != 1:
        _errore(t("Il processo deve avere un solo evento iniziale."), inizi[1] if inizi else None)
    seguenti, precedenti = {i: [] for i in nodi}, {i: [] for i in nodi}
    for flusso in flussi:
        da, a = flusso.get("sourceRef"), flusso.get("targetRef")
        if da not in nodi or a not in nodi:
            _errore(t("Una freccia non collega due elementi del processo."), flusso.get("id"))
        seguenti[da].append(a)
        precedenti[a].append(da)
    for i, nodo in nodi.items():
        if not precedenti[i] and i != inizi[0]:
            _errore(t("«{nodo}» non è collegato: nessuna freccia ci arriva.", nodo=_nome(nodo)), i)
        if not seguenti[i] and _tipo(nodo) != "endEvent":
            _errore(t("Dopo «{nodo}» il processo si interrompe: collega il passaggio successivo.", nodo=_nome(nodo)), i)
        if _tipo(nodo) == "endEvent" and not (nodo.get("name") or "").strip():
            _errore(t("Dai un nome all'evento finale: diventa l'esito della richiesta."), i)
    raggiunti, da_vedere = set(), [inizi[0]]
    while da_vedere:
        i = da_vedere.pop()
        if i not in raggiunti:
            raggiunti.add(i)
            da_vedere += seguenti[i]
    for i in nodi:
        if i not in raggiunti:
            _errore(t("«{nodi}» non si può raggiungere dall'inizio.", nodi=_nome(nodi[i])), i)
    # Un giro senza attività non si fermerebbe mai: si tolgono via via i nodi senza ingressi.
    automatici = {i for i, n in nodi.items() if _tipo(n) not in COMPITI}
    while liberi := {i for i in automatici if not automatici.intersection(precedenti[i])}:
        automatici -= liberi
    if automatici:
        _errore(t("C'è un giro senza attività: il processo non si fermerebbe mai."), sorted(automatici)[0])


def _controlla_condizioni(nodi, flussi, moduli, variabili):
    uscite = {}
    for flusso in flussi:
        uscite.setdefault(flusso.get("sourceRef"), []).append(flusso)
    noti = _campi_noti(nodi, flussi, moduli, variabili)
    for origine, frecce in uscite.items():
        nodo = nodi[origine]
        bivio = _tipo(nodo) == "exclusiveGateway" and len(frecce) > 1
        predefinita = nodo.get("default")
        if bivio and predefinita not in {f.get("id") for f in frecce}:
            _errore(t("Nel bivio «{nodo}» scegli la freccia da seguire in tutti gli altri casi.", nodo=_nome(nodo)), origine)
        for freccia in frecce:
            condizione = freccia.find(BPMN + "conditionExpression")
            testo = "" if condizione is None else (condizione.text or "").strip()
            if not bivio:
                if testo:
                    _errore(t("Una condizione vale solo su una freccia che esce da un bivio."), freccia.get("id"))
                continue
            if freccia.get("id") == predefinita:
                continue
            if not testo:
                _errore(t("Una freccia del bivio «{nodo}» non ha una condizione.", nodo=_nome(nodo)), freccia.get("id"))
            _controlla_tipi(testo, freccia.get("id"), variabili, noti[origine][1])


def _campi_noti(nodi, flussi, moduli, variabili):
    """Per ogni nodo, i dati che ci sono di certo quando il processo ci arriva e quelli che ci sono quando lo lascia."""
    precedenti = {i: [] for i in nodi}
    for flusso in flussi:
        precedenti[flusso.get("targetRef")].append(flusso.get("sourceRef"))
    parametri = {p["nome"] for p in moduli.get("parametri", [])}
    schede = {i: moduli.get("attivita", {}).get(i, {}) for i in nodi}
    propri = {i: {v["nome"] for c in s.get("campi", []) for v in (c, *totali(c))} | {v["nome"] for v in s.get("variabili", [])}
              for i, s in schede.items()}
    prima, noti = {}, {i: set(variabili) for i in nodi}
    cambiato = True
    while cambiato:
        cambiato = False
        for i, nodo in nodi.items():
            arrivi = [noti[p] for p in precedenti[i]]
            if not arrivi:
                insieme = set(parametri)
            elif _tipo(nodo) == "parallelGateway":
                insieme = set.union(*arrivi)
            else:
                insieme = set.intersection(*arrivi)
            prima[i] = insieme
            insieme = (insieme | propri[i]) & set(variabili)
            if insieme != noti[i]:
                noti[i], cambiato = insieme, True
    return {i: (prima[i], noti[i]) for i in nodi}


def _controlla_tipi(testo, flusso, variabili, noti):
    albero = _albero(testo, flusso)
    nomi = {n.id for n in ast.walk(albero) if isinstance(n, ast.Name)}
    if nomi - set(variabili):
        _errore(t("La condizione «{quale}» usa campi che nessun modulo contiene: {nomi}.", quale=testo, nomi=', '.join(sorted(nomi - set(variabili)))), flusso)
    if any(variabili[n].tipo == "tabella" for n in nomi):
        _errore(t("La condizione «{quale}» usa una tabella: usa il totale di una sua colonna.", quale=testo), flusso)
    if nomi - noti:
        _errore(t("La condizione «{quale}» usa campi che a quel punto possono non essere ancora compilati: {nomi}.", quale=testo, nomi=', '.join(sorted(nomi - noti))), flusso)
    for confronto in (n for n in ast.walk(albero) if isinstance(n, ast.Compare)):
        termini = [confronto.left, *confronto.comparators]
        campi = [variabili[t.id] for t in termini if isinstance(t, ast.Name)]
        valori = [t.value for t in termini if isinstance(t, ast.Constant)]
        if any(isinstance(o, ORDINE) for o in confronto.ops):
            famiglie = {"numero" if c.tipo in {"numero", "importo"} else c.tipo for c in campi} | {
                "numero" if type(v) is int else "data" for v in valori}
            if len(famiglie) != 1 or not famiglie <= {"numero", "data"} or len(campi) + len(valori) != len(termini):
                _errore(t("La condizione «{quale}» confronta valori di tipo diverso.", quale=testo), flusso)
            if not all(c.obbligatorio for c in campi):
                _errore(t("Per usarlo in «{quale}», il campo deve essere obbligatorio.", quale=testo), flusso)
        for campo in campi:
            for valore in valori:
                if campo.tipo == "scelta" and valore not in campo.scelte:
                    _errore(t("La condizione «{quale}» usa una scelta che il campo non prevede.", quale=testo), flusso)


def controlla_moduli(moduli, compiti):
    """Controlla i moduli e restituisce i campi e i parametri, per nome."""
    if not isinstance(moduli, dict) or set(moduli) - {"parametri", "attivita", "documenti", "email"}:
        _errore(t("Il file dei moduli deve contenere solo «parametri», «attivita», «documenti» e «email»."))
    variabili = {}
    parametri, attivita = moduli.get("parametri", []), moduli.get("attivita", {})
    if not isinstance(parametri, list) or not isinstance(attivita, dict):
        _errore(t("Nel file dei moduli «parametri» è un elenco e «attivita» un oggetto."))
    for parametro in parametri:
        if not isinstance(parametro, dict) or set(parametro) != {"nome", "etichetta", "tipo", "predefinito"}:
            _errore(t("Ogni valore da impostare ha nome, etichetta, tipo e predefinito."))
        _controlla_nome(parametro["nome"])
        _controlla_testo(parametro["etichetta"], t("Un valore da impostare non ha un'etichetta."))
        if parametro["tipo"] not in TIPI_PARAMETRO:
            _errore(t("Tipo di valore sconosciuto: {tipo}.", tipo=parametro['tipo']))
        atteso = str if parametro["tipo"] == "testo" else int
        if type(parametro["predefinito"]) is not atteso:
            _errore(t("Il valore iniziale di «{etichetta}» non corrisponde al tipo.", etichetta=parametro['etichetta']))
        if parametro["nome"] in variabili:
            _errore(t("Il nome {nome} è usato due volte.", nome=parametro['nome']))
        variabili[parametro["nome"]] = Campo(parametro["tipo"], obbligatorio=True)
    parametri = set(variabili)
    for codice, scheda in attivita.items():
        if codice not in compiti:
            _errore(t("Il modulo «{codice}» non corrisponde a un'attività del disegno.", codice=codice))
        propri = controlla_scheda(scheda, codice)
        if set(scheda.get("diverso_da", [])) - set(compiti):
            _errore(t("La regola sulle persone diverse indica un'attività che non esiste più."), codice)
        for nome, campo in propri.items():
            altro = variabili.get(nome)
            if nome in parametri or (altro and altro.tipo != campo.tipo):
                _errore(t("Il nome {nome} è già usato per un altro tipo di dato.", nome=nome), codice)
            if altro:  # lo stesso campo in due attività: vale la regola meno stretta
                campo = Campo(campo.tipo, campo.obbligatorio and altro.obbligatorio, campo.scelte + altro.scelte)
            variabili[nome] = campo
    voci = voci_dati(moduli)
    for codice, scheda in attivita.items():
        for nome, sempre in controlla_formule(scheda, voci, codice).items():
            altri = [c for s in attivita.values() for c in s.get("campi", []) if c["nome"] == nome and "formula" not in c]
            variabili[nome].obbligatorio = sempre and all(c.get("obbligatorio") for c in altri)
    _controlla_variabili_del_processo(attivita, voci, variabili)
    return variabili


def _controlla_variabili_del_processo(attivita, voci, variabili):
    """Aggiunge a `variabili` quelle definite nei moduli. Più attività possono impostare la stessa: vale l'ultimo valore."""
    dati, nuove = dict(variabili), {}
    for codice, scheda in attivita.items():
        for variabile in scheda.get("variabili", []):
            nome, etichetta, da = variabile["nome"], variabile["etichetta"], memoria.campo(variabile)
            if nome in dati:
                _errore(t("Il nome {nome} è già usato per un altro tipo di dato.", nome=nome), codice)
            if da is not None and da not in dati:
                _errore(t("La variabile «{etichetta}» prende il valore da un campo che non c'è più.", etichetta=etichetta), codice)
            voce = memoria.voce(variabile, voci)
            if voce["tipo"] == "tabella":
                _errore(t("La variabile «{etichetta}» non può contenere una tabella: usa il totale di una sua colonna.", etichetta=etichetta), codice)
            sempre = dati[da].obbligatorio if da is not None else voce["obbligatorio"]
            campo, altra = Campo(voce["tipo"], sempre, dati[da].scelte if da is not None else ()), nuove.get(nome)
            if altra:
                if altra.tipo != campo.tipo:
                    _errore(t("La variabile «{etichetta}» è impostata in più attività con valori di tipo diverso.", etichetta=etichetta), codice)
                campo = Campo(campo.tipo, campo.obbligatorio and altra.obbligatorio, campo.scelte + altra.scelte)
            nuove[nome] = campo
    variabili |= nuove


def voci_dati(moduli):
    """Tutti i dati di un processo per nome: campi, totali delle tabelle e valori da impostare."""
    voci = {p["nome"]: p for p in moduli.get("parametri", [])}
    schede = moduli.get("attivita", {}).values()
    for scheda in schede:
        voci |= _voci_scheda(scheda)
    nuove = {}
    for variabile in (v for s in schede for v in s.get("variabili", [])):
        voce = memoria.voce(variabile, voci)
        altra = nuove.setdefault(voce["nome"], voce)
        if altra is not voce and "scelte" in altra and "scelte" in voce:
            altra["scelte"] = altra["scelte"] + [s for s in voce["scelte"] if s not in altra["scelte"]]
        altra["obbligatorio"] = bool(altra.get("obbligatorio") and voce.get("obbligatorio"))
    return nuove | voci


def variabili_di_persone(moduli):
    """I nomi delle variabili che contengono un utente: a loro si può assegnare un'attività."""
    return {v["nome"] for s in moduli.get("attivita", {}).values() for v in s.get("variabili", []) if v["origine"] in memoria.DI_PERSONE}


def _voci_scheda(scheda):
    return {v["nome"]: v for c in scheda.get("campi", []) if c["tipo"] in TIPI_DATO for v in (c, *totali(c))}


def controlla_formule(scheda, altre, codice=None, incomplete=False):
    """Controlla i campi calcolati di un modulo e dice, per nome, se il risultato c'è sempre.

    `altre` sono i dati degli altri moduli. Con `incomplete` si accetta una formula ancora vuota.
    """
    esiti = {}

    def controlla(voce, voci, dove):
        if incomplete and not voce["formula"].strip():
            return
        try:
            esiti[voce["nome"]] = formule.controlla(voce, voci)
        except formule.FormulaNonValida as errore:
            _errore(t("Campo calcolato «{etichetta}»{dove}: {errore}.", etichetta=voce['etichetta'], dove=dove, errore=errore), codice)

    proprie = _voci_scheda(scheda)
    dopo = {c["nome"] for c in scheda.get("campi", []) if "formula" in c}
    for campo in scheda.get("campi", []):
        if campo["tipo"] == "tabella":
            colonne, seguenti = {c["nome"]: c for c in campo["colonne"]}, {c["nome"] for c in campo["colonne"] if "formula" in c}
            for colonna in campo["colonne"]:
                if "formula" in colonna:
                    _controlla_ordine(colonna, seguenti, codice)
                    controlla(colonna, colonne, (" " + t("della tabella «{etichetta}»", etichetta=campo['etichetta'])))
                    seguenti.discard(colonna["nome"])
        elif "formula" in campo:
            _controlla_ordine(campo, dopo, codice)
            controlla(campo, altre | proprie, "")
            dopo.discard(campo["nome"])
    propri = {c["nome"] for c in scheda.get("campi", [])}
    return {n: e for n, e in esiti.items() if n in propri}


def _controlla_ordine(voce, dopo, codice):
    if dopo & formule.nomi(voce["formula"]):
        _errore(t("Il campo calcolato «{etichetta}» usa sé stesso o un altro campo calcolato che viene dopo: spostalo più "
                  "in basso.", etichetta=voce['etichetta']), codice)


def _controlla_dati_delle_formule(nodi, flussi, moduli, variabili):
    """Una formula o una variabile può usare i dati di altre attività solo se a quel punto ci sono di sicuro."""
    noti = _campi_noti(nodi, flussi, moduli, variabili)
    for codice, scheda in moduli.get("attivita", {}).items():
        # Le variabili di questa attività si impostano all'invio: mentre si compila non ci sono ancora.
        prima, propri = noti[codice][0], set(_voci_scheda(scheda))
        for variabile in scheda.get("variabili", []):
            if (da := memoria.campo(variabile)) is not None and da not in prima | propri:
                _errore(t("La variabile «{etichetta}» usa un dato che a quel punto può non esserci ancora: {da}.", etichetta=variabile["etichetta"], da=da), codice)
        for campo in scheda.get("campi", []):
            if mancano := formule.nomi(campo.get("formula", "")) - prima - propri:
                _errore(t("Il campo calcolato «{etichetta}» usa dati che a quel punto possono non esserci ancora: {mancano}.", etichetta=campo['etichetta'], mancano=', '.join(sorted(mancano))), codice)


def _controlla_assegnazioni(flussi, moduli):
    """Un'attività si può assegnare a una variabile che contiene una persona, se un'attività precedente la imposta.

    Che poi abbia sempre un valore non è richiesto: se è vuota, l'attività la assegna l'amministratore.
    """
    schede, persone, precedenti = moduli.get("attivita", {}), variabili_di_persone(moduli), {}
    for flusso in flussi:
        precedenti.setdefault(flusso.get("targetRef"), []).append(flusso.get("sourceRef"))
    for codice, scheda in schede.items():
        if "assegnata_a_gruppo" in scheda and scheda["assegnata_a_gruppo"]["id"] is None:
            _errore(t("Scegli il gruppo a cui assegnare l'attività."), codice)
        if "assegnata_a_utente" in scheda and scheda["assegnata_a_utente"]["id"] is None:
            _errore(t("Scegli l'utente a cui assegnare l'attività."), codice)
        if "assegnata_a_variabile" not in scheda:
            continue
        nome = scheda["assegnata_a_variabile"]
        if nome not in persone:
            _errore(t("Scegli la variabile con la persona a cui assegnare l'attività."), codice)
        viste, da_vedere = set(), list(precedenti.get(codice, []))
        while da_vedere:
            nodo = da_vedere.pop()
            if nodo not in viste:
                viste.add(nodo)
                da_vedere += precedenti.get(nodo, [])
        if not any(v["nome"] == nome for c in viste for v in schede.get(c, {}).get("variabili", [])):
            _errore(t("Nessuna attività precedente imposta la variabile a cui questa è assegnata."), codice)


def elenchi_usati(moduli):
    """I codici degli elenchi da cui prendono i valori i campi «lista»."""
    campi = [c for s in moduli.get("attivita", {}).values() for c in s.get("campi", [])]
    return {v.get("elenco") for c in campi for v in (c, *(c.get("colonne") or [])) if v.get("tipo") == "lista"}


def controlla_scheda(scheda, codice=None):
    """Controlla il modulo di un'attività e restituisce i suoi dati, per nome."""
    if not isinstance(scheda, dict) or set(scheda) - CHIAVI_ATTIVITA:
        _errore(t("Il modulo contiene voci sconosciute."), codice)
    if not isinstance(scheda.get("campi", []), list):
        _errore(t("I campi del modulo devono essere un elenco."), codice)
    for chiave in ("istruzioni", "pulsante"):
        if not isinstance(scheda.get(chiave, ""), str) or len(scheda.get(chiave, "")) > 2000:
            _errore(t("Istruzioni e pulsante devono essere testi."), codice)
    if scheda.get("larghezza", "piena") != "piena":
        _errore(t("La larghezza del modulo non è valida."), codice)
    for chiave in ("diverso_da", "dati_visibili", "modificabili"):
        if not isinstance(scheda.get(chiave, []), list) or not all(isinstance(v, str) for v in scheda.get(chiave, [])):
            _errore(t("«{chiave}» deve essere un elenco di nomi.", chiave=chiave), codice)
    propri, nomi = {}, set()
    for campo in scheda.get("campi", []):
        _controlla_campo(codice, campo, propri, nomi)
    if scheda.get("campo_esito") and getattr(propri.get(scheda["campo_esito"]), "tipo", None) != "scelta":
        _errore(t("Il campo che dà l'esito deve essere una scelta di questo modulo."), codice)
    _controlla_variabili(scheda.get("variabili", []), codice)
    if "assegnata_a_variabile" in scheda and (not isinstance(scheda["assegnata_a_variabile"], str) or scheda.get("al_richiedente")):
        _errore(t("Scegli la variabile con la persona a cui assegnare l'attività."), codice)
    for chiave in SCELTI:
        scelta = scheda.get(chiave, {"id": None, "nome": ""})
        if not isinstance(scelta, dict) or set(scelta) != {"id", "nome"} or type(scelta["id"]) not in (int, type(None)) or (
                not isinstance(scelta["nome"], str) or len(scelta["nome"]) > 150):
            _errore(t("Il gruppo o l'utente a cui è assegnata l'attività non è scritto bene: sceglilo di nuovo."), codice)
    if sum(chiave in scheda for chiave in ("assegnata_a_variabile", *SCELTI)) + bool(scheda.get("al_richiedente")) > 1:
        _errore(t("L'attività può essere assegnata in un modo solo: scegli di nuovo «Assegnata a»."), codice)
    return {n: c for n, c in propri.items() if c.tipo not in ALLEGATI}


def _controlla_variabili(variabili, codice):
    if not isinstance(variabili, list):
        _errore(t("Le variabili del modulo devono essere un elenco."), codice)
    nomi = set()
    for variabile in variabili:
        chiavi = {"nome", "etichetta", "origine"} | ({"tipo", "valore"} if isinstance(variabile, dict) and variabile.get("origine") == "valore" else set())
        if not isinstance(variabile, dict) or set(variabile) != chiavi:
            _errore(t("Una variabile del modulo ha voci mancanti o sconosciute."), codice)
        nome, etichetta, origine = variabile["nome"], variabile["etichetta"], variabile["origine"]
        _controlla_nome(nome, codice)
        _controlla_testo(etichetta, t("Una variabile non ha un nome."), codice)
        if nome in nomi:
            _errore(t("La variabile «{etichetta}» è ripetuta nella stessa attività.", etichetta=etichetta), codice)
        nomi.add(nome)
        if origine == "valore":
            if not _valore_fisso(variabile["tipo"], variabile["valore"]):
                _errore(t("Il valore della variabile «{etichetta}» non corrisponde al tipo.", etichetta=etichetta), codice)
        elif not isinstance(origine, str) or origine not in memoria.SISTEMA and not (origine.startswith("campo:") and origine != "campo:"):
            _errore(t("Scegli da dove la variabile «{etichetta}» prende il valore.", etichetta=etichetta), codice)


def _valore_fisso(tipo, valore):
    if not isinstance(tipo, str) or tipo not in memoria.TIPI_FISSI or type(valore) is not memoria.TIPI_FISSI[tipo]:
        return False
    if tipo == "data":
        try:
            date.fromisoformat(valore)
        except ValueError:
            return False
    return len(valore) <= 5000 if isinstance(valore, str) else abs(valore) < formule.MASSIMO


def _controlla_nome(nome, codice=None):
    if not isinstance(nome, str) or not nome.isascii() or not nome.isidentifier() or nome.startswith("_") \
            or keyword.iskeyword(nome) or len(nome) > 100:
        _errore(t("Nome non valido: {nome}. Usa lettere senza accenti, numeri e _.", nome=repr(nome)), codice)


def _controlla_testo(testo, messaggio, codice=None):
    if not isinstance(testo, str) or not testo.strip():
        _errore(messaggio, codice)


def _controlla_campo(codice, campo, propri, nomi):
    if not isinstance(campo, dict) or set(campo) - CHIAVI_CAMPO or not {"nome", "etichetta", "tipo"} <= set(campo):
        _errore(t("Un campo del modulo ha voci mancanti o sconosciute."), codice)
    nome, tipo, etichetta = campo["nome"], campo["tipo"], campo["etichetta"]
    _controlla_nome(nome, codice)
    _controlla_testo(etichetta, t("Un campo del modulo non ha un'etichetta."), codice)
    if nome in nomi:
        _errore(t("Il campo {nome} è ripetuto nel modulo.", nome=nome), codice)
    nomi.add(nome)
    if not isinstance(tipo, str) or tipo not in TIPI_CAMPO:
        _errore(t("Tipo di campo sconosciuto: {tipo}.", tipo=tipo), codice)
    if not isinstance(campo.get("aiuto", ""), str):
        _errore(t("L'aiuto di «{etichetta}» deve essere un testo.", etichetta=etichetta), codice)
    if campo.get("larghezza", "intera") not in ("intera", "meta") or campo.get("aspetto", "elenco") not in ("elenco", "menu"):
        _errore(t("L'aspetto di «{etichetta}» non è valido.", etichetta=etichetta), codice)
    if tipo not in TIPI_DATO:
        return
    valori = ()
    if tipo == "scelta":
        scelte = campo.get("scelte")
        if not isinstance(scelte, list) or not scelte or not all(
            isinstance(s, list) and len(s) == 2 and all(isinstance(v, str) and v.strip() for v in s) for s in scelte
        ):
            _errore(t("Scrivi almeno una scelta per «{etichetta}», e nessuna vuota.", etichetta=etichetta), codice)
        valori = tuple(s[0] for s in scelte)
        if len(set(valori)) != len(valori):
            _errore(t("Due scelte di «{etichetta}» sono uguali.", etichetta=etichetta), codice)
    if "unita" in campo and (tipo != "numero" or not isinstance(campo["unita"], str) or not UNITA.fullmatch(campo["unita"])):
        _errore(t("L'unità di misura di «{etichetta}» non è valida.", etichetta=etichetta), codice)
    if tipo == "tabella":
        _controlla_colonne(codice, campo)
    if tipo == "lista" and not isinstance(campo.get("elenco"), str):
        _errore(t("Scegli l'elenco da cui «{etichetta}» prende i valori.", etichetta=etichetta), codice)
    if "formula" in campo and (not isinstance(campo["formula"], str) or tipo not in formule.RISULTATI
                               or {"obbligatorio", "obbligatorio_se"} & set(campo)):
        _errore(t("Il campo calcolato «{etichetta}» non è valido.", etichetta=etichetta), codice)
    for totale in totali(campo):
        if totale["nome"] in nomi:
            _errore(t("Il nome {nome} è già usato dal totale di «{etichetta}».", nome=totale['nome'], etichetta=etichetta), codice)
        nomi.add(totale["nome"])
        propri[totale["nome"]] = Campo(totale["tipo"], True)
    regola = campo.get("obbligatorio_se")
    if regola is not None and not (
        isinstance(regola, dict) and set(regola) == {"campo", "valori"} and isinstance(regola["valori"], list)
        and isinstance(regola["campo"], str) and regola["campo"] in propri
        and all(isinstance(v, str) and v in propri[regola["campo"]].scelte for v in regola["valori"])
    ):
        _errore(t("La regola «obbligatorio se» di «{etichetta}» deve indicare una scelta che viene prima nel modulo.", etichetta=etichetta), codice)
    propri[nome] = Campo(tipo, bool(campo.get("obbligatorio")), valori)


def _controlla_colonne(codice, tabella):
    colonne, etichetta = tabella.get("colonne"), tabella["etichetta"]
    if not isinstance(colonne, list) or not 1 <= len(colonne) <= MAX_COLONNE:
        _errore(t("La tabella «{etichetta}» deve avere da 1 a {max_colonne} colonne.", etichetta=etichetta, max_colonne=MAX_COLONNE), codice)
    nomi = set()
    for colonna in colonne:
        if not isinstance(colonna, dict) or set(colonna) - CHIAVI_COLONNA or colonna.get("tipo") not in TIPI_COLONNA:
            _errore(t("Una colonna della tabella «{etichetta}» non è valida.", etichetta=etichetta), codice)
        _controlla_campo(codice, {c: v for c, v in colonna.items() if c != "totale"}, {}, nomi)


def totali(campo):
    """I totali di colonna di una tabella: dati a sé, che condizioni e documenti possono usare."""
    if campo["tipo"] != "tabella":
        return []
    return [{"nome": f"{campo['nome']}_{c['nome']}_totale", "etichetta": t("{etichetta}: totale {etichetta2}", etichetta=campo['etichetta'], etichetta2=c['etichetta']),
             "tipo": c["tipo"], "colonna": c["nome"], "unita": c.get("unita", "")}
            for c in campo["colonne"] if c.get("totale") and c["tipo"] in ("numero", "importo")]


def _chiavi(moduli, variabili, compiti):
    """I dati che un documento o un'email possono richiamare."""
    parametri = {p["nome"] for p in moduli.get("parametri", [])}
    return DATI_FISSI | {f"{'valore' if n in parametri else 'campo'}:{n}" for n in variabili} | {
        f"attivita:{c}:{dato}" for c in compiti for dato in DATI_ATTIVITA}


def _controlla_casi(regola, moduli, attivita, cosa, dove):
    """`regola` limita un documento o un'email a certe scelte fatte nell'attività."""
    if regola is None:
        return
    campi = moduli.get("attivita", {}).get(attivita, {}).get("campi", [])
    scelte = {c["nome"]: {s[0] for s in c["scelte"]} for c in campi if c["tipo"] == "scelta"}
    if not isinstance(regola, dict) or set(regola) != {"campo", "valori"} or regola["campo"] not in scelte \
            or not isinstance(regola["valori"], list) or not regola["valori"] \
            or not all(isinstance(v, str) and v in scelte[regola["campo"]] for v in regola["valori"]):
        _errore(t("{cosa}: indica per quali scelte dell'attività vale.", cosa=cosa), dove)


def controlla_documenti(moduli, variabili, compiti):
    """Controlla i documenti da creare e i dati che richiamano."""
    documenti = moduli.get("documenti", [])
    if not isinstance(documenti, list):
        _errore(t("I documenti devono essere un elenco."))
    chiavi = _chiavi(moduli, variabili, compiti)
    nomi = set()
    for documento in documenti:
        nome = controlla_documento(documento, chiavi)
        if nome in nomi:
            _errore(t("Due documenti hanno lo stesso nome interno: {nome}.", nome=nome), f"documento:{nome}")
        nomi.add(nome)
        dove, titolo = f"documento:{nome}", documento["titolo"]
        if documento.get("dopo") not in compiti:
            _errore(t("Scegli dopo quale attività creare il documento «{titolo}».", titolo=titolo), dove)
        _controlla_casi(documento.get("solo_se"), moduli, documento["dopo"], t("Documento «{titolo}»", titolo=titolo), dove)


def controlla_documento(documento, chiavi=None):
    """Controlla un documento e ne restituisce il nome. Senza `chiavi` accetta qualsiasi dato richiamato."""
    if not isinstance(documento, dict) or set(documento) - CHIAVI_DOCUMENTO:
        _errore(t("Un documento contiene voci sconosciute."))
    nome = documento.get("nome")
    _controlla_nome(nome)
    dove = f"documento:{nome}"
    _controlla_testo(documento.get("titolo"), t("Un documento non ha un titolo."), dove)
    titolo = documento["titolo"]
    for chiave in ("titolo", "intestazione", "pie"):
        if not isinstance(documento.get(chiave, ""), str) or len(documento.get(chiave, "")) > 200:
            _errore(t("Titolo, intestazione e piè di pagina di «{titolo}» possono avere al massimo 200 caratteri.", titolo=titolo[:50]), dove)
    if documento.get("carattere", "sans") not in ("sans", "serif") \
            or documento.get("orientamento", "verticale") not in ("verticale", "orizzontale") \
            or not _intero(documento.get("corpo", 11), 8, 16) or not _intero(documento.get("margine", 20), 10, 40):
        _errore(t("Le impostazioni di pagina di «{titolo}» non sono valide.", titolo=titolo), dove)
    contenuto = documento.get("contenuto")
    if not isinstance(contenuto, dict) or contenuto.get("type") != "doc":
        _errore(t("Il documento «{titolo}» non ha un contenuto.", titolo=titolo), dove)
    _controlla_blocco(contenuto, chiavi, t("Il documento «{titolo}»", titolo=titolo), dove, 0)
    return nome


def _intero(valore, minimo, massimo):
    return type(valore) is int and minimo <= valore <= massimo


def _controlla_blocco(blocco, chiavi, cosa, dove, livello):
    tipo, attributi = blocco["type"], blocco.get("attrs") or {}
    figli, stili = blocco.get("content", []), blocco.get("marks", [])
    valido = livello < 20 and isinstance(attributi, dict) and isinstance(figli, list) and isinstance(stili, list) \
        and all(isinstance(f, dict) and f.get("type") in CONTENUTI.get(tipo, ()) for f in figli) \
        and all(isinstance(s, dict) and s.get("type") in STILI for s in stili)
    if valido and tipo == "text":
        valido = isinstance(blocco.get("text"), str)
    elif valido and tipo == "heading":
        valido = _intero(attributi.get("level"), 1, 3)
    elif valido and tipo == "immagine":
        valido = _intero(attributi.get("id"), 1, 2**62) and _intero(attributi.get("larghezza"), 5, 100)
    elif valido and tipo in ("tableCell", "tableHeader"):
        larghezze = attributi.get("colwidth")
        valido = _intero(attributi.get("colspan", 1), 1, 30) and _intero(attributi.get("rowspan", 1), 1, 200) and (
            larghezze is None or isinstance(larghezze, list) and all(_intero(v, 0, 10000) for v in larghezze))
    elif valido and tipo in ("table", "tableRow"):
        valido = bool(figli) and len(figli) <= (30 if tipo == "tableRow" else 500)
    if not valido:
        _errore(t("{cosa} contiene un elemento non ammesso.", cosa=cosa), dove)
    if tipo == "campo":
        chiave = attributi.get("chiave")
        if not isinstance(chiave, str) or chiavi is not None and chiave not in chiavi:
            _errore(t("{cosa} usa un dato che non esiste più, segnato in rosso nel testo.", cosa=cosa), dove)
    for figlio in figli:
        _controlla_blocco(figlio, chiavi, cosa, dove, livello + 1)


def controlla_email(moduli, variabili, compiti):
    """Controlla le email da inviare. Che il mittente esista lo controlla chi conosce il database."""
    elenco = moduli.get("email", [])
    if not isinstance(elenco, list):
        _errore(t("Le email devono essere un elenco."))
    chiavi = _chiavi(moduli, variabili, compiti) | DATI_EMAIL
    documenti = {d["nome"] for d in moduli.get("documenti", [])}
    nomi = set()
    for email in elenco:
        nome = controlla_testo_email(email, chiavi)
        if nome in nomi:
            _errore(t("Due email hanno lo stesso nome interno: {nome}.", nome=nome), f"email:{nome}")
        nomi.add(nome)
        dove, cosa, quando = f"email:{nome}", t("Email «{titolo}»", titolo=email['titolo']), email.get("quando")
        if quando not in MOMENTI:
            _errore(t("{cosa}: scegli quando inviarla.", cosa=cosa), dove)
        attivita = email.get("attivita")
        if quando in ("completata", "attivata") and attivita != "*" and attivita not in compiti:
            _errore(t("{cosa}: scegli l'attività.", cosa=cosa), dove)
        if email.get("solo_se") is not None and quando != "completata":
            _errore(t("{cosa}: le scelte valgono solo quando un'attività viene completata.", cosa=cosa), dove)
        _controlla_casi(email.get("solo_se"), moduli, attivita, cosa, dove)
        if type(email.get("da", 1)) is not int or email.get("rispondi_a") not in (None, "richiedente", "svolta"):
            _errore(t("{cosa}: il mittente non è valido.", cosa=cosa), dove)
        allega = email.get("allega", [])
        if not isinstance(allega, list) or not all(isinstance(a, str) and a in documenti for a in allega):
            _errore(t("{cosa}: un documento da allegare non esiste più.", cosa=cosa), dove)
        destinatari = email.get("a")
        if not isinstance(destinatari, list) or not destinatari:
            _errore(t("{cosa}: scegli almeno un destinatario.", cosa=cosa), dove)
        for a in destinatari:
            if not isinstance(a, str) or not _destinatario_valido(a, variabili, compiti, quando):
                _errore(t("{cosa}: il destinatario «{a}» non è valido.", cosa=cosa, a=a), dove)


def _destinatario_valido(a, variabili, compiti, quando):
    tipo, _, resto = a.partition(":")
    match tipo:
        case "richiedente":
            return not resto
        case "incaricato":
            return not resto and quando == "attivata"
        case "svolta":
            return resto in compiti
        case "ruolo":
            return bool(resto.strip())
        case "campo":
            return resto in variabili and variabili[resto].tipo in ("email", "testo", "persona")
    return indirizzo_valido(a)


def indirizzo_valido(testo):
    try:
        validate_email(testo)
    except ValidationError:
        return False
    return len(testo) <= 254


def controlla_testo_email(email, chiavi=None):
    """Controlla oggetto e testo di un'email e ne restituisce il nome."""
    if not isinstance(email, dict) or set(email) - CHIAVI_EMAIL:
        _errore(t("Un'email contiene voci sconosciute."))
    nome = email.get("nome")
    _controlla_nome(nome)
    dove = f"email:{nome}"
    _controlla_testo(email.get("titolo"), t("Un'email non ha un nome."), dove)
    if len(email["titolo"]) > 200:
        _errore(t("Il nome di un'email può avere al massimo 200 caratteri."), dove)
    for parte, che in (("oggetto", "l'oggetto"), ("contenuto", t("il testo"))):
        contenuto = email.get(parte)
        if not isinstance(contenuto, dict) or contenuto.get("type") != "doc" or vuoto(contenuto):
            _errore(t("Email «{titolo}»: scrivi {che}.", titolo=email['titolo'], che=che), dove)
        _controlla_blocco(contenuto, chiavi, t("L'email «{titolo}»", titolo=email['titolo']), dove, 0)
        if any(b["type"] in ("immagine", "interruzione") or parte == "oggetto" and b["type"] not in ("doc", "paragraph", "text", "campo")
               for b in blocchi(contenuto)):
            _errore(t("L'email «{titolo}» contiene un elemento non ammesso.", titolo=email['titolo']), dove)
    return nome


def blocchi(contenuto):
    da_vedere = [contenuto]
    while da_vedere:
        blocco = da_vedere.pop()
        if isinstance(blocco, dict):
            yield blocco
            figli = blocco.get("content", [])
            da_vedere += figli if isinstance(figli, list) else []


def vuoto(contenuto):
    return not any(b.get("type") == "campo" or str(b.get("text", "")).strip() for b in blocchi(contenuto))


def immagini_usate(moduli):
    """Id delle immagini richiamate dai documenti, già controllati."""
    trovate, da_vedere = set(), [d["contenuto"] for d in moduli.get("documenti", [])]
    while da_vedere:
        blocco = da_vedere.pop()
        if blocco["type"] == "immagine":
            trovate.add(blocco["attrs"]["id"])
        da_vedere += blocco.get("content", [])
    return trovate


def nomi_compiti(bpmn):
    """Nome di ogni attività, nell'ordine del disegno."""
    return {n.get("id"): n.get("name") or n.get("id") for n in _apri(bpmn)[1].iter() if isinstance(n.tag, str) and _tipo(n) in COMPITI}
