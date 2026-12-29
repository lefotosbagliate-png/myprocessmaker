from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import BaseCommand, CommandError
from django.utils.text import slugify

from processi import esempi, motore
from processi.lingue import t

PASSWORD = "Password123!"
# Le persone che il programma creava in passato: restano negli archivi già in uso.
VECCHIE_PERSONE = {"anna", "bruno", "carla", "dario", "elena", "franca", "guido", "irene", "luca", "marta", "paolo"}


def nome_utente(ruolo):
    """«Ufficio personale» diventa «ufficio_personale»."""
    return slugify(ruolo).replace("-", "_") or "ruolo"


def _di_prova():
    dedicate = {nome_utente(g.name) for g in Group.objects.all()}
    return dedicate, get_user_model().objects.filter(username__in=dedicate | VECCHIE_PERSONE | {"admin", *(d[0] for d in esempi.DIPENDENTI)})


def reimposta_password():
    """Dà la password attuale alle persone di prova di un archivio creato quando era un'altra."""
    if not settings.PROVA:
        raise CommandError(t("Le password si reimpostano solo in modalità di prova."))
    for utente in _di_prova()[1]:
        utente.set_password(PASSWORD)
        utente.save(update_fields=["password"])


def elenco():
    """Le persone di prova con le funzioni che hanno adesso: prima quelle dedicate a una sola funzione."""
    dedicate, utenti = _di_prova()
    persone = []
    for utente in utenti.filter(is_active=True).prefetch_related("groups"):
        funzioni = sorted(g.name for g in utente.groups.all())
        if utente.is_superuser:
            funzioni.append(t("Amministrazione"))
        if funzioni:
            persone.append((utente.username, ", ".join(funzioni), utente.username in dedicate or utente.is_superuser))
    return sorted(persone, key=lambda p: (not p[2], p[1]))


class Command(BaseCommand):
    help = "Crea nell'archivio di prova un utente per ogni funzione, con password nota, e alcune richieste di esempio."

    def handle(self, *args, **opzioni):
        if not settings.PROVA:
            raise CommandError(t("Le persone di prova si creano solo in modalità di prova: usa prova.bat o prova.sh."))
        Utente = get_user_model()
        for ruolo in Group.objects.all():
            self.crea_utente(nome_utente(ruolo.name), ruolo.name[:140], "(prova)", ruolo)
        richiedente = Group.objects.filter(name="Richiedente").first()
        for nome, *persona in esempi.DIPENDENTI if richiedente else []:
            self.crea_utente(nome, *persona, richiedente)
        if not Utente.objects.filter(username="admin").exists():
            Utente.objects.create_superuser("admin", password=PASSWORD)
        try:
            if creati := esempi.crea():
                self.stdout.write(t("Ho aggiunto {creati} richieste di esempio.", creati=creati))
        except motore.OperazioneNonValida as errore:  # per esempio se una funzione non ha più nessuno
            self.stdout.write(t("Non ho potuto aggiungere le richieste di esempio. {errore}", errore=errore))
        self.stdout.write(("\n" + t("Persone di prova (password per tutti: {password})", password=PASSWORD)))
        for nome, funzioni, _ in elenco():
            self.stdout.write(f"  {nome:<26} {funzioni}")
        self.stdout.write("")

    def crea_utente(self, nome_utente, nome, cognome, ruolo):
        utente, creato = get_user_model().objects.get_or_create(username=nome_utente, defaults={"first_name": nome, "last_name": cognome})
        if creato:
            utente.set_password(PASSWORD)
            utente.save()
            utente.groups.add(ruolo)
