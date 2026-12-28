"""Collega SpiffWorkflow al database.

Ogni operazione blocca la richiesta, rilegge lo stato del motore, lo fa
avanzare e salva tutto insieme: se qualcosa fallisce, non cambia nulla.
"""

import logging

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.exceptions import SpiffWorkflowException
from SpiffWorkflow.util.task import TaskState

from .definizione import leggi_bpmn
from .models import Allegato, Attivita, Documento, Richiesta
from .posta import prepara_email
from .stampa import crea_pdf, valori_richiesta

log = logging.getLogger(__name__)
serializzatore = BpmnWorkflowSerializer()


class OperazioneNonValida(Exception):
    """L'operazione non è permessa; il messaggio è per l'utente."""


def avvia(processo, utente):
    if not processo.attivo:
        raise OperazioneNonValida("Questo processo non è attivo.")
    if not utente.groups.filter(pk=processo.ruolo_avvio_id).exists():
        raise OperazioneNonValida(f"Per avviare questo processo serve il ruolo {processo.ruolo_avvio}.")
    flusso = BpmnWorkflow(leggi_bpmn(processo.bpmn))
    flusso.task_tree.data.update(processo.valori_parametri())
    with transaction.atomic():
        richiesta = Richiesta(processo=processo, richiedente=utente, moduli=processo.moduli)
        nuove = _avanza(richiesta, flusso)
        _avvisa(richiesta, utente, flusso.task_tree.data, nuove)
    return richiesta


def _avanza(richiesta, flusso):
    try:
        flusso.do_engine_steps()
    except SpiffWorkflowException as errore:
        log.exception("Il motore si è fermato sulla richiesta %s", richiesta.pk)
        raise OperazioneNonValida(
            "Il processo non riesce a proseguire. Niente è stato salvato: avvisa chi amministra il programma."
        ) from errore
    if flusso.is_completed():
        richiesta.stato = Richiesta.Stato.CONCLUSA
        fine = [t for t in flusso.get_tasks(state=TaskState.COMPLETED)
                if type(t.task_spec).__name__ == "EndEvent" and t.task_spec.bpmn_id]
        richiesta.esito = (fine[-1].task_spec.bpmn_name or "") if fine else ""
    richiesta.flusso = serializzatore.serialize_json(flusso)
    richiesta.save()
    note = set(richiesta.attivita.values_list("compito", flat=True))
    nuove = []
    for compito in flusso.get_tasks(state=TaskState.READY, manual=True):
        if compito.id in note:
            continue
        codice = compito.task_spec.bpmn_id
        al_richiedente = richiesta.scheda(codice).get("al_richiedente")
        nuove.append(Attivita.objects.create(
            richiesta=richiesta, compito=compito.id, codice=codice, nome=compito.task_spec.bpmn_name,
            ruolo=None if al_richiedente else Group.objects.get_or_create(name=compito.task_spec.lane)[0],
            assegnata_a=richiesta.richiedente if al_richiedente else None))
    return nuove


def _avvisa(richiesta, utente, dati, nuove, completata=None):
    """Prepara le email per ciò che è appena successo."""
    if not richiesta.moduli.get("email"):
        return
    # Riletta, perché le regole su chi può svolgere un'attività guardano lo storico.
    richiesta = Richiesta.objects.get(pk=richiesta.pk)
    if completata:
        prepara_email(richiesta, "completata", utente, dati, completata)
    for attivita in nuove:
        attivita.richiesta = richiesta
        prepara_email(richiesta, "attivata", utente, dati, attivita, incaricati(attivita, utente))
    if richiesta.stato != Richiesta.Stato.IN_CORSO:
        prepara_email(richiesta, richiesta.stato, utente, dati)


def incaricati(attivita, utente=None):
    """Chi può svolgere un'attività aperta. Non comprende `utente` se è già sua: sa di averla."""
    if attivita.assegnata_a_id:
        return [] if utente and attivita.assegnata_a_id == utente.pk else [attivita.assegnata_a]
    persone = get_user_model().objects.filter(is_active=True, groups=attivita.ruolo).prefetch_related("groups")
    return [p for p in persone if motivo_blocco(attivita, p) is None]


def avvisa_incaricato(attivita, utente):
    """Dopo un'assegnazione dall'amministrazione: avvisa solo la persona scelta."""
    richiesta = attivita.richiesta
    if attivita.assegnata_a_id and richiesta.moduli.get("email"):
        prepara_email(richiesta, "attivata", utente, dati_noti(richiesta), attivita,
                      incaricati(attivita, utente), solo_incaricati=True)


def dati_noti(richiesta):
    """Tutto ciò che un campo calcolato può usare: i valori da impostare e i dati già inseriti."""
    return _dati_avvio(richiesta) | richiesta.dati


def _dati_avvio(richiesta):
    """I valori da impostare com'erano quando la richiesta è stata avviata."""
    return dict(serializzatore.deserialize_json(richiesta.flusso).task_tree.data)


def motivo_blocco(attivita, utente):
    """Dice perché l'utente non può svolgere l'attività; None se può."""
    if attivita.assegnata_a_id and attivita.assegnata_a_id != utente.pk:
        return "Questa attività è già di un'altra persona."
    affidata = attivita.assegnata_a_id and attivita.assegnata_da_id
    if attivita.ruolo_id and not affidata and attivita.ruolo_id not in {g.pk for g in utente.groups.all()}:
        return f"Per questa attività serve il ruolo {attivita.ruolo}."
    return None if affidata and attivita.regola_ignorata else incompatibilita(attivita, utente)


def incompatibilita(attivita, utente):
    """Dice perché l'attività spetta a un'altra persona, qualunque ruolo abbia l'utente; None se può svolgerla."""
    richiesta, scheda, motivi = attivita.richiesta, attivita.scheda, []
    if scheda.get("non_richiedente") and richiesta.richiedente_id == utente.pk:
        motivi.append("Non puoi approvare una tua richiesta.")
    for codice in scheda.get("diverso_da", []):
        ultima = max((a for a in richiesta.attivita.all() if a.codice == codice and a.completata_il),
                     key=lambda a: a.completata_il, default=None)
        if ultima and ultima.completata_da_id == utente.pk:
            motivi.append(f"Hai già svolto «{ultima.nome}»: qui serve un'altra persona.")
    return " ".join(motivi) or None


def _aperte():
    return Attivita.objects.aperte().select_related(
        "richiesta__processo", "richiesta__richiedente", "ruolo").prefetch_related("richiesta__attivita")


def escluse(utente):
    """Coppie (attività, motivo) che spettano a un ruolo dell'utente, ma non a lui per le regole del processo."""
    libere = _aperte().filter(assegnata_a=None, ruolo__in=utente.groups.all())
    return [(a, motivo) for a in libere if (motivo := motivo_blocco(a, utente))]


def da_fare(utente):
    """Restituisce (attività assegnate all'utente, attività che può prendere in carico)."""
    aperte = _aperte()
    libere = aperte.filter(assegnata_a=None, ruolo__in=utente.groups.all())
    return list(aperte.filter(assegnata_a=utente)), [a for a in libere if motivo_blocco(a, utente) is None]


def _blocca(attivita):
    """Blocca la richiesta e rilegge l'attività, che deve essere ancora aperta."""
    Richiesta.objects.select_for_update().get(pk=attivita.richiesta_id)
    aperta = Attivita.objects.aperte().select_related("richiesta", "ruolo").filter(pk=attivita.pk).first()
    if aperta is None:
        raise OperazioneNonValida("Questa attività è già stata completata.")
    return aperta


@transaction.atomic
def prendi_in_carico(attivita, utente):
    attivita = _blocca(attivita)
    motivo = motivo_blocco(attivita, utente)
    if motivo:
        raise OperazioneNonValida(motivo)
    if attivita.assegnata_a_id is None:
        attivita.assegnata_a, attivita.assegnata_da, attivita.regola_ignorata = utente, None, ""
        attivita.save(update_fields=["assegnata_a", "assegnata_da", "regola_ignorata"])


@transaction.atomic
def rilascia(attivita, utente):
    attivita = _blocca(attivita)
    if attivita.assegnata_a_id != utente.pk or attivita.ruolo_id is None:
        raise OperazioneNonValida("Puoi rilasciare solo un'attività di gruppo che hai in carico.")
    attivita.assegnata_a, attivita.assegnata_da, attivita.regola_ignorata = None, None, ""
    attivita.save(update_fields=["assegnata_a", "assegnata_da", "regola_ignorata"])


@transaction.atomic
def completa(attivita, utente, dati, allegati=()):
    """Completa l'attività con dati già controllati dal modulo.

    `allegati` contiene coppie (nome del campo, file caricato).
    """
    attivita = _blocca(attivita)
    motivo = motivo_blocco(attivita, utente)
    if motivo is None and attivita.assegnata_a_id != utente.pk:
        motivo = "Prima prendi in carico l'attività."
    if motivo:
        raise OperazioneNonValida(motivo)
    richiesta = attivita.richiesta
    attivita.completata_da, attivita.completata_il, attivita.dati = utente, timezone.now(), dati
    attivita.esito = _etichetta_esito(attivita.scheda, dati)
    attivita.save()
    for campo, file in allegati:
        Allegato.objects.create(attivita=attivita, campo=campo, nome=file.name[-255:], file=file)

    flusso = serializzatore.deserialize_json(richiesta.flusso)
    compito = flusso.get_task_from_id(attivita.compito)
    compito.data.update(dati)
    compito.run()
    richiesta.dati = {**richiesta.dati, **dati}
    if isinstance(dati.get("oggetto"), str):
        richiesta.titolo = dati["oggetto"][:200]
    nuove = _avanza(richiesta, flusso)
    _crea_documenti(attivita, compito.data)
    _avvisa(richiesta, utente, compito.data, nuove, attivita)
    return richiesta


def _crea_documenti(attivita, dati):
    """Crea i PDF previsti dopo questa attività. `dati` comprende anche i valori impostati all'avvio."""
    previsti = [d for d in attivita.richiesta.moduli.get("documenti", []) if d["dopo"] == attivita.codice and (
        "solo_se" not in d or dati.get(d["solo_se"]["campo"]) in d["solo_se"]["valori"])]
    if not previsti:
        return
    valori = valori_richiesta(attivita.richiesta, dati)
    for documento in previsti:
        try:
            pdf = crea_pdf(documento, valori)
        except Exception as errore:  # un documento mancante non deve passare inosservato
            log.exception("Documento %s non creato per la richiesta %s", documento["nome"], attivita.richiesta_id)
            raise OperazioneNonValida(
                f"Non riesco a creare il documento «{documento['titolo']}». Niente è stato salvato: "
                "avvisa chi amministra il programma.") from errore
        Documento.objects.create(attivita=attivita, codice=documento["nome"], titolo=documento["titolo"],
                                 file=ContentFile(pdf, name="documento.pdf"))


def _etichetta_esito(scheda, dati):
    for campo in scheda.get("campi", []):
        if campo["nome"] == scheda.get("campo_esito"):
            return dict(campo["scelte"]).get(dati.get(campo["nome"]), "")
    return ""


@transaction.atomic
def annulla(richiesta, utente):
    richiesta = Richiesta.objects.select_for_update().get(pk=richiesta.pk)
    if richiesta.richiedente_id != utente.pk or not richiesta.annullabile:
        raise OperazioneNonValida("Questa richiesta non si può più annullare.")
    richiesta.stato = Richiesta.Stato.ANNULLATA
    richiesta.save(update_fields=["stato", "aggiornata"])
    _avvisa(richiesta, utente, _dati_avvio(richiesta) | richiesta.dati, [])
