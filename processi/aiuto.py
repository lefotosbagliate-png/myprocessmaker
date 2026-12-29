"""Aiuto in linea: una pagina sola, con le parti che servono a chi legge.

A ogni versione aggiorna i testi in `templates/processi/aiuto/` e le novità in `novita.py`: le prove automatiche
controllano che ci siano la versione attuale, tutte le pagine e tutti i tipi di campo.
"""

from django.conf import settings
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .models import Versione
from .novita import NOVITA
from .versione import VERSIONE

PROGETTA, AMMINISTRA = "Progettare le procedure", "Amministrare"
SEZIONI = [  # (codice, titolo, gruppo)
    ("primi_passi", "Come funziona", "Usare il programma"),
    ("da_fare", "Da fare", "Usare il programma"),
    ("compilare", "Avviare e compilare", "Usare il programma"),
    ("richieste", "Seguire una richiesta", "Usare il programma"),
    ("tabelle", "Tabelle ed Excel", "Usare il programma"),
    ("problemi", "Se qualcosa non va", "Usare il programma"),
    ("progettazione", "Disegnare un processo", PROGETTA),
    ("moduli", "Moduli e campi", PROGETTA),
    ("documenti", "Documenti PDF e Word", PROGETTA),
    ("email", "Email automatiche", PROGETTA),
    ("persone", "Persone, ruoli e attività", AMMINISTRA),
    ("interventi", "Correggere una richiesta", AMMINISTRA),
    ("elenchi", "Elenchi", AMMINISTRA),
    ("posta", "Account di posta", AMMINISTRA),
    ("pannello", "Pannello di controllo", AMMINISTRA),
    ("copie", "Copie di sicurezza", AMMINISTRA),
    ("aggiornare", "Aggiornare il programma", AMMINISTRA),
    ("rete", "Uso in rete", AMMINISTRA),
]
# La parte da aprire da ogni pagina.
PAGINE = {
    "home": "da_fare", "nuova": "compilare", "attivita": "compilare", "richieste": "richieste", "richiesta": "richieste",
    "documento": "richieste", "riporta": "interventi", "riassegna": "interventi", "correggi": "interventi", "allegati": "interventi", "tabelle": "tabelle", "progettazione": "progettazione", "editor": "progettazione",
    "elimina_bozza": "progettazione", "password_change": "primi_passi", "password_change_done": "primi_passi",
}


@require_GET
def aiuto(request):
    gruppi = {}
    for codice, titolo, gruppo in SEZIONI:
        if (gruppo == PROGETTA and not request.user.has_perm("processi.change_processo")) or (
                gruppo == AMMINISTRA and not request.user.is_staff):
            continue
        gruppi.setdefault(gruppo, []).append((codice, titolo, f"processi/aiuto/{codice}.html"))
    installate = dict(Versione.objects.values_list("numero", "installata_il"))
    return render(request, "processi/aiuto.html", {
        "gruppi": gruppi, "novita": [(numero, data, voci, installate.get(numero)) for numero, data, voci in NOVITA], "versione": VERSIONE,
        "file_mb": settings.ALLEGATO_MAX_BYTE // 1024 // 1024, "tutti_mb": settings.ALLEGATI_MAX_BYTE // 1024 // 1024,
        "quanti_file": settings.ALLEGATI_MAX_FILE, "estensioni": ", ".join(settings.ALLEGATO_ESTENSIONI)})
