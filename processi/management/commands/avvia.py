import threading
import webbrowser

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from config.wsgi import application
from processi import https, posta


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
            avvisi.append("Attenzione: il collegamento non è cifrato. Password e dati viaggiano in chiaro nella rete.\n"
                          "Per cifrarlo togli «https = no» da impostazioni.ini.")
        try:
            server = https.crea_server(application, tls)
        except OSError as errore:
            raise CommandError(
                f"Non riesco a usare la porta {settings.PORTA}: forse il programma è già avviato. ({errore})") from errore
        schema = "https" if settings.HTTPS else "http"
        locale = f"{schema}://127.0.0.1:{settings.PORTA}/"
        self.stdout.write(f"Programma avviato: {locale}")
        if settings.IN_RETE:
            self.stdout.write(f"I colleghi lo aprono da: {settings.COLLEGAMENTO}/")
            self.stdout.write(f"In rete risponde ai nomi: {', '.join(settings.ALLOWED_HOSTS)}")
        for avviso in avvisi:
            self.stdout.write(f"\n{avviso}\n")
        self.stdout.write("Per fermarlo premi Ctrl+C.")
        self.stdout.flush()
        if opzioni["apri"]:
            threading.Timer(1, webbrowser.open, [locale]).start()
        posta.avvia_invio()
        try:
            server.serve()
        except KeyboardInterrupt:
            pass
        finally:
            server.stop()
