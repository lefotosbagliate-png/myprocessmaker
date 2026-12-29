import json
import sys

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from processi import https


class Command(BaseCommand):
    help = "Prepara il certificato con cui il pannello di controllo si apre dagli altri computer. Legge i nomi del server in JSON dall'ingresso."
    requires_system_checks = []  # il pannello deve funzionare anche quando il resto non va

    def handle(self, *args, **opzioni):
        dati = json.load(sys.stdin)
        try:
            # Quello del pannello resta sempre pronto: se un giorno le librerie non funzionano, si usa senza di loro.
            file, chiave, _ = https.certificato_proprio(
                settings.DATI_DIR / "pannello", https.nomi_certificato([*dati["nomi"], *dati["indirizzi"], "localhost", "127.0.0.1"]),
                https.nomi_certificato(dati["nomi"]))
            # Se la suite è già cifrata si usa il suo, che i colleghi forse hanno già installato.
            pem = https.pem_del_programma() if settings.HTTPS or settings.CERTIFICATO else file.read_bytes() + chiave.read_bytes()
        except (https.ErroreHttps, OSError, ValueError) as errore:
            raise CommandError(str(errore)) from errore
        self.stdout.write(json.dumps({"pem": pem.decode("ascii")}))
