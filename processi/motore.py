"""Collega SpiffWorkflow al database.

Ogni operazione blocca la richiesta, rilegge lo stato del motore, lo fa
avanzare e salva tutto insieme: se qualcosa fallisce, non cambia nulla.
"""

import logging
import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.bpmn.specs.mixins.unstructured_join import UnstructuredJoin
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.exceptions import SpiffWorkflowException
from SpiffWorkflow.specs.ExclusiveChoice import ExclusiveChoice
from SpiffWorkflow.util.task import TaskState

from .definizione import ALLEGATI, TIPI_DATO, leggi_bpmn, totali
from .lingue import in_lingua, t
from .models import Allegato, Attivita, Documento, Intervento, Richiesta, usa_dati, va_creato
from .posta import prepara_email
from .stampa import crea_pdf, valori_richiesta
from .word import crea_docx

log = logging.getLogger(__name__)
serializzatore = BpmnWorkflowSerializer()


class OperazioneNonValida(Exception):
    """L'operazione non è permessa; il messaggio è per l'utente."""


def avvia(processo, utente):
    if not processo.attivo:
        raise OperazioneNonValida(t("Questo processo non è attivo."))
    if not utente.groups.filter(pk=processo.ruolo_avvio_id).exists():
        raise OperazioneNonValida(t("Per avviare questo processo serve il ruolo {ruolo_avvio}.", ruolo_avvio=processo.ruolo_avvio))
    flusso = BpmnWorkflow(leggi_bpmn(processo.bpmn))
    flusso.task_tree.data.update(processo.valori_parametri())
    with transaction.atomic():
        versione = next((v for v in processo.versioni.all() if (v.bpmn, v.moduli) == (processo.bpmn, processo.moduli)), None)
        richiesta = Richiesta(processo=processo, richiedente=utente, moduli=processo.moduli, versione=versione)
        nuove = _avanza(richiesta, flusso)
        _avvisa(richiesta, utente, flusso.task_tree.data, nuove)
    return richiesta


def _avanza(richiesta, flusso):
    try:
        flusso.do_engine_steps()
    except SpiffWorkflowException as errore:
        log.exception("Il motore si è fermato sulla richiesta %s", richiesta.pk)
        raise OperazioneNonValida(
            t("Il processo non riesce a proseguire. Niente è stato salvato: avvisa chi amministra il programma.")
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
        return t("Questa attività è già di un'altra persona.")
    affidata = attivita.assegnata_a_id and attivita.assegnata_da_id
    if attivita.ruolo_id and not affidata and attivita.ruolo_id not in {g.pk for g in utente.groups.all()}:
        return t("Per questa attività serve il ruolo {ruolo}.", ruolo=attivita.ruolo)
    return None if affidata and attivita.regola_ignorata else incompatibilita(attivita, utente)


def incompatibilita(attivita, utente):
    """Dice perché l'attività spetta a un'altra persona, qualunque ruolo abbia l'utente; None se può svolgerla."""
    richiesta, scheda, motivi = attivita.richiesta, attivita.scheda, []
    if scheda.get("non_richiedente") and richiesta.richiedente_id == utente.pk:
        motivi.append(t("Non puoi approvare una tua richiesta."))
    for codice in scheda.get("diverso_da", []):
        ultima = max((a for a in richiesta.attivita.all() if a.codice == codice and a.completata_il and not a.superata_da_id),
                     key=lambda a: a.completata_il, default=None)
        if ultima and ultima.completata_da_id == utente.pk:
            motivi.append(t("Hai già svolto «{nome}»: qui serve un'altra persona.", nome=ultima.nome))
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
        raise OperazioneNonValida(t("Questa attività non è più da svolgere: è già stata completata, oppure la richiesta è cambiata."))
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
        raise OperazioneNonValida(t("Puoi rilasciare solo un'attività di gruppo che hai in carico."))
    attivita.assegnata_a, attivita.assegnata_da, attivita.regola_ignorata = None, None, ""
    attivita.save(update_fields=["assegnata_a", "assegnata_da", "regola_ignorata"])


@transaction.atomic
def riassegna(attivita, utente, persona, forza=False):
    """L'amministratore affida un'attività aperta a una persona o, con None, a chi ha il ruolo. Dice se è cambiato qualcosa."""
    attivita = _blocca(attivita)
    if attivita.assegnata_a_id == (persona and persona.pk):
        return False
    if persona is None and attivita.ruolo_id is None:
        raise OperazioneNonValida(t("Questa attività non ha un ruolo: scegli una persona."))
    motivo = persona and incompatibilita(attivita, persona)
    if motivo and not forza:
        raise OperazioneNonValida(t("Le regole del processo vietano questa assegnazione: «{motivo}»", motivo=motivo))
    attivita.assegnata_a, attivita.assegnata_da = persona, utente if persona else None
    with in_lingua():  # resta scritta nello storico
        attivita.regola_ignorata = (motivo and incompatibilita(attivita, persona) or "")[:300]
    attivita.save(update_fields=["assegnata_a", "assegnata_da", "regola_ignorata"])
    avvisa_incaricato(attivita, utente)
    return True


@transaction.atomic
def completa(attivita, utente, dati, allegati=()):
    """Completa l'attività con dati già controllati dal modulo.

    `allegati` contiene coppie (nome del campo, file caricato).
    """
    attivita = _blocca(attivita)
    motivo = motivo_blocco(attivita, utente)
    if motivo is None and attivita.assegnata_a_id != utente.pk:
        motivo = t("Prima prendi in carico l'attività.")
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


def _crea_documenti(attivita, dati, chiavi=None, nome=None):
    """Crea i documenti previsti dopo questa attività, in PDF e in Word con gli stessi dati.

    `dati` comprende anche i valori impostati all'avvio. Con `chiavi` crea solo i documenti che usano quei dati, con `nome` solo quello.
    """
    previsti = [d for d in attivita.richiesta.documenti_previsti if d["dopo"] == attivita.codice and va_creato(d, dati)
                and (chiavi is None or usa_dati(d, chiavi)) and nome in (None, d["nome"])]
    if not previsti:
        return 0
    for documento in previsti:
        try:
            with in_lingua():  # un documento resta com'è: non segue la lingua di chi ha premuto il pulsante
                valori = valori_richiesta(attivita.richiesta, dati, attivita.completata_il)
                pdf, word = crea_pdf(documento, valori), crea_docx(documento, valori)
        except Exception as errore:  # un documento mancante non deve passare inosservato
            log.exception("Documento %s non creato per la richiesta %s", documento["nome"], attivita.richiesta_id)
            raise OperazioneNonValida(
                t("Non riesco a creare il documento «{titolo}». Niente è stato salvato: avvisa chi amministra il programma.", titolo=documento['titolo'])) from errore
        Documento.objects.create(attivita=attivita, codice=documento["nome"], titolo=documento["titolo"],
                                 file=ContentFile(pdf, name="documento.pdf"),
                                 word=ContentFile(word, name="documento.docx"))
    return len(previsti)


def _etichetta_esito(scheda, dati):
    for campo in scheda.get("campi", []):
        if campo["nome"] == scheda.get("campo_esito"):
            return dict(campo["scelte"]).get(dati.get(campo["nome"]), "")
    return ""


@transaction.atomic
def annulla(richiesta, utente):
    richiesta = Richiesta.objects.select_for_update().get(pk=richiesta.pk)
    if richiesta.richiedente_id != utente.pk or not richiesta.annullabile:
        raise OperazioneNonValida(t("Questa richiesta non si può più annullare."))
    richiesta.stato = Richiesta.Stato.ANNULLATA
    richiesta.save(update_fields=["stato", "aggiornata"])
    _avvisa(richiesta, utente, _dati_avvio(richiesta) | richiesta.dati, [])


# --- interventi dell'amministratore

def _torna(flusso, compito):
    """Riporta il motore a `compito`, che torna da fare, e toglie tutto ciò che ne dipendeva.

    I rami paralleli non toccati restano come sono. Se si erano già riuniti, il punto in cui si riuniscono torna in attesa.
    """
    prima = {t.id for t in flusso.get_tasks()}
    riunioni = {t.task_spec.name for t in flusso.get_tasks() if t.is_descendant_of(compito) and isinstance(t.task_spec, UnstructuredJoin)}
    flusso.reset_from_task_id(compito.id)
    for riunione in flusso.get_tasks(state=TaskState.COMPLETED):  # dall'alto: togliendo la prima spariscono le seguenti
        if riunione.task_spec.name in riunioni and riunione.id in flusso.tasks and not compito.is_descendant_of(riunione):
            flusso.reset_from_task_id(riunione.id)
    flusso.completed = False
    return prima - {t.id for t in flusso.get_tasks()} | {compito.id}


def _valide(richiesta):
    """Le attività completate che contano ancora, in ordine di tempo."""
    return sorted((a for a in richiesta.attivita.all() if a.completata_il and not a.superata_da_id), key=lambda a: (a.completata_il, a.pk))


def _da_rifare(richiesta, attivita):
    if attivita.completata_il is None or attivita.superata_da_id:
        raise OperazioneNonValida(t("Si può tornare solo a un passo completato che non è già da rifare."))
    flusso = serializzatore.deserialize_json(richiesta.flusso)
    compito = flusso.get_task_from_id(attivita.compito)
    tolti = _torna(flusso, compito)
    return flusso, compito, [a for a in richiesta.attivita.all() if a.compito in tolti and not a.superata_da_id]


def effetti_del_ritorno(attivita):
    """Le attività da rifare o da togliere se si torna ad `attivita`. Non cambia niente."""
    return _da_rifare(attivita.richiesta, attivita)[2]


@transaction.atomic
def riporta(attivita, utente, motivo=""):
    """Riporta la richiesta a un'attività già completata, che torna da svolgere. Lo storico resta."""
    richiesta = Richiesta.objects.select_for_update().get(pk=attivita.richiesta_id)
    attivita = richiesta.attivita.get(pk=attivita.pk)
    flusso, compito, superate = _da_rifare(richiesta, attivita)
    # Il passo da rifare è una nuova attività: quella di prima, con il suo codice, resta nello storico.
    vecchio, nuovo = str(compito.id), uuid.uuid4()
    flusso = serializzatore.deserialize_json(serializzatore.serialize_json(flusso).replace(vecchio, str(nuovo)))
    intervento = Intervento.objects.create(
        richiesta=richiesta, attivita=attivita, tipo=Intervento.Tipo.RITORNO, autore=utente, motivo=motivo)
    Attivita.objects.filter(pk__in=[a.pk for a in superate]).update(superata_da=intervento)
    # I dati dei passi da rifare non valgono più: restano nello storico e, per il passo riaperto, già scritti nel modulo.
    tolti = {n for a in superate for n in a.dati}
    richiesta.dati = {n: v for n, v in richiesta.dati.items() if n not in tolti}
    richiesta = _con_dati_validi(richiesta, tolti)
    richiesta.stato, richiesta.esito = Richiesta.Stato.IN_CORSO, ""
    nuove = _avanza(richiesta, flusso)
    for nuova in nuove:
        if nuova.compito == nuovo:
            nuova.riportata_da = intervento
            nuova.save(update_fields=["riportata_da"])
    _avvisa(richiesta, utente, dati_noti(richiesta), nuove)
    return richiesta


def _con_dati_validi(richiesta, nomi):
    for fatta in richiesta.attivita.exclude(completata_il=None).filter(superata_da=None).order_by("completata_il", "pk"):
        richiesta.dati |= {n: v for n, v in fatta.dati.items() if n in nomi}
    return richiesta


def scheda_correzione(attivita):
    """I campi che si possono correggere in un'attività completata, e quelli che vanno corretti in una più recente."""
    richiesta, nomi, altrove = attivita.richiesta, [], []
    for voce in (v for v in attivita.scheda.get("campi", []) if v["tipo"] in TIPI_DATO):
        ultima = _proprietarie(richiesta).get(voce["nome"], attivita)
        (nomi if ultima.pk == attivita.pk else altrove).append(voce)
    cambiabili = {n for v in nomi for n in (v["nome"], *(t["nome"] for t in totali(v)))}
    campi = [{**v, "obbligatorio": False, "aiuto": t("Il file scelto si aggiunge a quelli già presenti.")} if v["tipo"] in ALLEGATI else v
             for v in nomi] + richiesta.da_ricalcolare(cambiabili, cambiabili)
    return {"campi": [{k: v for k, v in c.items() if c["tipo"] not in ALLEGATI or k != "obbligatorio_se"} for c in campi]}, altrove


def _proprietarie(richiesta):
    """Per ogni dato, l'ultima attività valida che l'ha scritto."""
    return {n: a for a in _valide(richiesta) for n in a.dati}


@transaction.atomic
def correggi(attivita, utente, dati, allegati=(), motivo="", rifai_documenti=True):
    """Corregge i dati di un'attività completata senza spostare la richiesta. Restituisce l'intervento, o None se è tutto uguale.

    `dati` può contenere anche campi calcolati di altre attività, che dipendono da quelli corretti.
    """
    richiesta = Richiesta.objects.select_for_update().get(pk=attivita.richiesta_id)
    attivita = richiesta.attivita.get(pk=attivita.pk)
    if attivita.completata_il is None or attivita.superata_da_id:
        raise OperazioneNonValida(t("Questi dati non si possono più correggere: il passo è da rifare."))
    proprietarie, modifiche, cambiate = _proprietarie(richiesta), [], {}
    for nome, valore in dati.items():
        sua = proprietarie.get(nome, attivita)
        prima = sua.dati.get(nome)
        if prima == valore or prima in (None, "", []) and valore in (None, "", []):
            continue
        sua = cambiate.setdefault(sua.pk, sua)
        sua.dati[nome] = valore
        modifiche.append({"campo": nome, "prima": prima, "dopo": valore})
    modifiche += [{"campo": campo, "file": file.name[-255:], "azione": "Aggiunto"} for campo, file in allegati]
    if not modifiche:
        return None
    for sua in cambiate.values():
        sua.esito = _etichetta_esito(sua.scheda, sua.dati)
        sua.save(update_fields=["dati", "esito"])
    for campo, file in allegati:
        Allegato.objects.create(attivita=attivita, campo=campo, nome=file.name[-255:], file=file)
    nuovi = {m["campo"]: m["dopo"] for m in modifiche if "file" not in m}
    richiesta.dati |= nuovi
    if isinstance(nuovi.get("oggetto"), str):
        richiesta.titolo = nuovi["oggetto"][:200]
    flusso = serializzatore.deserialize_json(richiesta.flusso)
    avviso = _correggi_flusso(flusso, {n: proprietarie.get(n, attivita).compito for n in nuovi}, nuovi)
    richiesta.flusso = serializzatore.serialize_json(flusso)
    richiesta.save()
    intervento = Intervento.objects.create(
        richiesta=richiesta, attivita=attivita, tipo=Intervento.Tipo.CORREZIONE, autore=utente, motivo=motivo,
        modifiche=modifiche, avviso=avviso)
    intervento.documenti_rifatti = 0
    if rifai_documenti:
        for fatta in richiesta.attivita.exclude(completata_il=None).filter(superata_da=None).order_by("completata_il", "pk"):
            fatta.richiesta = richiesta
            intervento.documenti_rifatti += _crea_documenti(
                fatta, flusso.get_task_from_id(fatta.compito).data, intervento.chiavi)
    return intervento


@transaction.atomic
def crea_mancante(richiesta, nome):
    """Crea un documento che non esisteva ancora quando la sua attività è stata completata, con i dati di quel passaggio."""
    richiesta = Richiesta.objects.select_for_update().get(pk=richiesta.pk)
    attivita = next((a for a, d in richiesta.documenti_mancanti if d["nome"] == nome), None)
    if attivita is None:
        raise OperazioneNonValida(t("Questo documento non è più da creare."))
    attivita.richiesta = richiesta
    flusso = serializzatore.deserialize_json(richiesta.flusso)
    _crea_documenti(attivita, flusso.get_task_from_id(attivita.compito).data, nome=nome)


@transaction.atomic
def cambia_allegati(attivita, utente, aggiunti=(), togli=(), rimetti=(), motivo=""):
    """Aggiunge, toglie o rimette allegati a un'attività completata. Restituisce l'intervento, o None se non cambia niente.

    `aggiunti` contiene coppie (nome del campo, file), `togli` e `rimetti` numeri di allegati. I file tolti restano nell'archivio.
    """
    richiesta = Richiesta.objects.select_for_update().get(pk=attivita.richiesta_id)
    attivita = richiesta.attivita.get(pk=attivita.pk)
    if attivita.completata_il is None:
        raise OperazioneNonValida(t("Gli allegati si cambiano nei passi completati."))
    tolti = list(attivita.allegati.filter(pk__in=togli, tolto_da=None))
    rimessi = list(attivita.allegati.filter(pk__in=rimetti).exclude(tolto_da=None))
    modifiche = [{"campo": f.campo, "file": f.nome, "azione": azione} for azione, elenco in (("Tolto", tolti), ("Rimesso", rimessi)) for f in elenco]
    modifiche += [{"campo": campo, "file": file.name[-255:], "azione": "Aggiunto"} for campo, file in aggiunti]
    if not modifiche:
        return None
    intervento = Intervento.objects.create(
        richiesta=richiesta, attivita=attivita, tipo=Intervento.Tipo.ALLEGATI, autore=utente, motivo=motivo, modifiche=modifiche)
    Allegato.objects.filter(pk__in=[f.pk for f in tolti]).update(tolto_da=intervento)
    Allegato.objects.filter(pk__in=[f.pk for f in rimessi]).update(tolto_da=None)
    for campo, file in aggiunti:
        Allegato.objects.create(attivita=attivita, campo=campo, nome=file.name[-255:], file=file)
    richiesta.save(update_fields=["aggiornata"])
    return intervento


@in_lingua()  # l'avviso resta scritto nello storico
def _correggi_flusso(flusso, da, nuovi):
    """Mette i valori nuovi nei passi del motore da quando sono stati inseriti. Dice se a un bivio cambierebbe la strada."""
    bivi = [t for t in flusso.get_tasks(state=TaskState.COMPLETED) if isinstance(t.task_spec, ExclusiveChoice)]
    prima = {b.id: _strada(b) for b in bivi}
    for nome, valore in nuovi.items():
        inizio = flusso.get_task_from_id(da[nome]).last_state_change
        for passo in flusso.get_tasks():
            if nome in passo.data and passo.last_state_change >= inizio:
                passo.data[nome] = valore
    if all(_strada(b) == prima[b.id] for b in bivi):
        return ""
    return (t("Con questi dati il processo avrebbe preso un'altra strada. La richiesta è rimasta dov'era: se un "
              "passaggio va rifatto, riportala indietro."))


def _strada(bivio):
    for condizione, uscita in bivio.task_spec.cond_task_specs:
        if condizione is not None:
            try:
                if condizione._matches(bivio):
                    return uscita
            except SpiffWorkflowException:  # un dato lasciato vuoto
                return None
    return bivio.task_spec.default_task_spec
