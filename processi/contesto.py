from django.urls import reverse
from django.utils.functional import SimpleLazyObject

from . import lingue
from .motore import da_assegnare, da_fare
from .versione import VERSIONE


def avvisi(request):
    """Numero di attività da fare e versione, mostrati in ogni pagina, e la parte dell'aiuto che la riguarda."""
    from .aiuto import PAGINE
    utente = getattr(request, "user", None)
    if utente is None or not utente.is_authenticated:
        return {}
    pagina = getattr(request.resolver_match, "url_name", None)
    return {"numero_da_fare": SimpleLazyObject(lambda: sum(map(len, da_fare(utente))) + (
                len(da_assegnare()) if utente.has_perm("processi.change_richiesta") else 0)),
            "versione_programma": VERSIONE, "parte_aiuto": PAGINE.get(pagina, "")}


def lingua(request):
    """La lingua in uso, quelle tra cui scegliere e l'indirizzo dei testi per gli script."""
    adesso = lingue.adesso()
    return {"lingua": adesso, "lingue": SimpleLazyObject(lingue.attive),
            "catalogo": f"{reverse('catalogo', args=[adesso.codice])}?v={VERSIONE}-{lingue.impronta(adesso.codice)}"}
