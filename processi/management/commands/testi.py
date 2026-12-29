"""Raccoglie dal programma i testi italiani da tradurre e li scrive in `traduzioni/testi.json`.

Va eseguito dopo aver cambiato un testo; le prove automatiche controllano che sia stato fatto.
"""

import ast
import json
import re

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand

from processi import lingue, novita

CHIAMATE = {"t": 0, "tl": 0, "da_tradurre": 0, "LinguaNonValida": 0}
STRINGA_JS = re.compile(r'\bt\(\s*("(?:[^"\\]|\\.)*")')
COMMENTI_JS = re.compile(r"^\s*//.*$", re.MULTILINE)
# Per chi traduce, dal più usato: un testo sta nella prima parte in cui compare.
PARTI = ["pagine", "messaggi", "js", "pannello", "comandi", "aiuto", "novita"]
DA_FINESTRA = {"porte.py", "aggiorna.py"}


def _di_python(file):
    """I testi passati a t(), anche quando sono la scelta fra due."""
    trovati = []
    for nodo in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(nodo, ast.Call) and getattr(nodo.func, "id", getattr(nodo.func, "attr", "")) in CHIAMATE and nodo.args:
            trovati += _costanti(nodo.args[0])
    return trovati


def _costanti(nodo):
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
        return [nodo.value]
    if isinstance(nodo, ast.IfExp):
        return _costanti(nodo.body) + _costanti(nodo.orelse)
    return []


def di_javascript(testo):
    return [json.loads(s) for s in STRINGA_JS.findall(COMMENTI_JS.sub("", testo))]


def raccogli():
    base, parti = settings.BASE_DIR, {p: [] for p in PARTI}
    for file in sorted((base / "processi" / "templates").rglob("*.html")):
        parti["aiuto" if file.parent.name == "aiuto" else "pagine"] += lingue.frasi(file.read_text(encoding="utf-8"))
    for file in sorted([*(base / "processi").rglob("*.py"), *(base / "config").glob("*.py"), base / "porte.py", base / "aggiorna.py", base / "pannello.py"]):
        if "tests" in file.name or "migrations" in file.parts:
            continue
        parti["pannello" if file.name == "pannello.py" else "comandi" if "commands" in file.parts or file.name in DA_FINESTRA else "messaggi"] += _di_python(file)
    for modello in apps.get_app_config("processi").get_models():
        opzioni = modello._meta
        with lingue.in_lingua(lingue.ITALIANO):
            uno, tanti = str(opzioni.verbose_name), str(opzioni.verbose_name_plural)
            parti["messaggi"] += [uno, tanti if tanti != uno else f"{uno}¦plurale"]
            for campo in opzioni.local_fields + opzioni.local_many_to_many:
                parti["messaggi"] += [str(campo.verbose_name), str(campo.help_text), *(str(nome) for _, nome in campo.choices or ())]
    for file in sorted((base / "processi" / "static" / "processi").rglob("*.js")):
        if "vendor" not in file.parts:
            parti["js"] += di_javascript(file.read_text(encoding="utf-8"))
    pannello = (base / "pannello.html").read_text(encoding="utf-8")
    parti["pannello"] += lingue.frasi(pannello) + di_javascript(pannello)
    parti["novita"] += [voce for _, _, voci in novita.NOVITA for voce in voci]
    # Gli script e il pannello hanno il loro elenco intero, perché ricevono solo quello; negli altri ogni testo sta una volta sola.
    visti, esito = set(), {}
    for parte in PARTI:
        esito[parte] = [x for x in dict.fromkeys(parti[parte]) if x.strip() and re.search(r"[^\W\d_]", x) and (parte in ("js", "pannello") or x not in visti)]
        visti |= set(esito[parte])
    return esito


def scritto(testi):
    return json.dumps(testi, ensure_ascii=False, indent=1) + "\n"


class Command(BaseCommand):
    help = "Aggiorna l'elenco dei testi da tradurre."

    def handle(self, *args, **opzioni):
        testi = raccogli()
        (lingue.FORNITE / "testi.json").write_text(scritto(testi), encoding="utf-8", newline="\n")
        for parte, elenco in testi.items():
            self.stdout.write(f"{parte}: {len(elenco)}")
