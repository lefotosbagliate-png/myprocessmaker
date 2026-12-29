import json
import sys

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError

from processi.lingue import t


class Command(BaseCommand):
    help = "Crea il primo amministratore. Nome, email e password arrivano in JSON dall'ingresso, così non restano nell'elenco dei programmi."

    def handle(self, *args, **opzioni):
        modello, dati = get_user_model(), json.load(sys.stdin)
        if modello.objects.filter(is_superuser=True, is_active=True).exists():
            raise CommandError(t("Un amministratore c'è già. Gli altri si creano in Amministrazione."))
        utente = modello(username=dati["nome"].strip(), email=dati["email"].strip(), is_staff=True, is_superuser=True)
        try:
            validate_password(dati["password"], utente)
            utente.set_password(dati["password"])
            utente.full_clean()
        except ValidationError as errore:
            corta = t("La password è troppo corta: servono almeno 8 caratteri.")
            raise CommandError(" ".join(
                corta if e.code == "password_too_short" else e.messages[0]
                for e in (errore.error_list if hasattr(errore, "error_list") else sum(errore.error_dict.values(), [])))) from errore
        utente.save()
        self.stdout.write(t("Amministratore «{username}» creato.", username=utente.username))
