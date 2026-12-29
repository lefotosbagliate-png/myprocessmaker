from django.core.management import BaseCommand, CommandError
from django.db import DatabaseError

from processi import backup
from processi.lingue import t


class Command(BaseCommand):
    help = "Crea una copia di sicurezza di tutti i dati. Il programma può restare in uso."

    def add_arguments(self, parser):
        parser.add_argument("cartella", nargs="?", help="Dove metterla, se non nella cartella dei backup.")

    def handle(self, *args, **opzioni):
        self.stdout.write(t("Creo la copia di sicurezza..."))
        try:
            file = backup.crea(opzioni["cartella"])
        except (backup.ErroreBackup, OSError, DatabaseError) as errore:
            raise CommandError(t("Copia non riuscita. {errore}", errore=errore)) from errore
        self.stdout.write(t("Copia creata e verificata ({mega} MB): {file}", mega=f"{file.stat().st_size / 1024 / 1024:.1f}", file=file))
        self.stdout.write(t("Contiene tutti i dati, le password cifrate e le chiavi: conservala in un posto protetto."))
