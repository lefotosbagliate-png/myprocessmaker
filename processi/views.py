from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from . import motore
from .definizione import voci_dati
from .forms import ModuloAttivita
from .models import Allegato, Attivita, Documento, Processo, Richiesta

PASSI_NEL_GRAFICO = 7


@require_GET
def home(request):
    mie, libere = motore.da_fare(request.user)
    tutte = mie + libere
    fasce = [("Arrivate oggi", 0, 0, "recente"), ("Da 1 a 3 giorni", 1, 3, "recente"),
             ("Da 4 a 7 giorni", 4, 7, "attenzione"), ("Oltre 7 giorni", 8, float("inf"), "ritardo")]
    attese = [{"nome": nome, "livello": livello, "n": sum(da <= a.giorni <= a_ for a in tutte)} for nome, da, a_, livello in fasce]
    visibili = Richiesta.objects.visibili_a(request.user).filter(stato=Richiesta.Stato.IN_CORSO)
    ferme = list(Attivita.objects.aperte().filter(richiesta__in=visibili.values("pk")).values("nome").annotate(
        n=Count("pk")).order_by("-n", "nome"))
    if len(ferme) > PASSI_NEL_GRAFICO:
        altre = ferme[PASSI_NEL_GRAFICO - 1:]
        ferme = ferme[:PASSI_NEL_GRAFICO - 1] + [{"altre": len(altre), "n": sum(f["n"] for f in altre)}]
    avviate = [r for r in Richiesta.objects.filter(richiedente=request.user, stato=Richiesta.Stato.IN_CORSO).select_related(
        "processo").prefetch_related("attivita__assegnata_a", "attivita__ruolo") if r.attive]
    avviate.sort(key=lambda r: r.attive[0].creata)
    return render(request, "processi/home.html", {
        "mie": mie, "libere": libere, "escluse": motore.escluse(request.user), "attese": attese, "in_ritardo": attese[-1]["n"],
        "attese_max": max(a["n"] for a in attese), "ferme": ferme, "ferme_max": max((f["n"] for f in ferme), default=0),
        "vede_tutto": request.user.has_perm("processi.view_richiesta"), "avviate": avviate[:5], "quante_avviate": len(avviate)})


@require_GET
def richieste(request):
    elenco = Richiesta.objects.visibili_a(request.user).select_related("processo", "richiedente")
    solo_mie = request.GET.get("vista") != "tutte"
    if solo_mie:
        elenco = elenco.filter(richiedente=request.user)
    cerca = request.GET.get("cerca", "").strip()
    if cerca:
        filtro = Q(titolo__icontains=cerca)
        if cerca.isascii() and cerca.isdigit() and len(cerca) < 18:
            filtro |= Q(pk=int(cerca))
        elenco = elenco.filter(filtro)
    attesa = request.GET.get("attesa", "")
    if attesa:
        elenco = elenco.filter(pk__in=Attivita.objects.aperte().filter(nome=attesa).values("richiesta"))
    pagina = Paginator(elenco.prefetch_related("attivita__assegnata_a", "attivita__ruolo"), 25).get_page(
        request.GET.get("pagina"))
    return render(request, "processi/richieste.html", {"pagina": pagina, "solo_mie": solo_mie, "cerca": cerca, "attesa": attesa})


@require_GET
def nuova(request):
    processi = Processo.objects.filter(attivo=True, ruolo_avvio__in=request.user.groups.all())
    return render(request, "processi/nuova.html", {
        "processi": processi, "nessuna_procedura": not Processo.objects.filter(attivo=True).exists()})


@require_POST
def avvia(request, pk):
    processo = get_object_or_404(Processo, pk=pk)
    try:
        nuova_richiesta = motore.avvia(processo, request.user)
    except motore.OperazioneNonValida as errore:
        messages.error(request, str(errore))
        return redirect("nuova")
    prima = nuova_richiesta.attive[0]
    if prima.assegnata_a_id == request.user.pk:
        return redirect("attivita", pk=prima.pk)
    return redirect(nuova_richiesta)


def _richiesta_visibile(utente, pk):
    return get_object_or_404(
        Richiesta.objects.visibili_a(utente).select_related("processo", "richiedente").prefetch_related(
            "attivita__assegnata_a", "attivita__assegnata_da", "attivita__ruolo", "attivita__completata_da",
            "attivita__allegati", "attivita__documenti", "email"), pk=pk)


@require_GET
def richiesta(request, pk):
    trovata = _richiesta_visibile(request.user, pk)
    return render(request, "processi/richiesta.html", {
        "richiesta": trovata,
        "attive": [(a, motore.motivo_blocco(a, request.user)) for a in trovata.attive]
        if trovata.stato == Richiesta.Stato.IN_CORSO else [],
        "storico": [a for a in trovata.attivita.all() if a.completata_il],
        "si_puo_annullare": trovata.richiedente_id == request.user.pk and trovata.annullabile,
    })


@require_POST
def annulla(request, pk):
    trovata = _richiesta_visibile(request.user, pk)
    try:
        motore.annulla(trovata, request.user)
        messages.success(request, "Richiesta annullata.")
    except motore.OperazioneNonValida as errore:
        messages.error(request, str(errore))
    return redirect(trovata)


def _attivita_visibile(utente, pk):
    trovata = get_object_or_404(Attivita, pk=pk)
    trovata.richiesta = _richiesta_visibile(utente, trovata.richiesta_id)
    return trovata


def attivita(request, pk):
    trovata = _attivita_visibile(request.user, pk)
    aperta = trovata.completata_il is None and trovata.richiesta.stato == Richiesta.Stato.IN_CORSO
    if not aperta or trovata.assegnata_a_id != request.user.pk or motore.motivo_blocco(trovata, request.user):
        if request.method == "POST":
            messages.error(request, "Questa attività non è più in carico a te: i dati non sono stati salvati.")
        elif aperta and trovata.assegnata_a_id == request.user.pk:
            messages.error(request, motore.motivo_blocco(trovata, request.user))
        return redirect(trovata.richiesta)
    dati, scheda = trovata.richiesta.dati, trovata.scheda
    iniziali = dati if scheda.get("ripropone") else {n: dati[n] for n in scheda.get("modificabili", []) if n in dati}
    noti = {"altre": voci_dati(trovata.richiesta.moduli), "noti": motore.dati_noti(trovata.richiesta)} if any(
        "formula" in c for c in scheda.get("campi", [])) else {}
    if request.method == "POST":
        modulo = ModuloAttivita(request.POST, request.FILES, scheda=scheda, initial=iniziali, **noti)
        if modulo.is_valid():
            try:
                aggiornata = motore.completa(trovata, request.user, modulo.dati(), modulo.allegati())
            except motore.OperazioneNonValida as errore:
                messages.error(request, str(errore))
            else:
                messages.success(request, f"«{trovata.nome}» completata.")
                return redirect(aggiornata)
    else:
        modulo = ModuloAttivita(scheda=scheda, initial=iniziali, **noti)
    storico = [a for a in trovata.richiesta.attivita.all() if a.completata_il]
    return render(request, "processi/attivita.html", {
        "attivita": trovata, "richiesta": trovata.richiesta, "modulo": modulo, "storico": storico,
        "limiti": {"file": settings.ALLEGATO_MAX_BYTE, "tutti": settings.ALLEGATI_MAX_BYTE, "quanti": settings.ALLEGATI_MAX_FILE}})


def _cambia_carico(request, pk, operazione, destinazione):
    trovata = _attivita_visibile(request.user, pk)
    try:
        operazione(trovata, request.user)
    except motore.OperazioneNonValida as errore:
        messages.error(request, str(errore))
        return redirect(trovata.richiesta)
    return redirect(destinazione(trovata))


@require_POST
def prendi(request, pk):
    return _cambia_carico(request, pk, motore.prendi_in_carico, lambda a: f"/attivita/{a.pk}/")


@require_POST
def rilascia(request, pk):
    return _cambia_carico(request, pk, motore.rilascia, lambda a: "home")


@require_GET
def allegato(request, pk):
    trovato = get_object_or_404(Allegato.objects.select_related("attivita"), pk=pk)
    _richiesta_visibile(request.user, trovato.attivita.richiesta_id)
    return FileResponse(trovato.file.open("rb"), as_attachment=True, filename=trovato.nome)


def _documento_visibile(utente, pk):
    trovato = get_object_or_404(Documento.objects.select_related("attivita"), pk=pk)
    return trovato, _richiesta_visibile(utente, trovato.attivita.richiesta_id)


@require_GET
def documento(request, pk):
    trovato, sua_richiesta = _documento_visibile(request.user, pk)
    return render(request, "processi/documento.html", {"documento": trovato, "richiesta": sua_richiesta})


@require_GET
@xframe_options_sameorigin
def documento_pdf(request, pk):
    trovato, _ = _documento_visibile(request.user, pk)
    return FileResponse(trovato.file.open("rb"), as_attachment="scarica" in request.GET,
                        filename=trovato.nome_file, content_type="application/pdf")
