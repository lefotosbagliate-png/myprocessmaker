import hashlib
import json
import sys
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import BaseCommand, CommandError, call_command

from processi import aggiornamento
from processi.lingue import t
from processi.management.commands import dati_prova
from processi.models import PROGETTISTI, Bozza, Processo
from processi.versione import numeri

DEFINIZIONI = Path(__file__).resolve().parents[2] / "definizioni"
PROCESSI = [
    ("richiesta_acquisto", "Richiesta di acquisto", "Dalla richiesta all'ordine, con verifica della spesa e approvazione."),
    ("richiesta_ferie", "Richiesta di ferie", "Ferie, festività soppresse e recuperi, con verifica dei giorni e approvazione."),
    ("rimborso_spese", "Rimborso spese", "Nota spese con giustificativi, controllo, approvazione e pagamento."),
    ("validazione_documento", "Validazione di un documento", "Revisione, validazione e protocollo di un documento."),
]
# Impronte delle definizioni consegnate in passato con il programma.
VERSIONI_SUPERATE = {
    "299bd1fb6ddbe34aa5e36d4906db9f98da7cc57a0a3261d495029841d3a68685",
    "a05663bf87a756d7603d947b2fbbde449f54fa60ddf78b5f492ca62d7d61c99f",
}


def impronta(bpmn, moduli):
    return hashlib.sha256((bpmn + json.dumps(moduli, sort_keys=True)).encode()).hexdigest()


class Command(BaseCommand):
    help = "Prepara l'archivio, carica i processi di prova e, se manca, crea l'amministratore."

    def add_arguments(self, parser):
        parser.add_argument("--senza-amministratore", action="store_true")

    def handle(self, *args, **opzioni):
        try:
            prima = aggiornamento.aggiorna(self.stdout.write)
        except aggiornamento.ErroreAggiornamento as errore:
            raise CommandError(str(errore)) from errore
        if settings.PROVA and prima and numeri(prima) < (1, 0, 1):
            dati_prova.reimposta_password()
            self.stdout.write(t("La password degli utenti di prova adesso è {password}", password=dati_prova.PASSWORD))
        for codice, nome, descrizione in PROCESSI:
            self.carica_processo(codice, nome, descrizione)
        progettisti, creato = Group.objects.get_or_create(name=PROGETTISTI)
        if creato:
            progettisti.permissions.add(Permission.objects.get(
                codename="change_processo", content_type__app_label="processi"))
        if opzioni["senza_amministratore"] or get_user_model().objects.filter(is_superuser=True).exists():
            return
        if sys.stdin.isatty():
            self.stdout.write(t("Crea l'utente che amministra il programma."))
            call_command("createsuperuser")
        else:
            self.stdout.write(t("Manca l'amministratore: esegui «python manage.py createsuperuser»."))

    def carica_processo(self, codice, nome, descrizione):
        """Carica un processo pronto, solo nell'ambiente di prova, o lo aggiorna se nessuno l'ha modificato."""
        bpmn = (DEFINIZIONI / f"{codice}.bpmn").read_text(encoding="utf-8")
        moduli = json.loads((DEFINIZIONI / f"{codice}.json").read_text(encoding="utf-8"))
        processo = Processo.objects.filter(codice=codice).first()
        if processo is None:
            if not settings.PROVA or Bozza.objects.filter(codice=codice).exists():
                return
            processo = Processo(nome=nome, descrizione=descrizione)
        elif impronta(processo.bpmn, processo.moduli) not in VERSIONI_SUPERATE or hasattr(processo, "bozza"):
            return
        processo.bpmn, processo.moduli = bpmn, moduli
        processo.save()
        self.stdout.write(t("Processo «{nome}» caricato.", nome=nome))
