import json
from pathlib import Path

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import FileExtensionValidator
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils.html import format_html

from . import formule, lingue
from .definizione import ALLEGATI, TIPI_DATO, totali
from .formati import leggi_importo, leggibile, scrivi_importo, somma
from .lingue import t, tl
from .models import Attivita, Elenco
from .motore import incompatibilita

MAX_RIGHE = 200


class CampoImporto(forms.CharField):
    def __init__(self, **opzioni):
        super().__init__(widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": scrivi_importo(0)}), **opzioni)

    def prepare_value(self, valore):
        return scrivi_importo(valore) if type(valore) is int else valore

    def clean(self, valore):
        testo = super().clean(valore)
        if not testo:
            return None
        try:
            importo = leggi_importo(testo)
        except ValueError:
            raise forms.ValidationError(t("Scrivi l'importo così: {esempio}", esempio=scrivi_importo(123456))) from None
        if not 0 < importo < 10**14:
            raise forms.ValidationError(t("L'importo deve essere maggiore di zero."))
        return importo


class Calcolato(forms.Widget):
    """Mostra il risultato di una formula, che `calcoli.js` aggiorna mentre si compila."""

    def __init__(self, voce, voci=None, noti=None):
        super().__init__()
        self.voce, self.voci, self.noti = voce, voci or {}, noti or {}

    def __deepcopy__(self, memo):
        return Calcolato(self.voce, self.voci, self.noti)

    def value_from_datadict(self, data, files, name):
        return None  # non si prende mai dal browser

    def render(self, name, value, attrs=None, renderer=None):
        try:
            formula = json.dumps(formule.albero(self.voce["formula"], self.voci, self.noti))
        except formule.FormulaNonValida:  # solo nell'anteprima di un modulo incompleto
            formula = ""
        return format_html(
            '<output id="{}" class="calcolato" data-calcolato="{}" data-campo="{}" data-tipo="{}" data-unita="{}" data-formula="{}"{}>{}</output>',
            (attrs or {}).get("id", ""), name, self.voce["nome"], self.voce["tipo"], lingue.scritta_intera(self.voce.get("unita")), formula, format_html(
                ' aria-label="{}"', self.attrs["aria-label"]) if "aria-label" in self.attrs else "",
            leggibile(self.voce, value) or t("Si calcola da solo"))


def _calcola(voci, tutte, valori, errori):
    """Aggiunge a `valori` i campi calcolati, nell'ordine del modulo. Restituisce (nome, messaggio) di quelli impossibili."""
    problemi = []
    for voce in (v for v in voci if "formula" in v):
        serve = formule.nomi(voce["formula"])
        valori[voce["nome"]] = None
        if serve & set(errori):
            continue
        try:
            valori[voce["nome"]] = formule.calcola(voce, tutte, valori)
        except formule.RisultatoTroppoGrande:
            problemi.append((voce["nome"], t("Il risultato è troppo grande: controlla i valori inseriti.")))
    return problemi


class RigaTabella(forms.Form):
    """Una riga di una tabella: un campo per colonna."""

    use_required_attribute = False

    def __init__(self, *args, colonne, **kwargs):
        super().__init__(*args, **kwargs)
        self.colonne = colonne
        for colonna in colonne:
            campo = _crea_campo({**colonna, "aspetto": "menu"}, {c["nome"]: c for c in colonne})
            campo.widget.attrs["aria-label"] = colonna["etichetta"]
            self.fields[colonna["nome"]] = campo

    @property
    def vuota(self):
        return self.is_bound and not any(self[c["nome"]].data for c in self.colonne if "formula" not in c)

    def clean(self):
        puliti = super().clean()
        for nome, messaggio in _calcola(self.colonne, {c["nome"]: c for c in self.colonne}, puliti, self.errors):
            self.add_error(nome, messaggio)
        return puliti

    def celle(self):
        return [(c, self[c["nome"]], () if self.vuota else self[c["nome"]].errors) for c in self.colonne]

    def dati(self):
        return {n: v.isoformat() if hasattr(v, "isoformat") else v for n, v in self.cleaned_data.items()}


class Tabella(forms.Widget):
    """Mostra le righe e un modello nascosto, che `tabelle.js` copia per aggiungerne altre."""

    def __init__(self, colonne):
        super().__init__()
        self.colonne = colonne

    def __deepcopy__(self, memo):
        return Tabella(self.colonne)

    def riga(self, nome, numero, **opzioni):
        return RigaTabella(colonne=self.colonne, prefix=f"{nome}-{numero}", **opzioni)

    def value_from_datadict(self, data, files, name):
        # Ogni riga porta il suo numero in un campo nascosto, perché quelle tolte lasciano buchi.
        numeri = data.getlist(f"{name}-riga") if hasattr(data, "getlist") else []
        numeri = list(dict.fromkeys(n for n in numeri if n.isascii() and n.isdigit() and len(n) < 7))
        return [self.riga(name, n, data=data) for n in numeri[:MAX_RIGHE + 1]]

    def value_omitted_from_data(self, data, files, name):
        return False

    def render(self, name, value, attrs=None, renderer=None):
        righe = [r if isinstance(r, RigaTabella) else self.riga(name, i, initial=r) for i, r in enumerate(value or [])]
        righe = righe or [self.riga(name, 0)]
        return render_to_string("processi/_tabella.html", {
            "nome": name, "colonne": self.colonne, "righe": [(r.prefix.rpartition("-")[2], r) for r in righe],
            "modello": self.riga(name, "__N__"), "con_totali": any(c.get("totale") for c in self.colonne)})


class CampoTabella(forms.Field):
    default_error_messages = {"required": tl("Compila almeno una riga.")}

    def __init__(self, colonne, **opzioni):
        super().__init__(widget=Tabella(colonne), **opzioni)

    def clean(self, righe):
        piene = [r for r in righe or [] if not r.vuota]
        if len(piene) > MAX_RIGHE:
            raise forms.ValidationError(t("La tabella può avere al massimo {max_righe} righe.", max_righe=MAX_RIGHE))
        if not piene and self.required:
            raise forms.ValidationError(self.error_messages["required"], code="required")
        if not all([r.is_valid() for r in piene]):
            raise forms.ValidationError(t("Controlla le celle segnalate."))
        return [r.dati() for r in piene]


def _allegato_non_troppo_grande(file):
    if file.size > settings.ALLEGATO_MAX_BYTE:
        raise forms.ValidationError(t("Il file supera {allegato_max_byte} MB.", allegato_max_byte=settings.ALLEGATO_MAX_BYTE // 1024 // 1024))


class PiuFile(forms.ClearableFileInput):
    allow_multiple_selected = True
    template_name = "django/forms/widgets/file.html"


class CampoAllegati(forms.FileField):
    """Più file nello stesso campo."""

    widget = PiuFile

    def clean(self, file, iniziale=None):
        file = [f for f in file or [] if f]
        if not file:
            return super().clean(None, None) or []
        if len(file) > settings.ALLEGATI_MAX_FILE:
            raise forms.ValidationError(t("Puoi allegare al massimo {allegati_max_file} file.", allegati_max_file=settings.ALLEGATI_MAX_FILE))
        puliti, errori = [], []
        for uno in file:
            try:
                puliti.append(super().clean(uno, None))
            except forms.ValidationError as errore:
                errori += [f"{uno.name}: {messaggio}" for messaggio in errore.messages]
        if errori:
            raise forms.ValidationError(errori)
        return puliti


class CampoImmagine(forms.ImageField):
    """Un'immagine che i browser sanno mostrare. L'estensione è sempre quella del suo vero formato."""

    default_validators = [_allegato_non_troppo_grande]

    def widget_attrs(self, widget):
        return {"accept": ",".join(f"image/{f.lower()}" for f in settings.IMMAGINE_FORMATI)}

    def to_python(self, file):
        self.error_messages["invalid_image"] = non_valida = t("Scegli un'immagine PNG, JPEG, GIF o WebP.")
        pulito = super().to_python(file)
        if pulito is not None:
            estensioni = settings.IMMAGINE_FORMATI.get(pulito.image.format)
            if not estensioni:
                raise forms.ValidationError(non_valida)
            if not pulito.name.lower().endswith(estensioni):
                pulito.name = Path(pulito.name).stem + estensioni[0]
        return pulito


def _con_valori(voci, iniziali):
    """Aggiunge ai campi «lista» i valori del loro elenco, letti una volta sola.

    Quelli già scelti restano validi anche se nel frattempo sono stati tolti dall'elenco.
    """
    liste = [v for c in voci for v in (c, *(c.get("colonne") or [])) if v["tipo"] == "lista"]
    if not liste:
        return voci
    elenchi = dict(Elenco.objects.filter(codice__in={v["elenco"] for v in liste}).values_list("codice", "voci"))

    def completa(voce, scelti):
        if voce["tipo"] != "lista":
            return voce
        attuali = elenchi.get(voce["elenco"], [])
        return {**voce, "valori": attuali + [s for s in dict.fromkeys(scelti) if s and s not in attuali]}

    completi = []
    for voce in voci:
        prima = iniziali.get(voce["nome"])
        if voce["tipo"] == "tabella":
            righe = prima if isinstance(prima, list) else []
            voce = {**voce, "colonne": [completa(c, [r.get(c["nome"]) for r in righe]) for c in voce["colonne"]]}
        completi.append(completa(voce, [prima]))
    return completi


def _crea_campo(voce, voci=None, noti=None):
    if "formula" in voce:
        return forms.Field(label=voce["etichetta"], help_text=voce.get("aiuto", ""), required=False, widget=Calcolato(voce, voci, noti))
    comuni = {"label": voce["etichetta"], "help_text": voce.get("aiuto", ""), "required": voce.get("obbligatorio", False)}
    match voce["tipo"]:
        case "testo":
            return forms.CharField(max_length=200, **comuni)
        case "testo_lungo":
            return forms.CharField(max_length=5000, widget=forms.Textarea(attrs={"rows": 3}), **comuni)
        case "email":
            return forms.EmailField(max_length=254, **comuni)
        case "numero":
            return forms.IntegerField(min_value=0, max_value=10**9, **comuni)
        case "importo":
            return CampoImporto(**comuni)
        case "data":
            return forms.DateField(
                input_formats=["%Y-%m-%d", "%d/%m/%Y"],
                widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}), **comuni)
        case "scelta":
            if voce.get("aspetto") == "menu":
                return forms.ChoiceField(choices=[("", t("Scegli...")), *voce["scelte"]], **comuni)
            return forms.ChoiceField(choices=voce["scelte"], widget=forms.RadioSelect, **comuni)
        case "lista":
            return forms.ChoiceField(choices=[("", t("Scegli...")), *((v, v) for v in voce["valori"])], error_messages={
                "invalid_choice": t("«%(value)s» non è più nell'elenco: scegli un altro valore.")}, **comuni)
        case "casella":
            return forms.BooleanField(**comuni)
        case "tabella":
            return CampoTabella(voce["colonne"], **comuni)
        case "allegato":
            return forms.FileField(
                validators=[FileExtensionValidator(settings.ALLEGATO_ESTENSIONI), _allegato_non_troppo_grande], **comuni)
        case "immagine":
            return CampoImmagine(widget=forms.FileInput, **comuni)
        case "allegati":
            return CampoAllegati(
                validators=[FileExtensionValidator(settings.ALLEGATO_ESTENSIONI), _allegato_non_troppo_grande], **comuni)


class ModuloAssegnazione(forms.ModelForm):
    forza = forms.BooleanField(
        label=tl("Forza l'assegnazione"), required=False,
        help_text=tl("Assegna l'attività anche se le regole del processo lo vietano. Resta scritto nello storico della "
                     "richiesta."))

    class Meta:
        model = Attivita
        fields = ["assegnata_a"]
        help_texts = {"assegnata_a": tl("Può svolgerla anche se non ha il ruolo richiesto. Vale solo per questa attività.")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["forza"].initial = bool(self.instance.regola_ignorata)

    def clean(self):
        puliti = super().clean()
        persona = puliti.get("assegnata_a")
        motivo = persona and incompatibilita(self.instance, persona)
        if motivo and not puliti.get("forza"):
            self.add_error("assegnata_a", t("Le regole del processo lo vietano. Per chi la riceve vale: «{motivo}» Se vuoi assegnarla lo stesso, "
                                            "spunta «Forza l'assegnazione».", motivo=motivo))
        with lingue.in_lingua():  # resta scritta nello storico
            self.instance.regola_ignorata = (motivo and incompatibilita(self.instance, persona) or "")[:300]
        return puliti

    def clean_assegnata_a(self):
        persona = self.cleaned_data["assegnata_a"]
        if persona is None and self.instance.ruolo_id is None:
            raise forms.ValidationError(t("Questa attività non ha un ruolo: scegli una persona."))
        return persona


class ModuloRiassegna(ModuloAssegnazione):
    """Le stesse regole, nella pagina della richiesta: le persone sono divise fra chi ha il ruolo e chi no."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo, ruolo = self.fields["assegnata_a"], self.instance.ruolo
        campo.queryset = get_user_model().objects.filter(
            Q(is_active=True) | Q(pk=self.instance.assegnata_a_id)).prefetch_related("groups").order_by("first_name", "last_name", "username")
        con, senza = [], []
        for persona in campo.queryset:
            (con if ruolo in persona.groups.all() else senza).append((persona.pk, persona.get_full_name() or persona.username))
        nessuno = [("", t("Nessuno: può prenderla chi ha il ruolo {ruolo}", ruolo=ruolo))] if ruolo else []
        if self.instance.assegnata_a_id is None and not ruolo:
            nessuno = [("", t("Scegli..."))]
        campo.choices = nessuno + ([(t("Con il ruolo {ruolo}", ruolo=ruolo), con)] if con else []) + (
            [(t("Altre persone") if ruolo else t("Persone"), senza)] if senza else [])


class ModuloAllegati(forms.Form):
    """L'amministratore aggiunge file a un'attività completata: a un suo campo, oppure senza campo."""

    campo = forms.ChoiceField(label=tl("Dove"), required=False)
    file = CampoAllegati(
        label=tl("Aggiungi file"), required=False,
        validators=[FileExtensionValidator(settings.ALLEGATO_ESTENSIONI), _allegato_non_troppo_grande])
    motivo = forms.CharField(label=tl("Motivo"), required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, campi, immagini=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.immagini = immagini  # i campi che accettano solo immagini
        self.fields["campo"].choices = [*campi, ("", t("Altri allegati"))]
        self.fields["campo"].initial = campi[0][0] if campi else ""

    def clean(self):
        puliti = super().clean()
        if puliti.get("campo") in self.immagini:
            try:
                puliti["file"] = [CampoImmagine().clean(f) for f in puliti.get("file", [])]
            except forms.ValidationError as errore:
                self.add_error("file", errore)
        return puliti


class ModuloAttivita(forms.Form):
    """Modulo costruito dalla scheda dell'attività.

    Per i campi calcolati servono anche i dati degli altri moduli: `altre` li descrive e `noti` ne ha i valori.
    `immagini` contiene quelle già caricate, da mostrare accanto al loro campo.
    """

    use_required_attribute = False

    def __init__(self, *args, scheda, altre=None, noti=None, immagini=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.immagini = immagini or {}
        self.elementi_scheda = _con_valori(scheda.get("campi", []), self.initial)
        self.voci = [v for v in self.elementi_scheda if v["tipo"] in TIPI_DATO]
        proprie = {v["nome"]: v for c in self.voci for v in (c, *totali(c))}
        self.tutte = (altre or {}) | proprie
        self.noti = {n: (noti or {}).get(n) for n in self.tutte if n not in proprie}
        for voce in self.voci:
            self.fields[voce["nome"]] = _crea_campo(voce, self.tutte, self.noti)

    @property
    def lingua(self):
        """Quella in cui sono scritti gli importi del modulo, anche se nel frattempo chi compila l'ha cambiata."""
        return self.data.get("_lingua") or lingue.adesso().codice

    def full_clean(self):
        with lingue.scritto_in(self.data.get("_lingua")):
            super().full_clean()

    def elementi(self):
        """Campi, titoli e testi nell'ordine in cui vanno mostrati."""
        return [({**v, "immagini": self.immagini.get(v["nome"])} if v["tipo"] == "immagine" else v, self[v["nome"]] if v["tipo"] in TIPI_DATO else None)
                for v in self.elementi_scheda]

    def clean(self):
        puliti = super().clean()
        if any("formula" in v for v in self.voci):
            valori = self.noti | puliti | {n: v for c in self.voci for n, v in self._totali(c, puliti.get(c["nome"]))}
            errori = {n for c in self.voci if c["nome"] in self.errors for n in (c["nome"], *(t["nome"] for t in totali(c)))}
            for nome, messaggio in _calcola(self.voci, self.tutte, valori, errori):
                self.add_error(nome, messaggio)
            puliti |= {v["nome"]: valori[v["nome"]] for v in self.voci if "formula" in v}
        for voce in self.voci:
            regola, nome = voce.get("obbligatorio_se"), voce["nome"]
            if regola and puliti.get(regola["campo"], self.initial.get(regola["campo"])) in regola["valori"] and not puliti.get(nome) \
                    and nome not in self.errors:
                self.add_error(nome, t("Questo campo è obbligatorio per la scelta fatta."))
        return puliti

    @staticmethod
    def _totali(voce, righe):
        return [(t["nome"], somma({"nome": t["colonna"]}, righe)) for t in totali(voce)]

    def dati(self):
        """Valori da consegnare al motore, tutti rappresentabili in JSON."""
        valori = {}
        for voce in self.voci:
            valore = self.cleaned_data[voce["nome"]]
            if voce["tipo"] == "data" and valore:
                valore = valore.isoformat()
            if voce["tipo"] not in ALLEGATI:
                valori[voce["nome"]] = valore
            valori |= self._totali(voce, valore)
        return valori

    def allegati(self):
        return [(v["nome"], file) for v in self.voci if v["tipo"] in ALLEGATI and self.cleaned_data[v["nome"]]
                for file in (self.cleaned_data[v["nome"]] if v["tipo"] == "allegati" else [self.cleaned_data[v["nome"]]])]
