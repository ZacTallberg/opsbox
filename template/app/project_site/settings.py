"""Settings for __APP__. Everything that differs between machines comes from the environment
(dokku config; opsbox-app-deploy sets SECRET_KEY and APP_HOST when it creates the app).
Fail-closed: no SECRET_KEY outside DEBUG means no start."""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_NAME = "__APP__"
# What people see: the name at the top of every page, on the home-screen icon and in the tab. Its colour
# is the icon's and the phone's bar; keep it the palette's accent (app.css).
APP_TITLE = "__APP_TITLE__"
APP_COLOR = "#e2553b"

# Dokku mounts persistent storage at /app/data; the database lives there so it survives every ship.
DATA_DIR = Path("/app/data") if Path("/app/data").is_dir() else BASE_DIR

DEBUG = os.environ.get("DEBUG", "") == "1"

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-ephemeral-" + secrets.token_urlsafe(32)
    else:
        raise RuntimeError("SECRET_KEY must be set (no insecure default).")

APP_HOST = os.environ.get("APP_HOST", "__APP__.__DOMAIN__")
ALLOWED_HOSTS = [APP_HOST, "localhost", "127.0.0.1", "testserver"]
ALLOWED_HOSTS += [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [f"https://{APP_HOST}"]
# A copy of a site that still lives somewhere else must not be found by search engines beside it:
# `dokku config:set <app> NOINDEX=1` until the real address moves here (docs/SITES.md in the kit).
NOINDEX = os.environ.get("NOINDEX", "0") == "1"

if not DEBUG:
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Outside DEBUG the cookies are "__Host-sessionid" and "__Host-csrftoken": a browser takes a cookie of
# that name only when it is Secure, for path / and names no Domain, so no other app under the same
# parent domain can set this app's sign-in or form token. `COOKIE_PREFIX=` keeps Django's own names.
COOKIE_PREFIX = os.environ.get("COOKIE_PREFIX", "" if DEBUG else "__Host-")
if COOKIE_PREFIX not in ("", "__Host-"):
    raise RuntimeError("COOKIE_PREFIX is either empty or __Host-")
SESSION_COOKIE_NAME = COOKIE_PREFIX + "sessionid"
CSRF_COOKIE_NAME = COOKIE_PREFIX + "csrftoken"
if COOKIE_PREFIX:
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "app",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "app.context.NoIndexMiddleware",
]

ROOT_URLCONF = "project_site.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "app.context.build_sha",
        "app.context.app_info",
    ]},
}]

# SQLite takes one writer at a time. IMMEDIATE makes a second writer wait its turn (up to `timeout`
# seconds); the default refuses it at once with "database is locked", which the first app made here
# for two people met as soon as both tapped at the same moment (docs/ADR/K003 in the kit).
# synchronous=NORMAL writes to the disk at checkpoints, not at every save: the database cannot be
# damaged by a power cut, but the last few saves before one may be gone. Take it out for an app
# where that matters more than the disk's wear.
DATABASES = {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(DATA_DIR / "db.sqlite3"),
                "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE",
                            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"}},
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "app.storage.PlainNames"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
MEDIA_ROOT = DATA_DIR / "media"
MEDIA_URL = "/media/"

# Signing in through the operator console (README.md, "Signing in"). Off until SSO_KEY is set.
OPERATOR_USERNAME = os.environ.get("OPERATOR_USERNAME", "__OPERATOR__")
SSO_KEY = os.environ.get("SSO_KEY", "")
SSO_START = os.environ.get("SSO_START", "https://__OPS_HOST__/studio/console/sso/__APP__")
