"""Richieste inventate per l'ambiente di prova. L'ambiente effettivo non le riceve mai."""

import json
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from django.utils.datastructures import MultiValueDict

from . import lingue, motore
from .definizione import esamina
from .forms import ModuloAttivita
from .models import Attivita, Processo, Richiesta
from .stampa import crea_pdf

DEFINIZIONI = Path(__file__).parent / "definizioni"
SEGNO = "_esempio"  # nei dati delle richieste: dice che gli esempi ci sono già
GIULIA, MARCO, SARA = "giulia.marchetti", "marco.fontana", "sara.bellini"
DIPENDENTI = [(GIULIA, "Giulia", "Marchetti"), (MARCO, "Marco", "Fontana"), (SARA, "Sara", "Bellini")]


def giorno(quanti):
    """La data di tanti giorni lavorativi fa; con un numero negativo, nel futuro."""
    data, passo = timezone.localdate(), -1 if quanti > 0 else 1
    while quanti or data.weekday() > 4:
        data += timedelta(days=passo)
        if quanti and data.weekday() < 5:
            quanti += passo
    return data


def _iso(quanti):
    return giorno(quanti).isoformat()


def _file(nome, titolo, *righe):
    """Un piccolo PDF da allegare."""
    paragrafi = [{"type": "paragraph", "content": [{"type": "text", "text": r}]} for r in (titolo, *righe, "Documento inventato, solo per le prove.")]
    return SimpleUploadedFile(nome, crea_pdf({"titolo": titolo, "contenuto": {"type": "doc", "content": paragrafi}}, {}), "application/pdf")


def _spese(*righe):
    dati = {"spese-riga": [str(i) for i in range(len(righe))]}
    for i, (quando, tipo, descrizione, importo) in enumerate(righe):
        dati |= {f"spese-{i}-data": _iso(quando), f"spese-{i}-tipo": tipo, f"spese-{i}-descrizione": descrizione, f"spese-{i}-importo": importo}
    return dati


def esempi():
    """(processo, chi la avvia, passi). Un passo è (giorni lavorativi fa, ora, dati del modulo): lo svolge chi ne ha la funzione."""
    return [
        ("richiesta_ferie", GIULIA, [
            (15, "09:10", {"tipo": "ferie", "dal": _iso(-4), "al": _iso(-8), "giorni": "5", "sostituto": "Marco Fontana"}),
            (14, "11:30", {"saldo": "sufficiente", "giorni_residui": "18"}),
            (13, "10:05", {"esito": "approva"}),
            (12, "09:20", {"data_registrazione": _iso(12)})]),
        ("richiesta_ferie", MARCO, [
            (5, "12:15", {"tipo": "ferie", "dal": _iso(-15), "al": _iso(-24), "giorni": "10", "sostituto": "Sara Bellini",
                          "note": "Viaggio già prenotato: se possibile vorrei una risposta entro la settimana."}),
            (4, "09:40", {"saldo": "sufficiente", "giorni_residui": "21"})]),
        ("richiesta_ferie", SARA, [
            (1, "08:50", {"tipo": "recupero", "dal": _iso(-2), "al": _iso(-2), "giorni": "1", "sostituto": "Giulia Marchetti",
                          "note": "Recupero delle ore svolte durante il trasloco dell'archivio."})]),
        ("rimborso_spese", MARCO, [
            (16, "10:00", {"oggetto": "Corso sulla sicurezza a Bologna", "dal": _iso(19), "al": _iso(18), "dichiarazione": "on",
                           "giustificativi": _file("ricevute_bologna.pdf", "Ricevute del corso a Bologna", "Treno 58,00 €", "Albergo 89,00 €", "Pasti 41,50 €"),
                           **_spese((19, "viaggio", "Treno andata e ritorno", "58,00"), (19, "alloggio", "Albergo, una notte", "89,00"),
                                    (19, "vitto", "Cena", "24,00"), (18, "vitto", "Pranzo", "17,50"))}),
            (15, "12:20", {"controllo_esito": "regolare"}),
            (13, "10:15", {"esito": "approva"}),
            (10, "09:30", {"importo_liquidato_cent": "188,50", "data_pagamento": _iso(10), "riferimento": "MAND-0417"})]),
        ("rimborso_spese", GIULIA, [
            (12, "15:40", {"oggetto": "Pranzo con i colleghi dell'ufficio", "dal": _iso(13), "al": _iso(13), "dichiarazione": "on",
                           **_spese((13, "vitto", "Pranzo per quattro persone", "96,00"))}),
            (11, "09:15", {"controllo_esito": "regolare", "nota_controllo": "La spesa non è legata a una missione: decide il responsabile."}),
            (10, "11:00", {"esito": "rifiuta", "nota_decisione": "Non è una spesa di servizio e non può essere rimborsata."})]),
        ("rimborso_spese", SARA, [
            (6, "14:30", {"oggetto": "Convegno sugli archivi digitali a Firenze", "dal": _iso(8), "al": _iso(8), "dichiarazione": "on",
                          **_spese((8, "viaggio", "Treno andata e ritorno", "72,40"), (8, "vitto", "Pranzo", "18,00"), (8, "altro", "Iscrizione al convegno", "120,00"))}),
            (3, "10:45", {"controllo_esito": "integrare", "nota_controllo": "Manca la ricevuta dell'iscrizione al convegno."})]),
        ("rimborso_spese", GIULIA, [
            (4, "16:10", {"oggetto": "Sopralluogo alla sede di Modena", "dal": _iso(5), "al": _iso(5), "dichiarazione": "on",
                          "giustificativi": _file("ricevute_modena.pdf", "Ricevute del sopralluogo a Modena", "Autobus 9,80 €", "Pranzo 15,50 €"),
                          **_spese((5, "viaggio", "Autobus andata e ritorno", "9,80"), (5, "vitto", "Pranzo", "15,50"))}),
            (2, "09:05", {"controllo_esito": "regolare"})]),
        ("richiesta_acquisto", SARA, [
            (18, "09:30", {"oggetto": "Carta A4 per le stampanti", "motivazione": "Le scorte bastano per circa due settimane.",
                           "quantita": "40", "importo_cent": "168,00", "fornitore_suggerito": "Cartoleria Esempio"}),
            (17, "10:10", {"copertura": "presente"}),
            (16, "12:00", {"esito": "approva"}),
            (15, "09:45", {"fornitore": "Cartoleria Esempio", "importo_effettivo_cent": "159,60"}),
            (15, "10:00", {"numero_ordine": "ORD-0231", "data_ordine": _iso(15)}),
            (9, "11:20", {"nota_conferma": "Consegnate 40 risme, tutto in ordine."})]),
        ("richiesta_acquisto", GIULIA, [
            (8, "10:20", {"oggetto": "Fornitura annuale di cancelleria e toner", "motivazione": "Un solo ordine per tutti gli uffici, con un prezzo migliore.",
                          "quantita": "1", "importo_cent": "6.200,00", "fornitore_suggerito": "Forniture Esempio"}),
            (7, "09:00", {"copertura": "presente", "nota_copertura": "Capitolo cancelleria e stampati."}),
            (5, "15:30", {"esito": "approva"})]),
        ("richiesta_acquisto", MARCO, [
            (11, "11:45", {"oggetto": "Penne ed evidenziatori con il logo", "motivazione": "Da distribuire durante gli incontri con il pubblico.",
                           "quantita": "500", "importo_cent": "890,00"}),
            (10, "09:50", {"copertura": "presente"}),
            (9, "10:30", {"esito": "rifiuta", "nota_decisione": "In magazzino ci sono ancora le scorte dello scorso anno."})]),
        ("richiesta_acquisto", GIULIA, [
            (10, "08:55", {"oggetto": "Faldoni e cartelline per l'archivio", "motivazione": "Servono per riordinare le pratiche chiuse.",
                           "quantita": "120", "importo_cent": "312,00", "fornitore_suggerito": "Cartoleria Esempio"}),
            (9, "12:10", {"copertura": "presente"}),
            (8, "09:25", {"esito": "approva"})]),
        ("richiesta_acquisto", SARA, [
            (0, "08:30", {"oggetto": "Blocchi e penne per la sala riunioni", "motivazione": "Per gli incontri dei prossimi mesi.",
                          "quantita": "60", "importo_cent": "96,50"})]),
        ("validazione_documento", None, [
            (14, "09:00", {"oggetto": "Regolamento per l'uso delle auto di servizio", "tipo_documento": "atto", "versione": "1.0",
                           "documento": _file("regolamento_auto.pdf", "Regolamento per l'uso delle auto di servizio", "Versione 1.0")}),
            (12, "10:40", {"esito_revisione": "conforme", "completo": "on", "riferimenti": "on"}),
            (11, "12:30", {"esito_validazione": "valida"}),
            (11, "15:00", {"numero_protocollo": "PROT-1058", "data_protocollo": _iso(11), "collocazione": "Archivio, regolamenti"})]),
        ("validazione_documento", None, [
            (9, "09:35", {"oggetto": "Procedura per gli acquisti di cancelleria", "tipo_documento": "procedura", "versione": "0.9",
                          "documento": _file("procedura_acquisti_v09.pdf", "Procedura per gli acquisti di cancelleria", "Versione 0.9")}),
            (7, "11:10", {"esito_revisione": "correggere", "osservazioni": "Manca l'indicazione di chi verifica la copertura di spesa."}),
            (6, "10:00", {"oggetto": "Procedura per gli acquisti di cancelleria", "tipo_documento": "procedura", "versione": "1.0",
                          "documento": _file("procedura_acquisti_v10.pdf", "Procedura per gli acquisti di cancelleria", "Versione 1.0"),
                          "descrizione": "Aggiunto il passaggio in ragioneria."}),
            (3, "09:55", {"esito_revisione": "conforme", "completo": "on", "riferimenti": "on"})]),
    ]


def presenti():
    return Richiesta.objects.filter(dati__has_key=SEGNO).exists()


@transaction.atomic
def crea():
    """Crea gli esempi, se non ci sono già, e dice quanti ne ha creati. Le richieste esistenti non cambiano."""
    if not settings.PROVA:
        raise RuntimeError("Gli esempi si creano solo nell'ambiente di prova.")
    if presenti():
        return 0
    adesso, passi = timezone.now(), []
    processi = {p.codice: p for p in map(_come_consegnato, Processo.objects.all()) if p}
    scelti = [e for e in esempi() if e[0] in processi]
    for numero, (codice, chi, suoi) in enumerate(scelti):
        for posto, (giorni_fa, ora, dati) in enumerate(suoi):
            quando = timezone.make_aware(datetime.combine(giorno(giorni_fa), time.fromisoformat(ora)))
            passi.append((min(quando, adesso), numero, posto, codice, chi, dati))
    richieste = {}
    for quando, numero, posto, codice, chi, dati in sorted(passi, key=lambda p: p[:3]):  # in ordine di tempo, come se fossero vere
        with _nel_passato(quando):
            if posto == 0:
                richieste[numero] = _avvia(processi[codice], chi)
            _svolgi(richieste[numero], dati)
    return len(richieste)


def _come_consegnato(processo):
    """Il processo com'è fornito con il programma, senza salvarlo: chi prova può averlo cambiato."""
    if not (DEFINIZIONI / f"{processo.codice}.bpmn").exists():
        return None
    processo.bpmn = (DEFINIZIONI / f"{processo.codice}.bpmn").read_text(encoding="utf-8")
    processo.moduli = json.loads((DEFINIZIONI / f"{processo.codice}.json").read_text(encoding="utf-8"))
    processo.attivo = True
    processo.ruolo_avvio = Group.objects.get_or_create(name=esamina(processo.bpmn, processo.moduli).ruolo_avvio)[0]
    processo.valori_parametri = lambda: {p["nome"]: p["predefinito"] for p in processo.moduli.get("parametri", [])}
    return processo


@contextmanager
def _nel_passato(quando):
    """Date, storico e PDF portano il giorno indicato, e non si prepara nessuna email."""
    with mock.patch.object(timezone, "now", return_value=quando), mock.patch.object(motore, "_avvisa"):
        yield


def _avvia(processo, chi):
    persone = get_user_model().objects.filter(is_active=True, groups=processo.ruolo_avvio)
    utente = persone.filter(username=chi).first() or _preferita(persone, processo.ruolo_avvio)
    richiesta = motore.avvia(processo, utente)
    richiesta.dati = {SEGNO: True}
    richiesta.save(update_fields=["dati"])
    return richiesta


def _preferita(persone, ruolo):
    """Meglio la persona dedicata a quella funzione."""
    from .management.commands.dati_prova import nome_utente
    if not persone:
        raise motore.OperazioneNonValida(f"Nessuno può svolgere la funzione {ruolo}.")
    return next((p for p in persone if p.username == nome_utente(ruolo.name)), persone[0])


def _svolgi(richiesta, dati):
    attivita = Attivita.objects.aperte().select_related("richiesta", "ruolo").get(richiesta=richiesta)
    utente = attivita.assegnata_a
    if utente is None:
        utente = _preferita(motore.incaricati(attivita), attivita.ruolo)
        motore.prendi_in_carico(attivita, utente)
    file = MultiValueDict({n: [v] for n, v in dati.items() if isinstance(v, SimpleUploadedFile)})
    testi = MultiValueDict({n: v if isinstance(v, list) else [v] for n, v in dati.items() if n not in file})
    testi["_lingua"] = lingue.ITALIANO  # gli importi qui sopra sono scritti all'italiana, qualunque sia la lingua predefinita
    modulo = ModuloAttivita(testi, file, scheda=attivita.scheda, initial=attivita.richiesta.dati)
    if not modulo.is_valid():
        raise motore.OperazioneNonValida(f"«{attivita.nome}»: {modulo.errors.as_text()}")
    motore.completa(attivita, utente, modulo.dati(), modulo.allegati())
