from django.core.management import BaseCommand, CommandError
from django.db import DatabaseError

from processi import backup


class Command(BaseCommand):
    help = "Crea una copia di sicurezza di tutti i dati. Il programma può restare in uso."

    def add_arguments(self, parser):
        parser.add_argument("cartella", nargs="?", help="Dove metterla, se non nella cartella dei backup.")

    def handle(self, *args, **opzioni):
        self.stdout.write("Creo la copia di sicurezza...")
        try:
            file = backup.crea(opzioni["cartella"])
        except (backup.ErroreBackup, OSError, DatabaseError) as errore:
            raise CommandError(f"Copia non riuscita. {errore}") from errore
        self.stdout.write(f"Copia creata e verificata ({file.stat().st_size / 1024 / 1024:.1f} MB): {file}")
        self.stdout.write("Contiene tutti i dati, le password cifrate e le chiavi: conservala in un posto protetto.")
