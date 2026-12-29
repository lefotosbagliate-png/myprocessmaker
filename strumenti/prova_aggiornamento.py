"""Prova l'aggiornamento da ogni versione precedente con dati veri, e confronta gli archivi senza usare il codice del programma.

prova_aggiornamento.py <python del venv> <pacchetto nuovo> <pacchetti precedenti...>
Lavora in una cartella temporanea. Va eseguito prima di consegnare ogni versione.
"""
import os, sqlite3, subprocess, sys, tempfile, zipfile
from pathlib import Path

python, nuovo, *precedenti = sys.argv[1:]
nuovo = Path(nuovo).resolve()
# I processi forniti e mai modificati si aggiornano apposta: vedi VERSIONI_SUPERATE in prepara.py.
APPOSTA = {("processi_processo", "bpmn"), ("processi_processo", "moduli")}
# La 1.0.1 ha cambiato la password degli utenti di prova. Con i dati veri non succede.
APPOSTA.add(("auth_user", "password"))
APRI = '''
from django.test import Client
from django.contrib.auth import get_user_model
from processi.models import Richiesta, Processo, Attivita
c = Client(headers={"host": "localhost"}); c.force_login(get_user_model().objects.get(username="admin"))
pagine = ["/", "/richieste/?vista=tutte", "/tabelle/", "/progettazione/", "/amministrazione/"] + [f"/richieste/{r.pk}/" for r in Richiesta.objects.all()]
for p in pagine:
    r = c.get(p); assert r.status_code == 200, (p, r.status_code)
disegni = 0
for x in Richiesta.objects.all():
    r = c.get(f"/richieste/{x.pk}/disegno/"); assert r.status_code == 200 and "bpmn" in r.json(), (x.pk, r.content[:200]); disegni += 1
aperte = 0
for a in Attivita.objects.aperte():
    if a.assegnata_a_id:
        c.force_login(a.assegnata_a); r = c.get(f"/attivita/{a.pk}/"); assert r.status_code in (200, 302), a.pk; aperte += 1
print("PAGINE", len(pagine), "ATTIVITA", aperte, "DISEGNI", disegni)
'''


def esegui(cartella, *argomenti, ingresso=""):
    r = subprocess.run([python, *map(str, argomenti)], cwd=cartella, input=ingresso, text=True, capture_output=True,
                       env={**os.environ, "MPM_PROVA": "1", "PYTHONUTF8": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def estrai(pacchetto, dove):
    with zipfile.ZipFile(pacchetto) as z:
        z.extractall(dove)


def leggi(file):
    db = sqlite3.connect(file); db.row_factory = sqlite3.Row
    tabelle = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != 'django_session'")]
    dati = {t: [dict(r) for r in db.execute(f'SELECT * FROM "{t}"')] for t in tabelle}
    db.close()
    return dati


for vecchio in precedenti:
    with tempfile.TemporaryDirectory() as t:
        base = Path(t) / "myprocessmaker"
        estrai(vecchio, t)
        esegui(base, "manage.py", "prepara", "--senza-amministratore")
        esegui(base, "manage.py", "dati_prova")
        archivio = base / "dati-prova" / "archivio.sqlite3"
        prima = leggi(archivio)
        file_prima = {f: f.read_bytes() for f in (base / "dati-prova").rglob("*") if f.is_file() and f != archivio}
        if (base / "aggiorna.py").exists():
            uscita = esegui(base, "aggiorna.py", nuovo)
        else:  # le versioni senza numero si aggiornano estraendo lo zip sopra la cartella
            estrai(nuovo, t)
            uscita = esegui(base, "manage.py", "prepara", "--senza-amministratore")
        assert "non manca niente" in uscita, uscita
        dopo = leggi(archivio)
        righe = 0
        for tabella, vecchie in prima.items():
            trovate = {str(r.get("id", r)): r for r in dopo[tabella]}
            for r in vecchie:
                attuale = trovate[str(r.get("id", r))]
                diversi = {c for c in r if c not in attuale or attuale[c] != r[c]}
                if apposta := {c for c in diversi if (tabella, c) in APPOSTA}:
                    print(f"  cambiato apposta: {r.get('nome') or r.get('username')} ({', '.join(sorted(apposta))})")
                    diversi -= apposta
                assert not diversi, (tabella, r.get("id"), diversi)
                righe += 1
        assert all(f.read_bytes() == b for f, b in file_prima.items())
        assert list((base / "backup").glob("*.zip"))
        pagine = esegui(base, "manage.py", "shell", ingresso=APRI).strip().splitlines()[-1]
        print(f"{Path(vecchio).name}: {righe} righe uguali, {len(file_prima)} file uguali, {len(prima['processi_richiesta'])} richieste; {pagine}")
