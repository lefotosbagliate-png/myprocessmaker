import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, permission_required
from django.core.exceptions import DisallowedHost
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.defaults import bad_request
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from . import cruscotto, in_funzione, motore
from .definizione import ALLEGATI, voci_dati
from .forms import ModuloAllegati, ModuloAttivita, ModuloRiassegna
from .formati import giorno_ora
from .lingue import t
from .models import Allegato, Attivita, Documento, Processo, Richiesta
from .percorso import percorso
from .templatetags.processi_tag import persona
from .versione import VERSIONE
from .word import TIPO_DOCX

PRIME_ATTIVITA = 8  # le altre si aprono con un clic, così i grafici restano vicini


@require_GET
def home(request):
    mie, libere = motore.da_fare(request.user)
    tutte = mie + libere
    fasce = [(t("Arrivate oggi"), 0, 0, "recente"), (t("Da 1 a 3 giorni"), 1, 3, "recente"),
             (t("Da 4 a 7 giorni"), 4, 7, "attenzione"), (t("Oltre 7 giorni"), 8, float("inf"), "ritardo")]
    attese = [{"nome": nome, "livello": livello, "n": sum(da <= a.giorni <= a_ for a in tutte)} for nome, da, a_, livello in fasce]
    gruppi = []
    for codice, nome, elenco in (("mie", t("In carico a te"), mie), ("libere", t("Da prendere in carico"), libere)):
        quante = PRIME_ATTIVITA if len(elenco) > PRIME_ATTIVITA + 1 else len(elenco)
        gruppi.append({"id": codice, "nome": nome, "prime": elenco[:quante], "altre": elenco[quante:]})
    amministra = request.user.has_perm("processi.change_richiesta")
    grafici = cruscotto.grafici(request.user)
    avviabili = list(cruscotto.avviabili(request.user))
    avviate = [r for r in Richiesta.objects.filter(richiedente=request.user, stato=Richiesta.Stato.IN_CORSO).select_related(
        "processo").prefetch_related("attivita__assegnata_a", "attivita__ruolo") if r.attive]
    avviate.sort(key=lambda r: r.attive[0].creata)
    return render(request, "processi/home.html", {
        "mie": mie, "libere": libere, "gruppi": gruppi, "escluse": motore.escluse(request.user),
        "da_assegnare": motore.da_assegnare() if amministra else [], "attese": attese, "in_ritardo": attese[-1]["n"],
        "attese_max": max(a["n"] for a in attese), **grafici, "ferme_max": max((f["n"] for f in grafici["ferme"]), default=0),
        "collegamenti": cruscotto.collegamenti(request.user), "avviabili": avviabili[:cruscotto.AVVII], "altri_avvii": len(avviabili) > cruscotto.AVVII,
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
    elenco, attivi = cruscotto.filtra(elenco, request.GET, request.user)
    filtri = []
    for parametro, valore, etichetta, testo in attivi:
        senza = request.GET.copy()
        for tolto in (parametro, "pagina"):
            senza.pop(tolto, None)
        filtri.append({"parametro": parametro, "valore": valore, "etichetta": etichetta, "testo": testo, "senza": f"?{senza.urlencode()}"})
    pagina = Paginator(elenco.prefetch_related("attivita__assegnata_a", "attivita__ruolo"), 25).get_page(
        request.GET.get("pagina"))
    return render(request, "processi/richieste.html", {"pagina": pagina, "solo_mie": solo_mie, "cerca": cerca, "filtri": filtri})


@require_GET
def nuova(request):
    processi = cruscotto.avviabili(request.user)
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
            "attivita__allegati", "attivita__documenti", "attivita__superata_da__attivita", "attivita__riportata_da", "email",
            "interventi__autore", "interventi__attivita"), pk=pk)


@require_GET
def richiesta(request, pk):
    trovata = _richiesta_visibile(request.user, pk)
    return render(request, "processi/richiesta.html", {
        "richiesta": trovata,
        "attive": [(a, motore.motivo_blocco(a, request.user)) for a in trovata.attive]
        if trovata.stato == Richiesta.Stato.IN_CORSO else [],
        "storico": trovata.storico,
        "mancanti": trovata.documenti_mancanti if request.user.has_perm("processi.change_richiesta") else [],
        "si_puo_annullare": trovata.richiedente_id == request.user.pk and trovata.annullabile,
    })


@require_GET
def disegno(request, pk):
    """Il disegno del processo e il punto in cui si trova la richiesta, per `percorso.js`."""
    trovata = _richiesta_visibile(request.user, pk)
    trovato = percorso(trovata)
    if trovato is None:
        return JsonResponse({"errore": t("Il disegno con cui è partita questa richiesta non è fra quelli conservati. I passaggi fatti si leggono "
                                         "nello storico.")})
    passi = {codice: {"stato": "fatto", "volte": len(fatte), "testo": [
        t("Completata da {completata_da} il {completata_il}", completata_da=persona(a.completata_da), completata_il=giorno_ora(timezone.localtime(a.completata_il)))
        + (f": {a.esito}" if a.esito else "") for a in fatte]} for codice, fatte in trovato["fatti"].items()}
    ferma = trovata.stato == Richiesta.Stato.ANNULLATA
    for codice, a in trovato["attuali"].items():
        passo = passi.setdefault(codice, {"volte": 0, "testo": []})
        passo["stato"] = "fermo" if ferma else "attuale"
        passo["testo"].append(t("Qui la richiesta è stata annullata") if ferma else t("La richiesta è qui, in attesa di {a}", a=a.in_attesa_di()))
    for codice in trovato["arrivi"]:
        passi[codice] = {"stato": "arrivo", "volte": 0, "testo": [t("La richiesta si è conclusa qui")]}
    fatte = list(dict.fromkeys(a.nome for elenco in trovato["fatti"].values() for a in elenco))
    adesso = [a.nome for a in trovato["attuali"].values()]
    descrizione = (t("Disegno del processo. Passaggi completati: {fatte}.", fatte=", ".join(fatte) or t("nessuno")) + " ") + (
        (t("Annullata mentre era a: {passaggi}.", passaggi=", ".join(adesso)) if ferma else t("Adesso è a: {passaggi}.", passaggi=", ".join(adesso)))
        if adesso else t("Richiesta conclusa: {stato_leggibile}.", stato_leggibile=trovata.stato_leggibile))
    return JsonResponse({"bpmn": trovato["bpmn"], "passi": passi, "chi": motore.a_chi_vanno(trovata, trovato["attuali"]), "frecce": trovato["frecce"], "descrizione": descrizione})


@require_POST
@permission_required("processi.change_richiesta", raise_exception=True)
def crea_documento(request, pk):
    """L'amministratore crea un documento pubblicato dopo che la sua attività era già stata completata."""
    trovata = _richiesta_visibile(request.user, pk)
    try:
        motore.crea_mancante(trovata, request.POST.get("documento", ""))
        messages.success(request, t("Documento creato."))
    except motore.OperazioneNonValida as errore:
        messages.error(request, str(errore))
    return redirect(trovata)


@require_POST
def annulla(request, pk):
    trovata = _richiesta_visibile(request.user, pk)
    try:
        motore.annulla(trovata, request.user)
        messages.success(request, t("Richiesta annullata."))
    except motore.OperazioneNonValida as errore:
        messages.error(request, str(errore))
    return redirect(trovata)


def _attivita_visibile(utente, pk):
    trovata = get_object_or_404(Attivita, pk=pk)
    trovata.richiesta = _richiesta_visibile(utente, trovata.richiesta_id)
    return trovata


def attivita(request, pk):
    trovata = _attivita_visibile(request.user, pk)
    aperta = trovata.completata_il is None and trovata.superata_da_id is None and trovata.richiesta.stato == Richiesta.Stato.IN_CORSO
    if not aperta or trovata.assegnata_a_id != request.user.pk or motore.motivo_blocco(trovata, request.user):
        if request.method == "POST":
            messages.error(request, t("Questa attività non è più in carico a te: i dati non sono stati salvati."))
        elif aperta and trovata.assegnata_a_id == request.user.pk:
            messages.error(request, motore.motivo_blocco(trovata, request.user))
        return redirect(trovata.richiesta)
    if motore.allinea(trovata):
        trovata = _attivita_visibile(request.user, pk)
    dati, scheda = trovata.richiesta.dati, trovata.scheda
    iniziali = dati if scheda.get("ripropone") else {n: dati[n] for n in scheda.get("modificabili", []) if n in dati}
    ritorno = trovata.riportata_da
    immagini = trovata.richiesta.immagini(trovata.codice) if ritorno or scheda.get("ripropone") else {}
    if ritorno:  # si riparte da ciò che era scritto, compresi i file già allegati
        iniziali = {**iniziali, **ritorno.attivita.dati}
        gia = {f.campo for f in ritorno.attivita.allegati_validi}
        scheda = {**scheda, "campi": [
            {**{k: v for k, v in c.items() if k != "obbligatorio_se"}, "obbligatorio": False, "aiuto": t("Il file di prima resta nello storico: scegline uno solo se va sostituito.")}
            if c["tipo"] in ALLEGATI and c["nome"] in gia else c for c in scheda.get("campi", [])]}
    if immagini:
        scheda = {**scheda, "campi": [
            {**{k: v for k, v in c.items() if k != "obbligatorio_se"}, "obbligatorio": False, "aiuto": t("Se ne scegli un'altra, prende il posto di quella di prima.")}
            if c["tipo"] == "immagine" and c["nome"] in immagini else c for c in scheda.get("campi", [])]}
    noti = _per_calcolare(trovata.richiesta, scheda)
    if request.method == "POST":
        modulo = ModuloAttivita(request.POST, request.FILES, scheda=scheda, initial=iniziali, immagini=immagini, **noti)
        if request.POST.get("_modulo", trovata.impronta_modulo) != trovata.impronta_modulo:
            messages.warning(request, t("Il modulo è cambiato mentre lo compilavi. Quello che hai scritto è ancora qui: controlla i campi, scegli di nuovo "
                                        "gli eventuali file e premi ancora il pulsante. Per adesso non è stato salvato niente."))
        elif modulo.is_valid():
            try:
                aggiornata = motore.completa(trovata, request.user, modulo.dati(), modulo.allegati())
            except motore.OperazioneNonValida as errore:
                messages.error(request, str(errore))
            else:
                messages.success(request, t("«{nome}» completata.", nome=trovata.nome))
                return redirect(aggiornata)
    else:
        modulo = ModuloAttivita(scheda=scheda, initial=iniziali, immagini=immagini, **noti)
    return render(request, "processi/attivita.html", {
        "attivita": trovata, "richiesta": trovata.richiesta, "modulo": modulo, "scheda": scheda,
        "storico": trovata.richiesta.storico, "ritorno": ritorno, "limiti": _limiti()})


def _limiti():
    return {"file": settings.ALLEGATO_MAX_BYTE, "tutti": settings.ALLEGATI_MAX_BYTE, "quanti": settings.ALLEGATI_MAX_FILE}


def _per_calcolare(richiesta, scheda):
    """Ciò che serve al modulo se ha campi calcolati."""
    if not any("formula" in c for c in scheda.get("campi", [])):
        return {}
    # Una formula aggiunta dopo l'avvio può citare campi che questa richiesta non ha: contano come non compilati.
    return {"altre": voci_dati(richiesta.processo.moduli) | voci_dati(richiesta.moduli), "noti": motore.dati_noti(richiesta)}


@permission_required("processi.change_richiesta", raise_exception=True)
def riporta(request, pk):
    """L'amministratore riporta la richiesta a un'attività già completata."""
    trovata = _attivita_visibile(request.user, pk)
    try:
        if request.method == "POST":
            aggiornata = motore.riporta(trovata, request.user, request.POST.get("motivo", "").strip()[:2000])
            messages.success(request, t("Richiesta riportata a «{nome}».", nome=trovata.nome))
            return redirect(aggiornata)
        effetti = motore.effetti_del_ritorno(trovata)
    except motore.OperazioneNonValida as errore:
        messages.error(request, str(errore))
        return redirect(trovata.richiesta)
    return render(request, "processi/riporta.html", {
        "attivita": trovata, "richiesta": trovata.richiesta, "a_chi": motore.a_chi_torna(trovata), "da_rifare": [a for a in effetti if a.completata_il and a.pk != trovata.pk],
        "da_togliere": [a for a in effetti if not a.completata_il] if trovata.richiesta.stato == Richiesta.Stato.IN_CORSO else []})


@permission_required("processi.change_richiesta", raise_exception=True)
def correggi(request, pk):
    """L'amministratore corregge i dati di un'attività già completata, senza spostare la richiesta."""
    trovata = _attivita_visibile(request.user, pk)
    sua = trovata.richiesta
    if trovata.completata_il is None or trovata.superata_da_id:
        messages.error(request, t("Si correggono solo i dati dei passi completati che valgono ancora."))
        return redirect(sua)
    scheda, altrove = motore.scheda_correzione(trovata)
    opzioni = {"scheda": scheda, "initial": sua.dati | trovata.dati, "immagini": sua.immagini(trovata.codice), **_per_calcolare(sua, scheda)}
    if request.method == "POST":
        modulo = ModuloAttivita(request.POST, request.FILES, **opzioni)
        if modulo.is_valid():
            try:
                intervento = motore.correggi(
                    trovata, request.user, modulo.dati(), modulo.allegati(), request.POST.get("motivo", "").strip()[:2000],
                    "documenti" in request.POST)
            except motore.OperazioneNonValida as errore:
                messages.error(request, str(errore))
            else:
                if intervento is None:
                    messages.info(request, t("Nessun dato è cambiato."))
                else:
                    rifatti = intervento.documenti_rifatti
                    messages.success(request, t("Dati corretti.") + (
                        (" " + t("Documenti creati di nuovo: {rifatti}.", rifatti=rifatti)) if rifatti else ""))
                    if intervento.avviso:
                        messages.warning(request, intervento.avviso)
                return redirect(sua)
    else:
        modulo = ModuloAttivita(**opzioni)
    return render(request, "processi/correggi.html", {
        "attivita": trovata, "richiesta": sua, "modulo": modulo, "scheda": {"pulsante": t("Salva la correzione")}, "altrove": altrove,
        "con_documenti": any(sua.documenti), "motivo": request.POST.get("motivo", ""),
        "rifai": request.method != "POST" or "documenti" in request.POST, "limiti": _limiti()})


@permission_required("processi.change_richiesta", raise_exception=True)
def allegati(request, pk):
    """L'amministratore aggiunge e toglie allegati in un'attività già completata."""
    trovata = _attivita_visibile(request.user, pk)
    if trovata.completata_il is None:
        messages.error(request, t("Gli allegati si cambiano nei passi completati."))
        return redirect(trovata.richiesta)
    campi = [(v["nome"], v["etichetta"]) for v in trovata.scheda.get("campi", []) if v["tipo"] in ALLEGATI]
    immagini = {v["nome"] for v in trovata.scheda.get("campi", []) if v["tipo"] == "immagine"}
    modulo = ModuloAllegati(request.POST or None, request.FILES or None, campi=campi, immagini=immagini)
    if request.method == "POST" and modulo.is_valid():
        scelti = {n: [int(v) for v in request.POST.getlist(n) if v.isascii() and v.isdigit() and len(v) < 18] for n in ("togli", "rimetti")}
        try:
            intervento = motore.cambia_allegati(
                trovata, request.user, [(modulo.cleaned_data["campo"], f) for f in modulo.cleaned_data["file"]],
                **scelti, motivo=modulo.cleaned_data["motivo"].strip())
        except motore.OperazioneNonValida as errore:
            messages.error(request, str(errore))
        else:
            messages.success(request, t("Allegati aggiornati.") if intervento else t("Nessun allegato è cambiato."))
        return redirect(trovata.richiesta)
    nomi = dict(campi)
    tutti = [(f, nomi.get(f.campo, t("Altri allegati"))) for f in trovata.allegati.all()]
    return render(request, "processi/allegati.html", {
        "attivita": trovata, "richiesta": trovata.richiesta, "modulo": modulo, "campi": nomi, "limiti": _limiti(),
        "presenti": [c for c in tutti if not c[0].tolto_da_id], "tolti": [c for c in tutti if c[0].tolto_da_id]})


@permission_required("processi.change_richiesta", raise_exception=True)
def riassegna(request, pk):
    """L'amministratore affida un'attività in corso a un'altra persona."""
    trovata = _attivita_visibile(request.user, pk)
    sua = trovata.richiesta
    if trovata.completata_il or trovata.superata_da_id or sua.stato != Richiesta.Stato.IN_CORSO:
        messages.error(request, t("Si riassegnano solo le attività ancora da svolgere."))
        return redirect(sua)
    prima, da_assegnare = trovata.in_attesa_di(), trovata.perche_da_assegnare
    modulo = ModuloRiassegna(request.POST or None, instance=trovata)
    if request.method == "POST" and modulo.is_valid():
        persona_scelta = modulo.cleaned_data["assegnata_a"]
        try:
            cambiata = motore.riassegna(trovata, request.user, persona_scelta, modulo.cleaned_data["forza"])
        except motore.OperazioneNonValida as errore:
            messages.error(request, str(errore))
        else:
            messages.success(request, t("L'assegnazione non è cambiata.") if not cambiata else
                             t("«{nome}» assegnata a {persona_scelta}.", nome=trovata.nome, persona_scelta=persona(persona_scelta)) if persona_scelta else
                             t("«{nome}» è di nuovo disponibile per chi ha il ruolo {ruolo}.", nome=trovata.nome, ruolo=trovata.ruolo))
        return redirect(sua)
    return render(request, "processi/riassegna.html", {"attivita": trovata, "richiesta": sua, "modulo": modulo, "prima": prima, "da_assegnare": da_assegnare})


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
    if trovato.tolto_da_id and not request.user.has_perm("processi.change_richiesta"):
        raise Http404(t("Questo allegato è stato tolto."))
    formato = next((f for f, estensioni in settings.IMMAGINE_FORMATI.items() if trovato.file.name.lower().endswith(estensioni)), None)
    if "mostra" in request.GET and formato and trovato.da_mostrare:
        risposta = FileResponse(trovato.file.open("rb"), filename=trovato.nome, content_type=f"image/{formato.lower()}")
        risposta["Cache-Control"] = "private, no-store"  # può essere un documento di identità: non resta nel computer di chi guarda
        return risposta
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


@require_GET
def documento_word(request, pk):
    trovato, _ = _documento_visibile(request.user, pk)
    if not trovato.word:
        raise Http404(t("Questo documento c'è solo in PDF."))
    return FileResponse(trovato.word.open("rb"), as_attachment=True, filename=trovato.nome_word, content_type=TIPO_DOCX)


def richiesta_sbagliata(request, exception):
    """Chi apre il programma con un nome che non conosce trova scritto che cosa fare, invece di un errore senza spiegazioni."""
    if not isinstance(exception, DisallowedHost):
        return bad_request(request, exception)
    nome = request.META.get("HTTP_HOST", "").rpartition(":")[0] or request.META.get("HTTP_HOST", "")
    testo = t("Il programma è raggiungibile, ma non conosce il nome «{nome}». Sul server aggiungilo nel pannello di controllo, in «Aprire il "
              "programma ai colleghi».", nome=nome[:100])
    return HttpResponse(testo, status=400, content_type="text/plain; charset=utf-8")


@require_GET
@login_not_required
def in_funzione_adesso(request):
    """Per il pannello di controllo: conferma chi risponde su questa porta, solo a chi conosce la firma."""
    if not in_funzione.firma or not secrets.compare_digest(
            request.headers.get(in_funzione.INTESTAZIONE, "").encode(), in_funzione.firma.encode()):
        raise Http404
    try:
        Processo.objects.exists()
        dati = True
    except DatabaseError:
        dati = False
    return JsonResponse({"programma": "myprocessmaker", "prova": settings.PROVA, "versione": VERSIONE, "dati": dati})
