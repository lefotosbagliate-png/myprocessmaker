"""Porta l'archivio alla versione del programma senza perdere dati.

Prima si fa una copia di sicurezza. Poi le modifiche si applicano a un duplicato (SQLite) o in una sola transazione
(PostgreSQL), si confronta ogni riga con quella di prima e solo se torna tutto i dati aggiornati prendono il posto dei
vecchi. Se qualcosa non riesce, l'archivio resta com'era.
"""

import hashlib
import json
import os
import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader

from . import backup, in_funzione
from .lingue import t
from .versione import VERSIONE, numeri

# Dati che una versione cambia apposta: ("processi.Modello", "colonna"), oppure (…, None) per una tabella tolta.
# Ogni altra differenza blocca l'aggiornamento.
CAMBIATI_APPOSTA = set()


class ErroreAggiornamento(Exception):
    pass


def in_uso():
    """Vero se il programma è avviato, anche su una porta diversa da quella scritta adesso nelle impostazioni."""
    mio = in_funzione.leggi(settings.DATI_DIR)
    if mio and in_funzione.interroga(mio):
        return True
    if not in_funzione.porta_occupata(settings.INDIRIZZO, settings.PORTA):
        return False
    # Sulla stessa porta può esserci l'altro ambiente, che non usa questi dati.
    altro = in_funzione.leggi(settings.BASE_DIR / ("dati" if settings.PROVA else "dati-prova"))
    return not (altro and altro["porta"] == settings.PORTA and in_funzione.interroga(altro))


def versione_dei_dati():
    """L'ultima versione che ha usato l'archivio; None se è precedente alla numerazione."""
    from .models import Versione
    if Versione._meta.db_table not in connection.introspection.table_names():
        return None
    return max(Versione.objects.values_list("numero", flat=True), key=numeri, default=None)


def aggiorna(avviso=print):
    """Da chiamare a ogni avvio. Non fa niente se i dati sono già di questa versione.

    Se aggiorna, restituisce la versione che avevano i dati, «0» se è precedente alla numerazione.
    """
    from .models import Versione
    lettore = MigrationLoader(connection)
    if not lettore.applied_migrations:
        call_command("migrate", interactive=False, verbosity=0)
        Versione.objects.create(numero=VERSIONE)
        return
    prima = versione_dei_dati()
    nostre = {n for n in lettore.applied_migrations if n[0] == "processi"}
    if nostre - set(lettore.graph.nodes) or (prima and numeri(prima) > numeri(VERSIONE)):
        raise ErroreAggiornamento(
            t("I dati sono stati usati con una versione più recente del programma ({prima}); questa è la {versione}. Non li ho toccati. "
              "Usa la versione più recente, oppure ripristina una copia fatta con questa.", prima=prima or "?", versione=VERSIONE))
    if prima == VERSIONE and not MigrationExecutor(connection).migration_plan(lettore.graph.leaf_nodes()):
        return
    if in_uso():
        raise ErroreAggiornamento(t("Il programma è già avviato: fermalo con Ctrl+C prima di aggiornare i dati."))

    avviso((t("Aggiorno i dati dalla versione {prima} alla versione {versione}.", prima=prima, versione=VERSIONE) if prima
            else t("Aggiorno i dati alla versione {versione}.", versione=VERSIONE)) + " " + t("Non chiudere questa finestra."))
    try:
        copia = backup.crea()
    except (backup.ErroreBackup, OSError, DatabaseError) as errore:
        raise ErroreAggiornamento(t("Non riesco a fare la copia di sicurezza, quindi non ho aggiornato niente. {errore}", errore=errore)) from errore
    avviso(t("Copia di sicurezza dei dati di prima: {copia}", copia=copia))
    try:
        if connection.vendor == "sqlite" and not connection.is_in_memory_db():
            righe, tabelle = _su_un_duplicato()
        else:
            with transaction.atomic():
                with connection.cursor() as cursore:
                    if connection.vendor == "postgresql":  # altrimenti non si possono cambiare tabelle appena scritte
                        cursore.execute("SET CONSTRAINTS ALL IMMEDIATE")
                righe, tabelle = _migra_e_controlla()
    except Exception as errore:
        raise ErroreAggiornamento(
            t("Aggiornamento non riuscito: i dati sono rimasti quelli di prima. {errore} Puoi continuare con la "
              "versione precedente del programma.", errore=errore)) from errore
    avviso(t("Aggiornamento riuscito. Ho confrontato {righe} righe in {tabelle} tabelle: non manca niente.", righe=righe, tabelle=tabelle))
    for problema in richieste_illeggibili():
        avviso(t("Attenzione: {problema}", problema=problema))
    return prima or "0"


def _su_un_duplicato():
    """Con SQLite si lavora su un duplicato, che alla fine prende il posto dell'archivio in un colpo solo."""
    archivio = Path(connection.settings_dict["NAME"])
    duplicato = archivio.with_name(f"{archivio.name}.in-aggiornamento")
    duplicato.unlink(missing_ok=True)  # di un tentativo interrotto
    connection.ensure_connection()
    destinazione = sqlite3.connect(duplicato)
    try:
        connection.connection.backup(destinazione)
    finally:
        destinazione.close()
    connection.close()
    try:
        connection.settings_dict["NAME"] = duplicato
        esito = _migra_e_controlla()
        connection.close()
        with open(duplicato, "rb+") as file:
            os.fsync(file.fileno())
        os.replace(duplicato, archivio)
        return esito
    finally:
        connection.close()
        connection.settings_dict["NAME"] = archivio
        duplicato.unlink(missing_ok=True)


def _migra_e_controlla():
    from .models import Versione
    prima, file_prima = fotografa(), _file()
    call_command("migrate", interactive=False, verbosity=0)
    connection.check_constraints()
    confronta(prima)
    if file_prima != _file():
        raise ErroreAggiornamento(t("Gli allegati non sono più gli stessi."))
    Versione.objects.get_or_create(numero=VERSIONE)
    return sum(len(chiavi) for chiavi, _ in prima.values()), len(prima)


# --- confronto

def _file():
    cartella = Path(settings.MEDIA_ROOT)
    return {f.relative_to(cartella).as_posix(): f.stat().st_size for f in cartella.rglob("*") if f.is_file()} if cartella.is_dir() else {}


def _impronte(modello, colonne, chiavi=None):
    """Le chiavi delle righe e, per ogni colonna, un'impronta di tutti i valori. Con `chiavi` ignora le altre righe."""
    trovate, impronte = set(), {c: hashlib.sha256() for c in colonne}
    for chiave, *valori in modello._base_manager.order_by("pk").values_list("pk", *colonne).iterator(chunk_size=500):
        if chiavi is not None and chiave not in chiavi:
            continue
        trovate.add(chiave)
        for colonna, valore in zip(colonne, valori):
            impronte[colonna].update(json.dumps([chiave, valore], sort_keys=True, default=str).encode() + b"\n")
    return trovate, {c: i.hexdigest() for c, i in impronte.items()}


def _tabelle():
    return {m._meta.label: m for m in backup._modelli(backup._applicate()[1])}


def fotografa():
    return {nome: _impronte(m, [c.attname for c in m._meta.concrete_fields]) for nome, m in _tabelle().items()}


def confronta(prima):
    """Si ferma se una riga o un valore che c'era prima manca o è diverso."""
    dopo = _tabelle()
    for nome, (chiavi, impronte) in prima.items():
        if (nome, None) in CAMBIATI_APPOSTA:
            continue
        if nome not in dopo:
            raise ErroreAggiornamento(t("Manca la tabella {nome}.", nome=nome))
        colonne = [c for c in impronte if (nome, c) not in CAMBIATI_APPOSTA]
        presenti = {c.attname for c in dopo[nome]._meta.concrete_fields}
        if mancano := set(colonne) - presenti:
            raise ErroreAggiornamento(t("Nella tabella {nome} mancano i dati di {mancano}.", nome=nome, mancano=', '.join(sorted(mancano))))
        trovate, nuove = _impronte(dopo[nome], colonne, chiavi)
        if perse := len(chiavi - trovate):
            raise ErroreAggiornamento(t("Nella tabella {nome} mancano {perse} righe.", nome=nome, perse=perse))
        if diverse := [c for c in colonne if nuove[c] != impronte[c]]:
            raise ErroreAggiornamento(t("Nella tabella {nome} sono cambiati i valori di {diverse}.", nome=nome, diverse=', '.join(diverse)))


def richieste_illeggibili():
    """Le richieste in corso e i processi che questa versione del programma non riuscirebbe a far proseguire."""
    from .forms import ModuloAttivita
    from .models import Processo, Richiesta
    from .motore import serializzatore
    problemi = []
    for richiesta in Richiesta.objects.filter(stato=Richiesta.Stato.IN_CORSO).prefetch_related("attivita").iterator(chunk_size=200):
        try:
            serializzatore.deserialize_json(richiesta.flusso)
            for attivita in richiesta.attive:
                ModuloAttivita(scheda=richiesta.scheda(attivita.codice), initial=richiesta.dati)
        except Exception as errore:
            problemi.append(t("la richiesta n. {richiesta} c'è, ma questa versione non riesce ad aprirla ({errore}).", richiesta=richiesta.pk, errore=errore))
    for processo in Processo.objects.all():
        try:
            processo.full_clean()
        except Exception as errore:
            problemi.append(t("il processo «{nome}» va controllato in Progettazione ({errore}).", nome=processo.nome, errore=errore))
    return problemi
