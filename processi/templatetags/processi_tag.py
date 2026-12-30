from datetime import datetime

from django import template
from django.conf import settings
from django.template.defaultfilters import linebreaksbr
from django.template.loader import render_to_string
from django.utils.safestring import SafeString
from django.utils.timezone import localtime

from processi import formati, lingue
from processi.definizione import voci_dati
from processi.formati import leggi_tabella, leggibile
from processi.lingue import da_tradurre, t

register = template.Library()
AZIONI = {"Aggiunto": da_tradurre("Aggiunto il file {file}"), "Tolto": da_tradurre("Tolto il file {file}"), "Rimesso": da_tradurre("Rimesso il file {file}")}


@register.simple_tag
def ambiente_di_prova():
    return settings.PROVA


@register.filter
def unita(codice):
    return lingue.unita(codice)


@register.filter
def unita_intera(codice):
    return lingue.scritta_intera(codice)


@register.filter
def giorno(quando):
    return formati.giorno(localtime(quando) if isinstance(quando, datetime) else quando) if quando else ""


@register.filter
def giorno_ora(quando):
    return formati.giorno_ora(localtime(quando)) if quando else ""


@register.filter
def breve_ora(quando):
    return formati.breve_ora(localtime(quando)) if quando else ""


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
def righe_dati(moduli, dati, scheda=None, visibili=None, immagini=None):
    """Coppie (etichetta, valore leggibile) dei campi compilati.

    Con `visibili`, un elenco di nomi, mostra solo quelli. `immagini` contiene i file dei campi «immagine».
    """
    schede = [scheda] if scheda is not None else moduli.get("attivita", {}).values()
    righe, visti = [], set()
    for voce in (v for s in schede for v in s.get("campi", [])):
        figura = voce["tipo"] == "immagine"
        valore = (immagini or {}).get(voce["nome"]) if figura else dati.get(voce["nome"])
        if voce["nome"] in visti or valore in (None, "", []) or (isinstance(visibili, list) and voce["nome"] not in visibili):
            continue
        visti.add(voce["nome"])
        righe.append((voce["etichetta"], render_to_string("processi/_immagini.html", {"file": valore, "etichetta": voce["etichetta"]}) if figura
                      else _tabella(voce, valore) if voce["tipo"] == "tabella" else leggibile(voce, valore)))
    return righe


@register.simple_tag
def righe_variabili(moduli, dati, scheda=None):
    """Coppie (nome, valore leggibile) delle variabili memorizzate; con `scheda` solo quelle che imposta."""
    sue = None if scheda is None else {v["nome"] for v in scheda.get("variabili", [])}
    def valore(voce, nome):
        testo = leggibile(voce, dati[nome]) or t("(vuota)")
        return t("{nome} (id {id})", nome=testo, id=dati[nome]) if voce["tipo"] == "persona" and dati[nome] is not None else testo
    return [(voce["etichetta"], valore(voce, nome)) for nome, voce in voci_dati(moduli).items()
            if voce.get("variabile") and nome in dati and (sue is None or nome in sue)]


@register.filter
def cambi(intervento, richiesta):
    """Terne (etichetta, prima, dopo) dei dati corretti; `prima` è None per un file aggiunto."""
    voci, righe = voci_dati(richiesta.moduli) | voci_dati({"attivita": {"": intervento.attivita.scheda}}), []
    for modifica in intervento.modifiche:
        voce = voci.get(modifica["campo"], {"etichetta": modifica["campo"] or t("Altri allegati"), "tipo": "testo"})
        if "file" in modifica:
            righe.append((voce["etichetta"], None, t(AZIONI.get(modifica.get("azione"), AZIONI["Aggiunto"]), file=modifica["file"])))
        else:
            righe.append((voce["etichetta"], *(
                t("(vuoto)") if valore in (None, "", []) else _tabella(voce, valore) if voce["tipo"] == "tabella" else leggibile(voce, valore)
                for valore in (modifica["prima"], modifica["dopo"]))))
    return righe
