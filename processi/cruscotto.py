"""I grafici e i collegamenti rapidi della Dashboard, e i filtri con cui si aprono gli elenchi."""

from datetime import date, timedelta
from math import cos, pi, sin

from django.db.models import Count
from django.db.models.functions import TruncMonth
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as scrivi_data
from django.utils.http import urlencode

from . import lingue
from .lingue import t, tl
from .models import Attivita, Processo, Richiesta

PASSI_NEL_GRAFICO = 7
FETTE = 5  # i colori che restano distinti anche per chi li vede male; il resto diventa «Altre»
MESI = 6
AVVII = 6
GIORNI_FERMA = 7
STATI = {"in_corso": tl("In corso"), "conclusa": tl("Concluse"), "annullata": tl("Annullate")}


def _elenco(**filtri):
    return f"{reverse('richieste')}?{urlencode({'vista': 'tutte', **filtri})}"


def torta(titolo, voci):
    """Le fette di una torta di raggio 50, in senso orario dall'alto. `voci`: dizionari con nome, n, colore e, se si apre, url."""
    voci = [v for v in voci if v["n"]]
    totale, inizio, fette = sum(v["n"] for v in voci), 0, []
    for voce in voci:
        fine = inizio + voce["n"]
        (x1, y1), (x2, y2) = ((50 * sin(2 * pi * q / totale), -50 * cos(2 * pi * q / totale)) for q in (inizio, fine))
        fette.append({**voce, "percento": max(round(100 * voce["n"] / totale), 1),
                      "tracciato": "" if len(voci) == 1 else  # un giro intero non si disegna con un arco
                      f"M0 0L{x1:.3f} {y1:.3f}A50 50 0 {int(2 * voce['n'] > totale)} 1 {x2:.3f} {y2:.3f}Z"})
        inizio = fine
    return {"titolo": titolo, "fette": fette, "totale": totale}


def per_stato(visibili):
    quante = dict(visibili.order_by().values_list("stato").annotate(Count("pk")))
    return torta(t("Richieste per stato"), [
        {"nome": nome, "n": quante.get(stato, 0), "colore": stato, "url": _elenco(stato=stato)} for stato, nome in STATI.items()])


def per_processo(visibili):
    righe = list(visibili.order_by().values("processo", "processo__nome").annotate(n=Count("pk")).order_by("-n", "processo"))
    prime = righe if len(righe) <= FETTE else righe[:FETTE - 1]
    altre = righe[len(prime):]
    # In ordine di processo, non di quantità: così i colori non si scambiano quando cambiano i numeri.
    voci = [{"nome": r["processo__nome"], "n": r["n"], "colore": f"c{i}", "url": _elenco(processo=r["processo"])}
            for i, r in enumerate(sorted(prime, key=lambda r: r["processo"]), 1)]
    if altre:
        voci.append({"nome": t("Altre {quante} procedure", quante=len(altre)), "n": sum(r["n"] for r in altre), "colore": "altre"})
    return torta(t("Richieste per procedura"), voci)


def _nome_mese(mese, forma):
    nome = scrivi_data(mese, forma)
    return nome.lower() if lingue.adesso().formati["mesi_minuscoli"] else nome


def per_mese(visibili):
    """Quante richieste sono state avviate negli ultimi mesi, compreso questo."""
    mesi = [timezone.localdate().replace(day=1)]
    while len(mesi) < MESI:
        mesi.insert(0, (mesi[0] - timedelta(days=1)).replace(day=1))
    quante = {quando.date(): n for quando, n in visibili.order_by().filter(
        creata__date__gte=mesi[0]).annotate(mese=TruncMonth("creata")).values_list("mese").annotate(Count("pk"))}
    massimo = max(quante.values(), default=0)
    return massimo and [{"nome": _nome_mese(m, "M"), "esteso": _nome_mese(m, "F Y"), "n": quante.get(m, 0),
                         "altezza": round(100 * quante.get(m, 0) / massimo), "url": _elenco(mese=f"{m:%Y-%m}")} for m in mesi]


def dove_sono(visibili):
    ferme = list(Attivita.objects.aperte().filter(richiesta__in=visibili.values("pk")).values("nome").annotate(
        n=Count("pk")).order_by("-n", "nome"))
    if len(ferme) > PASSI_NEL_GRAFICO:
        altre = ferme[PASSI_NEL_GRAFICO - 1:]
        ferme = ferme[:PASSI_NEL_GRAFICO - 1] + [{"altre": len(altre), "n": sum(f["n"] for f in altre)}]
    return ferme


def _ferme():
    """Le attività aperte che aspettano da troppo."""
    return Attivita.objects.aperte().filter(creata__date__lt=timezone.localdate() - timedelta(days=GIORNI_FERMA))


def avviabili(utente):
    return Processo.objects.filter(attivo=True, ruolo_avvio__in=utente.groups.all())


def collegamenti(utente):
    """I collegamenti rapidi, solo verso pagine che la persona può aprire: prima quelli di tutti, poi quelli di chi amministra."""
    puo = utente.has_perm
    tutti = [(t("Le mie richieste"), reverse("richieste"), None),
             (t("Tutte quelle in corso"), _elenco(stato="in_corso"), None),
             (t("Tabelle ed Excel"), reverse("tabelle"), None),
             (t("Report e stampe"), reverse("report"), None)]
    gestione = []
    if puo("processi.view_richiesta"):
        gestione.append((t("Richieste ferme da oltre 7 giorni"), _elenco(ferme=1), _ferme().values("richiesta").distinct().count()))
    if puo("processi.change_processo"):
        gestione.append((t("Progettazione"), reverse("progettazione"), None))
    if utente.is_staff:
        for permesso, nome, indirizzo in (
                ("auth.change_user", tl("Utenti e ruoli"), "admin:auth_user_changelist"),
                ("processi.change_elenco", tl("Elenchi di valori"), "admin:processi_elenco_changelist"),
                ("processi.view_email", tl("Email inviate"), "admin:processi_email_changelist")):
            if puo(permesso):
                gestione.append((nome, reverse(indirizzo), None))
        gestione.append((t("Tutta l'amministrazione"), reverse("admin:index"), None))
    return {"tutti": tutti, "gestione": gestione}


def filtra(elenco, scelte, utente):
    """Applica i filtri dell'indirizzo. Restituisce l'elenco e i filtri attivi: (parametro, valore, etichetta, testo)."""
    attivi = []
    if attesa := scelte.get("attesa", ""):
        elenco = elenco.filter(pk__in=Attivita.objects.aperte().filter(nome=attesa).values("richiesta"))
        attivi.append(("attesa", attesa, t("In attesa di"), attesa))
    if (stato := scelte.get("stato", "")) in STATI:
        elenco = elenco.filter(stato=stato)
        attivi.append(("stato", stato, t("Stato"), STATI[stato]))
    numero = scelte.get("processo", "")
    if numero.isascii() and numero.isdigit() and len(numero) < 18:
        elenco = elenco.filter(processo=int(numero))
        # Il nome solo se chi guarda può vedere almeno una delle sue richieste: gli altri processi non si rivelano.
        nome = Richiesta.objects.visibili_a(utente).filter(processo=int(numero)).order_by().values_list("processo__nome", flat=True).first() or numero
        attivi.append(("processo", numero, t("Procedura"), nome))
    try:
        mese = date.fromisoformat(f"{scelte.get('mese', '')}-01")
    except ValueError:
        pass
    else:
        elenco = elenco.filter(creata__year=mese.year, creata__month=mese.month)
        attivi.append(("mese", f"{mese:%Y-%m}", t("Avviate a"), _nome_mese(mese, "F Y")))
    if scelte.get("ferme"):
        elenco = elenco.filter(pk__in=_ferme().values("richiesta"))
        attivi.append(("ferme", "1", t("Ferme"), t("da oltre 7 giorni")))
    return elenco, attivi


def grafici(utente):
    visibili = Richiesta.objects.visibili_a(utente)
    return {"stati": per_stato(visibili), "processi": per_processo(visibili), "mesi": per_mese(visibili),
            "ferme": dove_sono(visibili.filter(stato=Richiesta.Stato.IN_CORSO))}
