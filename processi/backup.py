"""Copia di sicurezza e ripristino.

La copia è uno zip che non dipende dal tipo di archivio: si può ripristinare su un altro computer, passare da SQLite a
PostgreSQL e usare con una versione più recente del programma. Le tabelle sono righe JSON, scritte e rilette con la
struttura che avevano al momento della copia; al ripristino si aggiungono le modifiche arrivate dopo.
"""

import json
import os
import re
import shutil
import zipfile
import zlib
from datetime import date, datetime, time
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management import call_command
from django.core.management.color import no_style
from django.db import connection, models, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader

from .lingue import t
from .versione import VERSIONE, numeri

FORMATO = 1
ESCLUSE = {"sessions.Session"}  # dopo un ripristino ognuno accede di nuovo
SUL_DISCO = ("allegati", "https", "lingue", "chiave-segreta.txt")  # dentro la cartella dei dati


class ErroreBackup(Exception):
    pass


def _prefisso():
    return "myprocessmaker-prova-" if settings.PROVA else "myprocessmaker-"


def elenco():
    """Le copie nella cartella dei backup, dalla più recente."""
    if not settings.BACKUP_DIR.is_dir():
        return []
    forma = re.compile(re.escape(_prefisso()) + r"\d{4}-\d\d-\d\d-\d{6}\.zip")
    return sorted((p for p in settings.BACKUP_DIR.iterdir() if forma.fullmatch(p.name)), reverse=True)


def _modelli(app):
    return [m for m in app.get_models(include_auto_created=True)
            if m._meta.managed and not m._meta.proxy and m._meta.label not in ESCLUSE]


def _applicate():
    """Le ultime migrazioni applicate di ogni applicazione e la struttura che ne risulta."""
    lettore = MigrationLoader(connection)
    applicate = set(lettore.applied_migrations) & set(lettore.graph.nodes)
    ultime = sorted(n for n in applicate if not any(f.key in applicate and f.key[0] == n[0]
                                                    for f in lettore.graph.node_map[n].children))
    return ultime, lettore.project_state(ultime).apps


def _in_json(valore):
    if isinstance(valore, (datetime, date, time)):
        return valore.isoformat()
    return str(valore)


# --- copia

def crea(cartella=None):
    """Crea una copia e ne restituisce il percorso. Si può fare anche mentre il programma è in uso."""
    cartella = Path(cartella or settings.BACKUP_DIR)
    ultime, app = _applicate()
    if not ultime:
        raise ErroreBackup(t("L'archivio è vuoto: non c'è niente da copiare."))
    cartella.mkdir(parents=True, exist_ok=True)
    finale = cartella / f"{_prefisso()}{datetime.now():%Y-%m-%d-%H%M%S}.zip"
    parziale = finale.with_suffix(".parziale")
    from .aggiornamento import versione_dei_dati
    versione = versione_dei_dati()
    conteggi = {}
    descrittore = os.open(parziale, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with open(descrittore, "wb") as grezzo, zipfile.ZipFile(grezzo, "w", zipfile.ZIP_DEFLATED) as copia:
        prima = connection.in_atomic_block  # vero solo nelle prove automatiche
        with transaction.atomic():  # tutte le tabelle sono lette nello stesso istante
            if connection.vendor == "postgresql" and not prima:
                with connection.cursor() as cursore:
                    cursore.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            for modello in _modelli(app):
                nomi = [c.attname for c in modello._meta.concrete_fields]
                quante = 0
                with copia.open(f"tabelle/{modello._meta.label}.jsonl", "w", force_zip64=True) as file:
                    for riga in modello._base_manager.order_by("pk").values_list(*nomi).iterator(chunk_size=500):
                        file.write(json.dumps(dict(zip(nomi, riga)), ensure_ascii=False, default=_in_json).encode() + b"\n")
                        quante += 1
                conteggi[modello._meta.label] = quante
        # I file si aggiungono e non cambiano mai: quelli citati dalle tabelle ci sono già tutti.
        for nome in SUL_DISCO:
            origine = settings.DATI_DIR / nome
            for file in sorted(origine.rglob("*")) if origine.is_dir() else [origine]:
                if file.is_file():
                    copia.write(file, f"file/{file.relative_to(settings.DATI_DIR).as_posix()}")
        if settings.FILE_IMPOSTAZIONI.exists() and not settings.PROVA:
            copia.write(settings.FILE_IMPOSTAZIONI, "impostazioni.ini")
        copia.writestr("info.json", json.dumps({
            "programma": "myprocessmaker", "formato": FORMATO, "creata": datetime.now().isoformat(timespec="seconds"),
            "versione": versione or "0", "prova": settings.PROVA, "migrazioni": ultime, "righe": conteggi}, indent=1))
    controlla(parziale)
    parziale.rename(finale)
    return finale


# --- ripristino

def controlla(file):
    """Verifica che la copia sia integra e leggibile da questa versione del programma. Restituisce le sue informazioni."""
    try:
        with zipfile.ZipFile(file) as copia:
            info = json.loads(copia.read("info.json"))
            rovinato = copia.testzip()
            nomi = copia.namelist()
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, zlib.error) as errore:
        raise ErroreBackup(t("Il file non è una copia di MyProcessMaker o è rovinato: {file}", file=file)) from errore
    if rovinato:
        raise ErroreBackup(t("La copia è rovinata: non riesco a leggere {rovinato}.", rovinato=rovinato))
    if info.get("programma") != "myprocessmaker":
        raise ErroreBackup(t("Il file non è una copia di MyProcessMaker."))
    note = MigrationLoader(None, ignore_no_migrations=True).graph.nodes
    if info["formato"] > FORMATO or any(tuple(m) not in note for m in info["migrazioni"]) or (
            numeri(info.get("versione", "0")) > numeri(VERSIONE)):
        raise ErroreBackup(t("La copia viene da una versione più recente del programma: prima aggiorna il programma."))
    for nome in nomi:
        parti = PurePosixPath(nome).parts
        if ".." in parti or "\\" in nome or ":" in nome or nome.startswith("/") or (
                parti[0] == "file" and (len(parti) < 2 or parti[1] not in SUL_DISCO)):
            raise ErroreBackup(t("La copia contiene un percorso non valido: {nome}", nome=nome))
    if info["prova"] and not settings.PROVA:
        raise ErroreBackup(t("La copia viene dall'ambiente di prova, con password note a tutti: non si ripristina sui dati reali."))
    return info


def ripristina(file, avviso=print):
    """Sostituisce i dati attuali con quelli della copia. Il programma deve essere fermo.

    Niente va perso: i dati attuali finiscono in una cartella accanto, e se qualcosa non riesce tornano al loro posto.
    """
    info = controlla(file)
    postgres = connection.vendor == "postgresql"
    if postgres and _applicate()[0]:
        avviso(t("Prima copio i dati attuali: {crea}", crea=crea()))
    accanto = settings.DATI_DIR / f"prima-del-ripristino-{datetime.now():%Y-%m-%d-%H%M%S}"
    accanto.mkdir()
    da_spostare = [settings.DATI_DIR / n for n in SUL_DISCO]
    if not postgres:
        connection.close()
        archivio = Path(settings.DATABASES["default"]["NAME"])
        da_spostare += [archivio, *archivio.parent.glob(f"{archivio.name}-*")]
    spostati = []
    try:
        for origine in da_spostare:
            if origine.exists():
                origine.rename(accanto / origine.name)
                spostati.append(origine)
        with zipfile.ZipFile(file) as copia:
            for voce in copia.infolist():
                if voce.filename.startswith("file/") and not voce.is_dir():
                    meta = settings.DATI_DIR / voce.filename.removeprefix("file/")
                    meta.parent.mkdir(parents=True, exist_ok=True)
                    with copia.open(voce) as da, open(meta, "wb") as a:
                        shutil.copyfileobj(da, a)
                    if meta.parent.name != "allegati" and meta.suffix in (".pem", ".txt") and "allegati" not in meta.parts:
                        meta.chmod(0o600)
            if postgres:
                with transaction.atomic():
                    _svuota()
                    _ricostruisci(copia, info)
            else:
                _ricostruisci(copia, info)
            call_command("migrate", interactive=False, verbosity=0)
            _ferma_email()
            if "impostazioni.ini" in copia.namelist():
                salvate = copia.read("impostazioni.ini")
                attuali = settings.FILE_IMPOSTAZIONI
                if not settings.PROVA and not (attuali.exists() and attuali.read_bytes() == salvate):
                    (settings.DATI_DIR / "impostazioni-dalla-copia.ini").write_bytes(salvate)
                    avviso(t("Le impostazioni della copia sono diverse da quelle attuali, che non ho toccato. Le trovi in "
                             "impostazioni-dalla-copia.ini, nella cartella dei dati."))
    except BaseException:
        connection.close()
        scartati = accanto / "non-riuscito"
        for nuovo in da_spostare:
            if nuovo.exists() and (nuovo in spostati or not (accanto / nuovo.name).exists()):
                scartati.mkdir(exist_ok=True)
                nuovo.rename(scartati / nuovo.name)
        for origine in spostati:
            (accanto / origine.name).rename(origine)
        raise
    return accanto


def _svuota():
    """Toglie da PostgreSQL le tabelle del programma. È nella stessa transazione del ripristino: se fallisce, tornano."""
    presenti = set(connection.introspection.table_names())
    nostre = {m._meta.db_table for m in _applicate()[1].get_models(include_auto_created=True)} | {"django_migrations"}
    with connection.cursor() as cursore:
        for tabella in sorted(t for t in presenti if t in nostre or t.startswith("processi_")):  # anche quelle di una versione più recente
            cursore.execute(f"DROP TABLE {connection.ops.quote_name(tabella)} CASCADE")


def _ricostruisci(copia, info):
    ultime = [tuple(m) for m in info["migrazioni"]]
    MigrationExecutor(connection).migrate(ultime)
    app = MigrationLoader(connection).project_state(ultime).apps
    modelli = _modelli(app)
    if {m._meta.label for m in modelli} != set(info["righe"]):
        raise ErroreBackup(t("La copia non contiene tutte le tabelle previste."))
    with transaction.atomic():
        if connection.vendor == "postgresql":  # le tabelle si caricano in un ordine qualsiasi: i legami si controllano alla fine
            with connection.cursor() as cursore:
                cursore.execute("SET CONSTRAINTS ALL DEFERRED")
        for modello in modelli:
            modello._base_manager.all().delete()  # le migrazioni possono aver aggiunto righe iniziali
        for modello in modelli:
            _carica(modello, copia, info["righe"][modello._meta.label])
        connection.check_constraints()
        with connection.cursor() as cursore:
            for comando in connection.ops.sequence_reset_sql(no_style(), modelli):
                cursore.execute(comando)


def _carica(modello, copia, attese):
    campi = {c.attname: c for c in modello._meta.concrete_fields}
    for campo in campi.values():  # le date sono quelle della copia, non quella del ripristino
        if isinstance(campo, models.DateField):
            campo.auto_now = campo.auto_now_add = False

    def leggi(nome, valore):
        campo = campi[nome]
        if campo.is_relation:
            campo = campo.target_field
        return valore if isinstance(campo, models.JSONField) else campo.to_python(valore)

    gruppo, caricate = [], 0
    with copia.open(f"tabelle/{modello._meta.label}.jsonl") as file:
        for riga in file:
            gruppo.append(modello(**{n: leggi(n, v) for n, v in json.loads(riga).items()}))
            caricate += 1
            if len(gruppo) == 500:
                modello._base_manager.bulk_create(gruppo)
                gruppo = []
    modello._base_manager.bulk_create(gruppo)
    if caricate != attese:
        raise ErroreBackup(t("Nella copia mancano righe di {label}: {caricate} invece di {attese}.", label=modello._meta.label, caricate=caricate, attese=attese))


def _ferma_email():
    """Le email in partenza quando è stata fatta la copia forse sono già arrivate: non si ripetono da sole."""
    from .models import Email
    Email.objects.filter(stato__in=[Email.Stato.IN_ATTESA, Email.Stato.IN_INVIO]).update(
        stato=Email.Stato.ERRORE,
        errore=t("Dati ripristinati da una copia: controlla se è arrivata prima di inviarla di nuovo."))
