"""Dove si trova una richiesta sul disegno BPMN con cui è partita."""

from lxml import etree
from SpiffWorkflow.bpmn.specs.mixins.unstructured_join import UnstructuredJoin
from SpiffWorkflow.util.task import TaskState

from .definizione import DefinizioneNonValida, leggi_bpmn
from .models import Richiesta
from .motore import serializzatore

BPMN = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
FATTI = TaskState.COMPLETED
RAGGIUNTI = TaskState.COMPLETED | TaskState.READY | TaskState.WAITING | TaskState.STARTED


def disegno(richiesta):
    """Il BPMN in vigore all'avvio della richiesta; None se non è fra le versioni conservate."""
    versione = richiesta.versione or versione_dell_avvio(richiesta)
    return versione and versione.bpmn


def versione_dell_avvio(richiesta):
    # Le richieste nate prima della 1.9.0 non ricordano la versione: si cerca quella con gli stessi moduli e gli stessi passi.
    uguali = [v for v in richiesta.processo.versioni.all() if v.moduli == richiesta.moduli]
    if not uguali:
        return None
    passi = _passi(serializzatore.deserialize_json(richiesta.flusso).spec)
    # Fra versioni che differiscono solo per la posizione delle figure vale quella pubblicata prima dell'avvio.
    uguali.sort(key=lambda v: (v.pubblicata_il > richiesta.creata, -v.numero if v.pubblicata_il <= richiesta.creata else v.numero))
    for versione in uguali:
        try:
            if _passi(leggi_bpmn(versione.bpmn)) == passi:
                return versione
        except DefinizioneNonValida:
            continue
    return None


def _passi(specifica):
    return {(nome, type(s).__name__, s.bpmn_id, s.bpmn_name, s.lane, tuple(sorted(o.name if hasattr(o, "name") else o for o in s.outputs)))
            for nome, s in specifica.task_specs.items()}


def percorso(richiesta):
    """Il disegno, i passi fatti, quelli in cui la richiesta si trova adesso e le frecce percorse.

    I passi annullati da un ritorno indietro non risultano fatti: il motore li ha dimenticati, restano solo nello storico.
    """
    bpmn = disegno(richiesta)
    if bpmn is None:
        return None
    fatti, coppie = {}, set()
    for compito in serializzatore.deserialize_json(richiesta.flusso).get_tasks():
        codice = compito.task_spec.bpmn_id
        # Dove i rami si riuniscono, il motore annulla l'attesa di quelli arrivati prima: la freccia però è percorsa.
        arrivato = isinstance(compito.task_spec, UnstructuredJoin) and compito.has_state(TaskState.CANCELLED) and compito.parent.has_state(FATTI)
        if not codice or not (compito.has_state(RAGGIUNTI) or arrivato):
            continue
        if compito.has_state(FATTI):
            fatti.setdefault(codice, [])
        prima = compito.parent
        while prima and not prima.task_spec.bpmn_id:  # i passi interni del motore non sono sul disegno
            prima = prima.parent
        if prima:
            coppie.add((prima.task_spec.bpmn_id, codice))
    for a in richiesta.storico:
        if not hasattr(a, "tipo") and not a.superata_da_id:
            fatti.setdefault(a.codice, []).append(a)
    attuali = {a.codice: a for a in richiesta.attive} if richiesta.stato != Richiesta.Stato.CONCLUSA else {}
    radice = etree.fromstring(bpmn.encode(), etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, encoding="utf-8"))
    frecce = [f.get("id") for f in radice.iter(f"{BPMN}sequenceFlow") if (f.get("sourceRef"), f.get("targetRef")) in coppie]
    arrivi = [f.get("id") for f in radice.iter(f"{BPMN}endEvent") if f.get("id") in fatti
              ] if richiesta.stato == Richiesta.Stato.CONCLUSA else []
    return {"bpmn": bpmn, "fatti": fatti, "attuali": attuali, "frecce": frecce, "arrivi": arrivi}
