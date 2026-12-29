"""Le lingue in Amministrazione: elenco, formati, testi, importazione ed esportazione. Solo per l'amministratore."""

import json
from datetime import datetime
from functools import wraps
from hashlib import sha256

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.dateformat import format as scrivi_data
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import lingue
from .lingue import LinguaNonValida, t, tl

PER_PAGINA = 25
FILE_MAX = 5 * 1024 * 1024
PARTI = {"pagine": tl("Pagine"), "messaggi": tl("Messaggi e amministrazione"), "js": tl("Editor e moduli"), "pannello": tl("Pannello di controllo"),
         "comandi": tl("Finestra dei comandi"), "aiuto": tl("Aiuto"), "novita": tl("Novità delle versioni")}
MOSTRA = {"": tl("Tutti"), "mancanti": tl("Da tradurre"), "modificati": tl("Modificati qui")}
ESEMPIO = datetime(2026, 3, 7, 14, 5)
DATE_BREVI = ["d/m/Y", "m/d/Y", "Y-m-d", "d.m.Y", "d-m-Y", "j/n/Y", "d/m/y"]
DATE_LUNGHE = ["j F Y", "F j, Y", "j. F Y", r"j \d\e F \d\e Y", "Y F j"]
ORE = ["H:i", "g:i A", "H.i", r"H\hi"]


def amministratore(vista):
    @wraps(vista)
    def controllata(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return controllata


def _lingua(codice):
    trovata = lingue.lingua(codice)
    if trovata is None:
        raise Http404
    return trovata


def _mostra(request, modello, dati):
    return render(request, modello, {**admin.site.each_context(request), **dati})


class ModuloFormati(forms.Form):
    data_breve = forms.ChoiceField(label=tl("Data breve"))
    data_lunga = forms.ChoiceField(label=tl("Data per esteso"))
    ora = forms.ChoiceField(label=tl("Ora"))
    mesi_minuscoli = forms.BooleanField(label=tl("Nomi dei mesi con la minuscola"), required=False)
    decimali = forms.ChoiceField(label=tl("Segno dei decimali"), choices=[(",", tl("virgola: 0,50")), (".", tl("punto: 0.50"))])
    migliaia = forms.ChoiceField(label=tl("Segno delle migliaia"), required=False, choices=[
        (".", tl("punto: 1.000")), (",", tl("virgola: 1,000")), ("spazio", tl("spazio: 1 000")), ("'", tl("apostrofo: 1'000")), ("’", tl("apostrofo: 1’000")), ("", tl("nessuno: 1000"))])
    valuta = forms.CharField(label=tl("Valuta"), max_length=8, help_text=tl("Il simbolo o la sigla: €, $, CHF. Cambia solo come si scrive: gli importi non vengono convertiti."))
    valuta_prima = forms.BooleanField(label=tl("La valuta va prima del numero"), required=False)
    unita = forms.CharField(
        label=tl("Unità di misura"), required=False, widget=forms.Textarea(attrs={"rows": 12, "spellcheck": "false"}),
        help_text=tl("Una per riga: codice = scritta. Con la barra si dividono singolare e plurale, per esempio ore = ora|ore. Il codice resta nei moduli: "
                     "cambia solo la scritta, i numeri non vengono convertiti. Puoi aggiungere altre unità."))

    def __init__(self, *args, lingua, **kwargs):
        formati = lingua.formati
        super().__init__(*args, initial={
            **formati, "migliaia": "spazio" if formati["migliaia"] == " " else formati["migliaia"],
            "unita": "\n".join(f"{codice} = {scritta}" for codice, scritta in formati["unita"].items())}, **kwargs)
        for nome, proposti in (("data_breve", DATE_BREVI), ("data_lunga", DATE_LUNGHE), ("ora", ORE)):
            self.fields[nome].choices = [(f, scrivi_data(ESEMPIO, f)) for f in dict.fromkeys([*proposti, formati[nome]])]

    def clean_unita(self):
        unita = {}
        for riga in self.cleaned_data["unita"].splitlines():
            codice, uguale, scritta = riga.partition("=")
            if riga.strip():
                if not uguale:
                    raise forms.ValidationError(t("Riga non valida: «{riga}». Scrivi codice = scritta.", riga=riga[:60]))
                unita[codice.strip()] = scritta.strip()
        return unita

    def clean(self):
        puliti = super().clean()
        if not self.errors:
            puliti["migliaia"] = " " if puliti["migliaia"] == "spazio" else puliti["migliaia"]
            try:
                lingue.controlla_formati(puliti)
            except LinguaNonValida as errore:
                raise forms.ValidationError(str(errore)) from errore
        return puliti


@amministratore
@require_GET
def elenco(request):
    testi = lingue.tutti_i_testi()
    righe = []
    for x in lingue.tutte():
        mancano = 0 if x.codice == lingue.ITALIANO else sum(y not in x.testi for y in testi)
        righe.append({"lingua": x, "mancano": mancano, "percento": 100 * (len(testi) - mancano) // max(len(testi), 1),
                      "modificati": len(set(x.modifiche.get("testi") or {}) & set(testi)), "predefinita": x.codice == lingue.predefinita()})
    return _mostra(request, "admin/lingue.html", {"title": t("Lingue"), "righe": righe, "quanti": len(testi)})


@amministratore
@require_POST
def nuova(request):
    codice, nome = request.POST.get("codice", "").strip().lower(), request.POST.get("nome", "")
    try:
        if lingue.lingua(codice):
            raise LinguaNonValida("Questa lingua c'è già.")
        # Finché non è tradotta non si propone a chi usa il programma.
        lingue.salva(codice, nome=nome, attiva=False)
    except LinguaNonValida as errore:
        messages.error(request, str(errore))
        return redirect("lingue")
    messages.success(request, t("Lingua aggiunta. Traduci i testi, poi attivala dall'elenco: quelli che mancano si leggono in italiano."))
    return redirect("lingua", codice)


@amministratore
@require_POST
def importa(request):
    file = request.FILES.get("file")
    try:
        if file is None or file.size > FILE_MAX:
            raise LinguaNonValida("Scegli un file di lingua, al massimo di 5 MB.")
        importata, buoni, scartati, estranei = lingue.importa(file.read())
    except LinguaNonValida as errore:
        messages.error(request, str(errore))
        return redirect("lingue")
    messages.success(request, t("{nome}: importati {n} testi e i formati.", nome=importata.nome, n=buoni))
    if scartati:
        prime = " ".join(f"«{originale[:60]}»: {motivo}" for originale, motivo in scartati[:5])
        messages.warning(request, t("Testi scartati: {n}. Restano com'erano. {prime}", n=len(scartati), prime=prime))
    if estranei:
        messages.info(request, t("Testi che questa versione del programma non usa: {n}.", n=estranei))
    return redirect("lingua", importata.codice)


@amministratore
@require_GET
def esporta(request, codice):
    contenuto = json.dumps(lingue.da_esportare(_lingua(codice)), ensure_ascii=False, indent=1) + "\n"
    return HttpResponse(contenuto, content_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="myprocessmaker-{codice}.json"'})


@amministratore
@require_POST
def attiva(request, codice):
    si = request.POST.get("attiva") == "1"
    try:
        trovata = lingue.salva(_lingua(codice).codice, attiva=si)
        messages.success(request, t("{nome}: adesso si può scegliere.", nome=trovata.nome) if si else t("{nome}: non si può più scegliere. I testi restano.", nome=trovata.nome))
    except LinguaNonValida as errore:
        messages.error(request, str(errore))
    return redirect("lingue")


@amministratore
@require_http_methods(["GET", "POST"])
def formati(request, codice):
    trovata = _lingua(codice)
    modulo = ModuloFormati(request.POST or None, lingua=trovata)
    if request.method == "POST" and modulo.is_valid():
        try:
            lingue.salva(codice, nome=request.POST.get("nome"), formati=modulo.cleaned_data)
            messages.success(request, t("Formati salvati."))
            return redirect("formati_lingua", codice)
        except LinguaNonValida as errore:
            modulo.add_error(None, str(errore))
    return _mostra(request, "admin/lingua_formati.html", {"title": trovata.nome, "scelta": trovata, "modulo": modulo})


def _chiave(testo):
    return sha256(testo.encode()).hexdigest()[:16]


@amministratore
@require_http_methods(["GET", "POST"])
def testi(request, codice):
    trovata, elenchi = _lingua(codice), lingue.elenco_testi()
    parte, mostra, cerca = (request.GET.get(n, "") for n in ("parte", "mostra", "cerca"))
    errori, scritti = {}, {}
    if request.method == "POST":
        per_chiave = {_chiave(x): x for x in lingue.tutti_i_testi()}
        nuovi = {}
        for nome, valore in request.POST.items():
            originale = per_chiave.get(nome.removeprefix("testo-")) if nome.startswith("testo-") else None
            valore = valore.replace("\r\n", "\n").strip()
            if originale is None or valore == (trovata.testi.get(originale) or "").strip():
                continue
            if valore and (problema := lingue.difetto(originale, valore)):
                errori[originale], scritti[originale] = str(problema), valore
            else:
                nuovi[originale] = valore
        if nuovi:
            lingue.salva(codice, testi=nuovi)
            messages.success(request, t("Testi salvati: {n}.", n=len(nuovi)))
        if not errori:
            return redirect(request.get_full_path())
        messages.error(request, t("Alcune traduzioni non si possono usare: sono segnalate qui sotto e non sono state salvate."))
        trovata = _lingua(codice)
    tutti = elenchi.get(parte) if parte in PARTI else lingue.tutti_i_testi()
    modificati = trovata.modifiche.get("testi") or {}
    if errori:  # la pagina resta quella: ciò che è appena stato tradotto non deve far scorrere l'elenco
        tutti = [x for x in lingue.tutti_i_testi() if f"testo-{_chiave(x)}" in request.POST]
    else:
        if mostra == "mancanti":
            tutti = [x for x in tutti if x not in trovata.testi]
        elif mostra == "modificati":
            tutti = [x for x in tutti if x in modificati]
        for parola in cerca.lower().split():
            tutti = [x for x in tutti if parola in x.lower() or parola in trovata.testi.get(x, "").lower()]
    pagina = Paginator(tutti, PER_PAGINA).get_page(1 if errori else request.GET.get("pagina"))
    fornite = lingue.fornite(codice)
    voci = [{"chiave": _chiave(x), "originale": x, "traduzione": scritti.get(x, trovata.testi.get(x, "")).strip(), "errore": errori.get(x),
             "modificato": x in modificati, "fornita": fornite.get(x, x if codice == lingue.ITALIANO else ""), "righe": min(8, 1 + len(x) // 55)} for x in pagina]
    parametri = request.GET.copy()
    parametri.pop("pagina", None)
    return _mostra(request, "admin/lingua_testi.html", {
        "title": trovata.nome, "scelta": trovata, "voci": voci, "pagina": pagina, "parti": PARTI.items(), "modi": MOSTRA.items(), "parte": parte,
        "mostra": mostra, "cerca": cerca, "parametri": parametri.urlencode(), "italiano": codice == lingue.ITALIANO})
