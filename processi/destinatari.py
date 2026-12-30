"""A chi va un'attività: chi ha il ruolo della corsia oppure, se lo dice la sua scheda, un altro gruppo, un utente preciso, chi ha avviato
la richiesta o la persona in una variabile.

Gruppo e utente si riconoscono dall'id, così si possono rinominare. Accanto si conserva il nome (per gli utenti il nome utente), che serve
per ritrovarli in un altro archivio e per dire chi manca.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from .definizione import SCELTI, DefinizioneNonValida
from .lingue import t


def nome_di(utente):
    return utente.get_full_name() or utente.username


def _trova(chiave, **filtro):
    if chiave == "assegnata_a_gruppo":
        return Group.objects.filter(**filtro).first()
    return get_user_model().objects.filter(**filtro).first()


def _nome_interno(trovato):
    return trovato.name if isinstance(trovato, Group) else trovato.username


def scelte(moduli):
    """Per ogni attività con un gruppo o un utente scelto: il suo codice, la chiave e la scelta."""
    for codice, scheda in moduli.get("attivita", {}).items():
        for chiave in SCELTI:
            if isinstance(scheda.get(chiave), dict):
                yield codice, chiave, scheda[chiave]


def scelto(scheda):
    """La chiave, il gruppo o l'utente scelto (None se non c'è più) e il suo nome; None se la scheda non ne sceglie uno."""
    for chiave in SCELTI:
        if chiave in scheda:
            trovato = _trova(chiave, pk=scheda[chiave]["id"])
            nome = scheda[chiave]["nome"] if trovato is None else trovato.name if isinstance(trovato, Group) else nome_di(trovato)
            return chiave, trovato, nome
    return None


def controlla_destinatari(moduli):
    """Alla pubblicazione gruppi e utenti scelti devono esserci."""
    for codice, chiave, scelta in scelte(moduli):
        trovato = _trova(chiave, pk=scelta["id"])
        if chiave == "assegnata_a_gruppo" and trovato is None:
            raise DefinizioneNonValida(t("Il gruppo «{nome}», a cui è assegnata l'attività, non esiste più: scegline un altro.", nome=scelta["nome"]), codice)
        if chiave == "assegnata_a_utente" and (trovato is None or not trovato.is_active):
            raise DefinizioneNonValida(t("«{nome}», a cui è assegnata l'attività, non è un utente attivo: scegline un altro.", nome=scelta["nome"]), codice)


def aggiorna_nomi(moduli):
    """Prima di esportare: una copia dei moduli con i nomi di adesso."""
    schede = {c: dict(s) for c, s in moduli.get("attivita", {}).items()}
    for codice, chiave, scelta in scelte(moduli):
        if trovato := _trova(chiave, pk=scelta.get("id")):
            schede[codice][chiave] = {"id": trovato.pk, "nome": _nome_interno(trovato)}
    return {**moduli, "attivita": schede}


def ritrova(moduli):
    """Dopo aver letto un file: gli id valgono solo dove è stato scritto, quindi gruppi e utenti si cercano per nome.

    Chi non si trova resta da scegliere, e senza una scelta il processo non si pubblica: darlo alla corsia potrebbe mostrare la richiesta
    alle persone sbagliate. Restituisce i nomi trovati e quelli che mancano.
    """
    trovati, mancano = [], []
    for _, chiave, scelta in scelte(moduli):
        nome = scelta.get("nome") if isinstance(scelta.get("nome"), str) else ""
        trovato = _trova(chiave, **({"name": nome} if chiave == "assegnata_a_gruppo" else {"username": nome, "is_active": True}))
        scelta.clear()
        scelta.update(id=trovato and trovato.pk, nome=nome)
        (trovati if trovato else mancano).append(nome or "?")
    return sorted(set(trovati)), sorted(set(mancano))


def processi_che_usano(oggetto):
    """I nomi dei processi pubblicati che assegnano un'attività a questo gruppo o a questo utente."""
    from .models import Processo
    chiave = "assegnata_a_gruppo" if isinstance(oggetto, Group) else "assegnata_a_utente"
    return [p.nome for p in Processo.objects.all() if any(k == chiave and s["id"] == oggetto.pk for _, k, s in scelte(p.moduli))]


def descrivi(scheda, richiesta, variabile):
    """A chi va l'attività se non a chi ha il ruolo della corsia, altrimenti None. `variabile` dà il nome che si legge di una variabile."""
    if scheda.get("al_richiedente"):
        return nome_di(richiesta.richiedente)
    if "assegnata_a_variabile" in scheda:
        return t("Variabile «{nome}»", nome=variabile(scheda["assegnata_a_variabile"]))
    trovato = scelto(scheda)
    return trovato and trovato[2]
