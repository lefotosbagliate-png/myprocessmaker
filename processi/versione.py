"""Numero di versione del programma. `aggiorna.py` lo legge anche dai pacchetti: lascialo scritto così.

Il primo numero cambia per novità che chiedono attenzione, il secondo per nuove funzioni, il terzo per correzioni.
A ogni versione vanno aggiornati anche `novita.py` e l'aiuto, in `templates/processi/aiuto/`.
"""

VERSIONE = "1.10.1"


def numeri(versione):
    """«1.10.0» diventa (1, 10, 0), per confrontare due versioni."""
    return tuple(int(n) for n in versione.split("."))
