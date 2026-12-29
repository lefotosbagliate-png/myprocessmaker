import json
import os
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import BaseCommand
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils.timezone import localtime

from processi import aggiornamento
from processi.formati import breve
from processi.lingue import t
from processi.models import AccountPosta, Allegato, Documento, Email, ImmagineDocumento, Processo, Richiesta
from processi.versione import VERSIONE, numeri

BENE, NOTA, ATTENZIONE, ERRORE = "bene", "nota", "attenzione", "errore"


class Command(BaseCommand):
    help = "Controlla un ambiente senza cambiare niente. Lo usa il pannello di controllo, che ne legge il JSON."

    def handle(self, *args, **opzioni):
        self.voci, self.amministratore, self.versione, self.richieste = [], None, None, None
        try:
            if self.archivio():
                self.contenuto()
        except DatabaseError as errore:
            self.voce(t("Dati"), ERRORE, t("Non riesco a leggere l'archivio. {errore}", errore=str(errore).strip()))
        self.certificato()
        self.stdout.write(json.dumps({"voci": self.voci, "amministratore": self.amministratore,
                                      "versione": self.versione, "richieste": self.richieste}))

    def voce(self, nome, esito, testo):
        self.voci.append({"nome": nome, "esito": esito, "testo": testo})

    def archivio(self):
        """Dice se i dati si possono leggere con questa versione del programma."""
        tipo = "PostgreSQL" if connection.vendor == "postgresql" else "SQLite"
        with connection.cursor() as cursore:
            if connection.vendor == "sqlite":
                cursore.execute("PRAGMA quick_check")
                if (esito := cursore.fetchone()[0]) != "ok":
                    self.voce(t("Dati"), ERRORE, t("L'archivio è danneggiato: ripristina una copia. {esito}", esito=esito[:200]))
                    return False
            else:
                cursore.execute("SELECT 1")
        versione = self.versione = aggiornamento.versione_dei_dati()
        if versione and numeri(versione) > numeri(VERSIONE):
            self.voce(t("Dati"), ERRORE, t("Sono della versione {versione}, più recente del programma: aggiorna il programma.", versione=versione))
            return False
        esecutore = MigrationExecutor(connection)
        if esecutore.migration_plan(esecutore.loader.graph.leaf_nodes()):
            vuoto = not connection.introspection.table_names()
            self.amministratore = False if vuoto else None
            self.voce(t("Dati"), NOTA, t("Archivio vuoto: si prepara al primo avvio.") if vuoto else
                      t("Vengono da una versione precedente: si aggiornano al prossimo avvio, dopo una copia di sicurezza."))
            return False
        self.voce(t("Dati"), BENE, t("Archivio {tipo} integro, aggiornato alla versione {versione}.", tipo=tipo, versione=versione or VERSIONE))
        return True

    def contenuto(self):
        self.amministratore = get_user_model().objects.filter(is_superuser=True, is_active=True).exists()
        if not self.amministratore and not settings.PROVA:  # in prova si crea a ogni avvio
            self.voce(t("Amministratore"), ERRORE, t("Manca: crealo qui sotto, poi avvia il programma."))
        attivi = Processo.objects.filter(attivo=True).count()
        self.voce(t("Processi"), BENE if attivi else NOTA, t("{attivi} attivi.", attivi=attivi) if attivi else t("Nessuno: si importano o si disegnano in Progettazione."))
        self.richieste = Richiesta.objects.count()
        utenti = get_user_model().objects.filter(is_active=True).count()
        self.voce(t("Contenuto"), BENE, t("Richieste: {richieste}. Utenti attivi: {utenti}.", richieste=self.richieste, utenti=utenti))
        attesi = [nome for modello, campo in ((Allegato, "file"), (Documento, "file"), (Documento, "word"), (ImmagineDocumento, "file"))
                  for nome in modello.objects.exclude(**{campo: ""}).values_list(campo, flat=True)]
        mancano = sum(not os.path.isfile(Path(settings.MEDIA_ROOT) / nome) for nome in attesi)
        self.voce(t("Allegati e documenti"), ERRORE if mancano else BENE,
                  t("Mancano {mancano} file su {attesi}.", mancano=mancano, attesi=len(attesi)) if mancano else t("File: {attesi}, tutti presenti.", attesi=len(attesi)) if attesi else t("Ancora nessuno."))
        ferme = Email.objects.filter(stato=Email.Stato.ERRORE).count()
        if AccountPosta.objects.filter(attivo=True).exists() or ferme:
            self.voce(t("Email"), ATTENZIONE if ferme else BENE, t("{ferme} non inviate: vedi Amministrazione, «Email».", ferme=ferme) if ferme else t("Nessuna email ferma."))
        else:
            self.voce(t("Email"), NOTA, t("Nessun account di posta impostato."))

    def certificato(self):
        if not settings.HTTPS:
            if settings.IN_RETE:
                self.voce(t("Collegamento"), ATTENZIONE, t("Non cifrato: le password viaggiano in chiaro nella rete."))
            return
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import pkcs12
        file = Path(settings.CERTIFICATO) if settings.CERTIFICATO else settings.HTTPS_DIR / "certificato.crt"
        if not settings.CERTIFICATO and not file.exists():
            self.voce(t("Certificato"), NOTA, t("Si crea al primo avvio."))
            return
        try:
            contenuto = file.read_bytes()
            if file.suffix.lower() in (".pfx", ".p12"):
                certificato = pkcs12.load_key_and_certificates(contenuto, settings.PASSWORD_CERTIFICATO.encode() or None)[1]
            else:
                certificato = x509.load_pem_x509_certificate(contenuto)
            scade = certificato.not_valid_after_utc
        except (OSError, ValueError, AttributeError) as errore:
            self.voce(t("Certificato"), ERRORE, t("Non riesco a leggere {file}. {errore}", file=file, errore=errore))
            return
        giorni = (scade - datetime.now(timezone.utc)).days
        self.voce(t("Certificato"), ERRORE if giorni < 0 else ATTENZIONE if giorni < 30 else BENE,
                  (t("Scaduto il {giorno}.", giorno=breve(localtime(scade))) if giorni < 0 else t("Valido fino al {giorno}.", giorno=breve(localtime(scade)))))
