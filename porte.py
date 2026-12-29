"""Mostra e cambia le porte di lavoro: porte.py [programma pannello [prova]]

Senza argomenti le chiede una per una. Le scrive in impostazioni.ini senza toccare il resto.
Usa solo la libreria di base di Python, così funziona anche prima del primo avvio.
"""

import sys
from pathlib import Path

from processi import impostazioni, in_funzione
from processi.lingue import t

CARTELLA = Path(__file__).resolve().parent
NOMI = {"programma": t("programma"), "pannello": t("pannello di controllo"), "prova": t("ambiente di prova")}


def in_corso():
    """Le porte che i programmi di questa cartella stanno usando adesso, per ambiente."""
    usate = {}
    for quale, cartella in (("programma", "dati"), ("prova", "dati-prova")):
        info = in_funzione.leggi(CARTELLA / cartella)
        if info and in_funzione.interroga(info):
            usate[quale] = info["porta"]
    if pannello := in_funzione.pannello_aperto(CARTELLA):
        usate["pannello"] = pannello["porta"]
    return usate


def chiedi(quale, attuale):
    while True:
        scritta = input((t("Porta: {nomi} [{attuale}]:", nomi=NOMI[quale], attuale=attuale) + " ")).strip()
        if not scritta:
            return attuale
        if scritta.isascii() and scritta.isdecimal() and 0 < int(scritta) < 65536:
            return int(scritta)
        print(("  " + t("Scrivi un numero tra 1 e 65535, oppure premi Invio per non cambiare.")))


def principale(argomenti):
    ini, attuali = impostazioni.leggi(CARTELLA), {}
    for quale in NOMI:
        try:
            attuali[quale] = impostazioni.porta(ini, quale)
        except impostazioni.ErroreImpostazioni as errore:
            print(errore)
            attuali[quale] = impostazioni.PORTE[quale][1]
            ini[impostazioni.PORTE[quale][0]]["porta"] = ""  # quella sbagliata va riscritta
    usate = in_corso()
    print((t("Porte di lavoro:") + " ") + ", ".join(f"{NOMI[q]} {attuali[q]}" for q in NOMI) + ".")
    if argomenti:
        if len(argomenti) not in (2, 3) or not all(a.isascii() and a.isdecimal() for a in argomenti):
            raise impostazioni.ErroreImpostazioni(t("Scrivi due numeri, la porta del programma e quella del pannello: per esempio 8000 8008. Un terzo numero "
                                                    "cambia quella dell'ambiente di prova."))
        nuove = {**attuali, **dict(zip(NOMI, map(int, argomenti)))}
        if motivo := impostazioni.controlla(nuove, attuali, usate.values()):
            raise impostazioni.ErroreImpostazioni(motivo)
    else:
        print((t("Scrivi i nuovi numeri, oppure premi Invio per lasciare quelli attuali.") + "\n"))
        while motivo := impostazioni.controlla(nuove := {q: chiedi(q, attuali[q]) for q in NOMI}, attuali, usate.values()):
            print(f"\n{motivo} {t('Riprova.')}\n")
    valori = {(impostazioni.PORTE[q][0], "porta"): n for q, n in nuove.items()
              if n != attuali[q] or ini.get(impostazioni.PORTE[q][0], "porta", fallback=None) == ""}
    if not valori:
        print(("\n" + t("Le porte restano quelle di prima.")))
        return
    impostazioni.cambia(CARTELLA, valori)
    print(("\n" + t("Porte salvate in impostazioni.ini:") + " ") + ", ".join(f"{NOMI[q]} {nuove[q]}" for q in NOMI) + ".")
    riavviare = [NOMI[q] for q, porta in usate.items() if porta != nuove[q]]
    if riavviare:
        print((t("Valgono dal prossimo avvio. Adesso è aperto con la porta di prima, quindi da riavviare:") + " ") + ", ".join(riavviare) + ".")
    collegamento = ini.get("server", "collegamento", fallback="").strip()
    if nuove["programma"] != attuali["programma"]:
        if collegamento:
            print(t("Controlla anche «collegamento» in impostazioni.ini, l'indirizzo scritto nelle email: adesso è "
                    "{collegamento}", collegamento=collegamento))
        print(t("Gli indirizzi salvati dai colleghi e quelli nelle email già inviate hanno ancora la porta di prima."))
    if sys.platform == "win32" and (cambiate := [n for q, n in nuove.items() if q != "prova" and n != attuali[q]]):
        print(("\n" + t("Se usi una regola del firewall per numero di porta, aggiungi quella nuova dal Prompt dei comandi aperto "
                "come amministratore:")))
        for n in cambiate:
            print(f'  netsh advfirewall firewall add rule name="MyProcessMaker {n}" dir=in action=allow protocol=TCP localport={n} profile=domain,private')


if __name__ == "__main__":
    try:
        principale(sys.argv[1:])
    except (impostazioni.ErroreImpostazioni, OSError) as errore:
        sys.exit(f"{errore}\n{t('Non ho cambiato niente.')}")
    except (EOFError, KeyboardInterrupt):
        sys.exit("\n" + t("Non ho cambiato niente."))
