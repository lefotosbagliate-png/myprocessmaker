"""Crea il pacchetto di una versione: crea_pacchetto.py <sorgenti> <cartella di uscita>"""
import re, sys, zipfile
from pathlib import Path
sorgenti, uscita = Path(sys.argv[1]), Path(sys.argv[2])
FUORI = {"dati", "dati-prova", "backup", "impostazioni.ini", ".venv", "versioni-precedenti", "__pycache__", ".git"}
versione = re.search(r'^VERSIONE = "(.*)"', (sorgenti / "processi/versione.py").read_text(encoding="utf-8"), re.M)[1]
for bat in sorgenti.glob("*.bat"):
    assert b"\n" not in bat.read_bytes().replace(b"\r\n", b""), f"{bat.name}: servono i fine riga di Windows"
pacchetto = uscita / f"myprocessmaker-{versione}.zip"
with zipfile.ZipFile(pacchetto, "x", zipfile.ZIP_DEFLATED) as z:  # una versione consegnata non si riscrive
    for f in sorted(sorgenti.rglob("*")):
        relativo = f.relative_to(sorgenti)
        if f.is_file() and not FUORI & set(relativo.parts):
            z.write(f, f"myprocessmaker/{relativo.as_posix()}")
print(pacchetto)
