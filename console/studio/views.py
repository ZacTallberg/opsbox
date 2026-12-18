"""The operator console: one always-on Claude agent with the run of the box, for the operator alone.

Only the account named by settings.OPERATOR_USERNAME gets in, and only as a superuser: the agent
behind this page has root on the box and reaches every app, so no other admin account is accepted,
whatever its flags. This module serves the gated HTML shell, the nginx auth_request check, the
sign-in, PWA bits and the upload sink; the agent, its transport and its control plane run on the
host (see _ops/console/).
"""
import json
import logging
import os
import re
import secrets
import threading
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.views import redirect_to_login
from django.core.cache import caches
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.template.loader import render_to_string
from django.views.decorators.clickjacking import xframe_options_exempt, xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import second
from .middleware import HINT

log = logging.getLogger(__name__)

def _console_version():
    """A short hash of the console template. An open console compares it with its own after each
    publish and reloads only when the console itself changed."""
    import hashlib
    try:
        folder = Path(__file__).resolve().parent / "templates" / "studio"
        src = (folder / "console.html").read_bytes() + (folder / "console_site.html").read_bytes()
    except OSError:
        return ""
    return hashlib.sha256(src).hexdigest()[:12]


CONSOLE_VERSION = _console_version()
MAX_UPLOAD = 25 * 1024 * 1024
ALLOWED_SUFFIX = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".avif", ".svg", ".pdf", ".txt",
                  ".md", ".csv", ".json", ".log", ".zip", ".docx", ".xlsx", ".pptx",
                  ".mp3", ".m4a", ".wav", ".ogg", ".mp4", ".mov", ".webm"}


SESSION_ENDED = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<title>Sign in to the Studio</title><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#141013;color:#f6eef0;
font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;text-align:center;padding:24px;box-sizing:border-box}
p{margin:0 0 18px;color:#c9b8be}a{display:inline-block;padding:12px 22px;border-radius:999px;
background:#b05656;color:#fff;text-decoration:none;font-weight:600}</style></head><body><div>
<p>Sign in to the operator console to use it here.</p><a href="/" target="_top">Sign in</a></div></body></html>"""


def _admin_only(request):
    """Superusers only. Signing in is only ever the site's modal: a page load goes to the
    homepage with the modal open, the embedded panel offers a button that does that for the whole
    page, and a background request is simply refused."""
    u = request.user
    if not u.is_authenticated:
        if request.method != "GET":
            return HttpResponse(status=403)
        if request.GET.get("embed") == "1":
            return _secure(HttpResponse(SESSION_ENDED))
        return redirect_to_login(request.get_full_path(), login_url=settings.LOGIN_URL)
    if not is_operator(u):
        return HttpResponse("This console is for the operator only.", status=403)
    return None


def is_operator(user):
    return (user.is_authenticated and user.is_active and user.is_superuser
            and user.get_username() == settings.OPERATOR_USERNAME)


def _secure(resp):
    resp["Vary"] = "Cookie"
    resp["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    resp["Pragma"] = "no-cache"
    resp["Referrer-Policy"] = "no-referrer"
    resp["X-Robots-Tag"] = "noindex, nofollow"
    return resp


@xframe_options_exempt
@require_GET
def console(request):
    denied = _admin_only(request)
    if denied:
        return denied
    get_token(request)
    nonce = secrets.token_urlsafe(16)
    html = render_to_string("studio/console_site.html", {
        "console_name": "Operator", "console_title": "Operator console",
        "profile_name": request.user.get_username(), "csp_nonce": nonce, "console_version": CONSOLE_VERSION,
        "embed": request.GET.get("embed") == "1", "second_on": second.is_on(request.user),
    })
    resp = _secure(HttpResponse(html))
    resp["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'nonce-" + nonce + "'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "connect-src 'self'; font-src 'self'; frame-src 'self'; "
        "frame-ancestors 'self' " + " ".join(settings.OPERATOR_EMBED_ORIGINS) + "; "
        "base-uri 'none'; object-src 'none'; form-action 'self'"
    )
    return resp


@require_GET
def console_auth(request):
    """nginx auth_request target for the WebSocket and control-plane routes. The 204 names the
    admin in X-Console-User, which nginx passes on so each admin gets their own studio session."""
    if is_operator(request.user):
        resp = HttpResponse(status=204)
        resp["X-Console-User"] = console_user_key(request.user)
        return resp
    return HttpResponse(status=403)


def console_user_key(user):
    """A tmux-safe name for an admin: lowercase letters and digits of the username, else the id."""
    key = re.sub(r"[^a-z0-9]", "", (user.get_username() or "").lower())[:16]
    return key or "id%d" % user.pk


@require_GET
def console_version(request):
    """The console template's version, for an open console to tell whether a publish changed it."""
    if not is_operator(request.user):
        return HttpResponse(status=403)
    return _secure(JsonResponse({"version": CONSOLE_VERSION}))


LOGIN_TRIES = 5
LOGIN_WINDOW = 30 * 60
# Wrong tries are counted three ways (ADR 0011):
# - per address, for a browser that has never signed in here. Through the edge the address is the
#   caller's real one; a request made on the box can name any address it likes.
# - all together, for those same browsers: past ALL_TRIES in ALL_WINDOW none of them may try, which
#   holds against many real addresses and against a caller on the box.
# - per browser, for one that has signed in here before. It carries a signed mark, so it is counted
#   by that mark and by nothing a stranger can set: nobody else's guessing, and nobody naming the
#   operator's address, shuts the operator's own browsers out.
ALL_TRIES = 40
ALL_WINDOW = 60 * 60
ALL_KEY = "studio-login-all"
KNOWN = "ops_known"
KNOWN_AGE = 60 * 60 * 24 * 400


def _known_gen_file():
    return Path(settings.DATA_DIR) / "known-gen"


def known_gen():
    """Marks are good for one generation. "Sign out every device" starts the next, so a lost phone's
    mark stops counting as a browser the operator has used."""
    try:
        return int(_known_gen_file().read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def forget_known_devices():
    f = _known_gen_file()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(str(known_gen() + 1))
    tmp.replace(f)


def known_device(request):
    """The key this browser's tries are counted under when the operator has signed in on it before
    ("" when not): a hash of its mark."""
    import hashlib
    from django.core import signing
    raw = request.COOKIES.get(KNOWN, "")
    try:
        mark = signing.loads(raw, salt="ops.known-device", max_age=KNOWN_AGE)
    except signing.BadSignature:
        return ""
    if not (isinstance(mark, dict) and mark.get("u") == settings.OPERATOR_USERNAME and mark.get("g") == known_gen()):
        return ""
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def mark_known(resp):
    from django.core import signing
    resp.set_cookie(KNOWN, signing.dumps({"u": settings.OPERATOR_USERNAME, "g": known_gen(), "k": secrets.token_urlsafe(8)},
                                         salt="ops.known-device"),
                    max_age=KNOWN_AGE, samesite="Lax", secure=not settings.DEBUG, httponly=True)
    return resp


_COUNT_LOCK = threading.Lock()


def _client_ip(request):
    return (request.META.get("HTTP_CF_CONNECTING_IP")
            or request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
            or request.META.get("REMOTE_ADDR", ""))


@require_http_methods(["GET", "POST"])
def site_login(request):
    """The front page's sign-in. GET hands the form a CSRF token. POST signs the operator in: the
    password, then the second step when it is set up (ADR 0010): a code from the authenticator, or
    a recovery code. Wrong tries are limited per address, and the count is kept on the data
    volume so a ship does not clear it."""
    if request.method == "GET":
        get_token(request)
        signed_in = is_operator(request.user)
        return _secure(JsonResponse({"ok": True, "signed_in": signed_in}))
    throttle = caches["throttle"]
    known = known_device(request)
    key = "studio-login:mark:" + known if known else "studio-login:" + _client_ip(request)
    # The try is counted before the password is looked at, under a lock: guesses sent together each
    # take a place, instead of all reading the same count and writing it once.
    with _COUNT_LOCK:
        tries = throttle.get(key, 0)
        if tries >= LOGIN_TRIES:
            return _secure(JsonResponse({"ok": False, "error": "Too many tries. Wait a few minutes, then try again."}, status=429))
        if not known and throttle.get(ALL_KEY, 0) >= ALL_TRIES:
            return _secure(JsonResponse({"ok": False, "error": "Too many wrong tries. Sign-in from a new browser is paused for now."}, status=429))
        throttle.set(key, tries + 1, LOGIN_WINDOW)
        if not known:
            throttle.set(ALL_KEY, throttle.get(ALL_KEY, 0) + 1, ALL_WINDOW)

    def uncount(whole=False):
        """This try was not a wrong one: take it off the counts (`whole`: a sign-in clears the key)."""
        with _COUNT_LOCK:
            if whole:
                throttle.delete(key)
            else:
                throttle.set(key, max(0, throttle.get(key, 1) - 1), LOGIN_WINDOW)
            if not known:
                throttle.set(ALL_KEY, max(0, throttle.get(ALL_KEY, 1) - 1), ALL_WINDOW)
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    user = authenticate(request, username=str(data.get("username", ""))[:150], password=str(data.get("password", ""))[:256])
    if user is None or not is_operator(user):
        return _secure(JsonResponse({"ok": False, "error": "That username and password didn't match the operator."}, status=400))
    if second.is_on(user):
        code = str(data.get("code", ""))[:40].strip()
        if not code:
            uncount()
            return _secure(JsonResponse({"ok": False, "need": "code"}, status=401))
        if second.locked(user):
            uncount()
            return _secure(JsonResponse({"ok": False, "need": "code", "error": "Too many wrong codes. Wait an hour, then try again."}, status=429))
        if not second.check(user, code):
            return _secure(JsonResponse({"ok": False, "need": "code", "error": "That code didn't match. Use the newest one."}, status=400))
    login(request, user)
    uncount(whole=True)
    resp = _secure(JsonResponse({"ok": True, "next": "/studio/console/"}))
    resp.set_cookie(HINT, "1", max_age=60 * 60 * 24 * 30, samesite="Lax", secure=not settings.DEBUG, httponly=False)
    return mark_known(resp)


@require_POST
def sign_out(request):
    """Sign this browser out of the console. With `everywhere`, every sign-in of the operator's is
    ended, on every device: for a lost phone."""
    denied = _admin_only(request)
    if denied:
        return denied
    from django.contrib.auth import SESSION_KEY
    from django.contrib.sessions.models import Session
    from django.http import HttpResponseRedirect
    if request.POST.get("everywhere") == "1":
        mine = str(request.user.pk)
        for row in Session.objects.all():
            if str(row.get_decoded().get(SESSION_KEY)) == mine:
                row.delete()
        forget_known_devices()
        log.info("sign-out: every device")
    logout(request)
    resp = _secure(HttpResponseRedirect("/"))
    resp.delete_cookie(HINT)
    return resp


SECOND_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<title>Sign-in</title><style>
:root{color-scheme:dark}body{margin:0;background:#141013;color:#f6eef0;font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:26rem;margin:0 auto;padding:28px 20px 48px}h1{font-size:1.25rem;margin:0 0 6px}p{margin:0 0 14px;color:#d8c9ce}
.note{color:#a3929a;font-size:.9rem}.err{color:#f0817a}.ok{color:#6fd39a}
input{font:inherit;width:100%%;padding:12px;border-radius:10px;border:1px solid #4a3b42;background:#1c1619;color:inherit;margin:0 0 10px;box-sizing:border-box}
button,a.btn{font:inherit;font-weight:650;display:block;width:100%%;padding:12px;border:0;border-radius:10px;background:#f0a9a9;color:#2a0e10;
text-align:center;text-decoration:none;cursor:pointer;margin:0 0 10px;box-sizing:border-box}
button.quiet{background:transparent;color:#d8c9ce;border:1px solid #4a3b42}
a{color:#f0b8b8}code{display:block;font:1.05rem/1.7 ui-monospace,Menlo,Consolas,monospace;background:#1c1619;border:1px solid #3a2e34;border-radius:10px;padding:10px 12px;margin:0 0 14px;word-spacing:.35em;overflow-wrap:anywhere}
ol{padding-left:1.2rem;margin:0 0 14px;color:#d8c9ce}li{margin:6px 0}form{margin:0}hr{border:0;border-top:1px solid #3a2e34;margin:20px 0}
</style></head><body><main>%s</main></body></html>"""


@require_http_methods(["GET", "POST"])
def console_second_step(request):
    """Setting up, renewing and turning off the second step of the sign-in. Operator only; every
    change to something already on needs a current code."""
    denied = _admin_only(request)
    if denied:
        return denied
    from django.middleware.csrf import get_token as token
    from django.utils.html import escape
    from .models import SecondStep
    user = request.user
    row = SecondStep.objects.filter(user=user).first()
    csrf = '<input type="hidden" name="csrfmiddlewaretoken" value="%s">' % escape(token(request))
    note = ""
    action = request.POST.get("action", "") if request.method == "POST" else ""
    code = request.POST.get("code", "") if request.method == "POST" else ""
    shown = None
    if action == "start" and not (row and row.confirmed):
        SecondStep.objects.filter(user=user).delete()
        row = SecondStep.objects.create(user=user, secret=second.new_secret())
    elif action == "confirm" and row and not row.confirmed:
        step = second.matching_step(row.secret, code)
        if step:
            shown, hashes = second.new_recovery()
            row.confirmed, row.last_step, row.recovery = True, step, hashes
            row.save()
            log.info("second step: turned on")
        else:
            note = '<p class="err">That code didn\'t match. Enter the newest one your authenticator shows.</p>'
    elif action in ("off", "recovery") and row and row.confirmed:
        if second.check(user, code):
            if action == "off":
                row.delete()
                row = None
                log.info("second step: turned off")
                note = '<p class="ok">The second step is off. The sign-in asks for the password only.</p>'
            else:
                shown, row.recovery = second.new_recovery()
                row.save(update_fields=["recovery"])
        else:
            note = '<p class="err">That code didn\'t match, so nothing was changed.</p>'
    if shown:
        body = ('<h1>The second step is on</h1><p>From now on a sign-in needs your password and a code from your authenticator.</p>'
                '<p><b>Keep these recovery codes somewhere safe.</b> Each works once, in place of a code, if you lose the phone. They are shown only now.</p>'
                '<code>%s</code><a class="btn" href="/studio/console/">Back to the console</a>' % "<br>".join(escape(c) for c in shown))
    elif row and row.confirmed:
        body = ('<h1>Second step: on</h1><p>A sign-in needs your password and a code from your authenticator. %d recovery codes are left.</p>%s'
                '<form method="post">%s<input name="code" inputmode="numeric" autocomplete="one-time-code" placeholder="Current code" required>'
                '<button name="action" value="recovery" class="quiet">Make new recovery codes</button>'
                '<button name="action" value="off" class="quiet">Turn the second step off</button></form>'
                '<p class="note">Lost the phone and the recovery codes? From a shell on the box: <br>sudo dokku run ops python manage.py secondstep off</p>'
                '<a class="btn" href="/studio/console/">Back to the console</a>' % (len(row.recovery), note, csrf))
    elif row:
        key = " ".join(row.secret[i:i + 4] for i in range(0, len(row.secret), 4))
        body = ('<h1>Add this console to your authenticator</h1><ol>'
                '<li>On this phone: <a href="%s">tap here to add it</a> to your password manager or authenticator.</li>'
                '<li>On another device, type this key into the authenticator instead:</li></ol><code>%s</code>%s'
                '<form method="post">%s<input name="code" inputmode="numeric" autocomplete="one-time-code" placeholder="The 6-digit code it shows" required autofocus>'
                '<button name="action" value="confirm">Turn the second step on</button></form>'
                '<p class="note">Nothing changes until a code is accepted here.</p>' % (escape(second.link(user, row.secret)), escape(key), note, csrf))
    else:
        body = ('<h1>Second step: off</h1>%s<p>The password is the only thing in front of this console, and the console has the run of the server. '
                'A second step asks for a six-digit code from your phone as well.</p>'
                '<form method="post">%s<button name="action" value="start">Set it up</button></form>'
                '<p class="note">It takes a minute. You need an authenticator: the phone\'s own Passwords app works.</p>'
                '<a class="btn quiet" href="/studio/console/" style="background:transparent;color:#d8c9ce;border:1px solid #4a3b42">Back to the console</a>' % (note, csrf))
    body += ('<hr><form method="post" action="/studio/logout">%s<input type="hidden" name="everywhere" value="1">'
             '<button class="quiet">Sign out every device</button></form>'
             '<p class="note">Ends every sign-in to this console, on every phone and computer, this one included. For a lost device.</p>' % csrf)
    resp = _secure(HttpResponse(SECOND_PAGE % body))
    resp["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    return resp


def upload_dir():
    return Path(settings.MEDIA_ROOT) / "uploads"


@require_POST
def console_upload(request):
    """Files from the browser land on the persistent volume, which the host agent reads directly."""
    denied = _admin_only(request)
    if denied:
        return denied
    files = request.FILES.getlist("files")
    if not files:
        return JsonResponse({"ok": False, "error": "nothing was sent"})
    for f in files:
        suffix = Path(f.name).suffix.lower()
        if suffix not in ALLOWED_SUFFIX:
            return JsonResponse({"ok": False, "error": f"{suffix or 'that type'} is not accepted"})
        if f.size > MAX_UPLOAD:
            return JsonResponse({"ok": False, "error": f"{f.name} is larger than 25 MB"})
    dest = upload_dir()
    dest.mkdir(parents=True, exist_ok=True)
    dest.chmod(0o755)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    saved = []
    for f in files:
        suffix = Path(f.name).suffix.lower()
        base = re.sub(r"[^A-Za-z0-9._-]", "_", Path(f.name).stem)[:60] or "file"
        name = f"{stamp}-{base}{suffix}"
        n = 2
        while (dest / name).exists():
            name = f"{stamp}-{base}-{n}{suffix}"
            n += 1
        target = dest / name
        with open(target, "wb") as out:
            for chunk in f.chunks():
                out.write(chunk)
        target.chmod(0o644)
        saved.append(name)
    if not saved:
        return JsonResponse({"ok": False, "error": "nothing was sent"})
    log.info("console upload: %s", ", ".join(saved))
    return JsonResponse({"ok": True, "names": saved, "host_dir": settings.HOST_MEDIA_DIR.rstrip("/") + "/uploads"})


@require_GET
def console_sso(request, app):
    """Single sign-on for the operator's own apps (ADR 0004). Signed in here as the operator → back to the
    app with a pass: signed with a key only the two apps share, good for 120 seconds, used once there.
    Only apps listed in settings.SSO_TARGETS; anyone else gets the console's usual refusal."""
    denied = _admin_only(request)
    if denied:
        return denied
    target = settings.SSO_TARGETS.get(app)
    key = os.environ.get("SSO_KEY_" + app.upper().replace("-", "_"), "")
    if not target or len(key) < 32:
        return HttpResponse("No single sign-on for that app.", status=404)
    from django.core import signing
    from django.http import HttpResponseRedirect
    from urllib.parse import quote
    nxt = request.GET.get("next", "/")
    if not nxt.startswith("/") or nxt.startswith("//"):
        nxt = "/"
    token = signing.dumps({"u": request.user.get_username(), "n": secrets.token_urlsafe(16), "a": app},
                          key=key, salt=settings.SSO_SALT)
    return _secure(HttpResponseRedirect(f"{target}?t={quote(token)}&next={quote(nxt)}"))


def outbox_dir():
    """Files the agent leaves for the operator (packets, exports, reports). The host side is
    <settings.HOST_MEDIA_DIR>/outbox; the agent writes there, the operator opens or downloads here."""
    return Path(settings.MEDIA_ROOT) / "outbox"


@require_GET
def console_files(request):
    """The outbox: what the agent has left for the operator, newest first."""
    denied = _admin_only(request)
    if denied:
        return denied
    from urllib.parse import quote
    from django.utils.html import escape
    base = outbox_dir()
    files = sorted((p for p in base.glob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True) if base.is_dir() else []
    def row(p):
        href = "/studio/console/files/" + escape(quote(p.name))
        opens = p.suffix.lower() in OPENS_AS
        return (f'<li><a href="{href}{"?open=1" if opens else ""}">{escape(p.name)}</a>'
                f' <small>{p.stat().st_size // 1024 + 1} KB · {datetime.fromtimestamp(p.stat().st_mtime):%b %d %H:%M}'
                + (f' · <a href="{href}">download</a>' if opens else "") + '</small></li>')
    rows = "".join(row(p) for p in files) or "<li>Nothing here yet.</li>"
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="robots" content="noindex, nofollow"><title>Outbox</title><style>body{font:16px/1.6 system-ui,sans-serif;'
            'max-width:40rem;margin:2rem auto;padding:0 1rem;background:#141013;color:#f6eef0}a{color:#f0b8b8}small{color:#a99}'
            'li{margin:.5rem 0}</style></head><body><h1>Outbox</h1><p>Files the agent left for you.</p><ul>' + rows + '</ul></body></html>')
    return _secure(HttpResponse(html))


OPENS_AS = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".pdf": "application/pdf",
            ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8", ".png": "image/png",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
PAGE_AS_PAPER = ("sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; "
                 "media-src data:; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")


@require_GET
def console_file(request, name):
    """One outbox file, operator only: a download, or with ?open=1 shown in the browser (ADR 0019).

    A page opened this way is paper, not a program: the policy gives it no scripts, no forms, no
    requests of its own and an origin that is not this site's, so nothing in a file the agent wrote
    can act with the operator's session."""
    denied = _admin_only(request)
    if denied:
        return denied
    from django.http import FileResponse, Http404
    base = outbox_dir().resolve()
    path = (base / name).resolve()
    if base not in path.parents or not path.is_file():
        raise Http404("No such file")
    shown = OPENS_AS.get(path.suffix.lower()) if request.GET.get("open") == "1" else None
    resp = FileResponse(open(path, "rb"), as_attachment=not shown, filename=path.name, content_type=shown)
    resp["X-Content-Type-Options"] = "nosniff"
    if shown and shown.startswith("text/html"):
        resp["Content-Security-Policy"] = PAGE_AS_PAPER
    return _secure(resp)


@require_GET
def console_sw(request):
    path = Path(__file__).resolve().parent / "static" / "studio" / "console-sw.js"
    resp = HttpResponse(path.read_text(encoding="utf-8"), content_type="application/javascript")
    resp["Cache-Control"] = "no-cache"
    resp["Service-Worker-Allowed"] = "/studio/"
    return resp


@require_GET
def console_manifest(request):
    return JsonResponse({
        "name": "Operator console",
        "short_name": "Operator",
        "start_url": "/studio/console/",
        "scope": "/studio/",
        "display": "standalone",
        "background_color": "#141013",
        "theme_color": "#141013",
        "icons": [],
    })
