import threading
import time
import webbrowser

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from config.wsgi import application
from processi import certificati, https, in_funzione, posta
from processi.lingue import t
from processi.versione import VERSIONE


class Command(BaseCommand):
    help = "Avvia il programma."

    def add_arguments(self, parser):
        parser.add_argument("--apri", action="store_true", help="Apre il browser su questo computer.")

    def handle(self, *args, **opzioni):
        tls, avvisi = None, []
        if settings.HTTPS:
            try:
                tls, avvisi = https.contesto()
            except https.ErroreHttps as errore:
                raise CommandError(str(errore)) from errore
        elif settings.IN_RETE:
            avvisi.append(t("Attenzione: il collegamento non è cifrato. Password e dati viaggiano in chiaro nella rete.\nPer cifrarlo "
                            "togli «https = no» da impostazioni.ini."))
        try:
            server = https.crea_server(application, tls)
        except OSError as errore:
            raise CommandError(
                t("Non riesco a usare la porta {porta}: forse il programma è già avviato. La porta si cambia con porte.bat "
                  "o porte.sh. ({errore})", porta=settings.PORTA, errore=errore)) from errore
        schema = "https" if settings.HTTPS else "http"
        locale = f"{schema}://127.0.0.1:{settings.PORTA}/"
        self.stdout.write(t("Programma avviato: {locale}", locale=locale))
        if settings.IN_RETE:
            self.stdout.write(t("I colleghi lo aprono da: {collegamento}/", collegamento=settings.COLLEGAMENTO))
            self.stdout.write(t("In rete risponde ai nomi: {allowed_hosts}", allowed_hosts=', '.join(settings.ALLOWED_HOSTS)))
        for avviso in avvisi:
            self.stdout.write(f"\n{avviso}\n")
        self.stdout.write(t("Per fermarlo premi Ctrl+C."))
        self.stdout.flush()
        if opzioni["apri"]:
            threading.Timer(1, webbrowser.open, [locale]).start()
        in_funzione.segna_avvio(
            settings.DATI_DIR, indirizzo=settings.INDIRIZZO, porta=settings.PORTA, https=settings.HTTPS, versione=VERSIONE,
            avviato=time.time(),
            apri=locale if settings.INDIRIZZO in ("127.0.0.1", "localhost", "0.0.0.0", "::", "") else f"{settings.COLLEGAMENTO}/",
            collegamento=settings.COLLEGAMENTO if settings.IN_RETE else "",
            certificato=certificati.impronta_in_uso() if settings.HTTPS else "")
        threading.Thread(target=self.aspetta_arresto, args=[server], daemon=True).start()
        posta.avvia_invio()
        try:
            server.serve()
        except KeyboardInterrupt:
            pass
        finally:
            server.stop()
            in_funzione.segna_arresto(settings.DATI_DIR)
            self.stdout.write(t("Programma fermato."))

    @staticmethod
    def aspetta_arresto(server):
        """Il pannello di controllo ferma il programma scrivendo un file: su Windows non c'è un modo pulito per farlo da fuori."""
        while not in_funzione.arresto_chiesto(settings.DATI_DIR):
            time.sleep(0.5)
        server.interrupt = KeyboardInterrupt()
