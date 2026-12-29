import json
import sys

from django.core.management import BaseCommand, CommandError

from processi import certificati, https
from processi.lingue import t


class Command(BaseCommand):
    help = "Mostra, rifà o carica il certificato. Lo usa il pannello di controllo: riceve e restituisce JSON."
    requires_system_checks = []

    def handle(self, *args, **opzioni):
        dati, esito = json.load(sys.stdin), {}
        try:
            if dati["azione"] == "crea":
                certificati.crea([*dati["nomi"], *dati["indirizzi"]])
            elif dati["azione"] == "carica":
                esito = certificati.carica(dati["certificato"], dati["chiave"], dati["password"])
            else:
                esito = certificati.descrivi(dati["nomi"])
        except https.ErroreHttps as errore:
            raise CommandError(str(errore)) from errore
        except (OSError, ValueError) as errore:
            raise CommandError(t("Non riesco a leggere il certificato. {errore}", errore=errore)) from errore
        self.stdout.write(json.dumps(esito))
