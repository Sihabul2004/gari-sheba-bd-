"""Django settings for MECH — Vehicle Repair & Workshop Marketplace."""
import os
import secrets
import urllib.parse
from pathlib import Path

from core.db import BASE_DIR as MECH_ROOT_DIR
from core.db import DATABASE_URL, DB_PATH, USE_POSTGRES

BASE_DIR = Path(MECH_ROOT_DIR)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip() or os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    SECRET_KEY = secrets.token_urlsafe(50)

DEBUG = os.environ.get("DJANGO_DEBUG", "").strip().lower() in ("1", "true", "yes")

ALLOWED_HOSTS = ["*"]
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024  # 12 MB max JSON/photo upload

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core.apps.CoreConfig",
    "marketplace.apps.MarketplaceConfig",
]

MIDDLEWARE = [
    "django.middleware.gzip.GZipMiddleware",
    "core.middleware.MechSecurityHeadersMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "mech_project.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "public"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "mech_project.wsgi.application"
ASGI_APPLICATION = "mech_project.asgi.application"

if USE_POSTGRES and DATABASE_URL:
    _pg = urllib.parse.urlparse(DATABASE_URL)
    _pg_qs = urllib.parse.parse_qs(_pg.query)
    _pg_opts = {}
    if _pg_qs.get("sslmode"):
        _pg_opts["sslmode"] = _pg_qs["sslmode"][0]
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": (_pg.path or "/neondb").lstrip("/"),
            "USER": urllib.parse.unquote(_pg.username or ""),
            "PASSWORD": urllib.parse.unquote(_pg.password or ""),
            "HOST": _pg.hostname or "localhost",
            "PORT": str(_pg.port or 5432),
            "CONN_MAX_AGE": 60,
            "OPTIONS": _pg_opts,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": DB_PATH,
        }
    }

AUTH_PASSWORD_VALIDATORS = []
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Dhaka"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Trust Render reverse proxy HTTPS header
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
X_FRAME_OPTIONS = "DENY"
