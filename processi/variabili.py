"""Variabili dei moduli: valori che si memorizzano da soli quando un'attività viene completata.

Le sceglie chi disegna il processo. Prendono un valore fisso, un dato già noto oppure un'informazione del programma, come
la persona che ha compilato. Una volta memorizzate sono dati della richiesta come gli altri. Di una persona si conserva l'id.
"""

from django.contrib.auth import get_user_model
from django.utils import timezone

from .formati import breve_ora, ora
from .lingue import in_lingua

# Ciò che il programma sa da solo. Le etichette sono nell'editor, in `variabili.js`.
SISTEMA = {
    "utente:persona": "persona", "utente:id": "numero", "utente:username": "testo", "utente:nome": "testo",
    "utente:cognome": "testo", "utente:nome_completo": "testo", "utente:email": "email",
    "compilazione:data": "data", "compilazione:ora": "testo", "compilazione:data_ora": "testo",
    "richiedente:persona": "persona", "richiesta:numero": "numero", "richiesta:data": "data",
}
TIPI_FISSI = {"testo": str, "numero": int, "importo": int, "data": str, "casella": bool}
POSSONO_MANCARE = {"utente:nome", "utente:cognome", "utente:email"}  # nei dati dell'utente sono facoltativi
DI_PERSONE = {"utente:persona", "utente:id", "richiedente:persona"}  # si può assegnare loro un'attività


def campo(variabile):
    """Il nome del dato da cui prende il valore, se è un dato della richiesta."""
    tipo, _, nome = variabile["origine"].partition(":")
    return nome if tipo == "campo" else None


def voce(variabile, voci):
    """Descrive una variabile come se fosse un campo. `voci` sono i dati da cui può prendere il valore, per nome."""
    comune = {"nome": variabile["nome"], "etichetta": variabile["etichetta"], "variabile": True}
    origine = variabile["origine"]
    if origine == "valore":
        return {**comune, "tipo": variabile["tipo"], "obbligatorio": True}
    if origine in SISTEMA:
        return {**comune, "tipo": SISTEMA[origine], "obbligatorio": origine not in POSSONO_MANCARE}
    da = voci.get(campo(variabile)) or {"tipo": "testo"}
    return {**comune, **{k: da[k] for k in ("tipo", "scelte", "unita", "obbligatorio") if k in da}}


@in_lingua()  # restano nei dati: non dipendono dalla lingua di chi compila
def calcola(variabili, richiesta, utente, quando, dati):
    """I valori da memorizzare. `dati` è tutto ciò che si sa nel momento in cui il modulo viene inviato."""
    quando, avvio = timezone.localtime(quando), timezone.localtime(richiesta.creata)
    sistema = {
        "utente:persona": utente.pk, "utente:id": utente.pk, "utente:username": utente.username, "utente:nome": utente.first_name,
        "utente:cognome": utente.last_name, "utente:nome_completo": utente.get_full_name() or utente.username,
        "utente:email": utente.email, "compilazione:data": quando.date().isoformat(), "compilazione:ora": ora(quando),
        "compilazione:data_ora": breve_ora(quando), "richiedente:persona": richiesta.richiedente_id,
        "richiesta:numero": richiesta.pk, "richiesta:data": avvio.date().isoformat(),
    }
    return {v["nome"]: v["valore"] if v["origine"] == "valore" else sistema[v["origine"]] if v["origine"] in sistema else dati.get(campo(v))
            for v in variabili}


def persona(valore):
    """L'utente memorizzato in una variabile, o None."""
    if type(valore) is not int:
        return None
    return get_user_model().objects.filter(pk=valore).first()
