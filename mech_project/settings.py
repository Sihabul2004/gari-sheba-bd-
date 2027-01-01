"""Django settings for MECH — Vehicle Repair & Workshop Marketplace."""
import hashlib
import os
import secrets
import urllib.parse
from pathlib import Path

from core.db import BASE_DIR as MECH_ROOT_DIR
from core.db import DATABASE_URL, DB_PATH, USE_POSTGRES, is_production_env

BASE_DIR = Path(MECH_ROOT_DIR)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip() or os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    if is_production_env():
        # shortcut: deterministic fallback if DJANGO_SECRET_KEY wasn't added in Render Dashboard yet; set DJANGO_SECRET_KEY explicitly in Render env.
        _seed = f"mech-prod-secret-v1|{DATABASE_URL}|{os.environ.get('ADMIN_PASS', '')}"
        SECRET_KEY = hashlib.sha256(_seed.encode("utf-8")).hexdigest()
    else:
        SECRET_KEY = secrets.token_urlsafe(50)

DEBUG = os.environ.get("DJANGO_DEBUG", "").strip().lower() in ("1", "true", "yes")

_raw_hosts = os.environ.get("ALLOWED_HOSTS", "").strip()
if _raw_hosts:
    ALLOWED_HOSTS = [h.strip() for h in _raw_hosts.split(",") if h.strip()]
else:
    ALLOWED_HOSTS = [
        "gari-sheba-bd.onrender.com",
        ".onrender.com",
        "localhost",
        "127.0.0.1",
        "testserver",
    ]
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
    _pg_opts = {
        "connect_timeout": 8,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    }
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
            "CONN_MAX_AGE": 240,
            "CONN_HEALTH_CHECKS": False,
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

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "core.hashers.MechScryptPasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]

AUTHENTICATION_BACKENDS = [
    "core.auth.MechAuthBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": "core.validators.MechPasswordPolicyValidator",
    },
]

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "mech-locmem-v1",
        "TIMEOUT": 300,
    }
}

_IS_PROD_COOKIE = is_production_env()
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
SESSION_COOKIE_NAME = "gc_session"
SESSION_COOKIE_AGE = 7 * 24 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = _IS_PROD_COOKIE

CSRF_COOKIE_NAME = "gc_csrf"
CSRF_HEADER_NAME = "HTTP_X_CSRF_TOKEN"
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = _IS_PROD_COOKIE

_raw_csrf_origins = os.environ.get("CSRF_TRUSTED_ORIGINS", "").strip()
if _raw_csrf_origins:
    CSRF_TRUSTED_ORIGINS = [o.strip().rstrip("/") for o in _raw_csrf_origins.split(",") if o.strip()]
else:
    CSRF_TRUSTED_ORIGINS = [
        "https://gari-sheba-bd.onrender.com",
        "https://*.onrender.com",
        "http://localhost:8099",
        "http://127.0.0.1:8099",
    ]
    _render_ext = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if _render_ext and _render_ext not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_render_ext)
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Dhaka"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}
WHITENOISE_MAX_AGE = 60 if DEBUG else 86400

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Trust Render reverse proxy HTTPS header
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
X_FRAME_OPTIONS = "DENY"
if is_production_env() and not DEBUG:
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
