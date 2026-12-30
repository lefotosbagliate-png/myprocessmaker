"""Report e stampe: per ogni voce del catalogo i filtri, i dati e il PDF. L'aspetto è in `foglio.py`.

Ognuno stampa solo ciò che può già aprire: le richieste passano sempre da `visibili_a`. Le voci di gestione chiedono un permesso.
"""

from collections import defaultdict
from datetime import date, timedelta
from io import BytesIO
from statistics import mean, median
from typing import Any, NamedTuple

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db.models import Max, Q
from django.http import Http404, HttpResponse, QueryDict
from django.shortcuts import render
from django.utils import timezone
from django.utils.html import strip_tags
from django.utils.http import content_disposition_header
from django.utils.text import get_valid_filename
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET
from lxml import etree
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError

from . import cruscotto, motore, prospetti
from .definizione import nomi_compiti, voci_dati
from .destinatari import nome_di, scelto
from .foglio import BPMN, FATTO, FERMO, QUI, Barre, Colonne, Foglio, Stato, Torta, immagine
from .formati import breve, breve_ora, giorno_ora, leggi_tabella, leggibile
from .lingue import adesso, t, tl, unita
from .models import Attivita, Intervento, Processo, Richiesta
from .percorso import percorso
from .templatetags.processi_tag import AZIONI, righe_variabili

MASSIME_RIGHE = 2000  # in una stampa; oltre, la stampa stessa dice quante ne mancano
MASSIMO_DA_UNIRE = 100 * 1024 * 1024  # byte di PDF in fondo a un fascicolo
MASSIME_COLONNE = 30
GIORNI_RITARDO = cruscotto.GIORNI_FERMA
TIPI = {
    "testo": tl("Testo"), "testo_lungo": tl("Testo lungo"), "numero": tl("Numero"), "importo": tl("Importo"), "data": tl("Data"),
    "scelta": tl("Scelta"), "casella": tl("Casella da spuntare"), "allegato": tl("Allegato"), "allegati": tl("Allegati"), "immagine": tl("Immagine"),
    "tabella": tl("Tabella"), "email": tl("Indirizzo email"), "lista": tl("Lista"), "persona": tl("Persona")}


# --- piccole cose comuni

def _il(quando):
    return breve(timezone.localtime(quando)) if quando else ""


def _il_ora(quando):
    return breve_ora(timezone.localtime(quando)) if quando else ""


def durata(tempo):
    """«35 minuti», «7 ore», «3,5 giorni»: una misura sola, quella che si capisce meglio."""
    if tempo is None:
        return ""
    minuti = tempo.total_seconds() / 60
    if minuti < 60:
        return f"{round(minuti)} {unita('minuti', round(minuti))}"
    if minuti < 48 * 60:
        return f"{round(minuti / 60)} {unita('ore', round(minuti / 60))}"
    giorni = round(minuti / 1440, 1 if minuti < 10 * 1440 else 0)
    numero = str(int(giorni)) if giorni == int(giorni) else str(giorni).replace(".", adesso().formati["decimali"])
    return f"{numero} {unita('giorni', giorni)}"


def _media(tempi):
    return timedelta(seconds=mean(x.total_seconds() for x in tempi)) if tempi else None


def _mediana(tempi):
    return timedelta(seconds=median(x.total_seconds() for x in tempi)) if tempi else None


def _da_giorni(quanti):
    return Stato(f"{quanti} {unita('giorni', quanti)}" if quanti else t("oggi"), "errore" if quanti > GIORNI_RITARDO else "c4" if quanti > 3 else "bene")


def _stato(richiesta):
    nome = str(richiesta.get_stato_display())
    return Stato(f"{nome}: {richiesta.esito}" if richiesta.esito and richiesta.esito != nome else nome, richiesta.stato)


def _periodo(scelte):
    dal, al = scelte.get("dal"), scelte.get("al")
    if dal and al:
        return t("dal {dal} al {al}", dal=breve(dal), al=breve(al))
    return t("dal {dal}", dal=breve(dal)) if dal else t("fino al {al}", al=breve(al)) if al else t("tutto")


def _nel_periodo(elenco, campo, scelte):
    """I momenti di `campo` fra le due date, comprese."""
    if scelte.get("dal"):
        elenco = elenco.filter(**{f"{campo}__date__gte": scelte["dal"]})
    if scelte.get("al"):
        elenco = elenco.filter(**{f"{campo}__date__lte": scelte["al"]})
    return elenco


def _dentro(quando, scelte):
    sua = timezone.localdate(quando)
    return (not scelte.get("dal") or sua >= scelte["dal"]) and (not scelte.get("al") or sua <= scelte["al"])


def _con_conclusione(elenco):
    """`fine` è il momento dell'ultimo passaggio valido; ha senso solo per le richieste concluse."""
    return elenco.annotate(fine=Max("attivita__completata_il", filter=Q(attivita__superata_da=None)))


def _tagliate(foglio, righe, quante=None):
    """Le righe che si stampano. Se sono troppe lo scrive sul foglio."""
    quante = len(righe) if quante is None else quante
    if quante > MASSIME_RIGHE:
        foglio.avviso(t("Le righe sono {quante}: qui ci sono le prime {massimo}. Restringi il periodo o i filtri per vedere le altre.",
                        quante=quante, massimo=MASSIME_RIGHE))
    return righe[:MASSIME_RIGHE]


def processi_visibili(utente):
    """Gli altri processi non si rivelano a chi non può aprire nessuna delle loro richieste."""
    if utente.has_perm("processi.view_richiesta"):
        return Processo.objects.all()
    return Processo.objects.filter(pk__in=Richiesta.objects.visibili_a(utente).order_by().values("processo"))


# --- filtri

class _Persone(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return nome_di(obj)


class Filtri(forms.Form):
    """I filtri stanno nell'indirizzo, così una stampa si può salvare tra i preferiti. `iniziali` vale quando si apre la pagina."""

    def __init__(self, dati, utente):
        self.utente = utente
        super().__init__(dati, label_suffix="")
        for nome, campo in self.fields.items():
            if isinstance(campo, forms.ModelChoiceField):
                campo.queryset = self.persone() if nome == "persona" else processi_visibili(utente)

    @staticmethod
    def persone():
        return get_user_model().objects.filter(is_active=True).order_by("last_name", "first_name", "username")

    @classmethod
    def iniziali(cls, utente):
        return {nome: "on" for nome, campo in cls.base_fields.items() if isinstance(campo, forms.BooleanField) and campo.initial}

    def clean(self):
        dati = super().clean()
        if dati.get("dal") and dati.get("al") and dati["dal"] > dati["al"]:
            self.add_error("al", t("La seconda data viene prima della prima."))
        return dati


def _data(etichetta):
    return forms.DateField(label=etichetta, required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), input_formats=["%Y-%m-%d"])


def _procedura(obbligatoria=False):
    return forms.ModelChoiceField(Processo.objects.none(), label=tl("Procedura"), required=obbligatoria, empty_label=tl("Tutte") if not obbligatoria else tl("Scegli"))


class ConPeriodo(Filtri):
    MESI = 12

    dal = _data(tl("Dal"))
    al = _data(tl("Al"))

    @classmethod
    def iniziali(cls, utente):
        """Gli ultimi dodici mesi, a partire dal primo giorno del mese."""
        oggi = timezone.localdate()
        inizio = oggi.replace(day=1)
        for _ in range(cls.MESI - 1):
            inizio = (inizio - timedelta(days=1)).replace(day=1)
        return super().iniziali(utente) | {"dal": inizio.isoformat(), "al": oggi.isoformat()}


class FiltriFascicolo(Filtri):
    richiesta = forms.IntegerField(label=tl("Numero della richiesta"), min_value=1, max_value=10**17, widget=forms.NumberInput(attrs={"list": "richieste"}))
    disegno = forms.BooleanField(label=tl("Il disegno con il punto raggiunto"), required=False, initial=True)
    storico = forms.BooleanField(label=tl("Lo storico dei passaggi"), required=False, initial=True)
    dettagli = forms.BooleanField(label=tl("I dati inseriti in ogni passaggio"), required=False)
    immagini = forms.BooleanField(label=tl("Le immagini"), required=False, initial=True)
    email = forms.BooleanField(label=tl("Le email inviate"), required=False)
    documenti = forms.BooleanField(label=tl("In fondo, i documenti creati"), required=False, initial=True)
    allegati = forms.BooleanField(label=tl("In fondo, gli allegati in PDF"), required=False)

    def clean_richiesta(self):
        trovata = Richiesta.objects.visibili_a(self.utente).filter(pk=self.cleaned_data["richiesta"]).first()
        if trovata is None:
            raise forms.ValidationError(t("Questa richiesta non c'è, oppure non puoi aprirla."))
        return trovata

    @property
    def suggerimenti(self):
        return Richiesta.objects.visibili_a(self.utente).select_related("processo").defer("moduli", "flusso", "dati").order_by("-pk")[:300]


class FiltriElenco(Filtri):
    processo = _procedura()
    stato = forms.ChoiceField(label=tl("Stato"), required=False, choices=[("", tl("Tutti gli stati")), *cruscotto.STATI.items()])
    dal = _data(tl("Avviate dal"))
    al = _data(tl("Al"))
    cerca = forms.CharField(label=tl("Parole nell'oggetto"), required=False, max_length=200)
    mie = forms.BooleanField(label=tl("Solo quelle avviate da me"), required=False)


class FiltriAttivita(ConPeriodo):
    MESI = 1
    persona = _Persone(get_user_model().objects.none(), label=tl("Persona"), required=False, empty_label=None)
    field_order = ["persona", "dal", "al"]

    def __init__(self, dati, utente):
        super().__init__(dati, utente)
        self.fields["dal"].label = t("Svolte dal")
        if not utente.has_perm("processi.change_richiesta"):
            del self.fields["persona"]

    @classmethod
    def iniziali(cls, utente):
        return super().iniziali(utente) | {"persona": str(utente.pk)}


class FiltriRiepilogo(ConPeriodo):
    processo = _procedura()
    field_order = ["processo", "dal", "al"]


class FiltriFerme(Filtri):
    processo = _procedura()
    giorni = forms.IntegerField(label=tl("Ferme da più di (giorni)"), min_value=0, max_value=3650)

    @classmethod
    def iniziali(cls, utente):
        return {"giorni": str(GIORNI_RITARDO)}


class FiltriScheda(Filtri):
    processo = _procedura(obbligatoria=True)
    campi = forms.BooleanField(label=tl("I campi di ogni modulo"), required=False, initial=True)
    messaggi = forms.BooleanField(label=tl("Documenti ed email"), required=False, initial=True)

    def __init__(self, dati, utente):
        super().__init__(dati, utente)
        self.fields["processo"].queryset = Processo.objects.all()


class FiltriPersone(Filtri):
    gruppo = forms.ModelChoiceField(Group.objects.none(), label=tl("Gruppo"), required=False, empty_label=tl("Tutti i gruppi"))
    inattivi = forms.BooleanField(label=tl("Anche gli utenti non attivi"), required=False)

    def __init__(self, dati, utente):
        super().__init__(dati, utente)
        self.fields["gruppo"].queryset = Group.objects.order_by("name")


# --- fascicolo di una richiesta

def _voci(schede, dati, immagini=None):
    """(voce, valore) dei campi compilati, come nella pagina della richiesta."""
    visti = set()
    for voce in (v for s in schede for v in s.get("campi", [])):
        valore = (immagini or {}).get(voce["nome"]) if voce["tipo"] == "immagine" else dati.get(voce["nome"])
        if voce["nome"] not in visti and valore not in (None, "", []):
            visti.add(voce["nome"])
            yield voce, valore


def _campi(foglio, schede, dati, immagini, variabili):
    """I dati compilati: quelli semplici in un elenco, poi le tabelle e le immagini, che hanno bisogno di spazio."""
    semplici, tabelle, figure = [], [], []
    for voce, valore in _voci(schede, dati, immagini):
        if voce["tipo"] == "tabella" and isinstance(valore, list):
            tabelle.append((voce["etichetta"], leggi_tabella(voce, valore)))
        elif voce["tipo"] == "immagine":
            figure.append((voce["etichetta"], valore))
        else:
            semplici.append((voce["etichetta"], leggibile(voce, valore)))
    foglio.dati(semplici + variabili)
    for etichetta, tabella in tabelle:
        foglio.titoletto(etichetta)
        foglio.tabella(tabella.colonne, tabella.righe, totali=tabella.totali or None)
    for etichetta, file in figure:
        for f in file:
            _figura(foglio, etichetta, f)
    return bool(semplici or variabili or tabelle or figure)


def _figura(foglio, etichetta, allegato):
    trovata = immagine(allegato.file, foglio.larghezza * 0.72, foglio.altezza * 0.42)
    foglio.titoletto(f"{etichetta}: {allegato.nome}" if etichetta else allegato.nome, trovata.height + 40 if trovata else 60)
    if trovata:
        foglio.aggiungi(trovata)
        foglio.spazio(8)
    else:
        foglio.testo(t("L'immagine non si legge: il file resta scaricabile dalla pagina della richiesta."))


def _testo_cambi(intervento):
    """Che cosa ha cambiato un intervento, una riga per dato."""
    richiesta, righe = intervento.richiesta, []
    voci = voci_dati(richiesta.moduli) | voci_dati({"attivita": {"": intervento.attivita.scheda}})

    def scritto(voce, valore):
        if valore in (None, "", []):
            return t("(vuoto)")
        if voce["tipo"] == "tabella" and isinstance(valore, list):
            return "; ".join(" · ".join(filter(None, riga)) for riga in leggi_tabella(voce, valore).righe)
        return leggibile(voce, valore)

    for modifica in intervento.modifiche:
        voce = voci.get(modifica["campo"], {"etichetta": modifica["campo"] or t("Altri allegati"), "tipo": "testo"})
        righe.append(f"{voce['etichetta']}: " + (
            t(AZIONI.get(modifica.get("azione"), AZIONI["Aggiunto"]), file=modifica["file"]) if "file" in modifica
            else t("prima «{prima}», dopo «{dopo}»", prima=scritto(voce, modifica["prima"]), dopo=scritto(voce, modifica["dopo"]))))
    return righe


def _titolo_intervento(i):
    return {"ritorno": t("Riportata a «{nome}»", nome=i.attivita.nome), "allegati": t("Cambiati gli allegati di «{nome}»", nome=i.attivita.nome)}.get(
        i.tipo, t("Corretti i dati di «{nome}»", nome=i.attivita.nome))


def _riga_storico(voce):
    if isinstance(voce, Intervento):
        note = [t("Motivo: {motivo}", motivo=voce.motivo)] if voce.motivo else []
        return [_il_ora(voce.quando), Stato(_titolo_intervento(voce), "c2"), nome_di(voce.autore),
                "\n".join(note + ([voce.avviso] if voce.avviso else []) + _testo_cambi(voce))]
    note = [voce.esito] if voce.esito else []
    if voce.assegnata_da_id:
        note.append(t("Assegnata da {persona}", persona=nome_di(voce.assegnata_da)) + (
            " " + t("forzando la regola «{regola}»", regola=voce.regola_ignorata) if voce.regola_ignorata else ""))
    if voce.superata_da_id:
        note.append(t("Non vale più: la richiesta è stata riportata a «{nome}».", nome=voce.superata_da.attivita.nome))
    return [_il_ora(voce.completata_il), Stato(voce.nome, "altre" if voce.superata_da_id else "bene"), nome_di(voce.completata_da), "\n".join(note)]


def _leggi_pdf(file):
    """Il PDF aperto, o None se non si può unire: rovinato o protetto da password."""
    try:
        with file.open("rb") as origine:
            letto = PdfReader(BytesIO(origine.read()))
        if letto.is_encrypted and not letto.decrypt(""):
            return None
        return letto if len(letto.pages) else None
    except (PyPdfError, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, NotImplementedError):
        return None


class _DaUnire:
    """I PDF da mettere in fondo al fascicolo."""

    def __init__(self):
        self.pronti, self.byte = [], 0

    def aggiungi(self, titolo, file):
        """Prova ad aprirlo e dice, per la tabella, com'è andata."""
        try:
            misura = file.size
        except OSError:
            return Stato(t("Non unito: il file non si trova"), "errore")
        if self.byte + misura > MASSIMO_DA_UNIRE:
            return Stato(t("Non unito: il fascicolo sarebbe troppo grande"), "errore")
        letto = _leggi_pdf(file)
        if letto is None:
            return Stato(t("Non unito: il PDF è protetto o non si legge"), "errore")
        self.byte += misura
        self.pronti.append((titolo, letto))
        return Stato(t("In fondo, {n} pagine", n=len(letto.pages)) if len(letto.pages) > 1 else t("In fondo, 1 pagina"), "bene")

    def unisci(self, pdf):
        if not self.pronti:
            return pdf
        scrittore = PdfWriter()
        scrittore.append(BytesIO(pdf))
        for titolo, letto in self.pronti:
            scrittore.append(letto, outline_item=titolo)
        uscita = BytesIO()
        scrittore.write(uscita)
        return uscita.getvalue()


def fascicolo(utente, scelte):
    from .views import _richiesta_visibile
    r = _richiesta_visibile(utente, scelte["richiesta"].pk)
    foglio, unire = Foglio(str(r), utente, r.processo.nome), _DaUnire()
    fine = max((a.completata_il for a in r.attivita.all() if a.completata_il and not a.superata_da_id), default=None) if r.stato == Richiesta.Stato.CONCLUSA else None
    fatte = len([a for a in r.attivita.all() if a.completata_il and not a.superata_da_id])
    foglio.indicatori([
        (t("Stato"), r.get_stato_display(), r.esito if r.esito != r.get_stato_display() else "", {"in_corso": "attesa", "conclusa": "bene"}.get(r.stato, "")),
        (t("Passaggi completati"), fatte, "", ""),
        (t("Durata"), durata((fine or timezone.now()) - r.creata) if r.stato != Richiesta.Stato.ANNULLATA else "–",
         t("dall'avvio alla conclusione") if fine else t("dall'avvio a oggi") if r.stato == Richiesta.Stato.IN_CORSO else "", "")])
    foglio.dati([(t("Procedura"), r.processo.nome), (t("Richiedente"), nome_di(r.richiedente)), (t("Avviata il"), giorno_ora(timezone.localtime(r.creata))),
                 *([(t("Conclusa il"), giorno_ora(timezone.localtime(fine)))] if fine else [])])
    if r.stato == Richiesta.Stato.IN_CORSO and r.attive:
        foglio.sezione(t("In attesa adesso"))
        foglio.tabella([t("Attività"), t("In attesa di"), t("Arrivata il"), t("Da quanto")],
                       [[a.nome, a.in_attesa_di(), _il_ora(a.creata), _da_giorni(a.giorni)] for a in r.attive], [4, 3, 2, 2])
    immagini = r.immagini() if scelte["immagini"] else {}
    foglio.sezione(t("Dati"))
    if not _campi(foglio, r.moduli.get("attivita", {}).values(), r.dati, immagini, righe_variabili(r.moduli, r.dati)):
        foglio.testo(t("Nessun dato inserito."))

    _allegati_e_documenti(foglio, unire, r, scelte)
    if scelte["storico"]:
        foglio.sezione(t("Storico"))
        foglio.tabella([t("Quando"), t("Passaggio"), t("Svolto da"), t("Esito e note")], [_riga_storico(v) for v in r.storico], [16, 30, 20, 34],
                       vuota=t("Nessun passaggio completato."))
    if scelte["dettagli"]:
        for a in (v for v in r.storico if isinstance(v, Attivita)):
            foglio.sezione(t("Dati inseriti in «{nome}»", nome=a.nome), f"{nome_di(a.completata_da)}, {_il_ora(a.completata_il)}")
            if not _campi(foglio, [a.scheda], a.dati, {}, righe_variabili(r.moduli, a.dati, a.scheda)):
                foglio.testo(t("Nessun dato inserito."))
    if scelte["email"]:
        foglio.sezione(t("Email"))
        foglio.tabella([t("Quando"), t("A chi"), t("Oggetto"), t("Stato")], [
            [_il_ora(e.creata), e.nome_destinatario or e.destinatario, e.oggetto,
             Stato(e.get_stato_display() + (f": {e.errore}" if e.stato == "errore" else ""), {"errore": "errore", "inviata": "bene"}.get(e.stato, "c4"))]
            for e in sorted(r.email.all(), key=lambda e: e.pk)], [16, 26, 36, 22], vuota=t("Nessuna email."))
    if scelte["disegno"]:
        _percorso(foglio, r)
    return unire.unisci(foglio.crea()), t("Fascicolo {numero}", numero=r.pk)


def _allegati_e_documenti(foglio, unire, r, scelte):
    ultimi = [d for d, ultimo in reversed(r.documenti) if ultimo]
    if ultimi:
        foglio.sezione(t("Documenti creati"))
        foglio.tabella([t("Documento"), t("Creato il"), t("In questo fascicolo")], [
            [d.titolo + (f"\n{d.nota}" if getattr(d, "nota", "") else ""), _il_ora(d.creato),
             unire.aggiungi(d.titolo, d.file) if scelte["documenti"] else t("Solo elencato")] for d in ultimi], [5, 2, 3])
    righe, figure = [], []
    for a in (v for v in r.storico if isinstance(v, Attivita) and not v.superata_da_id):
        nomi = {c["nome"]: c["etichetta"] for c in a.scheda.get("campi", [])}
        for f in a.allegati_validi:
            if f.da_mostrare:
                esito = t("Fra i dati") if scelte["immagini"] else t("Solo elencato")
            elif f.file.name.lower().endswith(".pdf"):
                esito = unire.aggiungi(f.nome, f.file) if scelte["allegati"] else t("Solo elencato")
            elif scelte["immagini"] and f.file.name.lower().endswith(tuple(e for tutte in settings.IMMAGINE_FORMATI.values() for e in tutte)):
                figure.append(f)
                esito = t("Qui sotto")
            else:
                esito = t("Solo elencato")
            righe.append([f.nome, nomi.get(f.campo, t("Altri allegati")), a.nome, esito])
    if righe:
        foglio.sezione(t("Allegati"))
        foglio.tabella([t("File"), t("Campo"), t("Aggiunto in"), t("In questo fascicolo")], righe, [32, 22, 22, 24])
        for f in figure:
            _figura(foglio, "", f)


def _percorso(foglio, r):
    trovato = percorso(r)
    if trovato is None:
        foglio.sezione(t("A che punto è"))
        return foglio.testo(t("Il disegno con cui è partita questa richiesta non è fra quelli conservati. I passaggi fatti si leggono nello storico."))
    ferma = r.stato == Richiesta.Stato.ANNULLATA
    passi = dict.fromkeys(trovato["fatti"], FATTO) | dict.fromkeys(trovato["attuali"], FERMO if ferma else QUI)
    adesso_a = ", ".join(a.nome for a in trovato["attuali"].values())
    legenda = t("In verde i passaggi fatti e le strade percorse, in grigio quelli non raggiunti.")
    if adesso_a:
        legenda = (t("Annullata mentre era a: {passaggi}.", passaggi=adesso_a) if ferma else t("Adesso è a: {passaggi}, con il bordo più scuro.", passaggi=adesso_a)) + " " + legenda
    foglio.disegno(t("A che punto è"), trovato["bpmn"], legenda, passi=passi, frecce=trovato["frecce"], chi=motore.a_chi_vanno(r, trovato["attuali"]))


# --- elenco delle richieste

def elenco_richieste(utente, scelte):
    richieste = _nel_periodo(Richiesta.objects.visibili_a(utente), "creata", scelte)
    if scelte["processo"]:
        richieste = richieste.filter(processo=scelte["processo"])
    if scelte["mie"]:
        richieste = richieste.filter(richiedente=utente)
    if scelte["cerca"]:
        richieste = richieste.filter(titolo__icontains=scelte["cerca"])
    if scelte["stato"]:
        richieste = richieste.filter(stato=scelte["stato"])
    foglio = Foglio(t("Elenco delle richieste"), utente, filtri=[
        (t("Procedura"), scelte["processo"] and scelte["processo"].nome), (t("Stato"), str(cruscotto.STATI.get(scelte["stato"], ""))),
        (t("Avviate"), _periodo(scelte)), (t("Oggetto"), scelte["cerca"]), (t("Richiedente"), nome_di(utente) if scelte["mie"] else "")], orizzontale=True)
    quante = {stato: 0 for stato in cruscotto.STATI}
    for stato in richieste.order_by().values_list("stato", flat=True):
        quante[stato] += 1
    totale = sum(quante.values())
    if not scelte["stato"]:
        foglio.indicatori([(t("Richieste"), totale, "", "")] + [
            (str(nome), quante[stato], _percento(quante[stato], totale), "") for stato, nome in cruscotto.STATI.items()])
    foglio.sezione(t("Richieste ({quante})", quante=totale))
    righe = _con_conclusione(richieste.select_related("processo", "richiedente")).defer("moduli", "flusso", "dati").prefetch_related(
        "attivita__assegnata_a", "attivita__ruolo").order_by("-pk")[:MASSIME_RIGHE]
    _tagliate(foglio, righe, totale)

    def riga(r):
        concluse = r.stato == Richiesta.Stato.CONCLUSA
        attesa = "\n".join(f"{a.nome} ({a.in_attesa_di()})" for a in r.attive) if r.stato == Richiesta.Stato.IN_CORSO else ""
        return [r.pk, r.titolo or "–", r.processo.nome, nome_di(r.richiedente), _il(r.creata), _stato(r), attesa, _il(r.fine) if concluse else "",
                durata(r.fine - r.creata) if concluse and r.fine else ""]
    foglio.tabella([(t("N."), True), t("Oggetto"), t("Procedura"), t("Richiedente"), t("Avviata il"), t("Stato"), t("In attesa di"), t("Conclusa il"), t("Durata")],
                   [riga(r) for r in righe], [5, 23, 16, 14, 10, 16, 23, 10, 9], vuota=t("Nessuna richiesta con questi filtri."))
    return foglio.crea(), t("Elenco delle richieste")


def _percento(n, totale):
    return f"{round(100 * n / totale)}%" if totale else ""


# --- attività di una persona

def attivita_di(utente, scelte):
    persona = scelte.get("persona") or utente
    foglio = Foglio(t("Attività di {persona}", persona=nome_di(persona)), utente, filtri=[(t("Svolte"), _periodo(scelte))])
    mie, libere = motore.da_fare(persona)
    svolte = _nel_periodo(Attivita.objects.filter(completata_da=persona, superata_da=None), "completata_il", scelte).select_related(
        "richiesta__processo").defer("dati", "richiesta__moduli", "richiesta__flusso", "richiesta__dati").order_by("-completata_il")
    svolte = list(svolte)
    tardi = sum(a.giorni > GIORNI_RITARDO for a in mie)
    foglio.indicatori([
        (t("In carico"), len(mie), t("adesso"), ""), (t("Da più di {giorni} giorni", giorni=GIORNI_RITARDO), tardi, t("fra quelle in carico"), "errore" if tardi else ""),
        (t("Da prendere in carico"), len(libere), t("adesso, per i suoi gruppi"), ""), (t("Svolte"), len(svolte), t("nel periodo"), "")])
    for titolo, elenco, vuota in ((t("In carico"), mie, t("Nessuna attività in carico.")),
                                  (t("Da prendere in carico"), libere, t("Nessuna attività da prendere in carico."))):
        foglio.sezione(titolo)
        foglio.tabella([(t("N."), True), t("Richiesta"), t("Attività"), t("Procedura"), t("Arrivata il"), t("Da quanto")], [
            [a.richiesta_id, a.richiesta.titolo or "–", a.nome, a.richiesta.processo.nome, _il(a.creata), _da_giorni(a.giorni)]
            for a in sorted(elenco, key=lambda a: a.creata)], [6, 28, 24, 20, 11, 11], vuota=vuota)
    if svolte:
        per_mese = _serie([a.completata_il for a in svolte], scelte)
        if len(per_mese) > 1:
            foglio.spazio(6)
            foglio.grafico(lambda larghezza: Colonne(t("Attività svolte"), [(nome, [n]) for nome, n in per_mese], [(t("Svolte"), "accento")], larghezza, 140))
    foglio.sezione(t("Svolte nel periodo"))
    foglio.tabella([t("Completata il"), (t("N."), True), t("Richiesta"), t("Attività"), t("Esito"), t("Tempo")], [
        [_il_ora(a.completata_il), a.richiesta_id, a.richiesta.titolo or "–", a.nome, a.esito, durata(a.completata_il - a.creata)]
        for a in _tagliate(foglio, svolte)], [14, 6, 27, 25, 16, 12], vuota=t("Nessuna attività svolta in questo periodo."))
    return foglio.crea(), t("Attività di {persona}", persona=nome_di(persona))


def _serie(*momenti_e_scelte):
    """Quanti momenti in ogni mese del periodo; in ogni anno se i mesi sono più di 18. Con più elenchi, un numero per elenco."""
    *elenchi, scelte = momenti_e_scelte
    giorni = [[timezone.localdate(m) for m in elenco] for elenco in elenchi]
    tutti = [g for elenco in giorni for g in elenco]
    if not tutti:
        return []
    primo, ultimo = scelte.get("dal") or min(tutti), scelte.get("al") or max(tutti)
    primo, ultimo = min(primo, *tutti), max(ultimo, *tutti)
    mesi = (ultimo.year - primo.year) * 12 + ultimo.month - primo.month + 1
    if mesi > 18:
        chiavi, chiave, nome = list(range(primo.year, ultimo.year + 1)), lambda g: g.year, str
        chiavi = chiavi[-20:]
    else:
        chiavi, chiave = [(primo.year + (primo.month - 1 + i) // 12, (primo.month - 1 + i) % 12 + 1) for i in range(mesi)], lambda g: (g.year, g.month)

        def nome(c):
            return cruscotto._nome_mese(date(*c, 1), "M") + (f" {c[0] % 100:02d}" if c[1] == 1 or c == chiavi[0] else "")
    conti = []
    for elenco in giorni:
        quanti = defaultdict(int)
        for g in elenco:
            quanti[chiave(g)] += 1
        conti.append(quanti)
    return [(nome(c), conti[0][c] if len(conti) == 1 else [q[c] for q in conti]) for c in chiavi]


# --- riepilogo con i grafici

def riepilogo(utente, scelte):
    visibili = Richiesta.objects.visibili_a(utente)
    if scelte["processo"]:
        visibili = visibili.filter(processo=scelte["processo"])
    foglio = Foglio(t("Riepilogo delle richieste"), utente, filtri=[(t("Periodo"), _periodo(scelte)), (t("Procedura"), scelte["processo"] and scelte["processo"].nome)])
    avviate = list(_nel_periodo(visibili, "creata", scelte).order_by().values("processo", "processo__nome", "stato", "creata"))
    concluse = [r for r in _con_conclusione(visibili.filter(stato=Richiesta.Stato.CONCLUSA)).order_by().values("processo", "processo__nome", "creata", "fine")
                if r["fine"] and _dentro(r["fine"], scelte)]
    aperte = list(visibili.filter(stato=Richiesta.Stato.IN_CORSO).order_by().values_list("processo", "processo__nome"))
    tempi = [r["fine"] - r["creata"] for r in concluse]
    foglio.indicatori([
        (t("Avviate"), len(avviate), t("nel periodo"), ""), (t("Concluse"), len(concluse), t("nel periodo"), ""), (t("In corso"), len(aperte), t("adesso"), ""),
        (t("Durata tipica"), durata(_mediana(tempi)) or "–", t("mediana delle concluse"), "")])
    if not utente.has_perm("processi.view_richiesta"):
        foglio.testo(t("Contate le sole richieste che {persona} può aprire.", persona=nome_di(utente)))
    mesi = _serie([r["creata"] for r in avviate], [r["fine"] for r in concluse], scelte)
    foglio.grafico(lambda larghezza: Colonne(t("Avviate e concluse"), mesi, [(t("Avviate"), "accento"), (t("Concluse"), "conclusa")], larghezza))

    stati, processi = defaultdict(int), defaultdict(int)
    for r in avviate:
        stati[r["stato"]] += 1
        processi[r["processo"], r["processo__nome"]] += 1
    fette = [{"nome": str(nome), "n": stati[stato], "colore": stato} for stato, nome in cruscotto.STATI.items()]
    if scelte["processo"]:
        foglio.grafico(lambda larghezza: Torta(t("Stato delle richieste avviate nel periodo"), fette, larghezza))
    else:
        foglio.affianca(lambda larghezza: Torta(t("Avviate nel periodo, per stato"), fette, larghezza),
                        lambda larghezza: Torta(t("Avviate nel periodo, per procedura"), _fette_processi(processi), larghezza))
    ferme = cruscotto.dove_sono(visibili.filter(stato=Richiesta.Stato.IN_CORSO))
    if ferme:
        voci = [(f.get("nome") or t("Altri {quanti} passaggi", quanti=f["altre"]), f["n"], str(f["n"]), "altre" if "altre" in f else "") for f in ferme]
        foglio.grafico(lambda larghezza: Barre(t("Dove si trovano adesso le richieste in corso"), voci, larghezza))
    foglio.sezione(t("Per procedura"), t("La durata va dall'avvio alla conclusione, per le richieste concluse nel periodo. Metà delle richieste è durata meno della mediana."))
    nomi = {r["processo"]: r["processo__nome"] for r in avviate + concluse} | dict(aperte)
    righe = []
    for pk, nome in sorted(nomi.items(), key=lambda v: v[1].casefold()):
        sue = [r["fine"] - r["creata"] for r in concluse if r["processo"] == pk]
        righe.append([nome, processi[pk, nome], len(sue), sum(p == pk for p, _ in aperte), durata(_mediana(sue)), durata(_media(sue)), durata(max(sue, default=None))])
    foglio.tabella([t("Procedura"), (t("Avviate"), True), (t("Concluse"), True), (t("In corso"), True), (t("Mediana"), True), (t("Media"), True), (t("Più lunga"), True)],
                   righe, [30, 11, 11, 11, 13, 13, 13], vuota=t("Nessuna richiesta in questo periodo."),
                   totali=[t("Totale"), len(avviate), len(concluse), len(aperte), durata(_mediana(tempi)), durata(_media(tempi)), durata(max(tempi, default=None))] if len(righe) > 1 else None)
    return foglio.crea(), t("Riepilogo delle richieste")


def _fette_processi(processi):
    """Come nella Dashboard: al massimo cinque colori, il resto insieme."""
    righe = sorted(processi.items(), key=lambda v: (-v[1], v[0][0]))
    prime = righe if len(righe) <= cruscotto.FETTE else righe[:cruscotto.FETTE - 1]
    fette = [{"nome": nome, "n": n, "colore": f"c{i}"} for i, ((_, nome), n) in enumerate(sorted(prime), 1)]
    if altre := righe[len(prime):]:
        fette.append({"nome": t("Altre {quante} procedure", quante=len(altre)), "n": sum(n for _, n in altre), "colore": "altre"})
    return fette


# --- gestione

def tempi_medi(utente, scelte):
    foglio = Foglio(t("Tempi delle procedure"), utente, filtri=[(t("Periodo"), _periodo(scelte)), (t("Procedura"), scelte["processo"] and scelte["processo"].nome)])
    concluse = _con_conclusione(Richiesta.objects.filter(stato=Richiesta.Stato.CONCLUSA)).order_by()
    fatte = _nel_periodo(Attivita.objects.exclude(completata_il=None).filter(superata_da=None), "completata_il", scelte).order_by()
    if scelte["processo"]:
        concluse, fatte = concluse.filter(processo=scelte["processo"]), fatte.filter(richiesta__processo=scelte["processo"])
    durate, passi, nomi = defaultdict(list), defaultdict(lambda: defaultdict(list)), {}
    for processo, creata, fine in concluse.values_list("processo", "creata", "fine"):
        if fine and _dentro(fine, scelte):
            durate[processo].append(fine - creata)
    for processo, codice, nome, creata, fine in fatte.order_by("completata_il").values_list("richiesta__processo", "codice", "nome", "creata", "completata_il"):
        passi[processo][codice].append(fine - creata)
        nomi[processo, codice] = nome
    processi = [p for p in Processo.objects.all() if p.pk in durate or p.pk in passi]
    tutte, tutti = [d for sue in durate.values() for d in sue], [d for sua in passi.values() for tempi in sua.values() for d in tempi]
    foglio.indicatori([
        (t("Richieste concluse"), len(tutte), t("nel periodo"), ""), (t("Durata tipica"), durata(_mediana(tutte)) or "–", t("mediana"), ""),
        (t("Passaggi completati"), len(tutti), t("nel periodo"), ""), (t("Tempo tipico di un passaggio"), durata(_mediana(tutti)) or "–", t("mediana"), "")])
    foglio.testo(t("Il tempo di un passaggio va da quando arriva a quando viene completato, giorni festivi e notti compresi. I passaggi da rifare, "
                   "annullati da un amministratore, non contano. Metà dei tempi sta sotto la mediana, che risente meno dei casi eccezionali."))
    colonne = [(t("Volte"), True), (t("Mediana"), True), (t("Media"), True), (t("Più lungo"), True)]

    def riga(nome, tempi):
        return [nome, len(tempi), durata(_mediana(tempi)), durata(_media(tempi)), durata(max(tempi, default=None))]
    foglio.sezione(t("Dall'avvio alla conclusione"))
    foglio.tabella([t("Procedura"), *colonne], [riga(p.nome, durate[p.pk]) for p in processi if p.pk in durate], [40, 12, 16, 16, 16],
                   vuota=t("Nessuna richiesta conclusa in questo periodo."))
    for p in processi:
        if p.pk not in passi:
            continue
        ordine = list(ordine_dei_passi(p.bpmn))
        suoi = sorted(passi[p.pk].items(), key=lambda v: ordine.index(v[0]) if v[0] in ordine else len(ordine))
        lento = max(suoi, key=lambda v: _mediana(v[1]))[0]
        foglio.sezione(p.nome, spazio=min(60 + 18 * len(suoi) + 60, 400))
        voci = [(nomi[p.pk, c], _mediana(tempi).total_seconds(), durata(_mediana(tempi)), "c2" if c == lento and len(suoi) > 1 else "") for c, tempi in suoi]
        foglio.grafico(lambda larghezza, voci=voci: Barre(t("Tempo tipico di ogni passaggio, in arancione il più lento"), voci, larghezza))
        foglio.tabella([t("Passaggio"), *colonne], [riga(nomi[p.pk, c], tempi) for c, tempi in suoi], [40, 12, 16, 16, 16])
    return foglio.crea(), t("Tempi delle procedure")


def ferme(utente, scelte):
    soglia = scelte["giorni"]
    foglio = Foglio(t("Attività ferme"), utente, filtri=[
        (t("Ferme da più di"), f"{soglia} {unita('giorni', soglia)}"), (t("Procedura"), scelte["processo"] and scelte["processo"].nome)], orizzontale=True)
    aperte = Attivita.objects.aperte().select_related("richiesta__processo", "richiesta__richiedente", "ruolo", "assegnata_a").defer(
        "dati", "richiesta__moduli", "richiesta__flusso", "richiesta__dati").order_by("creata")
    if scelte["processo"]:
        aperte = aperte.filter(richiesta__processo=scelte["processo"])
    aperte = list(aperte)
    vecchie = [a for a in aperte if a.giorni > soglia]
    orfane = set(Attivita.objects.senza_persona().values_list("pk", flat=True))
    da_assegnare = [a for a in aperte if a.pk in orfane]
    foglio.indicatori([
        (t("Ferme"), len(vecchie), _percento(len(vecchie), len(aperte)) and t("{percento} di quelle aperte", percento=_percento(len(vecchie), len(aperte))), "errore" if vecchie else "bene"),
        (t("Attività aperte"), len(aperte), t("adesso"), ""), (t("La più vecchia"), f"{aperte[0].giorni} {unita('giorni', aperte[0].giorni)}" if aperte else "–", "", ""),
        (t("Da assegnare"), len(da_assegnare), t("nessuno può svolgerle"), "errore" if da_assegnare else "")])
    if vecchie:
        dove, chi = defaultdict(int), defaultdict(int)
        for a in vecchie:
            dove[a.nome] += 1
            chi[a.in_attesa_di()] += 1
        foglio.affianca(lambda larghezza: Barre(t("In quali passaggi"), _prime(dove), larghezza), lambda larghezza: Barre(t("In attesa di chi"), _prime(chi), larghezza))
    colonne = [(t("N."), True), t("Richiesta"), t("Procedura"), t("Richiedente"), t("Attività"), t("In attesa di"), t("Arrivata il"), t("Da quanto")]
    pesi = [5, 24, 17, 14, 20, 17, 9, 10]

    def righe(elenco):
        return [[a.richiesta_id, a.richiesta.titolo or "–", a.richiesta.processo.nome, nome_di(a.richiesta.richiedente), a.nome, a.in_attesa_di(),
                 _il(a.creata), _da_giorni(a.giorni)] for a in elenco]
    foglio.sezione(t("Ferme, dalla più vecchia"))
    foglio.tabella(colonne, righe(_tagliate(foglio, vecchie)), pesi, vuota=t("Nessuna attività ferma da così tanto tempo."))
    if da_assegnare:
        foglio.sezione(t("Da assegnare"), t("Nessuno può svolgerle finché un amministratore non sceglie una persona, qualunque sia il tempo passato."))
        foglio.tabella(colonne, righe(_tagliate(foglio, da_assegnare)), pesi)
    return foglio.crea(), t("Attività ferme")


def _prime(conti, quante=8):
    righe = sorted(conti.items(), key=lambda v: (-v[1], v[0]))
    if len(righe) > quante:
        altre = righe[quante - 1:]
        return [(n, q, str(q), "") for n, q in righe[:quante - 1]] + [(t("Altri {quanti}", quanti=len(altre)), sum(q for _, q in altre), str(sum(q for _, q in altre)), "altre")]
    return [(n, q, str(q), "") for n, q in righe]


def carico(utente, scelte):
    foglio = Foglio(t("Carico di lavoro"), utente, filtri=[(t("Svolte"), _periodo(scelte)), (t("Procedura"), scelte["processo"] and scelte["processo"].nome)])
    aperte = Attivita.objects.aperte().select_related("ruolo", "assegnata_a").defer("dati").order_by("creata")
    svolte = _nel_periodo(Attivita.objects.exclude(completata_il=None).filter(superata_da=None), "completata_il", scelte).order_by()
    if scelte["processo"]:
        aperte, svolte = aperte.filter(richiesta__processo=scelte["processo"]), svolte.filter(richiesta__processo=scelte["processo"])
    aperte = list(aperte)
    in_mano, tempi, di_gruppo, svolte_gruppo = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(int)
    for a in aperte:
        if a.assegnata_a_id:
            in_mano[a.assegnata_a_id].append(a.giorni)
        elif a.ruolo_id:
            di_gruppo[a.ruolo_id].append(a.giorni)
    for persona, ruolo, creata, fine in svolte.values_list("completata_da", "ruolo", "creata", "completata_il"):
        tempi[persona].append(fine - creata)
        svolte_gruppo[ruolo] += 1
    persone = sorted(get_user_model().objects.filter(Q(is_active=True, groups__isnull=False) | Q(pk__in={*in_mano, *tempi} - {None})).distinct(),
                     key=lambda p: (-len(in_mano[p.pk]), -len(tempi[p.pk]), nome_di(p).casefold()))
    libere = sum(len(v) for v in di_gruppo.values())
    foglio.indicatori([
        (t("In carico a qualcuno"), sum(len(v) for v in in_mano.values()), t("adesso"), ""), (t("Da prendere in carico"), libere, t("adesso"), ""),
        (t("Senza nessuno"), (senza := sum(not a.assegnata_a_id and not a.ruolo_id for a in aperte)), t("da assegnare"), "errore" if senza else ""),
        (t("Svolte"), sum(len(v) for v in tempi.values()), t("nel periodo"), "")])
    in_testa = [(nome_di(p), len(in_mano[p.pk]), str(len(in_mano[p.pk])), "") for p in persone if in_mano[p.pk]][:10]
    piu_svolte = sorted(((nome_di(p), len(tempi[p.pk]), str(len(tempi[p.pk])), "") for p in persone if tempi[p.pk]), key=lambda v: -v[1])[:10]
    foglio.affianca(lambda larghezza: Barre(t("In carico adesso"), in_testa, larghezza), lambda larghezza: Barre(t("Svolte nel periodo"), piu_svolte, larghezza))
    foglio.sezione(t("Persone"), t("Il tempo va da quando l'attività arriva a quando viene completata: comprende l'attesa prima di prenderla in carico."))
    foglio.tabella([t("Persona"), (t("In carico"), True), (t("Da più di {giorni} giorni", giorni=GIORNI_RITARDO), True), (t("Svolte"), True), (t("Tempo tipico"), True), (t("Tempo medio"), True)], [
        [nome_di(p) + ("" if p.is_active else f" ({t('non attivo')})"), len(in_mano[p.pk]), sum(g > GIORNI_RITARDO for g in in_mano[p.pk]), len(tempi[p.pk]),
         durata(_mediana(tempi[p.pk])), durata(_media(tempi[p.pk]))] for p in persone], [34, 12, 15, 11, 14, 14], vuota=t("Nessuna persona."))
    gruppi = [g for g in Group.objects.order_by("name").prefetch_related("user_set") if g.pk in di_gruppo or g.pk in svolte_gruppo]
    foglio.sezione(t("Gruppi"), t("Solo i gruppi che hanno attività aperte o svolte. «Da prendere» sono quelle che nessuno ha ancora in carico."))
    foglio.tabella([t("Gruppo"), (t("Persone attive"), True), (t("Da prendere"), True), (t("Da più di {giorni} giorni", giorni=GIORNI_RITARDO), True), (t("Svolte"), True)], [
        [g.name, sum(p.is_active for p in g.user_set.all()), len(di_gruppo[g.pk]), sum(x > GIORNI_RITARDO for x in di_gruppo[g.pk]), svolte_gruppo[g.pk]] for g in gruppi],
        [40, 15, 15, 17, 13], vuota=t("Nessun gruppo."))
    return foglio.crea(), t("Carico di lavoro")


def ordine_dei_passi(bpmn):
    """I codici delle attività nell'ordine in cui si incontrano seguendo le frecce dall'inizio."""
    radice = etree.fromstring(bpmn.encode(), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, encoding="utf-8"))
    frecce, compiti = defaultdict(list), nomi_compiti(bpmn)
    for f in radice.iter(f"{BPMN}sequenceFlow"):
        frecce[f.get("sourceRef")].append(f.get("targetRef"))
    coda, visti = [e.get("id") for e in radice.iter(f"{BPMN}startEvent")], []
    while coda:
        codice = coda.pop(0)
        if codice not in visti:
            visti.append(codice)
            coda += frecce[codice]
    return {c: compiti[c] for c in [*visti, *compiti] if c in compiti}


def _corsie(bpmn):
    radice = etree.fromstring(bpmn.encode(), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, encoding="utf-8"))
    return {(n.text or "").strip(): corsia.get("name") or "" for corsia in radice.iter(f"{BPMN}lane") for n in corsia.iterfind(f"{BPMN}flowNodeRef")}


def scheda_procedura(utente, scelte):
    p = scelte["processo"]
    versione = p.versioni.first()
    foglio = Foglio(p.nome, utente, p.descrizione or t("Scheda della procedura"))
    passi, corsie, voci, schede = ordine_dei_passi(p.bpmn), _corsie(p.bpmn), voci_dati(p.moduli), p.moduli.get("attivita", {})
    foglio.dati([
        (t("Stato"), t("Attiva: si possono avviare nuove richieste") if p.attivo else t("Non attiva: non si possono avviare nuove richieste")),
        (t("Chi può avviarla"), p.ruolo_avvio.name),
        (t("Versione pubblicata"), t("{numero}, del {quando}", numero=versione.numero, quando=_il(versione.pubblicata_il)) + (
            f" ({nome_di(versione.pubblicata_da)})" if versione.pubblicata_da_id else "") if versione else "–"),
        (t("Richieste in corso"), str(p.richieste.filter(stato=Richiesta.Stato.IN_CORSO).count()))])

    def etichetta(nome):
        return voci.get(nome, {"etichetta": nome})["etichetta"]

    def a_chi(codice):
        """Chi la svolge e, se non è il ruolo della corsia, il testo breve per il disegno."""
        scheda, corsia = schede.get(codice, {}), corsie.get(codice, "")
        if scheda.get("al_richiedente"):
            return t("Chi ha avviato la richiesta"), "" if corsia == p.ruolo_avvio.name else t("Richiedente")
        if "assegnata_a_variabile" in scheda:
            return (testo := t("Variabile «{nome}»", nome=etichetta(scheda["assegnata_a_variabile"]))), testo
        if trovato := scelto(scheda):
            return (t("Gruppo «{nome}»", nome=trovato[2]) if trovato[0] == "assegnata_a_gruppo" else trovato[2]), "" if trovato[2] == corsia else trovato[2]
        return t("Gruppo «{nome}»", nome=corsia), ""

    def regole(scheda):
        righe = [t("Non può svolgerla chi ha avviato la richiesta.")] if scheda.get("non_richiedente") else []
        righe += [t("Non può svolgerla chi ha svolto «{nome}».", nome=passi[c]) for c in scheda.get("diverso_da", []) if c in passi]
        return "\n".join(righe + ([t("Qui la richiesta si può annullare.")] if scheda.get("annullabile") else []))

    chi = {c: a_chi(c) for c in passi}
    foglio.sezione(t("Passaggi"))
    foglio.tabella([(t("N."), True), t("Passaggio"), t("Chi lo svolge"), t("Regole")],
                   [[i, nome, chi[c][0], regole(schede.get(c, {}))] for i, (c, nome) in enumerate(passi.items(), 1)], [5, 32, 30, 33])
    if parametri := p.moduli.get("parametri"):
        valori = p.valori_parametri()
        foglio.sezione(t("Valori da impostare"))
        foglio.dati([(v["etichetta"], leggibile(v, valori.get(v["nome"]))) for v in parametri])
    if scelte["campi"]:
        for c, nome in passi.items():
            campi = [v for v in schede.get(c, {}).get("campi", []) if v["tipo"] not in ("titolo", "testo_fisso")]
            variabili = schede.get(c, {}).get("variabili", [])
            foglio.sezione(t("Modulo di «{nome}»", nome=nome))
            foglio.tabella([t("Campo"), t("Tipo"), t("Obbligatorio"), t("Note")], [_riga_campo(v, etichetta) for v in campi], [32, 20, 15, 33],
                           vuota=t("Nessun campo da compilare."))
            if variabili:
                foglio.testo(t("Memorizza le variabili: {nomi}.", nomi=", ".join(v.get("etichetta") or v["nome"] for v in variabili)))
    if scelte["messaggi"]:
        _documenti_ed_email(foglio, p, passi, etichetta)
    foglio.disegno(t("Disegno della procedura"), p.bpmn, t("Sotto un passaggio, chi lo svolge quando non è il gruppo della corsia."), chi={c: breve_ for c, (_, breve_) in chi.items() if breve_})
    return foglio.crea(), t("Scheda di {nome}", nome=p.nome)


def _riga_campo(voce, etichetta):
    note = []
    if voce.get("formula"):
        note.append(t("Calcolato: {formula}", formula=voce["formula"]))
    if voce["tipo"] == "scelta":
        note.append(", ".join(str(nome) for _, nome in voce.get("scelte", [])))
    if voce["tipo"] == "lista":
        note.append(t("Valori dall'elenco «{elenco}»", elenco=voce.get("elenco", "")))
    if voce["tipo"] == "tabella":
        note.append(t("Colonne: {colonne}", colonne=", ".join(c["etichetta"] for c in voce.get("colonne", []))))
    if voce.get("aiuto"):
        note.append(voce["aiuto"])
    regola = voce.get("obbligatorio_se")
    obbligatorio = t("Se «{campo}» ha certi valori", campo=etichetta(regola["campo"])) if isinstance(regola, dict) and "campo" in regola else t("Sì") if voce.get("obbligatorio") else t("No")
    return [voce["etichetta"], str(TIPI.get(voce["tipo"], voce["tipo"])), obbligatorio, "\n".join(note)]


def _documenti_ed_email(foglio, p, passi, etichetta):
    documenti, email = p.moduli.get("documenti", []), p.moduli.get("email", [])
    if documenti:
        foglio.sezione(t("Documenti"))
        foglio.tabella([t("Documento"), t("Si crea dopo")], [[d["titolo"], passi.get(d["dopo"], d["dopo"]) + (
            " " + t("(solo in certi casi)") if d.get("solo_se") else "")] for d in documenti], [1, 1])

    def quando(e):
        passo = passi.get(e.get("attivita"), t("ogni passaggio"))
        return {"completata": t("Al termine di «{passo}»", passo=passo), "attivata": t("Quando arriva «{passo}»", passo=passo),
                "conclusa": t("Quando la richiesta si conclude"), "annullata": t("Quando la richiesta viene annullata")}[e["quando"]] + (
                    " " + t("(solo in certi casi)") if e.get("solo_se") else "")

    def a_chi(a):
        tipo, _, resto = a.partition(":")
        return {"richiedente": t("il richiedente"), "incaricato": t("chi deve svolgerla"), "svolta": t("chi ha svolto «{passo}»", passo=passi.get(resto, resto)),
                "ruolo": t("il gruppo «{nome}»", nome=resto), "campo": t("il campo «{nome}»", nome=etichetta(resto))}.get(tipo, a)
    if email:
        foglio.sezione(t("Email"))
        foglio.tabella([t("Email"), t("Quando parte"), t("A chi")], [[e["titolo"], quando(e), ", ".join(map(a_chi, e["a"]))] for e in email], [30, 40, 30])


def registro(utente, scelte):
    foglio = Foglio(t("Registro degli interventi"), utente, filtri=[(t("Periodo"), _periodo(scelte)), (t("Procedura"), scelte["processo"] and scelte["processo"].nome)], orizzontale=True)
    interventi = _nel_periodo(Intervento.objects.all(), "quando", scelte).select_related("richiesta", "attivita__richiesta", "autore").order_by("-quando", "-pk")
    affidate = _nel_periodo(Attivita.objects.exclude(assegnata_da=None), "creata", scelte).select_related(
        "richiesta", "assegnata_da", "assegnata_a", "completata_da").defer("dati").order_by("-creata", "-pk")
    if scelte["processo"]:
        interventi, affidate = interventi.filter(richiesta__processo=scelte["processo"]), affidate.filter(richiesta__processo=scelte["processo"])
    interventi, affidate = list(interventi), list(affidate)
    tipi = Intervento.Tipo
    foglio.testo(t("Tutto ciò che gli amministratori hanno cambiato fuori dal percorso normale delle richieste."))
    foglio.indicatori([(nome, sum(i.tipo == tipo for i in interventi), t("nel periodo"), "") for tipo, nome in (
        (tipi.RITORNO, t("Ritorni a un passaggio")), (tipi.CORREZIONE, t("Correzioni dei dati")), (tipi.ALLEGATI, t("Cambi agli allegati")))] + [
        (t("Attività affidate"), len(affidate), t("{quante} forzando una regola", quante=sum(bool(a.regola_ignorata) for a in affidate)), "")])
    foglio.sezione(t("Interventi"))
    foglio.tabella([t("Quando"), (t("N."), True), t("Richiesta"), t("Intervento"), t("Amministratore"), t("Motivo"), t("Che cosa è cambiato")], [
        [_il_ora(i.quando), i.richiesta_id, i.richiesta.titolo or "–", _titolo_intervento(i), nome_di(i.autore), i.motivo, "\n".join(([i.avviso] if i.avviso else []) + _testo_cambi(i))]
        for i in _tagliate(foglio, interventi)], [11, 5, 18, 18, 13, 16, 27], vuota=t("Nessun intervento in questo periodo."))
    foglio.sezione(t("Attività affidate da un amministratore"), t("In base al giorno in cui l'attività è arrivata. Resta registrata l'ultima assegnazione."))
    foglio.tabella([t("Arrivata il"), (t("N."), True), t("Richiesta"), t("Attività"), t("Affidata a"), t("Affidata da"), t("Regola forzata")], [
        [_il_ora(a.creata), a.richiesta_id, a.richiesta.titolo or "–", a.nome, nome_di(a.completata_da or a.assegnata_a) if a.completata_da_id or a.assegnata_a_id else "–", nome_di(a.assegnata_da), a.regola_ignorata]
        for a in _tagliate(foglio, affidate)], [11, 5, 20, 20, 15, 15, 22], vuota=t("Nessuna attività affidata in questo periodo."))
    return foglio.crea(), t("Registro degli interventi")


def persone_e_gruppi(utente, scelte):
    gruppo = scelte["gruppo"]
    foglio = Foglio(t("Persone e gruppi"), utente, filtri=[(t("Gruppo"), gruppo and gruppo.name), (t("Utenti"), t("anche non attivi") if scelte["inattivi"] else t("attivi"))], orizzontale=True)
    persone = get_user_model().objects.prefetch_related("groups").order_by("last_name", "first_name", "username")
    if not scelte["inattivi"]:
        persone = persone.filter(is_active=True)
    if gruppo:
        persone = persone.filter(groups=gruppo)
    persone, gruppi = list(persone), list(Group.objects.filter(pk=gruppo.pk) if gruppo else Group.objects.order_by("name"))
    membri = {g.pk: [p for p in persone if g in p.groups.all()] for g in gruppi}
    vuoti = sum(not any(p.is_active for p in m) for m in membri.values())
    foglio.indicatori([
        (t("Persone"), len(persone), "", ""), (t("Gruppi"), len(gruppi), "", ""), (t("Gruppi senza persone attive"), vuoti, "", "errore" if vuoti else ""),
        (t("Entrano in amministrazione"), sum(p.is_staff and p.is_active for p in persone), "", "")])
    foglio.sezione(t("Gruppi"))
    foglio.tabella([t("Gruppo"), (t("Persone"), True), t("Chi ne fa parte")], [
        [g.name, len(membri[g.pk]), ", ".join(nome_di(p) + ("" if p.is_active else f" ({t('non attivo')})") for p in membri[g.pk]) or "–"] for g in gruppi], [28, 9, 63], vuota=t("Nessun gruppo."))
    foglio.sezione(t("Persone"))
    foglio.tabella([t("Persona"), t("Nome utente"), t("Email"), t("Gruppi"), t("Amministrazione"), t("Ultimo accesso"), t("Stato")], [
        [nome_di(p), p.username, p.email, ", ".join(sorted(g.name for g in p.groups.all())), t("Tutti i permessi") if p.is_superuser else t("Sì") if p.is_staff else "",
         _il_ora(p.last_login) or t("mai"), Stato(t("Attivo"), "bene") if p.is_active else Stato(t("Non attivo"), "altre")] for p in _tagliate(foglio, persone)],
        [18, 15, 22, 28, 13, 12, 10], vuota=t("Nessuna persona."))
    return foglio.crea(), t("Persone e gruppi")


def tabella_pdf(prospetto):
    """La pagina «Tabelle» com'è adesso, con i campi scelti."""
    p, scelte = prospetto, prospetto.scelte[:MASSIME_COLONNE]
    vista = {prospetti.RICHIESTE: t("Richieste"), prospetti.TUTTE: t("Attività¦plurale")}.get(p.vista) or p.definizioni.passi[p.vista]
    foglio = Foglio(p.processo.nome, p.utente, vista, [
        (t("Stato"), str(dict(p.stati).get(p.stato, ""))), (t("Avviate") if p.vista == prospetti.RICHIESTE else t("Arrivate"), _periodo({"dal": p.dal, "al": p.al})),
        (t("Contiene"), p.cerca), (t("In ordine di"), p.ordine.etichetta if p.ordine else "")], orizzontale=True, grande=len(scelte) > 10)
    if len(p.scelte) > MASSIME_COLONNE:
        foglio.avviso(t("I campi scelti sono {quanti}: qui ci sono i primi {massimo}. In Excel ci sono tutti.", quanti=len(p.scelte), massimo=MASSIME_COLONNE))
    righe = p.righe()
    foglio.sezione(t("Righe: {quante}", quante=len(righe)))
    foglio.tabella([(c.etichetta, c.tipo in prospetti.A_DESTRA) for c in scelte],
                   [[prospetti.testo(c, v) for c, v in zip(scelte, valori)] for _, valori in _tagliate(foglio, righe)], corpo=8 if len(scelte) < 8 else 7)
    return foglio.crea(), f"{p.processo.nome} - {vista}"


# --- catalogo

class Voce(NamedTuple):
    codice: str
    nome: Any
    descrizione: Any
    filtri: type
    crea: Any
    icona: str  # il tracciato di un disegno di 24 per 24
    permessi: tuple = ()  # ne basta uno; senza, è per tutti

    def permessa(self, utente):
        return not self.permessi or any(utente.has_perm(p) for p in self.permessi)


GESTIONE = ("processi.change_richiesta",)
CATALOGO = [
    (tl("Le tue richieste e attività"), [
        Voce("fascicolo", tl("Fascicolo di una richiesta"), tl("Tutto ciò che riguarda una richiesta: dati, immagini, storico, il punto sul disegno e, in fondo, i documenti."),
             FiltriFascicolo, fascicolo, "M3 6h6l2 2h10v11H3zM7 12h10M7 15.5h7"),
        Voce("elenco", tl("Elenco delle richieste"), tl("Una riga per richiesta, con stato, chi deve agire e durata. Si sceglie per procedura, stato e periodo."),
             FiltriElenco, elenco_richieste, "M8 6h12M8 12h12M8 18h12M3.5 6h.01M3.5 12h.01M3.5 18h.01"),
        Voce("attivita", tl("Attività di una persona"), tl("Che cosa c'è in carico, che cosa si può prendere e che cosa è stato svolto nel periodo."),
             FiltriAttivita, attivita_di, "M9 11l3 3 8-8M20 12v7H4V5h10"),
        Voce("riepilogo", tl("Riepilogo con grafici"), tl("Quante richieste sono state avviate e concluse, mese per mese, per stato e per procedura."),
             FiltriRiepilogo, riepilogo, "M4 20V4M4 20h16M8 16v-5M12 16V7M16 16v-3")]),
    (tl("Per chi amministra"), [
        Voce("tempi", tl("Tempi delle procedure"), tl("Quanto dura ogni procedura e quanto tempo prende ogni passaggio, con il più lento in evidenza."),
             FiltriRiepilogo, tempi_medi, "M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3.5 2", GESTIONE),
        Voce("ferme", tl("Attività ferme"), tl("Che cosa aspetta da troppo tempo, in quale passaggio e chi dovrebbe occuparsene."),
             FiltriFerme, ferme, "M12 4l9.5 16h-19zM12 10v4.5M12 17.2h.01", GESTIONE),
        Voce("carico", tl("Carico di lavoro"), tl("Per ogni persona e gruppo: attività in carico, da prendere, svolte e tempi."),
             FiltriRiepilogo, carico, "M9 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM2.5 20a6.5 6.5 0 0113 0M16 4.3a3.5 3.5 0 010 6.4M18 14.2a6.5 6.5 0 013.5 5.8", GESTIONE),
        Voce("procedura", tl("Scheda di una procedura"), tl("Il disegno, chi svolge ogni passaggio, i campi dei moduli, i documenti e le email."),
             FiltriScheda, scheda_procedura, "M3 9h6v6H3zM15 3h6v6h-6zM15 15h6v6h-6zM9 12h3M12 6v12M12 6h3M12 18h3", (*GESTIONE, "processi.change_processo")),
        Voce("interventi", tl("Registro degli interventi"), tl("Che cosa hanno cambiato gli amministratori: ritorni, correzioni, allegati e assegnazioni."),
             FiltriRiepilogo, registro, "M4 20h4L19 9l-4-4L4 16zM13 7l4 4", GESTIONE),
        Voce("persone", tl("Persone e gruppi"), tl("Gli utenti, i gruppi di cui fanno parte e l'ultimo accesso."),
             FiltriPersone, persone_e_gruppi, "M4 5h16v14H4zM9 12.2a2 2 0 100-4 2 2 0 000 4zM6 16.5a3 3 0 016 0M14.5 9.5h3M14.5 13h3", ("auth.view_user",))]),
]


def disponibili(utente):
    gruppi = [(nome, [v for v in voci if v.permessa(utente)]) for nome, voci in CATALOGO]
    return [(nome, voci) for nome, voci in gruppi if voci]


def _voce(utente, codice):
    trovata = next((v for _, voci in CATALOGO for v in voci if v.codice == codice), None)
    if trovata is None:
        raise Http404
    if not trovata.permessa(utente):
        raise PermissionDenied
    return trovata


def _filtri(request, voce):
    """`f` nell'indirizzo dice che il modulo è stato inviato: solo allora una casella assente vuol dire «no»."""
    dati = request.GET.copy()
    if "f" not in dati:
        dati = QueryDict(mutable=True)
        dati.update(voce.filtri.iniziali(request.user) | request.GET.dict() | {"f": "1"})
    return voce.filtri(dati, request.user)


@require_GET
def pagina(request):
    return render(request, "processi/report.html", {"gruppi": disponibili(request.user)})


@require_GET
def scelta(request, codice):
    voce = _voce(request.user, codice)
    modulo = _filtri(request, voce)
    manca = next((n for n, c in modulo.fields.items() if c.required and not modulo.data.get(n)), None)
    if manca and "f" not in request.GET:  # la prima volta non è un errore: si deve ancora scegliere
        modulo.is_bound = False
        modulo.initial = {n: modulo.data.get(n) == "on" if isinstance(c, forms.BooleanField) else modulo.data.get(n) for n, c in modulo.fields.items()}
    pronto = modulo.is_bound and modulo.is_valid()
    return render(request, "processi/report_scelta.html", {
        "voce": voce, "modulo": modulo, "pronto": pronto, "indirizzo": modulo.data.urlencode(), "caselle": [c for c in modulo if isinstance(c.field, forms.BooleanField)],
        "campi": [c for c in modulo if not isinstance(c.field, forms.BooleanField)], "con_periodo": "dal" in modulo.fields})


def _risposta(request, pdf, nome):
    risposta = HttpResponse(pdf, content_type="application/pdf")
    risposta["Content-Disposition"] = content_disposition_header("scarica" in request.GET, f"{get_valid_filename(nome)}_{timezone.localdate():%Y-%m-%d}.pdf")
    risposta["Cache-Control"] = "private, no-store"  # può contenere dati personali: non resta nel computer di chi guarda
    return risposta


@require_GET
@xframe_options_sameorigin
def pdf(request, codice):
    voce = _voce(request.user, codice)
    modulo = _filtri(request, voce)
    if not modulo.is_valid():
        return HttpResponse(" ".join(strip_tags(e) for errori in modulo.errors.values() for e in errori), status=400, content_type="text/plain; charset=utf-8")
    return _risposta(request, *voce.crea(request.user, modulo.cleaned_data))


@require_GET
def tabella(request):
    prospetto = prospetti.Prospetto(request)
    if prospetto.processo is None:
        return render(request, "processi/prospetto.html", {"prospetto": prospetto})
    return _risposta(request, *tabella_pdf(prospetto))
