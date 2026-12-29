"""La lingua di chi usa il programma: la sceglie dal menu di ogni pagina e resta la sua, su qualunque computer.

Chi non ha scelto usa quella predefinita, impostata dal pannello di controllo. Prima dell'accesso la scelta sta in un cookie.
"""

import json

from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.signals import user_logged_in
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.dispatch import receiver
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET, require_POST

from . import lingue
from .models import Preferenza



def _cookie(request):
    """Un nome per ogni modo di collegarsi: senza cifratura il browser non lascia sostituire un cookie sicuro."""
    return "lingua" if request.is_secure() else "lingua_http"


def _scelta(request):
    if request.user.is_authenticated:
        codice = Preferenza.objects.filter(utente=request.user).values_list("lingua", flat=True).first()
    else:
        codice = request.COOKIES.get(_cookie(request))
    scelta = lingue.lingua(codice) if codice else None
    return codice if scelta and scelta.attiva else None


def lingua_di_chi_legge(get_response):
    def middleware(request):
        lingue.usa(_scelta(request))
        try:
            risposta = get_response(request)
            risposta.headers.setdefault("Content-Language", lingue.adesso().codice)
            return risposta
        finally:
            lingue.usa(None)
    return middleware


@login_not_required
@require_POST
def cambia(request):
    scelta = lingue.lingua(request.POST.get("lingua"))
    if scelta is None or not scelta.attiva:
        return HttpResponseBadRequest(lingue.t("Questa lingua non c'è."))
    dopo = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(dopo, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        dopo = "/"
    risposta = HttpResponseRedirect(dopo)
    if request.user.is_authenticated:
        Preferenza.objects.update_or_create(utente=request.user, defaults={"lingua": scelta.codice})
    else:
        request.session["lingua_scelta"] = scelta.codice
        risposta.set_cookie(_cookie(request), scelta.codice, max_age=365 * 86400, samesite="Lax", httponly=True, secure=request.is_secure())
    return risposta


@receiver(user_logged_in)
def _ricorda(request, user, **_):
    """Chi ha scelto la lingua nella pagina di accesso la ritrova anche dopo."""
    scelta = request.session.pop("lingua_scelta", None) if hasattr(request, "session") else None
    if scelta:
        Preferenza.objects.update_or_create(utente=user, defaults={"lingua": scelta})


@login_not_required
@require_GET
@cache_control(max_age=86400, private=True)
def catalogo(request, codice):
    """I testi e i formati che servono agli script delle pagine. L'indirizzo cambia quando cambia la lingua."""
    lingua = lingue.lingua(codice) or lingue.lingua(lingue.ITALIANO)
    testi = {testo: lingua.testi[testo] for testo in lingue.elenco_testi().get("js", []) if testo in lingua.testi}
    formati = {chi: {n: v for n, v in x.formati.items() if n != "unita"} for chi, x in (
        ("formati", lingua), ("formati_predefiniti", lingue.lingua(lingue.predefinita())))}
    contenuto = json.dumps({"codice": lingua.codice, "testi": testi, **formati}, ensure_ascii=False)
    return HttpResponse(f"globalThis.MPM_LINGUA = {contenuto};\n", content_type="text/javascript; charset=utf-8")
