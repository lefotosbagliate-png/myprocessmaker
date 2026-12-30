"""Email: si preparano insieme ai dati della richiesta e partono in sottofondo.

Così un server di posta lento o spento non ferma mai chi sta compilando un'attività.
"""

import base64
import hashlib
import imaplib
import logging
import re
import smtplib
import socket
import ssl
import threading
import time
from datetime import timedelta
from email.utils import formataddr, make_msgid

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives, get_connection
from django.core.mail.backends.smtp import EmailBackend
from django.db import close_old_connections, transaction
from django.utils import timezone
from django.utils.html import escape

from . import variabili
from .definizione import indirizzo_valido, voci_dati
from .formati import ValoreTabella, nome_persona
from .lingue import in_lingua, t
from .models import AccountPosta, Email
from .stampa import valori_richiesta

log = logging.getLogger(__name__)

ATTESA_RETE = 20  # secondi
ATTESE = [1, 5, 30, 120]  # minuti prima di ogni nuovo tentativo
MARCATORI = {"bold": "strong", "italic": "em", "underline": "u"}
DI_CONTROLLO = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_sveglia = threading.Event()


# --- account

def _cifrario():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"posta:" + settings.SECRET_KEY.encode()).digest()))


def cifra(password):
    return _cifrario().encrypt(password.encode()).decode() if password else ""


def _password(account):
    try:
        return _cifrario().decrypt(account.password_cifrata.encode()).decode() if account.password_cifrata else ""
    except InvalidToken:
        raise ErrorePosta(t("La password salvata non si può più leggere: scrivila di nuovo nell'account di posta.")) from None


class ErrorePosta(Exception):
    """Un problema spiegato a chi amministra. `definitivo`: riprovare non serve."""

    def __init__(self, messaggio, definitivo=False):
        super().__init__(messaggio)
        self.definitivo = definitivo


def _contesto(certificato):
    """Senza `certificato` valgono le autorità riconosciute dal computer; altrimenti solo quel certificato."""
    if not certificato:
        return ssl.create_default_context()
    contesto = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    contesto.check_hostname = False  # si accetta quel preciso certificato, qualunque nome riporti
    contesto.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    contesto.load_verify_locations(cadata=certificato)
    return contesto


def leggi_certificato(protocollo, server, porta, sicurezza):
    """Il certificato presentato dal server, da conservare quando chi amministra decide di fidarsene."""
    if sicurezza == "nessuna":
        return ""
    aperto = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    aperto.check_hostname, aperto.verify_mode = False, ssl.CERT_NONE
    try:
        if sicurezza == "ssl":
            with socket.create_connection((server, porta), ATTESA_RETE) as presa, \
                    aperto.wrap_socket(presa, server_hostname=server) as cifrata:
                return ssl.DER_cert_to_PEM_cert(cifrata.getpeercert(True))
        if protocollo == "smtp":
            with smtplib.SMTP(server, porta, timeout=ATTESA_RETE) as posta:
                posta.starttls(context=aperto)
                return ssl.DER_cert_to_PEM_cert(posta.sock.getpeercert(True))
        with imaplib.IMAP4(server, porta, timeout=ATTESA_RETE) as posta:
            posta.starttls(aperto)
            return ssl.DER_cert_to_PEM_cert(posta.sock.getpeercert(True))
    except (OSError, smtplib.SMTPException, imaplib.IMAP4.error) as errore:
        raise ErrorePosta(f"{protocollo.upper()}: {spiega(errore)}") from errore


def _testo(risposta):
    return risposta.decode("utf-8", "replace") if isinstance(risposta, bytes) else str(risposta)


def spiega(errore):
    """L'errore di rete in parole comprensibili."""
    if isinstance(errore, smtplib.SMTPAuthenticationError):
        return t("nome utente o password non accettati dal server ({smtp_error}).", smtp_error=_testo(errore.smtp_error))
    if isinstance(errore, ssl.SSLCertVerificationError):
        return (t("il certificato del server non è riconosciuto da questo computer. Se è il server del tuo ente, spunta "
                  "«Fidati del certificato di questo server» nell'account."))
    if isinstance(errore, ssl.SSLError):
        return t("la connessione cifrata non riesce: controlla porta e sicurezza ({reason}).", reason=errore.reason)
    if isinstance(errore, socket.gaierror):
        return t("il nome del server non esiste o non è raggiungibile.")
    if isinstance(errore, TimeoutError):
        return t("il server non risponde: controlla indirizzo e porta.")
    if isinstance(errore, ConnectionRefusedError):
        return t("il server rifiuta la connessione: controlla indirizzo e porta.")
    if isinstance(errore, smtplib.SMTPRecipientsRefused):
        return (t("destinatario rifiutato dal server:") + " ") + "; ".join(_testo(r) for _, r in errore.recipients.values())
    if isinstance(errore, smtplib.SMTPNotSupportedError):
        return t("il server non offre questo tipo di accesso o di cifratura: controlla la sicurezza e il nome utente.")
    if isinstance(errore, smtplib.SMTPServerDisconnected):
        return t("il server ha chiuso la connessione: controlla porta, sicurezza, nome utente e password.")
    if isinstance(errore, smtplib.SMTPResponseException):
        return t("il server ha rifiutato il messaggio ({smtp_code} {smtp_error}).", smtp_code=errore.smtp_code, smtp_error=_testo(errore.smtp_error))
    return str(errore) or type(errore).__name__


def _definitivo(errore):
    if isinstance(errore, smtplib.SMTPRecipientsRefused):
        return all(codice >= 500 for codice, _ in errore.recipients.values())
    return isinstance(errore, (smtplib.SMTPSenderRefused, smtplib.SMTPDataError)) and errore.smtp_code >= 500


class _Accesso:
    """smtplib accetta solo nomi utente e password senza lettere accentate."""

    def login(self, user, password, **altro):
        if (user + password).isascii():
            return super().login(user, password, **altro)
        self.ehlo_or_helo_if_needed()
        tipi = self.esmtp_features.get("auth", "").upper().split()
        if "PLAIN" in tipi:
            risposta = self.docmd("AUTH", "PLAIN " + base64.b64encode(f"\0{user}\0{password}".encode()).decode())
        elif "LOGIN" in tipi:
            risposta = self.docmd("AUTH", "LOGIN " + base64.b64encode(user.encode()).decode())
            if risposta[0] == 334:
                risposta = self.docmd(base64.b64encode(password.encode()).decode())
        else:
            raise smtplib.SMTPNotSupportedError("AUTH")
        if risposta[0] not in (235, 503):
            raise smtplib.SMTPAuthenticationError(*risposta)
        return risposta


class _Smtp(_Accesso, smtplib.SMTP):
    pass


class _SmtpSsl(_Accesso, smtplib.SMTP_SSL):
    pass


class Smtp(EmailBackend):
    def __init__(self, *args, certificato="", **altro):
        super().__init__(*args, **altro)
        if self.use_tls or self.use_ssl:
            self.ssl_context = _contesto(certificato)

    @property
    def connection_class(self):
        return _SmtpSsl if self.use_ssl else _Smtp


def spedisci(account, destinatario, oggetto, testo, html=None, rispondi_a="", allegati=()):
    """Invia un messaggio e ne salva la copia. Restituisce l'eventuale problema della copia, che non annulla l'invio."""
    messaggio = EmailMultiAlternatives(
        oggetto, testo, formataddr((account.nome_mittente, account.indirizzo)), [destinatario],
        reply_to=[rispondi_a] if rispondi_a else None,
        headers={"Message-ID": make_msgid(domain=account.indirizzo.rpartition("@")[2]), "Auto-Submitted": "auto-generated"})
    if html:
        messaggio.attach_alternative(html, "text/html")
    for nome, contenuto in allegati:
        messaggio.attach(nome, contenuto, "application/pdf")
    connessione = get_connection(
        settings.EMAIL_BACKEND, host=account.smtp_server, port=account.smtp_porta, username=account.utente,
        password=_password(account), use_tls=account.smtp_sicurezza == "starttls",
        use_ssl=account.smtp_sicurezza == "ssl", timeout=ATTESA_RETE, certificato=account.smtp_certificato)
    try:
        messaggio.connection = connessione
        messaggio.send()
    except (OSError, smtplib.SMTPException) as errore:
        raise ErrorePosta(t("SMTP: {errore}", errore=spiega(errore)), _definitivo(errore)) from errore
    if not account.imap_server:
        return ""
    try:
        _copia_inviata(account, messaggio.message().as_bytes(linesep="\r\n"))
    except (OSError, imaplib.IMAP4.error, ErrorePosta) as errore:
        log.warning("Copia non salvata nella posta inviata di %s: %s", account, errore)
        return t("Copia non salvata nella posta inviata. IMAP: {errore}", errore=spiega(errore))
    return ""


def _copia_inviata(account, contenuto):
    contesto = _contesto(account.imap_certificato) if account.imap_sicurezza != "nessuna" else None
    if account.imap_sicurezza == "ssl":
        posta = imaplib.IMAP4_SSL(account.imap_server, account.imap_porta, ssl_context=contesto, timeout=ATTESA_RETE)
    else:
        posta = imaplib.IMAP4(account.imap_server, account.imap_porta, timeout=ATTESA_RETE)
    with posta:
        if account.imap_sicurezza == "starttls":
            posta.starttls(contesto)
        posta._encoding = "utf-8"  # imaplib di suo rifiuta le password con lettere accentate
        posta.login(account.utente, _password(account))
        cartella = _utf7(account.imap_cartella) if account.imap_cartella else _posta_inviata(posta)
        esito, risposta = posta.append(f'"{cartella}"', r"(\Seen)", imaplib.Time2Internaldate(time.time()), contenuto)
        if esito != "OK":
            raise ErrorePosta(t("la cartella «{imap_cartella}» non accetta il messaggio ({risposta}).", imap_cartella=account.imap_cartella or cartella, risposta=_testo(risposta[0])))


def _posta_inviata(posta):
    """La cartella che il server segnala come posta inviata, o una con un nome consueto."""
    nomi = {}
    for riga in posta.list()[1] or []:
        trovato = re.match(r'\((?P<segni>[^)]*)\) (?:"[^"]*"|NIL) "?(?P<nome>.*?)"?$', _testo(riga or b""))
        if trovato and r"\sent" in trovato["segni"].lower():
            return trovato["nome"]
        if trovato:
            nomi[re.split(r"[./]", trovato["nome"])[-1].lower()] = trovato["nome"]
    for consueto in ("sent", "sent items", "sent messages", "inviata", "posta inviata", "inviati"):
        if consueto in nomi:
            return nomi[consueto]
    raise ErrorePosta(t("non trovo la cartella della posta inviata: scrivine il nome nell'account."))


def _utf7(nome):
    """Le cartelle IMAP con lettere accentate si scrivono in UTF-7 modificato."""
    def gruppo(m):
        return "&" + base64.b64encode(m[0].encode("utf-16-be")).decode().rstrip("=").replace("/", ",") + "-"
    nome = re.sub(r'(["\\])', r"\\\1", nome.replace("&", "&-"))
    return re.sub(r"[^\x20-\x7e]+", gruppo, nome)


# --- testi

def _valore(nodo, valori):
    if nodo["type"] == "text":
        return nodo["text"]
    return valori.get(nodo["attrs"]["chiave"], "") if nodo["type"] == "campo" else "\n"


def _in_testo(valore):
    if isinstance(valore, ValoreTabella):
        righe = [[nome for nome, _ in valore.colonne], *valore.righe, *([valore.totali] if valore.totali else [])]
        return "\n" + "\n".join(" | ".join(riga) for riga in righe) + "\n"
    return valore


def testo_semplice(contenuto, valori):
    def scrivi(nodo, rientro=""):
        figli = nodo.get("content", [])
        match nodo["type"]:
            case "text" | "campo" | "hardBreak":
                return _in_testo(_valore(nodo, valori))
            case "paragraph" | "heading":
                return "".join(scrivi(f) for f in figli) + "\n"
            case "bulletList" | "orderedList":
                primo = (nodo.get("attrs") or {}).get("start") or 1
                segni = [f"{primo + i}. " if nodo["type"] == "orderedList" else "- " for i in range(len(figli))]
                return "".join(rientro + s + "".join(scrivi(x, rientro + "  ") for x in f.get("content", []))
                               for s, f in zip(segni, figli))
            case "tableRow":
                return " | ".join(scrivi(f).strip().replace("\n", " ") for f in figli) + "\n"
            case "horizontalRule":
                return "-" * 30 + "\n"
        return "".join(scrivi(f, rientro) + ("\n" if nodo["type"] == "doc" and f["type"] != "paragraph" else "") for f in figli)
    return re.sub(r"\n{3,}", "\n\n", DI_CONTROLLO.sub("", scrivi(contenuto))).strip() + "\n"


CELLA = "border:1px solid #8a949c;padding:4px 8px;vertical-align:top"
TABELLA = "border-collapse:collapse;margin:0 0 12px"


def _tabella_html(tabella):
    def riga(valori, nome="td", stile=""):
        celle = "".join(
            f'<{nome} style="{CELLA};text-align:{"right" if destra else "left"}{stile}">{escape(v)}</{nome}>'
            for v, (_, destra) in zip(valori, tabella.colonne))
        return f"<tr>{celle}</tr>"
    corpo = riga([n for n, _ in tabella.colonne], "th", ";background:#eef1f3") + "".join(map(riga, tabella.righe))
    if tabella.totali:
        corpo += riga(tabella.totali, stile=";font-weight:bold")
    return f'<table style="{TABELLA}">{corpo}</table>'


def testo_html(contenuto, valori):
    """HTML con gli stili in linea, come vogliono i programmi di posta."""
    def stile(nodo, base):
        allinea = (nodo.get("attrs") or {}).get("textAlign")
        return base + (f";text-align:{allinea}" if allinea in ("left", "center", "right", "justify") else "")

    def in_riga(nodi):
        pezzi = []
        for nodo in nodi:
            valore = _valore(nodo, valori)
            if isinstance(valore, ValoreTabella):
                valore = _in_testo(valore)
            pezzo = escape(DI_CONTROLLO.sub("", valore)).replace("\n", "<br>")
            if nodo["type"] == "campo" and nodo["attrs"]["chiave"] == "richiesta:collegamento" and valore.startswith("http"):
                pezzo = f'<a href="{pezzo}">{pezzo}</a>'
            for segno in nodo.get("marks", []):
                pezzo = f"<{MARCATORI[segno['type']]}>{pezzo}</{MARCATORI[segno['type']]}>"
            pezzi.append(pezzo)
        return "".join(pezzi)

    def scrivi(nodo):
        figli, attributi = nodo.get("content", []), nodo.get("attrs") or {}
        match nodo["type"]:
            case "paragraph":
                # Una tabella compilata non può stare dentro un paragrafo.
                pezzi, gruppo = [], []
                for figlio in [*figli, None]:
                    valore = _valore(figlio, valori) if figlio else None
                    if figlio and not isinstance(valore, ValoreTabella):
                        gruppo.append(figlio)
                        continue
                    if gruppo or not figli:
                        pezzi.append(f'<p style="{stile(nodo, "margin:0 0 12px")}">{in_riga(gruppo) or "&nbsp;"}</p>')
                    gruppo = []
                    if figlio and valore.righe:
                        pezzi.append(_tabella_html(valore))
                return "".join(pezzi)
            case "heading":
                livello = attributi["level"]
                return f'<h{livello} style="{stile(nodo, "margin:16px 0 8px")}">{in_riga(figli)}</h{livello}>'
            case "horizontalRule":
                return '<hr style="border:0;border-top:1px solid #8a949c">'
            case "table":
                return f'<table style="{TABELLA}">{"".join(map(scrivi, figli))}</table>'
            case "tableCell" | "tableHeader":
                nome = "th" if nodo["type"] == "tableHeader" else "td"
                aspetto = CELLA + (";background:#eef1f3;font-weight:normal;text-align:left" if nome == "th" else "")
                unite = "".join(f' {k}="{attributi[k]}"' for k in ("colspan", "rowspan") if attributi.get(k, 1) > 1)
                return f'<{nome} style="{aspetto}"{unite}>{"".join(map(scrivi, figli))}</{nome}>'
        nome = {"bulletList": "ul", "orderedList": "ol", "listItem": "li", "tableRow": "tr"}.get(nodo["type"])
        dentro = "".join(map(scrivi, figli))
        inizio = f' start="{attributi["start"]}"' if nome == "ol" and type(attributi.get("start")) is int else ""
        return f"<{nome}{inizio}>{dentro}</{nome}>" if nome else dentro

    return ('<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"></head>'
            '<body style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.45;color:#1c2329">'
            f"{scrivi(contenuto)}</body></html>")


def oggetto(contenuto, valori):
    return re.sub(r"\s+", " ", testo_semplice(contenuto, valori)).strip()[:300]


# --- preparazione

def _nome(persona):
    return persona.get_full_name() or persona.username


def _destinatari(email, richiesta, dati, attivita, incaricati):
    """Elenco di (persona, indirizzo, nome, problema). Le persone senza indirizzo restano nel registro, con il motivo."""
    persone, altri, voci = [], [], voci_dati(richiesta.moduli)
    for a in email["a"]:
        tipo, _, resto = a.partition(":")
        if tipo == "richiedente":
            persone.append(richiesta.richiedente)
        elif tipo == "incaricato":
            persone += incaricati
        elif tipo == "svolta":
            fatte = [x for x in richiesta.attivita.all() if x.codice == resto and x.completata_il and not x.superata_da_id]
            if fatte:
                persone.append(max(fatte, key=lambda x: x.completata_il).completata_da)
        elif tipo == "ruolo":
            trovate = list(get_user_model().objects.filter(is_active=True, groups__name=resto))
            persone += trovate
            if not trovate:
                altri.append((None, "", t("ruolo {resto}", resto=resto), t("Nessuna persona attiva ha questo ruolo.")))
        elif tipo == "campo" and voci.get(resto, {}).get("tipo") == "persona":
            persona = variabili.persona(dati.get(resto))
            if persona and persona.is_active:
                persone.append(persona)
            elif dati.get(resto):
                altri.append((None, "", nome_persona(dati[resto]), t("Questa persona non è più un utente attivo.")))
        else:
            indirizzo = str(dati.get(resto) or "").strip() if tipo == "campo" else a
            if indirizzo:  # un campo lasciato vuoto non è un errore
                valido = indirizzo_valido(indirizzo)
                altri.append((None, indirizzo[:254], "", "" if valido else t("L'indirizzo scritto nel modulo non è valido.")))
    viste = {}
    for persona in persone:
        problema = "" if indirizzo_valido(persona.email) else t("Questa persona non ha un indirizzo email valido tra i suoi dati.")
        viste.setdefault(persona.email.lower() or persona.pk, (persona, persona.email, _nome(persona), problema))
    for altro in altri:
        viste.setdefault(altro[1].lower() or altro[2], altro)
    return list(viste.values())


@in_lingua()  # chi riceve non è chi ha premuto il pulsante
def prepara_email(richiesta, momento, utente, dati, attivita=None, incaricati=(), solo_incaricati=False):
    """Mette in attesa le email previste per `momento`. Va chiamata nella transazione che cambia la richiesta."""
    previste = [e for e in richiesta.moduli.get("email", []) if e["quando"] == momento
                and (attivita is None or e["attivita"] in ("*", attivita.codice))
                and ("solo_se" not in e or dati.get(e["solo_se"]["campo"]) in e["solo_se"]["valori"])]
    if solo_incaricati:
        previste = [{**e, "a": ["incaricato"]} for e in previste if "incaricato" in e["a"]]
    if not previste:
        return
    chi = attivita.completata_da if attivita and attivita.completata_da_id else utente
    valori = valori_richiesta(richiesta, dati) | {
        "richiesta:collegamento": settings.COLLEGAMENTO + richiesta.get_absolute_url(),
        "richiesta:esito": richiesta.stato_leggibile,
        "questa:attivita": attivita.nome if attivita else "",
        "questa:persona": _nome(chi),
        "questa:esito": attivita.esito if attivita else "",
    }
    account = {a.pk: a for a in AccountPosta.objects.filter(attivo=True)}
    predefinito = next((a for a in account.values() if a.predefinito), None)
    ultimi = {}
    for fatta in richiesta.attivita.filter(superata_da=None).prefetch_related("documenti"):
        for documento in fatta.documenti.all():
            ultimi[documento.codice] = max(documento, ultimi.get(documento.codice, documento), key=lambda d: d.pk)
    for email in previste:
        mittente = account.get(email["da"]) if "da" in email else predefinito
        rispondi = {"richiedente": richiesta.richiedente, "svolta": chi}.get(email.get("rispondi_a"))
        for persona, indirizzo, nome, problema in _destinatari(email, richiesta, dati, attivita, incaricati):
            if not problema and mittente is None:
                problema = t("Manca l'account di posta da cui inviare.")
            suoi = {**valori, "destinatario:nome": nome}
            nuova = Email.objects.create(
                richiesta=richiesta, attivita=attivita, account=mittente, persona=persona, destinatario=indirizzo, nome_destinatario=nome,
                rispondi_a=rispondi.email if rispondi and indirizzo_valido(rispondi.email) else "",
                oggetto=oggetto(email["oggetto"], suoi) or t("(senza oggetto)"),
                testo=testo_semplice(email["contenuto"], suoi), html=testo_html(email["contenuto"], suoi),
                stato=Email.Stato.ERRORE if problema else Email.Stato.IN_ATTESA, errore=problema)
            nuova.documenti.set(ultimi[n] for n in email.get("allega", []) if n in ultimi)
    transaction.on_commit(_sveglia.set)


# --- invio in sottofondo

def invia_in_attesa():
    """Invia le email pronte, una alla volta. Restituisce quante ne ha provate."""
    provate = 0
    pronte = Email.objects.filter(stato=Email.Stato.IN_ATTESA, prossimo_tentativo__lte=timezone.now())
    for pk in list(pronte.order_by("pk").values_list("pk", flat=True)[:100]):
        # Chi riesce a cambiare lo stato è l'unico a inviarla.
        if not Email.objects.filter(pk=pk, stato=Email.Stato.IN_ATTESA).update(stato=Email.Stato.IN_INVIO):
            continue
        provate += 1
        _invia(Email.objects.select_related("account").get(pk=pk))
    return provate


def _invia(email):
    email.tentativi += 1
    try:
        if email.account is None or not email.account.attivo:
            raise ErrorePosta(t("L'account di posta non c'è più o non è attivo."), definitivo=True)
        allegati = []
        for documento in email.documenti.all():
            with documento.file.open("rb") as file:
                allegati.append((documento.nome_file, file.read()))
        email.errore = spedisci(email.account, email.destinatario, email.oggetto, email.testo, email.html,
                                email.rispondi_a, allegati)[:500]
        email.stato, email.inviata_il = Email.Stato.INVIATA, timezone.now()
    except Exception as errore:  # qualunque problema va nel registro: qui non c'è nessuno a cui mostrarlo
        if not isinstance(errore, ErrorePosta):
            log.exception("Email %s non inviata", email.pk)
        email.errore = (str(errore) or type(errore).__name__)[:500]
        finita = getattr(errore, "definitivo", False) or email.tentativi > len(ATTESE)
        email.stato = Email.Stato.ERRORE if finita else Email.Stato.IN_ATTESA
        if not finita:
            email.prossimo_tentativo = timezone.now() + timedelta(minutes=ATTESE[email.tentativi - 1])
    email.save(update_fields=["tentativi", "errore", "stato", "inviata_il", "prossimo_tentativo"])


def rimetti_in_attesa(email):
    """Prova di nuovo le email non inviate, con l'indirizzo e l'account di adesso."""
    predefinito = AccountPosta.objects.filter(attivo=True, predefinito=True).first()
    rimesse = 0
    for una in email.filter(stato=Email.Stato.ERRORE).select_related("account", "persona"):
        if una.account is None or not una.account.attivo:
            una.account = predefinito
        if not indirizzo_valido(una.destinatario):
            una.destinatario = una.persona.email if una.persona else una.destinatario
        if una.account and indirizzo_valido(una.destinatario):
            una.stato, una.tentativi, una.errore, una.prossimo_tentativo = Email.Stato.IN_ATTESA, 0, "", timezone.now()
            una.save()
            rimesse += 1
    transaction.on_commit(_sveglia.set)
    return rimesse


def avvia_invio():
    """Avvia il filo che invia. Lo fa solo il programma vero, non i comandi e le prove."""
    # Interrotte da uno spegnimento: forse sono arrivate, quindi non si ripetono da sole.
    Email.objects.filter(stato=Email.Stato.IN_INVIO).update(
        stato=Email.Stato.ERRORE,
        errore=t("Il programma si è fermato durante l'invio: controlla se è arrivata prima di inviarla di nuovo."))
    threading.Thread(target=_ciclo, name="email", daemon=True).start()


def _ciclo():
    while True:
        try:
            close_old_connections()
            _sveglia.clear()
            while invia_in_attesa():
                pass
        except Exception:
            log.exception("Invio delle email interrotto: riprovo tra poco")
        finally:
            close_old_connections()
        _sveglia.wait(20)
