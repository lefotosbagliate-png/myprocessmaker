"""I certificati di cifratura: quale è in uso, se va bene, e come si carica quello dell'ente. Li usa il pannello di controllo."""

import base64
import ipaddress
import os
import ssl
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from django.conf import settings

from . import https
from .formati import breve
from .lingue import t

CARTELLA = settings.DATI_DIR / "certificati"  # quelli caricati: fuori da «https», che un ripristino sostituisce


def file_in_uso():
    """Il certificato del programma, o quello del solo pannello se il programma non ne ha mai avuto uno."""
    if settings.CERTIFICATO:
        return Path(settings.CERTIFICATO)
    return (settings.HTTPS_DIR if https.ha_il_suo() else settings.DATI_DIR / "pannello") / "certificato.crt"


def _leggi(file):
    contenuto = file.read_bytes()
    if file.suffix.lower() in (".pfx", ".p12"):
        _, primo, altri = pkcs12.load_key_and_certificates(contenuto, settings.PASSWORD_CERTIFICATO.encode() or None)
        if primo is None:
            raise ValueError(t("il file non contiene un certificato"))
        return [primo, *altri]
    return x509.load_pem_x509_certificates(contenuto)


def _impronta(certificato):
    return certificato.fingerprint(hashes.SHA256()).hex()


def impronta_in_uso():
    return _impronta(_leggi(file_in_uso())[0])


def _nome(nome):
    comune = nome.get_attributes_for_oid(NameOID.COMMON_NAME) or nome.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    return str(comune[0].value) if comune else nome.rfc4514_string()


def nomi(certificato):
    try:
        scritti = certificato.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return [str(v) for v in [*scritti.get_values_for_type(x509.DNSName), *scritti.get_values_for_type(x509.IPAddress)]]


def _comprende(scritti, nome):
    nome = nome.lower().strip("[]")
    try:
        return str(ipaddress.ip_address(nome)) in scritti
    except ValueError:
        scritti = [s.lower() for s in scritti]
        return nome in scritti or ("." in nome and f"*.{nome.split('.', 1)[1]}" in scritti)


def _si_firma_da_solo(certificato):
    try:
        certificato.verify_directly_issued_by(certificato)
        return True
    except (ValueError, TypeError, InvalidSignature):
        return False


def descrivi(attesi):
    """Che cosa mostra il pannello. `attesi` sono i nomi con cui i colleghi aprono il programma."""
    file = file_in_uso()
    dati = {"dell_ente": bool(settings.CERTIFICATO), "programma": settings.HTTPS, "in_rete": settings.IN_RETE, "esiste": file.exists(), "file": str(file)}
    if not dati["esiste"]:
        return dati
    primo, *altri = _leggi(file)
    # Sui PC si installa solo un certificato che garantisce da sé: il nostro, o la radice dell'ente se è nel file.
    radice = next((c for c in [primo, *altri] if _si_firma_da_solo(c)), None)
    scritti = nomi(primo)
    return {**dati, "intestato": _nome(primo.subject), "emesso": _nome(primo.issuer), "nomi": scritti, "impronta": _impronta(primo),
            "dal": primo.not_valid_before_utc.isoformat(), "al": primo.not_valid_after_utc.isoformat(),
            "giorni": (primo.not_valid_after_utc - datetime.now(timezone.utc)).days,
            "mancano": [n for n in attesi if not _comprende(scritti, n)],
            "da_installare": radice.public_bytes(serialization.Encoding.PEM).decode() if radice else ""}


def crea(attesi):
    """Rifà il certificato del programma, o del pannello se il programma non ne ha mai avuto uno. Quello di prima resta accanto."""
    if https.ha_il_suo():
        https.certificato_proprio(settings.HTTPS_DIR, https.nomi_certificato(settings.ALLOWED_HOSTS), forza=True)
    else:
        https.certificato_proprio(settings.DATI_DIR / "pannello", https.nomi_certificato([*attesi, "localhost", "127.0.0.1"]), forza=True)


# --- certificato dell'ente

def _certificati(contenuto):
    if b"-----BEGIN" in contenuto:
        return x509.load_pem_x509_certificates(contenuto)
    return [x509.load_der_x509_certificate(contenuto)]


def _chiave(contenuto, password):
    leggi = serialization.load_pem_private_key if b"-----BEGIN" in contenuto else serialization.load_der_private_key
    try:
        return leggi(contenuto, password)
    except TypeError:
        if password:  # la password c'è, ma la chiave non è protetta
            return leggi(contenuto, None)
        raise https.ErroreHttps(t("La chiave è protetta: scrivi la sua password.")) from None


def carica(certificato, chiave, password):
    """Controlla il certificato ricevuto e lo salva con la sua chiave. Restituisce i percorsi da scrivere nelle impostazioni."""
    certificato, chiave, password = base64.b64decode(certificato), base64.b64decode(chiave), password.encode() or None
    if b"-----BEGIN" in certificato or chiave:
        try:
            tutti = _certificati(certificato)
        except ValueError as errore:
            raise https.ErroreHttps(t("Il primo file non è un certificato .pfx, .p12, .crt, .cer o .pem leggibile.")) from errore
        if not chiave and b"PRIVATE KEY-----" not in certificato:
            raise https.ErroreHttps(t("Manca la chiave privata: aggiungi anche il file .key, oppure usa un file .pfx."))
        try:
            privata = _chiave(chiave or certificato, password)
        except ValueError as errore:
            raise https.ErroreHttps(t("Non riesco a leggere la chiave: controlla il file e la password.")) from errore
    else:
        try:
            privata, primo, altri = pkcs12.load_key_and_certificates(certificato, password)
        except ValueError as errore:
            try:
                _certificati(certificato)
            except ValueError:
                raise https.ErroreHttps(t("Non riesco ad aprire il file: controlla che sia un .pfx e che la password sia giusta.")) from errore
            raise https.ErroreHttps(t("Manca la chiave privata: aggiungi anche il file .key, oppure usa un file .pfx.")) from errore
        if privata is None:
            raise https.ErroreHttps(t("Il file non contiene la chiave privata: esporta di nuovo il certificato includendola."))
        tutti = [c for c in (primo, *altri) if c]
    pubblica = _spki(privata.public_key())
    primo = next((c for c in tutti if _spki(c.public_key()) == pubblica), None)
    if primo is None:
        raise https.ErroreHttps(t("La chiave non corrisponde al certificato."))
    adesso = datetime.now(timezone.utc)
    if primo.not_valid_after_utc < adesso:
        raise https.ErroreHttps(t("Il certificato è scaduto il {giorno}.", giorno=breve(primo.not_valid_after_utc)))
    if primo.not_valid_before_utc > adesso:
        raise https.ErroreHttps(t("Il certificato vale solo dal {giorno}.", giorno=breve(primo.not_valid_before_utc)))
    try:
        usi = primo.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        usi = [ExtendedKeyUsageOID.SERVER_AUTH]
    if ExtendedKeyUsageOID.SERVER_AUTH not in usi and ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE not in usi:
        raise https.ErroreHttps(t("Questo certificato non è per un server: forse è per la firma o per l'accesso di una persona."))
    CARTELLA.mkdir(exist_ok=True)
    nome = f"ente-{datetime.now():%Y-%m-%d-%H%M%S}"
    file, file_chiave = CARTELLA / f"{nome}.crt", CARTELLA / f"{nome}-chiave.pem"
    with open(os.open(file_chiave, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(https.pem_chiave(privata))
    file.write_bytes(b"".join(c.public_bytes(serialization.Encoding.PEM) for c in [primo, *(c for c in tutti if c != primo)]))
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(file, file_chiave)
    except ssl.SSLError as errore:
        raise https.ErroreHttps(t("Il certificato non si può usare per un collegamento cifrato. ({errore})", errore=errore)) from errore
    return {"certificato": file.relative_to(settings.BASE_DIR).as_posix(), "chiave": file_chiave.relative_to(settings.BASE_DIR).as_posix()}


def _spki(pubblica):
    return pubblica.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
