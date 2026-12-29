from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import DatabaseError

from processi import aggiornamento, backup
from processi.formati import breve_ora
from processi.lingue import t


class Command(BaseCommand):
    help = "Sostituisce i dati attuali con quelli di una copia di sicurezza."

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?", help="La copia da ripristinare. Se manca, si sceglie da un elenco.")
        parser.add_argument("--si", action="store_true", help="Non chiede conferma.")

    def handle(self, *args, **opzioni):
        if aggiornamento.in_uso():
            raise CommandError(t("Il programma è avviato: fermalo con Ctrl+C e riprova."))
        file = Path(opzioni["file"]) if opzioni["file"] else self._scegli()
        try:
            info = backup.controlla(file)
            quando = datetime.fromisoformat(info["creata"])
            self.stdout.write(t(
                "Copia del {quando}, con {richieste} richieste e {utenti} utenti.", quando=breve_ora(quando),
                richieste=info["righe"].get("processi.Richiesta", 0), utenti=info["righe"].get("auth.User", 0)))
            if not opzioni["si"]:
                self.stdout.write(t("I dati attuali saranno sostituiti. Li metto da parte, senza cancellarli."))
                if input(t("Scrivi SI per continuare:") + " ").strip().upper() not in ("SI", "SÌ", t("SI")):
                    self.stdout.write(t("Non ho cambiato niente."))
                    return
            accanto = backup.ripristina(file, self.stdout.write)
        except (backup.ErroreBackup, OSError, DatabaseError) as errore:
            raise CommandError(t("Ripristino non riuscito, i dati sono rimasti quelli di prima. {errore}", errore=errore)) from errore
        self.stdout.write(t("Dati ripristinati. Quelli di prima sono in {accanto}", accanto=accanto))
        self.stdout.write(t("Ora puoi avviare il programma."))

    def _scegli(self):
        copie = backup.elenco()[:20]
        if not copie:
            raise CommandError(t("Non ci sono copie in {backup_dir}. Indica il file da ripristinare.", backup_dir=settings.BACKUP_DIR))
        for numero, copia in enumerate(copie, 1):
            self.stdout.write(f"{numero:>3}. {copia.name}")
        scelta = input((t("Quale vuoi ripristinare? Scrivi il numero:") + " ")).strip()
        if not scelta.isdecimal() or not 0 < int(scelta) <= len(copie):
            raise CommandError(t("Numero non valido. Non ho cambiato niente."))
        return copie[int(scelta) - 1]
