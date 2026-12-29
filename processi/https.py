"""Il server web, con o senza cifratura (HTTPS), e il certificato che il programma si crea da solo."""

import ipaddress
import os
import re
import socket
import ssl
import tempfile
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cheroot import wsgi
from cheroot.makefile import MakeFile
from cheroot.server import HTTPConnection
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from django.conf import settings

from .lingue import t

DURATA = timedelta(days=5 * 365)


class ErroreHttps(Exception):
    pass


# --- certificato

def contesto():
    """Restituisce il contesto TLS e gli avvisi da mostrare a chi avvia il programma."""
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    avvisi = []
    if settings.CERTIFICATO:
        file, chiave, password = Path(settings.CERTIFICATO), settings.CHIAVE or None, settings.PASSWORD_CERTIFICATO
        try:
            if file.suffix.lower() in (".pfx", ".p12"):
                certificato = _carica_pfx(tls, file, password)
            else:
                # Una password sbagliata deve dare errore, non fermarsi a chiederla sul terminale.
                tls.load_cert_chain(file, chiave, password)
                certificato = x509.load_pem_x509_certificate(file.read_bytes())
        except (OSError, ValueError) as errore:
            raise ErroreHttps(t("Non riesco a usare il certificato {file}. Controlla file, chiave e password. ({errore})", file=file, errore=errore)) from errore
    else:
        file, chiave, nuovo = certificato_proprio(settings.HTTPS_DIR, nomi_certificato(settings.ALLOWED_HOSTS))
        tls.load_cert_chain(file, chiave)
        certificato = x509.load_pem_x509_certificate(file.read_bytes())
        if nuovo:
            avvisi.append(t("Ho creato un certificato nuovo: {file}\nFinché non lo installi sui computer dei colleghi, il browser "
                            "mostra un avviso. Vedi LEGGIMI.md.", file=file))
    mancano = (certificato.not_valid_after_utc - datetime.now(timezone.utc)).days
    if mancano < 30:
        avvisi.append(t("Attenzione: il certificato è scaduto.") if mancano < 0
                      else t("Attenzione: il certificato scade tra {mancano} giorni.", mancano=mancano))
    return tls, avvisi


def contesto_di_prima():
    """Se il programma non è più cifrato: il certificato che usava, solo per rimandare all'indirizzo nuovo chi apre quello con https."""
    try:
        if settings.CERTIFICATO:
            return contesto()[0]
        file = settings.HTTPS_DIR / "certificato.crt"
        if not file.exists():
            return None
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(file, settings.HTTPS_DIR / "chiave.pem")
        return tls
    except (ErroreHttps, OSError, ValueError):
        return None


def ha_il_suo():
    """Il programma ha un certificato suo, in uso o messo da parte: il pannello usa lo stesso, così sui PC se ne installa uno solo."""
    return settings.HTTPS or (settings.HTTPS_DIR / "certificato.crt").exists()


def _pem_da_pfx(file, password):
    chiave, certificato, altri = pkcs12.load_key_and_certificates(file.read_bytes(), password.encode() or None)
    if chiave is None or certificato is None:
        raise ValueError(t("il file non contiene un certificato con la sua chiave"))
    return pem_chiave(chiave) + b"".join(uno.public_bytes(serialization.Encoding.PEM) for uno in (certificato, *altri)), certificato


def pem_chiave(chiave):
    return chiave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def pem_del_programma():
    """Il certificato della suite con la sua chiave, in un testo solo. Serve al pannello, che è un altro programma."""
    if not settings.CERTIFICATO:
        file, chiave, _ = certificato_proprio(settings.HTTPS_DIR, nomi_certificato(settings.ALLOWED_HOSTS))
        return file.read_bytes() + chiave.read_bytes()
    file, password = Path(settings.CERTIFICATO), settings.PASSWORD_CERTIFICATO
    if file.suffix.lower() in (".pfx", ".p12"):
        return _pem_da_pfx(file, password)[0]
    scritta = Path(settings.CHIAVE or file).read_bytes()
    try:
        chiave = serialization.load_pem_private_key(scritta, password.encode() or None)
    except TypeError:  # la password c'è, ma la chiave non è protetta
        chiave = serialization.load_pem_private_key(scritta, None)
    certificati = x509.load_pem_x509_certificates(file.read_bytes())
    return pem_chiave(chiave) + b"".join(uno.public_bytes(serialization.Encoding.PEM) for uno in certificati)


def _carica_pfx(tls, file, password):
    pem, certificato = _pem_da_pfx(file, password)
    # Il modulo ssl legge solo da file: ne basta uno provvisorio, che solo questo utente può aprire.
    descrittore, provvisorio = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(descrittore, "wb") as f:
            f.write(pem)
        tls.load_cert_chain(provvisorio)
    finally:
        os.unlink(provvisorio)
    return certificato


def nomi_certificato(scelti):
    """I nomi con cui si apre il programma, come vanno scritti nel certificato."""
    nomi = []
    for nome in scelti:
        try:
            voce = x509.IPAddress(ipaddress.ip_address(nome.strip("[]")))
        except ValueError:
            nome = f"*{nome}" if nome.startswith(".") else nome
            if nome == "*" or not nome.isascii():
                continue
            voce = x509.DNSName(nome)
        if voce not in nomi:
            nomi.append(voce)
    return nomi


def certificato_proprio(cartella, nomi, bastano=None, forza=False):
    """Il certificato firmato da sé. Si rifà solo se cambiano i nomi o se è scaduto: quello vecchio resta accanto.

    Con `bastano` si tiene quello che c'è finché comprende almeno quei nomi.
    """
    file, chiave_file = cartella / "certificato.crt", cartella / "chiave.pem"
    adesso = datetime.now(timezone.utc)
    if not forza and file.exists() and chiave_file.exists():
        attuale = x509.load_pem_x509_certificate(file.read_bytes())
        scritti = attuale.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        uguali = set(scritti) == set(nomi) if bastano is None else set(bastano) <= set(scritti)
        if uguali and attuale.not_valid_after_utc > adesso:
            return file, chiave_file, False
    cartella.mkdir(parents=True, exist_ok=True)
    for vecchio in (file, chiave_file):
        if vecchio.exists():
            vecchio.rename(vecchio.with_stem(f"{vecchio.stem}-fino-al-{datetime.now():%Y-%m-%d-%H%M%S}"))
    chiave = ec.generate_private_key(ec.SECP256R1())
    chi = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MyProcessMaker")])
    certificato = (
        x509.CertificateBuilder().subject_name(chi).issuer_name(chi).public_key(chiave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(adesso - timedelta(days=1)).not_valid_after(adesso + DURATA)
        .add_extension(x509.SubjectAlternativeName(nomi), critical=False)
        # Non è un'autorità: anche se la chiave venisse rubata, non potrebbe firmare certificati per altri siti.
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(chiave, hashes.SHA256()))
    with open(os.open(chiave_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(pem_chiave(chiave))
    file.write_bytes(certificato.public_bytes(serialization.Encoding.PEM))
    return file, chiave_file, True


# --- server

class Connessione(HTTPConnection):
    """Avvia la cifratura nel filo che serve la richiesta.

    Cheroot la avvierebbe nel filo che accetta le connessioni: un solo computer lento fermerebbe tutti gli altri.
    """

    cifrata = controllata = False

    def communicate(self):
        tls = self.server.tls
        if tls and not self.cifrata and not self._cifra(tls):
            return False
        if self.server.tls_di_prima and not self.controllata and not self._in_chiaro(self.server.tls_di_prima):
            return False
        return super().communicate()

    def _in_chiaro(self, tls):
        """Il programma non è cifrato: chi scrive ancora https:// viene portato all'indirizzo nuovo."""
        self.controllata = True
        try:
            primo = self.socket.recv(1, socket.MSG_PEEK)
            if primo == b"\x16":
                self.socket = tls.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
                self.socket.do_handshake()
                self._rimanda("http")
            return primo not in (b"", b"\x16")
        except (OSError, ValueError):
            return False

    def _cifra(self, tls):
        try:
            if self.socket.recv(1, socket.MSG_PEEK) != b"\x16":  # non è l'inizio di un collegamento cifrato
                self._rimanda()
                return False
            # Prima si tiene la presa nuova e poi si negozia: se non riesce, close() deve chiudere quella.
            self.socket = tls.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
            self.socket.do_handshake()
        except (OSError, ValueError):  # certificato non accettato, connessione chiusa o troppo lenta
            return False
        self.rfile = MakeFile(self.socket, "rb", self.rbufsize)
        self.wfile = MakeFile(self.socket, "wb", self.wbufsize)
        self.ssl_env = {"wsgi.url_scheme": "https", "HTTPS": "on"}
        self.cifrata = True
        return True

    def close(self):
        # Per cheroot un errore qui è fatale e ferma il server: basta un browser che chiude nel momento sbagliato.
        with suppress(OSError):
            super().close()

    def _rimanda(self, schema="https"):
        """Chi scrive http:// al posto di https://, o il contrario, arriva comunque alla pagina giusta."""
        richiesta = self.socket.recv(8192).decode("latin-1")
        pagina = re.match(r"(?:GET|HEAD) (/[^\s\\]*) HTTP/1", richiesta)
        host = re.search(r"\r\nHost: *([\w.\-:\[\]]+)\r\n", richiesta, re.IGNORECASE)
        if pagina and host:
            # Provvisorio, perché la cifratura si può accendere e spegnere. Fino alla 1.14.0 il rimando a https era definitivo e i browser
            # se lo ricordano per ogni pagina: verso http si aggiunge qualcosa all'indirizzo, altrimenti girerebbero in tondo.
            segno = "" if schema == "https" else "&senza-https" if "?" in pagina[1] else "?senza-https"
            testa = f"302 Found\r\nLocation: {schema}://{host[1]}{pagina[1]}{segno}\r\nCache-Control: no-store"
        else:
            testa = "400 Bad Request"
        self.socket.sendall(f"HTTP/1.1 {testa}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode("latin-1"))


def crea_server(applicazione, tls=None, tls_di_prima=None):
    server = wsgi.Server((settings.INDIRIZZO, settings.PORTA), applicazione, numthreads=16, server_name="MyProcessMaker")
    server.tls, server.tls_di_prima = tls, None if tls else tls_di_prima
    server.ConnectionClass = Connessione
    server.max_request_body_size = settings.ALLEGATI_MAX_BYTE + 10 * 1024 * 1024
    server.prepare()
    return server
