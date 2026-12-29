from django import template
from django.template.defaultfilters import linebreaksbr
from django.template.loader import render_to_string
from django.utils.safestring import SafeString

from processi.definizione import voci_dati
from processi.formati import leggi_tabella, leggibile

register = template.Library()


@register.filter
def persona(utente):
    return utente.get_full_name() or utente.username


def _tabella(voce, righe):
    tabella = leggi_tabella(voce, righe)
    destra = [d for _, d in tabella.colonne]
    return render_to_string("processi/_valori_tabella.html", {
        "t": tabella._replace(righe=[list(zip(riga, destra)) for riga in tabella.righe])})


@register.filter
def mostra(valore):
    """Un valore di `righe_dati`: le tabelle sono già HTML, i testi conservano gli a capo."""
    return valore if isinstance(valore, SafeString) else linebreaksbr(valore)


@register.simple_tag
def righe_dati(moduli, dati, scheda=None, visibili=None):
    """Coppie (etichetta, valore leggibile) dei campi compilati.

    Con `visibili`, un elenco di nomi, mostra solo quelli.
    """
    schede = [scheda] if scheda is not None else moduli.get("attivita", {}).values()
    righe, visti = [], set()
    for voce in (v for s in schede for v in s.get("campi", [])):
        valore = dati.get(voce["nome"])
        if voce["nome"] in visti or valore in (None, "", []) or (isinstance(visibili, list) and voce["nome"] not in visibili):
            continue
        visti.add(voce["nome"])
        righe.append((voce["etichetta"], _tabella(voce, valore) if voce["tipo"] == "tabella" else leggibile(voce, valore)))
    return righe


@register.filter
def cambi(intervento, richiesta):
    """Terne (etichetta, prima, dopo) dei dati corretti; `prima` è None per un file aggiunto."""
    voci, righe = voci_dati(richiesta.moduli), []
    for modifica in intervento.modifiche:
        voce = voci.get(modifica["campo"], {"etichetta": modifica["campo"] or "Altri allegati", "tipo": "testo"})
        if "file" in modifica:
            righe.append((voce["etichetta"], None, f"{modifica.get('azione', 'Aggiunto')} il file {modifica['file']}"))
        else:
            righe.append((voce["etichetta"], *(
                "(vuoto)" if valore in (None, "", []) else _tabella(voce, valore) if voce["tipo"] == "tabella" else leggibile(voce, valore)
                for valore in (modifica["prima"], modifica["dopo"]))))
    return righe
