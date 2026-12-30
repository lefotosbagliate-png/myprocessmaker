"""Impostazioni dell'applicazione.

I valori che cambiano da un'installazione all'altra stanno in `impostazioni.ini`
(vedi `impostazioni.esempio.ini`). Senza quel file si usa SQLite e il programma
risponde solo da questo computer.
"""

import configparser
import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key

from processi import impostazioni

BASE_DIR = Path(__file__).resolve().parent.parent

# L'ambiente di prova ha i suoi dati. Di impostazioni.ini usa solo come lo aprono i PC: la sua porta, indirizzo, nomi e certificato del programma.
# Archivio, cartella delle copie e collegamento delle email sono dell'ambiente effettivo e non li legge mai.
PROVA = os.environ.get("MPM_PROVA") == "1"

FILE_IMPOSTAZIONI = BASE_DIR / "impostazioni.ini"
_scritte = configparser.ConfigParser(interpolation=None)
_scritte.read(FILE_IMPOSTAZIONI, encoding="utf-8-sig")
_ini = configparser.ConfigParser(interpolation=None) if PROVA else _scritte

DATI_DIR = BASE_DIR / ("dati-prova" if PROVA else "dati")
DATI_DIR.mkdir(exist_ok=True)


BACKUP_DIR = BASE_DIR / (_ini.get("backup", "cartella", fallback="").strip() or "backup")


def _chiave_segreta():
    file = DATI_DIR / "chiave-segreta.txt"
    try:
        with open(file, "x", encoding="ascii") as f:
            f.write(get_random_secret_key())
        os.chmod(file, 0o600)
    except FileExistsError:
        pass
    return file.read_text(encoding="ascii").strip()


SECRET_KEY = _chiave_segreta()
DEBUG = os.environ.get("MPM_DEBUG") == "1"

INDIRIZZO = _scritte.get("server", "indirizzo", fallback="127.0.0.1")
PORTA = _scritte.getint("prova" if PROVA else "server", "porta", fallback=8000)
_nomi = _scritte.get("server", "nomi", fallback="")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", *(n.strip() for n in _nomi.split(",") if n.strip())]

IN_RETE = INDIRIZZO not in ("127.0.0.1", "localhost", "::1")
HTTPS = impostazioni.cifrato(_scritte, BASE_DIR / "dati", IN_RETE)  # solo se lo si è scelto, dal pannello o in impostazioni.ini
HTTPS_DIR = BASE_DIR / "dati" / "https"  # uno solo per i due ambienti, così sui PC se ne installa uno solo
CERTIFICATO, CHIAVE = (
    str(BASE_DIR / v) if (v := _scritte.get("server", nome, fallback="").strip()) else "" for nome in ("certificato", "chiave"))
PASSWORD_CERTIFICATO = _scritte.get("server", "password_certificato", fallback="")
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS
if not HTTPS:  # con gli stessi nomi, chi ha usato il programma cifrato non entrerebbe più: il browser non lascia sostituire i cookie sicuri
    SESSION_COOKIE_NAME, CSRF_COOKIE_NAME = "sessione", "csrf"
    SECURE_CROSS_ORIGIN_OPENER_POLICY = None  # senza https i browser la ignorano, e si lamentano
else:
    SESSION_COOKIE_NAME, CSRF_COOKIE_NAME = "sessionid", "csrftoken"
if PROVA:  # i browser danno i cookie a tutte le porte dello stesso server: con nomi uguali un ambiente farebbe uscire dall'altro
    SESSION_COOKIE_NAME, CSRF_COOKIE_NAME = f"{SESSION_COOKIE_NAME}_prova", f"{CSRF_COOKIE_NAME}_prova"

EMAIL_BACKEND = "processi.posta.Smtp"  # server e password sono negli account di posta
# Indirizzo da scrivere nelle email per aprire una richiesta.
COLLEGAMENTO = _ini.get("server", "collegamento", fallback="").strip().rstrip("/") or (
    f"{'https' if HTTPS else 'http'}://{next((n.strip() for n in _nomi.split(',') if n.strip()), '127.0.0.1')}"
    + ("" if PORTA == (443 if HTTPS else 80) else f":{PORTA}"))

INSTALLED_APPS = [
    "processi",  # prima degli altri: aggiunge l'aiuto alle pagine di amministrazione
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "processi.scelta_lingua.lingua_di_chi_legge",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "OPTIONS": {
            "loaders": [("processi.caricatore.Tradotti", ["django.template.loaders.app_directories.Loader"])],
            "builtins": ["processi.templatetags.processi_tag"],
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "processi.contesto.avvisi",
                "processi.contesto.lingua",
            ]
        },
    }
]

if _ini.get("database", "tipo", fallback="sqlite").strip().lower() == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": _ini.get("database", "nome"),
            "USER": _ini.get("database", "utente"),
            "PASSWORD": _ini.get("database", "password", fallback=""),
            "HOST": _ini.get("database", "host", fallback="localhost"),
            "PORT": _ini.get("database", "porta", fallback="5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": DATI_DIR / "archivio.sqlite3",
            # IMMEDIATE evita che due salvataggi insieme si blocchino a vicenda.
            "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20},
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{nome}"}
    for nome in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
LOGIN_URL = "accesso"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "accesso"

LANGUAGE_CODE = "it"
TIME_ZONE = "Europe/Rome"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
WHITENOISE_USE_FINDERS = True

MEDIA_ROOT = DATI_DIR / "allegati"
DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000  # una tabella di 200 righe e 10 colonne
ALLEGATO_MAX_BYTE = 10 * 1024 * 1024
ALLEGATI_MAX_BYTE = 50 * 1024 * 1024  # tutti i file di un modulo
ALLEGATI_MAX_FILE = 20  # in un campo che ne accetta più di uno
ALLEGATO_ESTENSIONI = [
    "pdf", "p7m", "doc", "docx", "odt", "xls", "xlsx", "ods", "csv", "txt", "eml", "msg", "zip",
    "png", "jpg", "jpeg", "gif", "webp",
]
IMMAGINE_FORMATI = {"PNG": (".png",), "JPEG": (".jpg", ".jpeg"), "GIF": (".gif",), "WEBP": (".webp",)}  # quelli che ogni browser sa mostrare
