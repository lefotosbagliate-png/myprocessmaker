from django.utils.functional import SimpleLazyObject

from .motore import da_fare
from .versione import VERSIONE


def avvisi(request):
    """Numero di attività da fare e versione, mostrati in ogni pagina, e la parte dell'aiuto che la riguarda."""
    from .aiuto import PAGINE
    utente = getattr(request, "user", None)
    if utente is None or not utente.is_authenticated:
        return {}
    pagina = getattr(request.resolver_match, "url_name", None)
    return {"numero_da_fare": SimpleLazyObject(lambda: sum(map(len, da_fare(utente)))),
            "versione_programma": VERSIONE, "parte_aiuto": PAGINE.get(pagina, "")}
