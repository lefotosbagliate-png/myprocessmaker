"""Pagine per disegnare i processi e i loro moduli.

Si lavora su una bozza, che si salva anche incompleta. Solo la pubblicazione
la controlla e la rende attiva; le richieste già avviate tengono il disegno con cui sono partite, ma prendono i moduli nuovi nei passi da completare.
"""

import json
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import scambio
from .definizione import (
    MAX_COLONNE, DefinizioneNonValida, attivita_del_disegno, controlla_documento, controlla_formule, controlla_scheda,
    controlla_testo_email, esamina,
)
from .destinatari import controlla_destinatari, nome_di
from .forms import ModuloAttivita
from .lingue import in_lingua, t, tutte_le_unita
from .models import (
    PROGETTISTI, AccountPosta, Bozza, Elenco, ImmagineDocumento, Processo, VersioneProcesso, controlla_elenchi,
    controlla_immagini, controlla_mittenti,
)
from .posta import oggetto, testo_html
from .stampa import crea_pdf, ogni_valore
from .word import TIPO_DOCX, crea_docx

BPMN_VUOTO = """<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI" xmlns:dc="http://www.omg.org/spec/DD/20100524/DC" xmlns:di="http://www.omg.org/spec/DD/20100524/DI" id="definizioni" targetNamespace="http://bpmn.io/schema/bpmn">
  <bpmn:collaboration id="collaborazione"><bpmn:participant id="ufficio" name="Ufficio" processRef="CODICE" /></bpmn:collaboration>
  <bpmn:process id="CODICE" isExecutable="true">
    <bpmn:laneSet id="corsie">
      <bpmn:lane id="corsia_1" name="Richiedente"><bpmn:flowNodeRef>inizio</bpmn:flowNodeRef><bpmn:flowNodeRef>compila</bpmn:flowNodeRef></bpmn:lane>
      <bpmn:lane id="corsia_2" name="Responsabile" />
    </bpmn:laneSet>
    <bpmn:startEvent id="inizio" name="Inizio"><bpmn:outgoing>freccia_1</bpmn:outgoing></bpmn:startEvent>
    <bpmn:userTask id="compila" name="Compila e invia"><bpmn:incoming>freccia_1</bpmn:incoming></bpmn:userTask>
    <bpmn:sequenceFlow id="freccia_1" sourceRef="inizio" targetRef="compila" />
  </bpmn:process>
  <bpmndi:BPMNDiagram id="diagramma"><bpmndi:BPMNPlane id="piano" bpmnElement="collaborazione">
    <bpmndi:BPMNShape id="ufficio_di" bpmnElement="ufficio" isHorizontal="true"><dc:Bounds x="120" y="80" width="900" height="320" /></bpmndi:BPMNShape>
    <bpmndi:BPMNShape id="corsia_1_di" bpmnElement="corsia_1" isHorizontal="true"><dc:Bounds x="150" y="80" width="870" height="160" /></bpmndi:BPMNShape>
    <bpmndi:BPMNShape id="corsia_2_di" bpmnElement="corsia_2" isHorizontal="true"><dc:Bounds x="150" y="240" width="870" height="160" /></bpmndi:BPMNShape>
    <bpmndi:BPMNShape id="inizio_di" bpmnElement="inizio"><dc:Bounds x="192" y="142" width="36" height="36" /></bpmndi:BPMNShape>
    <bpmndi:BPMNShape id="compila_di" bpmnElement="compila"><dc:Bounds x="280" y="120" width="100" height="80" /></bpmndi:BPMNShape>
    <bpmndi:BPMNEdge id="freccia_1_di" bpmnElement="freccia_1"><di:waypoint x="228" y="160" /><di:waypoint x="280" y="160" /></bpmndi:BPMNEdge>
  </bpmndi:BPMNPlane></bpmndi:BPMNDiagram>
</bpmn:definitions>
"""
MODULI_VUOTI = {
    "parametri": [],
    "attivita": {"compila": {"al_richiedente": True, "annullabile": True, "ripropone": True, "campi": [
        {"nome": "oggetto", "etichetta": "Oggetto", "tipo": "testo", "obbligatorio": True}]}},
}


def progettista(vista):
    @wraps(vista)
    def controllata(request, *args, **kwargs):
        if not request.user.has_perm("processi.change_processo"):
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return controllata


@require_GET
@progettista
def elenco(request):
    return render(request, "processi/progettazione.html", {
        "processi": Processo.objects.select_related("bozza").prefetch_related("versioni"),
        "nuove": Bozza.objects.filter(processo=None),
    })


def _codice_libero(nome):
    base = "processo_" + (slugify(nome).replace("-", "_")[:60] or "nuovo")
    codice, numero = base, 1
    while Processo.objects.filter(codice=codice).exists() or Bozza.objects.filter(codice=codice).exists():
        numero += 1
        codice = f"{base}_{numero}"
    return codice


@require_GET
@progettista
def esporta(request, pk):
    """Scarica in un solo file il processo pubblicato."""
    return _pacchetto(get_object_or_404(Processo, pk=pk))


@require_GET
@progettista
def esporta_bozza(request, pk):
    return _pacchetto(get_object_or_404(Bozza, pk=pk))


def _pacchetto(origine):
    return HttpResponse(
        scambio.esporta(origine.nome, origine.descrizione, origine.bpmn, origine.moduli), content_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slugify(origine.nome) or "processo"}.zip"'})


@require_POST
@progettista
def importa(request):
    """Mette in una bozza un processo esportato, o un BPMN di un altro programma. Non pubblica niente."""
    try:
        with transaction.atomic():
            bozza, avvisi = _importa(request)
    except DefinizioneNonValida as errore:
        messages.error(request, t("Importazione non riuscita. {errore}", errore=errore))
        return redirect("progettazione")
    messages.success(request, t("Processo importato in una bozza. Controllalo e poi pubblicalo."))
    for avviso in avvisi:
        messages.warning(request, avviso)
    return redirect("editor", pk=bozza.pk)


def _importa(request):
    letto = scambio.leggi(request.FILES.getlist("file"))
    processo = Processo.objects.filter(codice=letto.codice).first()
    copia = request.POST.get("come") == "copia"
    if not copia and Bozza.objects.filter(codice=letto.codice).exists():
        raise DefinizioneNonValida(t("Questo processo ha già una bozza: pubblicala o eliminala, oppure importa come processo nuovo."))
    if copia or not scambio.CODICE.fullmatch(letto.codice):
        nuovo_codice = _codice_libero(letto.nome)
        letto.bpmn, processo = scambio.cambia_codice(letto.bpmn, letto.codice, nuovo_codice), None
        letto.codice = nuovo_codice
        if Processo.objects.filter(nome=letto.nome).exists():
            letto.nome = f"{letto.nome[:192]} (copia)"

    def salva(nome, contenuto):
        modulo = ModuloImmagine({}, {"file": SimpleUploadedFile(nome, contenuto)})
        if not modulo.is_valid():
            raise DefinizioneNonValida(" ".join(modulo.errors["file"]))
        return ImmagineDocumento.objects.create(file=modulo.cleaned_data["file"], caricata_da=request.user).pk

    scambio.metti_immagini(letto, salva)
    letto.avvisi += scambio.crea_elenchi(letto, request.user.has_perm("processi.add_elenco"))
    bozza = Bozza.objects.create(
        processo=processo, codice=letto.codice, nome=letto.nome, descrizione=letto.descrizione, bpmn=letto.bpmn,
        moduli=letto.moduli, aggiornata_da=request.user)
    return bozza, letto.avvisi


@require_POST
@progettista
def nuovo(request):
    nome = request.POST.get("nome", "").strip()[:200]
    if not nome:
        messages.error(request, t("Scrivi il nome del processo."))
        return redirect("progettazione")
    codice = _codice_libero(nome)
    bozza = Bozza.objects.create(
        codice=codice, nome=nome, bpmn=BPMN_VUOTO.replace("CODICE", codice), moduli=MODULI_VUOTI,
        aggiornata_da=request.user)
    return redirect("editor", pk=bozza.pk)


@require_POST
@progettista
def modifica(request, pk):
    processo = get_object_or_404(Processo, pk=pk)
    bozza, _ = Bozza.objects.get_or_create(processo=processo, defaults={
        "codice": processo.codice, "nome": processo.nome, "descrizione": processo.descrizione,
        "bpmn": processo.bpmn, "moduli": processo.moduli, "aggiornata_da": request.user})
    return redirect("editor", pk=bozza.pk)


@require_GET
@progettista
def editor(request, pk):
    bozza = get_object_or_404(Bozza.objects.select_related("processo"), pk=pk)
    return render(request, "processi/editor.html", {
        "bozza": bozza,
        "versioni": bozza.processo.versioni.select_related("pubblicata_da") if bozza.processo else [],
        "ruoli": list(Group.objects.exclude(name=PROGETTISTI).order_by("name").values_list("name", flat=True)),
        "gruppi": [{"id": g.pk, "nome": g.name} for g in Group.objects.order_by("name")],
        "utenti": [{"id": u.pk, "nome": u.username, "persona": nome_di(u)}
                   for u in get_user_model().objects.filter(is_active=True).order_by("first_name", "last_name", "username")],
        "mittenti": [{"id": a.pk, "nome": str(a), "predefinito": a.predefinito}
                     for a in AccountPosta.objects.filter(attivo=True)],
        "unita": tutte_le_unita(),
        "elenchi": [{"codice": e.codice, "nome": e.nome, "quanti": len(e.voci)} for e in Elenco.objects.all()],
        "iniziale": {"bpmn": bozza.bpmn, "moduli": bozza.moduli, "revisione": bozza.revisione, "codice": bozza.codice},
    })


def _corpo(request):
    try:
        corpo = json.loads(request.body)
    except ValueError:
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _salva(bozza, corpo, utente):
    """Scrive la bozza; restituisce una risposta di errore se non è possibile."""
    attesi = {"nome": str, "descrizione": str, "bpmn": str, "moduli": dict, "revisione": int}
    if any(not isinstance(corpo.get(chiave), tipo) for chiave, tipo in attesi.items()):
        return JsonResponse({"errore": t("I dati inviati non sono completi.")}, status=400)
    if corpo["revisione"] != bozza.revisione:
        return JsonResponse({"errore": t("Questa bozza è stata modificata in un'altra finestra o da un'altra persona. Ricarica la pagina per "
                                         "continuare.")}, status=409)
    bozza.nome = corpo["nome"].strip()[:200] or bozza.nome
    bozza.descrizione, bozza.bpmn, bozza.moduli = corpo["descrizione"].strip(), corpo["bpmn"], corpo["moduli"]
    bozza.revisione += 1
    bozza.aggiornata_da = utente
    bozza.save()


def _moduli_usati(bozza):
    """I moduli delle attività ancora presenti: quelli delle attività tolte non servono più."""
    presenti = attivita_del_disegno(bozza.bpmn)
    schede = bozza.moduli.get("attivita", {})
    if not isinstance(schede, dict):
        return bozza.moduli
    return {**bozza.moduli, "attivita": {codice: s for codice, s in schede.items() if codice in presenti}}


def _errore_definizione(errore, bozza=None):
    dati = {"errore": str(errore), "elemento": errore.elemento}
    if bozza:
        dati["revisione"] = bozza.revisione
    return JsonResponse(dati, status=422)


@require_POST
@progettista
@transaction.atomic
def salva(request, pk):
    bozza = get_object_or_404(Bozza.objects.select_for_update(), pk=pk)
    return _salva(bozza, _corpo(request), request.user) or JsonResponse({"revisione": bozza.revisione})


@require_POST
@progettista
@transaction.atomic
def controlla(request, pk):
    bozza = get_object_or_404(Bozza.objects.select_for_update(), pk=pk)
    risposta = _salva(bozza, _corpo(request), request.user)
    if risposta:
        return risposta
    try:
        moduli = _moduli_usati(bozza)
        esamina(bozza.bpmn, moduli)
        controlla_immagini(moduli)
        controlla_mittenti(moduli)
        controlla_elenchi(moduli)
        controlla_destinatari(moduli)
    except DefinizioneNonValida as errore:
        return _errore_definizione(errore, bozza)
    return JsonResponse({"revisione": bozza.revisione})


@require_POST
@progettista
@transaction.atomic
def pubblica(request, pk):
    bozza = get_object_or_404(Bozza.objects.select_for_update(), pk=pk)
    risposta = _salva(bozza, _corpo(request), request.user)
    if risposta:
        return risposta
    processo = bozza.processo or Processo()
    try:
        moduli = _moduli_usati(bozza)
        esame = esamina(bozza.bpmn, moduli)
        controlla_immagini(moduli)
        controlla_mittenti(moduli)
        controlla_elenchi(moduli)
        controlla_destinatari(moduli)
        if esame.codice != bozza.codice:
            raise DefinizioneNonValida(t("L'id del processo nel disegno deve essere «{codice}».", codice=bozza.codice))
    except DefinizioneNonValida as errore:
        return _errore_definizione(errore, bozza)
    processo.nome, processo.descrizione = bozza.nome, bozza.descrizione
    processo.bpmn, processo.moduli, processo.autore = bozza.bpmn, moduli, request.user
    processo.save()
    bozza.delete()
    messages.success(request, t("«{nome}» pubblicato. Le richieste già in corso usano i moduli nuovi nei passaggi ancora da completare, "
                                "e proseguono con il disegno e le email con cui sono partite.", nome=processo.nome))
    return JsonResponse({"vai": "/progettazione/"})


@require_http_methods(["GET", "POST"])
@progettista
@transaction.atomic
def elimina(request, pk):
    """Elimina una bozza, dopo la conferma. Il processo pubblicato non cambia."""
    bozza = Bozza.objects.select_for_update().filter(pk=pk).first()
    if bozza is None:
        messages.warning(request, t("Questa bozza non c'è più: è già stata eliminata o pubblicata."))
        return redirect("progettazione")
    if request.method == "GET":
        return render(request, "processi/elimina_bozza.html", {"bozza": bozza})
    if request.POST.get("revisione") != str(bozza.revisione):
        messages.warning(request, t("Nel frattempo la bozza è stata modificata. Controlla se vuoi ancora eliminarla."))
        return redirect("elimina_bozza", pk=pk)
    bozza.delete()
    messages.success(request, t("Bozza di «{nome}» eliminata.", nome=bozza.nome))
    return redirect("progettazione")


@require_POST
@progettista
@transaction.atomic
def riprendi(request, pk, versione):
    """Riporta nella bozza una versione pubblicata in passato."""
    bozza = get_object_or_404(Bozza.objects.select_for_update(), pk=pk)
    scelta = get_object_or_404(VersioneProcesso, pk=versione, processo=bozza.processo)
    bozza.bpmn, bozza.moduli, bozza.aggiornata_da = scelta.bpmn, scelta.moduli, request.user
    bozza.revisione += 1
    bozza.save()
    messages.success(request, t("La bozza ora contiene la versione {numero}.", numero=scelta.numero))
    return redirect("editor", pk=bozza.pk)


@require_POST
@progettista
def anteprima(request):
    """Disegna il modulo con lo stesso codice usato nelle attività."""
    corpo = _corpo(request)
    scheda, altre = corpo.get("scheda"), corpo.get("altre")
    if not isinstance(altre, dict) or not all(isinstance(v, dict) and isinstance(v.get("tipo"), str) and isinstance(
            v.get("etichetta"), str) for v in altre.values()):
        altre = {}
    try:
        controlla_scheda(scheda)
        controlla_formule(scheda, altre, incomplete=True)
    except DefinizioneNonValida as errore:
        return _errore_definizione(errore)
    modulo = ModuloAttivita(scheda=scheda, altre=altre, auto_id="anteprima_%s")
    return JsonResponse({"html": render_to_string("processi/_campi.html", {"modulo": modulo, "scheda": scheda})})


@require_POST
@progettista
def anteprima_documento(request):
    """Crea il PDF o il Word della bozza, con le etichette al posto dei dati."""
    corpo = _corpo(request)
    documento = corpo.get("documento")
    try:
        controlla_documento(documento)
        controlla_immagini({"documenti": [documento]})
    except DefinizioneNonValida as errore:
        return _errore_definizione(errore)
    with in_lingua():
        if corpo.get("formato") == "word":
            return HttpResponse(crea_docx(documento, _etichette(corpo)), content_type=TIPO_DOCX)
        return HttpResponse(crea_pdf(documento, _etichette(corpo)), content_type="application/pdf")


def _etichette(corpo):
    """Per le anteprime: il nome di ogni dato, o le colonne se è una tabella."""
    etichette, tabelle = (corpo.get(n) if isinstance(corpo.get(n), dict) else {} for n in ("etichette", "tabelle"))
    return ogni_valore(etichette | {k: v for k, v in tabelle.items() if isinstance(v, list) and 0 < len(v) <= MAX_COLONNE})


@require_POST
@progettista
def anteprima_email(request):
    corpo = _corpo(request)
    email = corpo.get("email")
    try:
        controlla_testo_email(email)
    except DefinizioneNonValida as errore:
        return _errore_definizione(errore)
    valori = _etichette(corpo)
    return JsonResponse({"oggetto": oggetto(email["oggetto"], valori), "html": testo_html(email["contenuto"], valori)})


class ModuloImmagine(forms.Form):
    file = forms.ImageField()

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.image.format not in {"PNG", "JPEG"} or file.size > 3 * 1024 * 1024:
            raise forms.ValidationError(t("L'immagine deve essere PNG o JPEG e non superare 3 MB."))
        file.name = f"immagine.{file.image.format.lower()}"
        return file


@require_POST
@progettista
def carica_immagine(request):
    modulo = ModuloImmagine(request.POST, request.FILES)
    if not modulo.is_valid():
        return JsonResponse({"errore": " ".join(modulo.errors["file"])}, status=422)
    nuova = ImmagineDocumento.objects.create(file=modulo.cleaned_data["file"], caricata_da=request.user)
    return JsonResponse({"id": nuova.pk})


@require_GET
@progettista
def immagine(request, pk):
    trovata = get_object_or_404(ImmagineDocumento, pk=pk)
    tipo = "image/png" if trovata.file.name.endswith(".png") else "image/jpeg"
    return FileResponse(trovata.file.open("rb"), content_type=tipo)
