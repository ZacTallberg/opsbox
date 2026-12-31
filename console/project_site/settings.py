"""Settings for the operator console app.

Everything that differs between installs comes from the environment (dokku config, set by
install/40-console.sh): APP_HOST, SECRET_KEY, OPERATOR_USERNAME and the optional ones below.
Security defaults are fail-closed: SECRET_KEY and APP_HOST are required outside DEBUG.
"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Dokku bind-mounts persistent storage at /app/data; the database, uploads and outbox live there.
DATA_DIR = Path("/app/data") if Path("/app/data").is_dir() else BASE_DIR

DEBUG = os.environ.get("DEBUG", "") == "1"

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-ephemeral-" + secrets.token_urlsafe(32)
    else:
        raise RuntimeError("SECRET_KEY must be set (no insecure default).")

# The public name of this console, e.g. ops.example.com.
APP_HOST = os.environ.get("APP_HOST", "")
ALLOWED_HOSTS = [h for h in [APP_HOST, "localhost", "127.0.0.1", "testserver"] if h]
_extra = os.environ.get("ALLOWED_HOSTS", "")
if _extra:
    ALLOWED_HOSTS += [h.strip() for h in _extra.split(",") if h.strip()]

CSRF_TRUSTED_ORIGINS = [f"https://{APP_HOST}"] if APP_HOST else []

if not DEBUG:
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# COOKIE_PREFIX=__Host- names the console's cookies "__Host-..." (docs/ADR/K012). A browser takes a
# cookie of that name only when it is Secure, for path / and names no Domain, so no other host under
# the same parent domain (another box's app, or one of this box's own) can set one for this console.
# Unset, the console keeps the names it always had.
COOKIE_PREFIX = os.environ.get("COOKIE_PREFIX", "")
if COOKIE_PREFIX not in ("", "__Host-"):
    raise RuntimeError("COOKIE_PREFIX is either empty or __Host-")
if COOKIE_PREFIX:
    SESSION_COOKIE_NAME = COOKIE_PREFIX + "ops_session"
    CSRF_COOKIE_NAME = COOKIE_PREFIX + "ops_csrf"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "app",
    "studio",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "studio.middleware.OwnPagesOnlyMiddleware",  # HSTS, a content policy on every page, no rewriting at the edge
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "studio.middleware.StudioHintMiddleware",  # a browser the operator is signed in on is a known one
]
if COOKIE_PREFIX:
    # The operator's sign-in under the names from before is taken under the new ones, once.
    MIDDLEWARE.insert(MIDDLEWARE.index("django.contrib.sessions.middleware.SessionMiddleware") + 1,
                      "studio.middleware.CookieCarryMiddleware")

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
    ]},
}]
WSGI_APPLICATION = "project_site.wsgi.application"

DATABASES = {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(DATA_DIR / "db.sqlite3"),
                "OPTIONS": {"timeout": 20, "init_command": "PRAGMA journal_mode=WAL;"}},
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 14}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    # Checks nothing: a changed password ends every sign-in made with the old one.
    {"NAME": "studio.passwords.EndSignInsOnChange"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# The one account that may sign in. It must also be a superuser (the first migration creates it
# with no usable password; `manage.py changepassword` on the box sets one).
OPERATOR_USERNAME = os.environ.get("OPERATOR_USERNAME", "operator")
# Sites of the operator's own that may show this console in a frame (comma-separated https origins).
OPERATOR_EMBED_ORIGINS = [o.strip() for o in os.environ.get("OPERATOR_EMBED_ORIGINS", "").split(",")
                          if o.strip().startswith("https://")]
# Where the app's media folder is on the host, so the page can tell the agent where an upload landed.
HOST_MEDIA_DIR = os.environ.get("HOST_MEDIA_DIR", "/var/lib/dokku/data/storage/ops/media")
# Single sign-on for the operator's other apps: "name=https://name.example.com/sso/,other=https://…".
# Each also needs SSO_KEY_<NAME> (32+ characters) here and the same value as SSO_KEY in that app.
SSO_TARGETS = dict(
    pair.strip().split("=", 1) for pair in os.environ.get("SSO_TARGETS", "").split(",")
    if "=" in pair and pair.strip().split("=", 1)[1].startswith("https://"))

LOGIN_URL = "/"
# The salt of the pass handed to the operator's other apps; template/app checks it with the same one.
SSO_SALT = "opsbox.sso"
# Wrong sign-in tries are counted on the data volume, so the count survives a ship (docs/ADR/0010).
# The default cache stays in memory for everything else.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    "throttle": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                 "LOCATION": str(DATA_DIR / "throttle"), "TIMEOUT": 60 * 60,
                 # The default keeps 300 files and throws a third away at random past that; a count
                 # thrown away is a limit lifted. Room for far more addresses than an hour brings.
                 "OPTIONS": {"MAX_ENTRIES": 100000, "CULL_FREQUENCY": 4}},
}
MEDIA_ROOT = DATA_DIR / "media"
# Keys the operator gives the box (docs/ADR/0028): the Keys page leaves each request in KEYS_DIR/in,
# which only root on the box reads; what may be shown (never a key) comes back in KEYS_DIR/state.json.
KEYS_DIR = DATA_DIR / "keys"
# "Your box" (docs/ADR/0034): root on the box writes what the page may show into BOX_DIR/state.json
# and takes what it asks for from BOX_DIR/in.
BOX_DIR = DATA_DIR / "box"
# What this console is called: the sign-in page, the header, the tab, the phone's home screen.
CONSOLE_NAME = os.environ.get("CONSOLE_NAME", "Operator").strip()[:40] or "Operator"
# What the page calls the agent: Claude, Gemini or ChatGPT (the bring-up sets it from OPSBOX_AGENT).
CONSOLE_AGENT = "".join(c for c in os.environ.get("CONSOLE_AGENT_NAME", "") if c.isalnum() or c == " ")[:20].strip() or "Claude"
# This console faces the internet with a root agent behind it, so a password alone opens nothing but
# the page that sets up the second step (docs/SECURITY.md). Set REQUIRE_SECOND_STEP=0 only on a box
# that nothing outside your own network can reach.
REQUIRE_SECOND_STEP = os.environ.get("REQUIRE_SECOND_STEP", "1") == "1"
MEDIA_URL = "/media/"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_COOKIE_SAMESITE = "Lax"
