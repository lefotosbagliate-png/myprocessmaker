import json

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError

from . import posta
from .models import AccountPosta, Attivita, Elenco, Email, Parametro, Processo, Richiesta
from .motore import avvisa_incaricato, incompatibilita


class ModuloProcesso(forms.ModelForm):
    file_bpmn = forms.FileField(label="File BPMN", required=False, help_text="Il disegno del processo (.bpmn).")
    file_moduli = forms.FileField(
        label="File dei moduli", required=False, help_text="I campi di ogni attività (.json).")

    class Meta:
        model = Processo
        fields = ["nome", "descrizione", "attivo"]

    def clean_file_bpmn(self):
        file = self.cleaned_data["file_bpmn"]
        if file:
            try:
                self.instance.bpmn = file.read().decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValidationError("Il file deve essere in UTF-8.") from None
        elif not self.instance.pk:
            raise ValidationError("Per un nuovo processo serve il file BPMN.")
        return file

    def clean_file_moduli(self):
        file = self.cleaned_data["file_moduli"]
        if file:
            try:
                self.instance.moduli = json.loads(file.read().decode("utf-8-sig"))
            except (UnicodeDecodeError, ValueError) as errore:
                raise ValidationError(f"Il file non è un JSON valido: {errore}") from errore
        return file

    def clean(self):
        puliti = super().clean()
        if self.files and self.instance.pk and hasattr(self.instance, "bozza"):
            raise ValidationError("Questo processo ha una bozza aperta nella progettazione: pubblicala o eliminala prima.")
        return puliti

    def _post_clean(self):
        # Senza BPMN l'errore è già sul campo: il controllo del modello lo ripeterebbe.
        if "file_bpmn" not in self.errors and "file_moduli" not in self.errors:
            super()._post_clean()


class ModuloParametro(forms.ModelForm):
    testo = forms.CharField(label="Valore")

    class Meta:
        model = Parametro
        fields = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["testo"].initial = self.instance.scrivi()
            self.fields["testo"].help_text = "Euro, per esempio 5.000,00" if self.instance.tipo == "importo" else ""

    def clean_testo(self):
        try:
            self.instance.valore = self.instance.leggi(self.cleaned_data["testo"])
        except ValueError:
            raise ValidationError("Il valore non è valido.") from None
        return self.cleaned_data["testo"]


class ParametriInline(admin.TabularInline):
    model = Parametro
    form = ModuloParametro
    fields = ["testo"]
    extra = 0
    can_delete = False
    verbose_name_plural = "parametri (valgono per le richieste avviate da ora in poi)"

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Processo)
class ProcessoAdmin(admin.ModelAdmin):
    form = ModuloProcesso
    list_display = ["nome", "ruolo_avvio", "attivo"]
    readonly_fields = ["codice", "ruolo_avvio"]
    fields = ["nome", "descrizione", "attivo", "file_bpmn", "file_moduli", "codice", "ruolo_avvio"]

    def save_model(self, request, obj, form, change):
        obj.autore = request.user
        super().save_model(request, obj, form, change)

    def get_inlines(self, request, obj):
        return [ParametriInline] if obj else []

    def has_delete_permission(self, request, obj=None):
        return False


class ModuloElenco(forms.ModelForm):
    testo = forms.CharField(
        label="Valori", required=False, widget=forms.Textarea(attrs={"rows": 20, "cols": 60}),
        help_text="Uno per riga, nell'ordine in cui devono comparire. Si possono incollare da Excel. "
                  "I valori già scelti nelle richieste non cambiano.")

    class Meta:
        model = Elenco
        fields = ["nome"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["testo"].initial = "\n".join(self.instance.voci)

    def clean_testo(self):
        voci = list(dict.fromkeys(" ".join(r.split()) for r in self.cleaned_data["testo"].splitlines() if r.strip()))
        if any(len(v) > 200 for v in voci):
            raise ValidationError("Ogni valore può avere al massimo 200 caratteri.")
        if len(voci) > 5000:
            raise ValidationError("Un elenco può avere al massimo 5000 valori.")
        self.instance.voci = voci
        return self.cleaned_data["testo"]


@admin.register(Elenco)
class ElencoAdmin(admin.ModelAdmin):
    form = ModuloElenco
    list_display = ["nome", "quanti"]
    fields = ["nome", "testo", "usi"]
    readonly_fields = ["usi"]

    @admin.display(description="valori")
    def quanti(self, elenco):
        return len(elenco.voci)

    @admin.display(description="usato da")
    def usi(self, elenco):
        usi = elenco.usato_da() if elenco.pk else []
        return (", ".join(usi[:20]) + (" e altri" if len(usi) > 20 else "")) or "Nessuno"

    def has_delete_permission(self, request, obj=None):
        # Si elimina uno per volta, e solo se non serve a nessuno.
        return obj is not None and super().has_delete_permission(request, obj) and not obj.usato_da()


class SolaLettura(admin.ModelAdmin):
    """Richieste e storico non si creano né si cancellano da qui."""

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Richiesta)
class RichiestaAdmin(SolaLettura):
    list_display = ["id", "titolo", "processo", "richiedente", "stato", "esito", "aggiornata"]
    list_filter = ["stato", "processo"]
    search_fields = ["titolo"]

    def has_change_permission(self, request, obj=None):
        return False


class ModuloAssegnazione(forms.ModelForm):
    forza = forms.BooleanField(
        label="Forza l'assegnazione", required=False,
        help_text="Assegna l'attività anche se le regole del processo lo vietano. Resta scritto nello storico della richiesta.")

    class Meta:
        model = Attivita
        fields = ["assegnata_a"]
        help_texts = {"assegnata_a": "Può svolgerla anche se non ha il ruolo richiesto. Vale solo per questa attività."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["forza"].initial = bool(self.instance.regola_ignorata)

    def clean(self):
        puliti = super().clean()
        persona = puliti.get("assegnata_a")
        motivo = persona and incompatibilita(self.instance, persona)
        if motivo and not puliti.get("forza"):
            self.add_error("assegnata_a", f"Le regole del processo lo vietano. Per chi la riceve vale: «{motivo}» "
                                          "Se vuoi assegnarla lo stesso, spunta «Forza l'assegnazione».")
        self.instance.regola_ignorata = (motivo or "")[:300]
        return puliti

    def clean_assegnata_a(self):
        persona = self.cleaned_data["assegnata_a"]
        if persona is None and self.instance.ruolo_id is None:
            raise ValidationError("Questa attività non ha un ruolo: scegli una persona.")
        return persona


@admin.register(Attivita)
class AttivitaAdmin(SolaLettura):
    """Serve a passare un'attività aperta a un'altra persona, per esempio in caso di assenza."""

    form = ModuloAssegnazione
    list_display = ["nome", "richiesta", "ruolo", "assegnata_a", "creata", "completata_da"]
    list_filter = [("completata_il", admin.EmptyFieldListFilter), "nome"]
    fields = ["richiesta", "nome", "ruolo", "assegnata_a", "forza", "completata_da", "completata_il"]
    readonly_fields = ["richiesta", "nome", "ruolo", "completata_da", "completata_il"]

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and (obj is None or obj.completata_il is None)

    def save_model(self, request, obj, form, change):
        obj.assegnata_da = request.user if obj.assegnata_a_id else None
        # Solo questi campi: nel frattempo il resto può essere cambiato.
        obj.save(update_fields=["assegnata_a", "assegnata_da", "regola_ignorata"])
        if "assegnata_a" in form.changed_data:
            avvisa_incaricato(obj, request.user)


class ModuloAccount(forms.ModelForm):
    password = forms.CharField(
        required=False, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Lasciala vuota per non cambiare quella salvata.")
    fidati = forms.BooleanField(
        label="Fidati del certificato di questo server", required=False,
        help_text="Serve ai server interni con un certificato proprio. Vale solo per il certificato che il server usa adesso: "
                  "se verrà rinnovato, salva di nuovo l'account con questa spunta.")
    prova_a = forms.EmailField(
        label="Invia un'email di prova a", required=False, help_text="Parte appena salvi. Lascialo vuoto per salvare soltanto.")

    class Meta:
        model = AccountPosta
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fidati"].initial = bool(self.instance.smtp_certificato or self.instance.imap_certificato)

    def clean(self):
        puliti = super().clean()
        if puliti.get("imap_server") and not puliti.get("utente"):
            self.add_error("utente", "Per salvare le copie con IMAP serve il nome utente.")
        for protocollo in ("smtp", "imap"):
            certificato = ""
            server, porta = puliti.get(f"{protocollo}_server"), puliti.get(f"{protocollo}_porta")
            if puliti.get("fidati") and server and porta and not self.errors:
                try:
                    certificato = posta.leggi_certificato(protocollo, server, porta, puliti[f"{protocollo}_sicurezza"])
                except posta.ErrorePosta as errore:
                    self.add_error("fidati", f"Non riesco a leggere il certificato. {errore}")
            setattr(self.instance, f"{protocollo}_certificato", certificato)
        if puliti.get("password"):
            self.instance.password_cifrata = posta.cifra(puliti["password"])
        elif not puliti.get("utente"):
            self.instance.password_cifrata = ""
        return puliti


@admin.register(AccountPosta)
class AccountPostaAdmin(admin.ModelAdmin):
    form = ModuloAccount
    list_display = ["nome", "indirizzo", "smtp_server", "predefinito", "attivo"]
    fieldsets = [
        (None, {"fields": ["nome", "indirizzo", "nome_mittente", "predefinito", "attivo"]}),
        ("Accesso", {"fields": ["utente", "password", "fidati"]}),
        ("Invio (SMTP)", {"fields": ["smtp_server", "smtp_porta", "smtp_sicurezza"]}),
        ("Copia nella posta inviata (IMAP)", {"fields": ["imap_server", "imap_porta", "imap_sicurezza", "imap_cartella"]}),
        ("Prova", {"fields": ["prova_a"]}),
    ]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        destinatario = form.cleaned_data.get("prova_a")
        if not destinatario:
            return
        try:
            problema = posta.spedisci(obj, destinatario, "Prova di MyProcessMaker", "L'account di posta funziona.\n")
        except posta.ErrorePosta as errore:
            messages.error(request, f"L'email di prova non è partita. {errore}")
        else:
            messages.success(request, f"Email di prova inviata a {destinatario}.")
            if problema:
                messages.warning(request, problema)


@admin.register(Email)
class EmailAdmin(SolaLettura):
    list_display = ["creata", "destinatario", "nome_destinatario", "oggetto", "stato", "inviata_il", "errore"]
    list_filter = ["stato"]
    search_fields = ["oggetto", "destinatario", "nome_destinatario"]
    fields = ["richiesta", "account", "destinatario", "nome_destinatario", "rispondi_a", "oggetto", "testo", "documenti",
              "stato", "tentativi", "creata", "inviata_il", "errore"]
    actions = ["invia_di_nuovo"]

    def has_change_permission(self, request, obj=None):
        return False

    def has_invio_permission(self, request):
        return request.user.has_perm("processi.change_email")

    @admin.action(description="Invia di nuovo le email non inviate", permissions=["invio"])
    def invia_di_nuovo(self, request, queryset):
        rimesse = posta.rimetti_in_attesa(queryset)
        messages.info(request, f"Email rimesse in partenza: {rimesse}. Restano ferme quelle senza indirizzo o account.")
