import hashlib
import json
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.text import get_valid_filename, slugify

from .definizione import (
    CORREGGIBILI, DefinizioneNonValida, attivita_del_disegno, elenchi_usati, esamina, immagini_usate, totali,
)
from .formati import leggi_importo, scrivi_importo
from .formule import nomi as nomi_formula
from .lingue import t

PROGETTISTI = "Progettazione dei processi"  # il gruppo che può disegnare e pubblicare


def percorso_immagine(immagine, nome):
    return f"immagini/{uuid.uuid4().hex}{Path(nome).suffix.lower()}"


class ImmagineDocumento(models.Model):
    """Logo o figura da usare nei documenti. Non si modifica: chi la cambia ne carica un'altra."""

    file = models.ImageField(upload_to=percorso_immagine, width_field="larghezza", height_field="altezza")
    larghezza = models.PositiveIntegerField()
    altezza = models.PositiveIntegerField()
    caricata_da = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    caricata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "immagine"
        verbose_name_plural = "immagini"


def controlla_immagini(moduli):
    usate = immagini_usate(moduli)
    if ImmagineDocumento.objects.filter(pk__in=usate).count() != len(usate):
        raise DefinizioneNonValida("Un documento usa un'immagine che qui non c'è: caricala di nuovo nel testo.")


class AccountPosta(models.Model):
    """Una casella da cui il programma invia. La password è cifrata: vedi posta.py."""

    class Sicurezza(models.TextChoices):
        STARTTLS = "starttls", "STARTTLS (di solito porta 587)"
        SSL = "ssl", "SSL/TLS (di solito porta 465)"
        NESSUNA = "nessuna", "Nessuna cifratura (di solito porta 25)"

    class SicurezzaImap(models.TextChoices):
        SSL = "ssl", "SSL/TLS (di solito porta 993)"
        STARTTLS = "starttls", "STARTTLS (di solito porta 143)"
        NESSUNA = "nessuna", "Nessuna cifratura (di solito porta 143)"

    nome = models.CharField(max_length=100, unique=True, help_text="Per riconoscerlo nell'editor, per esempio «Ufficio acquisti».")
    indirizzo = models.EmailField("indirizzo del mittente")
    nome_mittente = models.CharField(max_length=100, blank=True, help_text="Il nome che legge chi riceve l'email.")
    predefinito = models.BooleanField(default=False, help_text="Usato dalle email che non indicano un altro mittente.")
    attivo = models.BooleanField(default=True)
    utente = models.CharField("nome utente", max_length=254, blank=True, help_text="Lascialo vuoto se il server non chiede l'accesso.")
    password_cifrata = models.TextField(blank=True, editable=False)

    smtp_server = models.CharField("server SMTP", max_length=253, help_text="Per inviare, per esempio mail.ente.it")
    smtp_porta = models.PositiveIntegerField("porta SMTP", default=587)
    smtp_sicurezza = models.CharField("sicurezza SMTP", max_length=10, choices=Sicurezza, default=Sicurezza.STARTTLS)
    smtp_certificato = models.TextField(blank=True, editable=False)

    imap_server = models.CharField(
        "server IMAP", max_length=253, blank=True,
        help_text="Facoltativo: serve a conservare una copia nella posta inviata della casella.")
    imap_porta = models.PositiveIntegerField("porta IMAP", default=993)
    imap_sicurezza = models.CharField("sicurezza IMAP", max_length=10, choices=SicurezzaImap, default=SicurezzaImap.SSL)
    imap_cartella = models.CharField(
        "cartella", max_length=200, blank=True, help_text="Lasciala vuota per usare quella della posta inviata.")
    imap_certificato = models.TextField(blank=True, editable=False)

    class Meta:
        verbose_name = "account di posta"
        verbose_name_plural = "account di posta"
        ordering = ["nome"]

    def __str__(self):
        return f"{self.nome} ({self.indirizzo})"

    def save(self, *args, **kwargs):
        with transaction.atomic():
            altri = AccountPosta.objects.exclude(pk=self.pk)
            if self.predefinito:
                altri.filter(predefinito=True).update(predefinito=False)
            elif not altri.filter(predefinito=True).exists():
                self.predefinito = True  # ce n'è sempre uno
            super().save(*args, **kwargs)


def controlla_mittenti(moduli):
    usati = {e["da"]: e for e in moduli.get("email", []) if "da" in e}
    for manca in set(usati) - set(AccountPosta.objects.filter(pk__in=usati, attivo=True).values_list("pk", flat=True)):
        email = usati[manca]
        raise DefinizioneNonValida(
            t("Email «{titolo}»: l'account di posta scelto non c'è più, scegline un altro.", titolo=email['titolo']), f"email:{email['nome']}")


class Versione(models.Model):
    """Le versioni del programma che hanno usato questo archivio: `aggiornamento.py` la legge a ogni avvio."""

    numero = models.CharField(max_length=20, unique=True)
    installata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "versione"
        verbose_name_plural = "versioni"

    def __str__(self):
        return self.numero


class Elenco(models.Model):
    """Valori per i campi «lista», come i fornitori o le sedi. Li cambia solo l'amministratore, senza ripubblicare i processi."""

    nome = models.CharField(max_length=100, unique=True, help_text="Per riconoscerlo nell'editor dei moduli, per esempio «Fornitori».")
    codice = models.CharField(max_length=100, unique=True, editable=False)  # non cambia: i moduli lo richiamano
    voci = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name = "elenco"
        verbose_name_plural = "elenchi"
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        if not self.codice:
            base = codice = slugify(self.nome).replace("-", "_")[:80] or "elenco"
            numero = 1
            while Elenco.objects.filter(codice=codice).exists():
                numero += 1
                codice = f"{base}_{numero}"
            self.codice = codice
        super().save(*args, **kwargs)

    def usato_da(self):
        """I processi, le bozze e le richieste in corso che ne hanno bisogno."""
        usi = [t("processo «{nome}»", nome=p.nome) for p in Processo.objects.only("nome", "moduli") if self.codice in elenchi_usati(p.moduli)]
        usi += [t("bozza «{nome}»", nome=b.nome) for b in Bozza.objects.only("nome", "moduli") if _usa_elenco(b.moduli, self.codice)]
        aperte = Richiesta.objects.filter(stato=Richiesta.Stato.IN_CORSO).only("moduli")
        return usi + [t("richiesta n. {r}", r=r.pk) for r in aperte if self.codice in elenchi_usati(r.moduli)]


def _usa_elenco(moduli, codice):
    try:
        return codice in elenchi_usati(moduli)
    except (AttributeError, TypeError):  # una bozza può essere incompleta
        return False


def controlla_elenchi(moduli):
    noti = set(Elenco.objects.values_list("codice", flat=True))
    for codice, scheda in moduli.get("attivita", {}).items():
        for campo in scheda.get("campi", []):
            for voce in (campo, *(campo.get("colonne") or [])):
                if voce["tipo"] == "lista" and voce["elenco"] not in noti:
                    raise DefinizioneNonValida(
                        t("L'elenco da cui «{etichetta}» prende i valori non c'è: scegline un altro, o chiedi all'amministratore di "
                          "crearlo in Amministrazione, Elenchi.", etichetta=voce['etichetta']), codice)


class Processo(models.Model):
    codice = models.CharField(max_length=100, unique=True, editable=False)
    nome = models.CharField(max_length=200)
    descrizione = models.TextField(blank=True)
    attivo = models.BooleanField(default=True, help_text="Se non è attivo non si possono avviare nuove richieste.")
    bpmn = models.TextField(editable=False)
    moduli = models.JSONField(default=dict, editable=False)
    ruolo_avvio = models.ForeignKey(
        Group, on_delete=models.PROTECT, editable=False, related_name="+", verbose_name="chi può avviarlo")

    autore = None  # chi sta pubblicando, per la nuova versione

    class Meta:
        verbose_name = "processo"
        verbose_name_plural = "processi"
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def clean(self):
        try:
            esame = esamina(self.bpmn, self.moduli)
            controlla_immagini(self.moduli)
            controlla_mittenti(self.moduli)
            controlla_elenchi(self.moduli)
        except DefinizioneNonValida as errore:
            raise ValidationError(str(errore)) from errore
        if self.pk and self.codice != esame.codice:
            raise ValidationError(t("Questo BPMN descrive il processo «{codice}», non «{codice2}».", codice=esame.codice, codice2=self.codice))
        if not self.pk and Processo.objects.filter(codice=esame.codice).exists():
            raise ValidationError(t("Il processo «{codice}» esiste già: aprilo per aggiornarlo.", codice=esame.codice))

    @transaction.atomic
    def save(self, *args, **kwargs):
        """Salva e crea i ruoli e i parametri che la definizione richiede."""
        esame = esamina(self.bpmn, self.moduli)
        self.codice = esame.codice
        ruoli = {nome: Group.objects.get_or_create(name=nome)[0] for nome in esame.ruoli}
        self.ruolo_avvio = ruoli[esame.ruolo_avvio]
        super().save(*args, **kwargs)
        for voce in self.moduli.get("parametri", []):
            parametro, creato = Parametro.objects.get_or_create(
                processo=self, nome=voce["nome"],
                defaults={"etichetta": voce["etichetta"], "tipo": voce["tipo"], "valore": voce["predefinito"]})
            if not creato:
                if parametro.tipo != voce["tipo"]:
                    parametro.valore = voce["predefinito"]
                parametro.etichetta, parametro.tipo = voce["etichetta"], voce["tipo"]
                parametro.save()

        ultima = self.versioni.first()
        if ultima is None or (ultima.bpmn, ultima.moduli) != (self.bpmn, self.moduli):
            VersioneProcesso.objects.create(
                processo=self, numero=ultima.numero + 1 if ultima else 1, bpmn=self.bpmn, moduli=self.moduli,
                pubblicata_da=self.autore)

    def valori_parametri(self):
        nomi = {p["nome"] for p in self.moduli.get("parametri", [])}
        return {p.nome: p.valore for p in self.parametri.all() if p.nome in nomi}


class VersioneProcesso(models.Model):
    """Copia di ogni definizione pubblicata, per poterla riprendere."""

    processo = models.ForeignKey(Processo, on_delete=models.CASCADE, related_name="versioni")
    numero = models.PositiveIntegerField()
    bpmn = models.TextField()
    moduli = models.JSONField()
    pubblicata_da = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    pubblicata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "versione"
        verbose_name_plural = "versioni"
        ordering = ["-numero"]
        constraints = [models.UniqueConstraint(fields=["processo", "numero"], name="versione_unica")]

    def __str__(self):
        return t("{processo}, versione {numero}", processo=self.processo, numero=self.numero)


class Bozza(models.Model):
    """Definizione in lavorazione: può essere incompleta e non cambia il processo pubblicato."""

    processo = models.OneToOneField(Processo, on_delete=models.CASCADE, null=True, related_name="bozza")
    codice = models.CharField(max_length=100, unique=True)
    nome = models.CharField(max_length=200)
    descrizione = models.TextField(blank=True)
    bpmn = models.TextField()
    moduli = models.JSONField()
    # Aumenta a ogni salvataggio: chi salva partendo da un numero vecchio viene avvisato.
    revisione = models.PositiveIntegerField(default=1)
    aggiornata = models.DateTimeField(auto_now=True)
    aggiornata_da = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")

    class Meta:
        verbose_name = "bozza"
        verbose_name_plural = "bozze"
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class Parametro(models.Model):
    processo = models.ForeignKey(Processo, on_delete=models.CASCADE, related_name="parametri")
    nome = models.CharField(max_length=100, editable=False)
    etichetta = models.CharField(max_length=200, editable=False)
    tipo = models.CharField(max_length=20, editable=False)
    valore = models.JSONField()

    class Meta:
        verbose_name = "parametro"
        verbose_name_plural = "parametri"
        constraints = [models.UniqueConstraint(fields=["processo", "nome"], name="parametro_unico")]

    def __str__(self):
        return self.etichetta

    def leggi(self, testo):
        if self.tipo == "importo":
            return leggi_importo(testo)
        return int(testo) if self.tipo == "numero" else testo

    def scrivi(self):
        return scrivi_importo(self.valore) if self.tipo == "importo" else str(self.valore)


class RichiestaQuerySet(models.QuerySet):
    def visibili_a(self, utente):
        """Chi l'ha avviata, chi ha un ruolo in un'attività già raggiunta, chi può vedere tutto."""
        if utente.has_perm("processi.view_richiesta"):
            return self
        coinvolte = Attivita.objects.filter(
            Q(ruolo__in=utente.groups.all()) | Q(completata_da=utente) | Q(assegnata_a=utente))
        return self.filter(Q(richiedente=utente) | Q(pk__in=coinvolte.values("richiesta")))


class Richiesta(models.Model):
    class Stato(models.TextChoices):
        IN_CORSO = "in_corso", "In corso"
        CONCLUSA = "conclusa", "Conclusa"
        ANNULLATA = "annullata", "Annullata"

    processo = models.ForeignKey(Processo, on_delete=models.PROTECT, related_name="richieste")
    richiedente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="richieste")
    titolo = models.CharField(max_length=200, blank=True)
    stato = models.CharField(max_length=20, choices=Stato.choices, default=Stato.IN_CORSO)
    esito = models.CharField(max_length=200, blank=True)
    # Parte dalla definizione in vigore all'avvio. Se poi il processo cambia, il motore aggiorna i passi non completati: vedi unione.py.
    # Il disegno invece non cambia mai: è dentro `flusso`.
    moduli = models.JSONField(editable=False)
    versione = models.ForeignKey(  # il disegno da mostrare; manca nelle richieste nate prima della 1.9.0
        VersioneProcesso, on_delete=models.PROTECT, null=True, editable=False, related_name="+")
    flusso = models.TextField(editable=False)
    dati = models.JSONField(default=dict, editable=False)
    creata = models.DateTimeField(auto_now_add=True)
    aggiornata = models.DateTimeField(auto_now=True)

    objects = RichiestaQuerySet.as_manager()

    class Meta:
        verbose_name = "richiesta"
        verbose_name_plural = "richieste"
        ordering = ["-aggiornata"]

    def __str__(self):
        return t("N. {numero}: {titolo}", numero=self.pk, titolo=self.titolo or self.processo.nome)

    def get_absolute_url(self):
        return reverse("richiesta", args=[self.pk])

    def scheda(self, codice):
        """La scheda di un'attività, preceduta dai campi già compilati altrove che lì si possono correggere."""
        schede = self.moduli.get("attivita", {})
        scheda = schede.get(codice, {})
        campi = scheda.get("campi", [])
        nomi, modificabili = {c["nome"] for c in campi}, set(scheda.get("modificabili", []))
        ripresi, cambiati = [], set()
        tutti = [c for altra in schede.values() for c in altra.get("campi", [])]
        for voce in tutti:
            if voce["nome"] in modificabili and voce["tipo"] in CORREGGIBILI and "formula" not in voce and voce["nome"] not in nomi:
                nomi.add(voce["nome"])
                ripresi.append(voce)
                cambiati |= {voce["nome"], *(t["nome"] for t in totali(voce))}
        ripresi += self.da_ricalcolare(cambiati, nomi)
        return {**scheda, "campi": ripresi + campi} if ripresi else scheda

    def da_ricalcolare(self, cambiati, esclusi):
        """I campi calcolati, già presenti nei dati, che dipendono da quelli `cambiati`: prima quelli che servono agli altri."""
        tutti = [c for altra in self.moduli.get("attivita", {}).values() for c in altra.get("campi", [])]
        calcolati = {v["nome"]: v for v in tutti if "formula" in v and v["nome"] in self.dati and v["nome"] not in esclusi}
        toccati, ordinati = set(), []
        while nuovi := {n for n, v in calcolati.items() if nomi_formula(v["formula"]) & (cambiati | toccati)} - toccati:
            toccati |= nuovi
        while pronti := [n for n in calcolati if n in toccati and not nomi_formula(calcolati[n]["formula"]) & toccati]:
            ordinati += [calcolati[n] for n in pronti]
            toccati -= set(pronti)
        return ordinati

    @property
    def stato_leggibile(self):
        return self.esito or self.get_stato_display()

    @property
    def attive(self):
        return [a for a in self.attivita.all() if a.completata_il is None and a.superata_da_id is None]

    @property
    def storico(self):
        """Attività completate e interventi dell'amministratore, in ordine di tempo."""
        fatte = [(a.completata_il, 0, a.pk, a) for a in self.attivita.all() if a.completata_il]
        return [voce for *_, voce in sorted(fatte + [(i.quando, 1, i.pk, i) for i in self.interventi.all()], key=lambda v: v[:3])]

    def immagini(self, codice=None):
        """Per ogni campo «immagine», quelle che valgono adesso; con `codice`, le ultime caricate in quell'attività.

        Se un'attività viene rifatta senza scegliere un'altra immagine, resta quella di prima.
        """
        valide, ultime = {}, {}
        for fatta in sorted((a for a in self.attivita.all() if a.completata_il), key=lambda a: (a.completata_il, a.pk)):
            for nome in (c["nome"] for c in fatta.scheda.get("campi", []) if c["tipo"] == "immagine"):
                sue = [f for f in fatta.allegati.all() if f.campo == nome]
                if sue:
                    ultime[fatta.codice, nome] = [f for f in sue if f.tolto_da_id is None]
                if fatta.superata_da_id is None and (fatta.codice, nome) in ultime:
                    valide[nome] = ultime[fatta.codice, nome]
        trovate = valide if codice is None else {nome: file for (passo, nome), file in ultime.items() if passo == codice}
        return {nome: file for nome, file in trovate.items() if file}

    @cached_property
    def documenti_previsti(self):
        """I documenti da creare: quelli pubblicati più di recente, anche se la richiesta è partita prima.

        Il percorso resta quello dell'avvio. Se la nuova versione lega un documento a un'attività che questa richiesta non ha,
        o non ha più l'attività a cui era legato, vale la definizione di partenza.
        """
        nuovi, vecchi = self.processo.moduli.get("documenti", []), {d["nome"]: d for d in self.moduli.get("documenti", [])}
        if nuovi == list(vecchi.values()):
            return nuovi
        sue = {s.get("bpmn_id") for s in json.loads(self.flusso)["spec"]["task_specs"].values()}
        previsti = [d if d["dopo"] in sue else vecchi.get(d["nome"]) for d in nuovi]
        nomi, attuali = {d["nome"] for d in nuovi}, attivita_del_disegno(self.processo.bpmn)
        return [d for d in previsti if d] + [d for n, d in vecchi.items() if n not in nomi and d["dopo"] not in attuali]

    @property
    def documenti_mancanti(self):
        """Coppie (attività completata, documento) per ciò che andava creato e non c'è: di solito è stato pubblicato dopo."""
        valide = sorted((a for a in self.attivita.all() if a.completata_il and not a.superata_da_id), key=lambda a: (a.completata_il, a.pk))
        ultime = {a.codice: a for a in valide}
        creati = {d.codice for a in valide for d in a.documenti.all()}
        return [(ultime[d["dopo"]], d) for d in self.documenti_previsti
                if d["dopo"] in ultime and d["nome"] not in creati and va_creato(d, ultime[d["dopo"]].dati)]

    @property
    def documenti(self):
        """Coppie (documento, è l'ultimo creato con quel nome), dal più recente."""
        visti, elenco = set(), []
        previsti = {d["nome"]: d for d in self.documenti_previsti}
        correzioni = [i for i in self.interventi.all() if i.tipo == Intervento.Tipo.CORREZIONE]
        for documento in sorted((d for a in self.attivita.all() for d in a.documenti.all()), key=lambda d: -d.pk):
            ultimo = documento.codice not in visti
            if not ultimo:
                documento.nota = t("Sostituito da una versione più recente")
            elif documento.attivita.superata_da_id:
                documento.nota = t("Creato in un passaggio che ora va rifatto")
            elif any(i.quando > documento.creato and usa_dati(previsti.get(documento.codice), i.chiavi) for i in correzioni):
                documento.nota = t("Contiene i dati di prima dell'ultima correzione")
            elenco.append((documento, ultimo))
            visti.add(documento.codice)
        return elenco

    @property
    def annullabile(self):
        attive = self.attive
        return self.stato == self.Stato.IN_CORSO and bool(attive) and all(
            self.scheda(a.codice).get("annullabile") for a in attive)


def va_creato(documento, dati):
    regola = documento.get("solo_se")
    return regola is None or dati.get(regola["campo"]) in regola["valori"]


def usa_dati(documento, chiavi):
    """Dice se un documento della stampa unione richiama uno di questi dati."""
    testo = json.dumps(documento, ensure_ascii=False)
    regola = (documento or {}).get("solo_se") or {}
    return f"campo:{regola.get('campo')}" in chiavi or any(f'"{c}"' in testo for c in chiavi)


class AttivitaQuerySet(models.QuerySet):
    def aperte(self):
        return self.filter(completata_il=None, superata_da=None, richiesta__stato=Richiesta.Stato.IN_CORSO)

    def senza_persona(self):
        """Quelle che nessuno può svolgere finché l'amministratore non le assegna."""
        piene = Group.objects.filter(user__is_active=True).values("pk")
        return self.aperte().filter(Q(assegnata_a=None, ruolo=None) | Q(assegnata_a=None) & ~Q(ruolo__in=piene) | Q(assegnata_a__is_active=False))


class Attivita(models.Model):
    """Un passaggio affidato a una persona. Quelle completate formano lo storico."""

    richiesta = models.ForeignKey(Richiesta, on_delete=models.PROTECT, related_name="attivita")
    compito = models.UUIDField(editable=False)
    codice = models.CharField(max_length=100, editable=False)
    nome = models.CharField(max_length=200, editable=False)
    ruolo = models.ForeignKey(Group, on_delete=models.PROTECT, null=True, editable=False, related_name="+")
    assegnata_a = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="attivita_assegnate")
    assegnata_da = models.ForeignKey(  # chi l'ha affidata dall'amministrazione: in quel caso il ruolo non serve
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, editable=False, related_name="+")
    regola_ignorata = models.CharField(  # compilata solo se l'amministrazione ha forzato l'assegnazione
        max_length=300, blank=True, editable=False)
    variabile = models.CharField(  # il nome che si legge della variabile da cui viene la persona: in quel caso non c'è un ruolo
        max_length=300, blank=True, editable=False)
    scheda_compilata = models.JSONField("modulo compilato", null=True, editable=False)  # solo se dopo il completamento quel modulo è cambiato
    scelto = models.CharField(  # il nome dell'utente scelto nel processo, o del gruppo se non esiste più: in quel caso non c'è un ruolo
        "scelto nel processo", max_length=300, blank=True, editable=False)
    da_assegnare = models.CharField(  # perché non c'è una persona: la sceglie l'amministratore
        max_length=300, blank=True, editable=False)
    creata = models.DateTimeField(auto_now_add=True)
    completata_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, editable=False, related_name="+")
    completata_il = models.DateTimeField(null=True, editable=False)
    esito = models.CharField(max_length=200, blank=True, editable=False)
    dati = models.JSONField(default=dict, editable=False)
    # Quando l'amministratore riporta indietro la richiesta: i passi da rifare restano nello storico, ma non contano più.
    superata_da = models.ForeignKey("Intervento", on_delete=models.PROTECT, null=True, editable=False, related_name="superate")
    riportata_da = models.ForeignKey("Intervento", on_delete=models.PROTECT, null=True, editable=False, related_name="riaperte")

    objects = AttivitaQuerySet.as_manager()

    class Meta:
        verbose_name = "attività"
        verbose_name_plural = "attività"
        ordering = ["creata", "pk"]
        constraints = [models.UniqueConstraint(fields=["richiesta", "compito"], name="compito_unico")]

    def __str__(self):
        return f"{self.nome} ({self.richiesta})"

    @property
    def scheda(self):
        """Il modulo di questo passaggio: se è completato, quello che è stato compilato, anche se poi è cambiato."""
        adesso = self.richiesta.moduli.get("attivita", {}).get(self.codice, {})
        if self.scheda_compilata is not None:
            return {**self.scheda_compilata, "variabili": adesso.get("variabili", [])}
        return self.richiesta.scheda(self.codice)

    @property
    def impronta_modulo(self):
        """Cambia quando cambiano i campi: serve a chi ha il modulo aperto mentre se ne pubblica un altro."""
        campi = self.richiesta.moduli.get("attivita", {}).get(self.codice, {}).get("campi", [])
        return hashlib.sha256(json.dumps(campi, sort_keys=True).encode()).hexdigest()[:16]

    @property
    def a_tutto_schermo(self):
        """Riguarda solo l'aspetto: vale la scelta di adesso nel processo, anche per le richieste già avviate."""
        return self.richiesta.processo.moduli.get("attivita", {}).get(self.codice, {}).get("larghezza") == "piena"

    @property
    def giorni(self):
        """Da quanti giorni di calendario aspetta."""
        return max((timezone.localdate() - timezone.localdate(self.creata)).days, 0)

    @property
    def attesa(self):
        return (t("oggi"), t("da ieri"))[self.giorni] if self.giorni < 2 else t("da {giorni} giorni", giorni=self.giorni)

    @property
    def livello(self):
        """Quanto è urgente: dà il colore, sempre accompagnato dal testo di `attesa`."""
        return "ritardo" if self.giorni > 7 else "attenzione" if self.giorni > 3 else "recente"

    @property
    def allegati_validi(self):
        return [f for f in self.allegati.all() if f.tolto_da_id is None]

    def in_attesa_di(self):
        if self.assegnata_a:
            return self.assegnata_a.get_full_name() or self.assegnata_a.username
        return self.ruolo.name if self.ruolo else t("un amministratore, che deve assegnarla")

    @property
    def perche_da_assegnare(self):
        """Vuoto se qualcuno può svolgerla."""
        if self.assegnata_a:
            return "" if self.assegnata_a.is_active else t("{persona} non è più un utente attivo.", persona=self.in_attesa_di())
        if self.ruolo_vuoto:
            return t("Nel gruppo «{ruolo}» non c'è nessuna persona attiva.", ruolo=self.ruolo)
        return "" if self.ruolo_id else self.da_assegnare

    @property
    def ruolo_vuoto(self):
        """Il ruolo c'è ma nessuno può svolgerla: appena una persona vi entra, l'attività torna da prendere in carico."""
        return self.ruolo_id is not None and not self.ruolo.user_set.filter(is_active=True).exists()


class Intervento(models.Model):
    """Ciò che l'amministratore cambia in una richiesta fuori dal suo percorso normale. Non si modifica e non si cancella."""

    class Tipo(models.TextChoices):
        RITORNO = "ritorno", "Ritorno a un passo precedente"
        CORREZIONE = "correzione", "Correzione dei dati"
        ALLEGATI = "allegati", "Allegati aggiunti o tolti"

    richiesta = models.ForeignKey(Richiesta, on_delete=models.PROTECT, related_name="interventi")
    attivita = models.ForeignKey(Attivita, on_delete=models.PROTECT, related_name="interventi")
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    quando = models.DateTimeField(auto_now_add=True)
    motivo = models.TextField(blank=True)
    modifiche = models.JSONField(default=list)  # {"campo", "prima", "dopo"} oppure {"campo", "file", "azione"}
    avviso = models.TextField(blank=True)

    class Meta:
        verbose_name = "intervento"
        verbose_name_plural = "interventi"
        ordering = ["pk"]

    def __str__(self):
        return f"{self.get_tipo_display()} ({self.richiesta})"

    @property
    def chiavi(self):
        """I dati cambiati, con i nomi che usano i documenti."""
        campi = {m["campo"] for m in self.modifiche if "file" not in m}
        return {f"campo:{c}" for c in campi} | ({"richiesta:titolo"} if "oggetto" in campi else set()) | (
            {f"attivita:{self.attivita.codice}:esito"} if self.attivita.scheda.get("campo_esito") in campi else set())


def percorso_allegato(allegato, nome):
    return f"{allegato.attivita.richiesta_id}/{uuid.uuid4().hex}{Path(nome).suffix.lower()}"


class Allegato(models.Model):
    attivita = models.ForeignKey(Attivita, on_delete=models.PROTECT, related_name="allegati")
    campo = models.CharField(max_length=100)
    nome = models.CharField(max_length=255)
    file = models.FileField(upload_to=percorso_allegato)
    # Un allegato tolto resta nell'archivio: lo vede solo l'amministratore, che può rimetterlo.
    tolto_da = models.ForeignKey(Intervento, on_delete=models.PROTECT, null=True, editable=False, related_name="allegati_tolti")

    class Meta:
        verbose_name = "allegato"
        verbose_name_plural = "allegati"

    def __str__(self):
        return self.nome

    @property
    def da_mostrare(self):
        """Vero se sta in un campo «immagine»: si vede nella pagina, invece di scaricarlo."""
        return any(c["nome"] == self.campo and c["tipo"] == "immagine" for c in self.attivita.scheda.get("campi", []))


def percorso_documento(documento, nome):
    return f"{documento.attivita.richiesta_id}/{uuid.uuid4().hex}{Path(nome).suffix}"


class Documento(models.Model):
    """PDF e Word creati quando un'attività è stata completata. Restano com'erano, anche se poi i dati cambiano."""

    attivita = models.ForeignKey(Attivita, on_delete=models.PROTECT, related_name="documenti")
    codice = models.CharField(max_length=100)
    titolo = models.CharField(max_length=200)
    file = models.FileField(upload_to=percorso_documento)
    word = models.FileField(upload_to=percorso_documento, blank=True)  # manca nei documenti creati prima della 1.1.0
    creato = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "documento"
        verbose_name_plural = "documenti"
        ordering = ["-pk"]

    def __str__(self):
        return self.titolo

    @property
    def nome_file(self):
        return f"{get_valid_filename(self.titolo)}_{self.attivita.richiesta_id}.pdf"

    @property
    def nome_word(self):
        return self.nome_file.removesuffix("pdf") + "docx"


class Email(models.Model):
    """Un messaggio per un destinatario. Si scrive insieme ai dati della richiesta e parte subito dopo, da sé."""

    class Stato(models.TextChoices):
        IN_ATTESA = "in_attesa", "Da inviare"
        IN_INVIO = "in_invio", "In invio"
        INVIATA = "inviata", "Inviata"
        ERRORE = "errore", "Non inviata"

    richiesta = models.ForeignKey(Richiesta, on_delete=models.PROTECT, related_name="email")
    attivita = models.ForeignKey(Attivita, on_delete=models.PROTECT, null=True, related_name="email")
    account = models.ForeignKey(AccountPosta, on_delete=models.SET_NULL, null=True, related_name="+")
    persona = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    destinatario = models.CharField(max_length=254, blank=True)
    nome_destinatario = models.CharField(max_length=300, blank=True)
    rispondi_a = models.EmailField(blank=True)
    oggetto = models.CharField(max_length=300)
    testo = models.TextField()
    html = models.TextField()
    documenti = models.ManyToManyField(Documento, related_name="+")
    stato = models.CharField(max_length=10, choices=Stato, default=Stato.IN_ATTESA, db_index=True)
    tentativi = models.PositiveSmallIntegerField(default=0)
    prossimo_tentativo = models.DateTimeField(default=timezone.now)
    errore = models.CharField(max_length=500, blank=True)
    creata = models.DateTimeField(auto_now_add=True)
    inviata_il = models.DateTimeField(null=True)

    class Meta:
        verbose_name = "email"
        verbose_name_plural = "email"
        ordering = ["-pk"]

    def __str__(self):
        return f"{self.oggetto} ({self.destinatario or self.nome_destinatario})"


class Preferenza(models.Model):
    """Ciò che ognuno sceglie per sé. Chi non ha scelto usa la lingua predefinita."""

    utente = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="preferenza")
    lingua = models.CharField(max_length=12)

    class Meta:
        verbose_name = "preferenza"
        verbose_name_plural = "preferenze"

    def __str__(self):
        return f"{self.utente}: {self.lingua}"
