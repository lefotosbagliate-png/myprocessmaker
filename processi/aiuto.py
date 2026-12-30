"""Aiuto in linea: una pagina sola, con le parti che servono a chi legge.

A ogni versione aggiorna i testi in `templates/processi/aiuto/` e le novità in `novita.py`: le prove automatiche
controllano che ci siano la versione attuale, tutte le pagine e tutti i tipi di campo.
"""

from django.conf import settings
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .formati import giorno, scrivi_importo
from .lingue import t, tl
from .models import Versione
from .novita import NOVITA
from .novita import giorno as quando
from .versione import VERSIONE

PROGETTA, AMMINISTRA = tl("Progettare le procedure"), tl("Amministrare")
SEZIONI = [  # (codice, titolo, gruppo)
    ("primi_passi", tl("Come funziona"), tl("Usare il programma")),
    ("da_fare", tl("Dashboard"), tl("Usare il programma")),
    ("compilare", tl("Avviare e compilare"), tl("Usare il programma")),
    ("richieste", tl("Seguire una richiesta"), tl("Usare il programma")),
    ("tabelle", tl("Tabelle ed Excel"), tl("Usare il programma")),
    ("report", tl("Report e stampe"), tl("Usare il programma")),
    ("problemi", tl("Se qualcosa non va"), tl("Usare il programma")),
    ("progettazione", tl("Disegnare un processo"), PROGETTA),
    ("moduli", tl("Moduli e campi"), PROGETTA),
    ("documenti", tl("Documenti PDF e Word"), PROGETTA),
    ("email", tl("Email automatiche"), PROGETTA),
    ("persone", tl("Persone, ruoli e attività"), AMMINISTRA),
    ("interventi", tl("Correggere una richiesta"), AMMINISTRA),
    ("elenchi", tl("Elenchi"), AMMINISTRA),
    ("posta", tl("Account di posta"), AMMINISTRA),
    ("lingue", tl("Lingue e formati"), AMMINISTRA),
    ("pannello", tl("Pannello di controllo"), AMMINISTRA),
    ("copie", tl("Copie di sicurezza"), AMMINISTRA),
    ("aggiornare", tl("Aggiornare il programma"), AMMINISTRA),
    ("rete", tl("Uso in rete"), AMMINISTRA),
]
# La parte da aprire da ogni pagina.
PAGINE = {
    "home": "da_fare", "nuova": "compilare", "attivita": "compilare", "richieste": "richieste", "richiesta": "richieste",
    "documento": "richieste", "riporta": "interventi", "riassegna": "interventi", "correggi": "interventi", "allegati": "interventi", "tabelle": "tabelle", "report": "report", "report_scelta": "report", "progettazione": "progettazione", "editor": "progettazione",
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
        "gruppi": gruppi, "novita": [(numero, giorno(quando(data)), [t(v) for v in voci], installate.get(numero)) for numero, data, voci in NOVITA], "versione": VERSIONE, "esempio_importo": scrivi_importo(123456),
        "file_mb": settings.ALLEGATO_MAX_BYTE // 1024 // 1024, "tutti_mb": settings.ALLEGATI_MAX_BYTE // 1024 // 1024,
        "quanti_file": settings.ALLEGATI_MAX_FILE, "estensioni": ", ".join(settings.ALLEGATO_ESTENSIONI)})
