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
import time
from datetime import datetime
from pathlib import Path

from django.templatetags.static import static
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.views import redirect_to_login
from django.core.cache import caches
from django.http import Http404, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.views.decorators.clickjacking import xframe_options_exempt, xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import console_attach, members, second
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


def needs_second_step(user):
    """Where the console is set to require it, a sign-in with no second step set up reaches only
    the page that sets one up."""
    return bool(getattr(settings, "REQUIRE_SECOND_STEP", False)) and is_operator(user) and not second.is_on(user)


def may_use(user):
    """The operator, or a member the operator added (ADR 0049)."""
    return is_operator(user) or members.is_member(user)


def _admin_only(request, enrolling=False, operator=False):
    """The operator and members (`operator`: the operator alone). Signing in is only ever the
    site's modal: a page load goes to the homepage with the modal open, the embedded panel offers
    a button that does that for the whole page, and a background request is simply refused."""
    u = request.user
    if not u.is_authenticated:
        if request.method != "GET":
            return HttpResponse(status=403)
        if request.GET.get("embed") == "1":
            return _secure(HttpResponse(SESSION_ENDED))
        return redirect_to_login(request.get_full_path(), login_url=settings.LOGIN_URL)
    if not (is_operator(u) if operator else may_use(u)):
        return HttpResponse("This console is for the operator only." if operator or not may_use(u) else "This page is the operator's.", status=403)
    if not enrolling and needs_second_step(u):
        # A password alone does not open a console that has the run of the server (ADR 0029).
        return redirect("/studio/console/second-step/") if request.method == "GET" else HttpResponse(status=403)
    return None


def is_operator(user):
    return (user.is_authenticated and user.is_active and user.is_superuser
            and user.get_username() == settings.OPERATOR_USERNAME)


def _secure(resp):
    resp["Vary"] = "Cookie"
    resp["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    resp["Pragma"] = "no-cache"
    # Not "no-referrer": with it a browser sends "Origin: null" with the page's own form, and the save is refused.
    resp["Referrer-Policy"] = "same-origin"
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
        "console_agent": getattr(settings, "CONSOLE_AGENT", "Claude"),
        "console_name": settings.CONSOLE_NAME, "console_title": settings.CONSOLE_NAME + " console",
        "profile_name": request.user.get_username(), "csp_nonce": nonce, "console_version": CONSOLE_VERSION,
        "embed": request.GET.get("embed") == "1", "second_on": second.is_on(request.user),
        "is_operator": is_operator(request.user), "csrf_cookie": settings.CSRF_COOKIE_NAME,
        "laptops": bool(getattr(settings, "DESK_HOST", "")) and is_operator(request.user),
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
    if may_use(request.user) and not needs_second_step(request.user):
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
    if not may_use(request.user):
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
KNOWN = getattr(settings, "COOKIE_PREFIX", "") + "ops_known"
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


def close_terminals():
    """End every terminal that is open now: the terminal bridge on the host watches this file. A
    page that is still signed in opens its terminal again by itself."""
    try:
        Path(str(_known_gen_file()) + ".terms").write_text(str(int(time.time())))
    except OSError:
        log.warning("could not mark open terminals as closed")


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


def set_known(resp, mark):
    resp.set_cookie(KNOWN, mark, max_age=KNOWN_AGE, samesite="Lax", secure=KNOWN.startswith("__Host-") or not settings.DEBUG,
                    httponly=True)
    return resp


def mark_known(resp):
    from django.core import signing
    return set_known(resp, signing.dumps({"u": settings.OPERATOR_USERNAME, "g": known_gen(), "k": secrets.token_urlsafe(8)},
                                         salt="ops.known-device"))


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
        signed_in = may_use(request.user)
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
    name, password = str(data.get("username", ""))[:150], str(data.get("password", ""))[:256]
    # The operator's own name (their account's or their first name, however a phone capitalised it)
    # signs the operator in, unless a member was given that name before it was the operator's.
    member = None if name == settings.OPERATOR_USERNAME else members.find(name)
    if member is None and members.is_operators_name(name):
        name = settings.OPERATOR_USERNAME
    if member is not None and members.claimable(member):
        # A member's first sign-in (ADR 0049): their name, then a password they choose, twice in the
        # form. Set only if the account still has none, so two first sign-ins cannot both win.
        new = str(data.get("new_password", ""))[:256]
        if not new:
            uncount()
            return _secure(JsonResponse({"ok": False, "need": "new", "name": member.first_name or member.username}, status=401))
        from django.contrib.auth.hashers import make_password
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError
        try:
            if len(new) < 8:
                raise ValidationError("Use at least 8 characters.")
            validate_password(new, member)
        except ValidationError as e:
            uncount()
            return _secure(JsonResponse({"ok": False, "need": "new", "error": " ".join(e.messages)}, status=400))
        User = type(member)
        if not User.objects.filter(pk=member.pk, password=member.password).update(password=make_password(new)):
            return _secure(JsonResponse({"ok": False, "error": "That name was just claimed. Ask whoever set this up."}, status=400))
        member.refresh_from_db()
        user = member
        log.info("member %s chose a password", member.username)
    else:
        if not password:
            uncount()
            return _secure(JsonResponse({"ok": False, "need": "password", "error": "Type your password too."}, status=400))
        user = authenticate(request, username=member.username if member is not None else name, password=password)
        if user is None or not may_use(user):
            return _secure(JsonResponse({"ok": False, "error": "That name and password didn't match."}, status=400))
    if is_operator(user) and second.is_on(user):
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
    resp.set_cookie(HINT, "1", max_age=60 * 60 * 24 * 30, samesite="Lax", secure=HINT.startswith("__Host-") or not settings.DEBUG,
                    httponly=False)
    # Only the operator's browsers are marked as known: a mark has its own count of tries (ADR 0011).
    return mark_known(resp) if is_operator(user) else resp


LINK_AGE = 15 * 60


def signin_link():
    """The path of a link that signs the operator in once: on the first browser that opens it, within
    fifteen minutes. Handed out only from a shell on the box (`manage.py signinlink`)."""
    token = secrets.token_urlsafe(32)
    caches["throttle"].set("signin-link:" + token, 1, LINK_AGE)
    return "/studio/in/" + token


@require_GET
def link_in(request, token):
    """Open a sign-in link: the operator is signed in on this browser and lands in the console."""
    from django.contrib.auth import get_user_model
    throttle = caches["throttle"]
    key = "signin-link:" + token[:80]
    with _COUNT_LOCK:
        live = throttle.get(key)
        if live:
            throttle.delete(key)
    user = get_user_model().objects.filter(username=settings.OPERATOR_USERNAME, is_active=True).first() if live else None
    if user is None:
        return _secure(HttpResponse("This sign-in link was already used, or is more than fifteen minutes old. Ask for a new one.",
                                    status=410, content_type="text/plain; charset=utf-8"))
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    log.info("operator signed in by link")
    resp = _secure(redirect("/studio/console/"))
    resp.set_cookie(HINT, "1", max_age=60 * 60 * 24 * 30, samesite="Lax", secure=HINT.startswith("__Host-") or not settings.DEBUG,
                    httponly=False)
    return mark_known(resp)


@require_POST
def sign_out(request):
    """Sign this browser out of the console. With `everywhere`, every sign-in of the operator's is
    ended, on every device: for a lost phone."""
    denied = _admin_only(request, enrolling=True)
    if denied:
        return denied
    from django.contrib.auth import SESSION_KEY
    from django.contrib.sessions.models import Session
    from django.http import HttpResponseRedirect
    if request.POST.get("everywhere") == "1" and is_operator(request.user):
        mine = str(request.user.pk)
        for row in Session.objects.all():
            if str(row.get_decoded().get(SESSION_KEY)) == mine:
                row.delete()
        forget_known_devices()
        log.info("sign-out: every device")
    everywhere = request.POST.get("everywhere") == "1" and is_operator(request.user)
    logout(request)
    # A terminal is checked against the sign-in only when it opens: any sign-out closes those open now.
    close_terminals()
    resp = _secure(HttpResponseRedirect("/"))
    resp.delete_cookie(HINT)
    if everywhere:
        # This browser is the operator's own: it keeps a mark of the new generation, so the limit on
        # wrong tries from browsers nobody has used cannot hold the operator out right after.
        mark_known(resp)
    return resp


SECOND_PAGE = """<!doctype html><html lang="en"[THEME]><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<title>Sign-in</title><link rel="stylesheet" href="[FONTS]"><style>
:root{--bg:#141013;--panel:#1c1619;--line:#3a2e34;--line2:#4a3b42;--ink:#f6eef0;--ink2:#d8c9ce;--muted:#a3929a;--accent:#f0a9a9;--accent-ink:#2a0e10;--link:#f0b8b8;--good:#6fd39a;--bad:#f0817a;color-scheme:dark}
[LIGHT]
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 "Inter",ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;-webkit-font-smoothing:antialiased;-webkit-text-size-adjust:100%%}
main{max-width:30rem;margin:0 auto;padding:calc(22px + env(safe-area-inset-top)) 20px 56px}
.home{display:inline-block;padding:10px 0;margin:-10px 0 6px;color:var(--muted);text-decoration:none;font-size:.94rem;font-weight:560}.home:hover{color:var(--ink)}
h1{font-family:"playfair",Georgia,"Times New Roman",serif;font-style:italic;font-weight:400;font-size:clamp(2.7rem,12vw,3.6rem);line-height:1.02;letter-spacing:-.02em;margin:0 0 14px;text-wrap:balance}
h2{font-family:"playfair",Georgia,serif;font-style:italic;font-weight:400;font-size:1.6rem;line-height:1.2;letter-spacing:-.01em;margin:0 0 6px;overflow-wrap:anywhere}
p{margin:0 0 14px;color:var(--ink2)}
.note{color:var(--muted);font-size:.9rem}.err{color:var(--bad)}.ok{color:var(--good)}
input,select{font:inherit;width:100%%;min-height:50px;padding:0;border:0;border-bottom:1px solid var(--line2);border-radius:0;background:transparent;color:inherit;margin:0 0 16px;box-sizing:border-box;outline:0}
input:focus,select:focus{border-bottom-color:var(--accent);box-shadow:0 1px 0 var(--accent)}input::placeholder{color:var(--muted);opacity:1}select option{background:var(--panel)}
button,a.btn{font:inherit;font-weight:640;display:block;width:100%%;min-height:50px;padding:12px 20px;border:0;border-radius:99px;background:var(--accent);color:var(--accent-ink);
text-align:center;text-decoration:none;cursor:pointer;margin:0 0 10px;box-sizing:border-box}button:active,a.btn:active{transform:scale(.985)}
button.quiet,a.btn.quiet{background:transparent;color:var(--ink2);border:1px solid var(--line2)}
:is(button,a,summary):focus-visible{outline:2px solid var(--accent);outline-offset:3px}
a{color:var(--link)}code{display:block;font:1.05rem/1.7 ui-monospace,Menlo,Consolas,monospace;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:10px 12px;margin:0 0 14px;word-spacing:.35em;overflow-wrap:anywhere}
ol{padding-left:1.2rem;margin:0 0 14px;color:var(--ink2)}li{margin:6px 0}form{margin:0}hr{border:0;border-top:1px solid var(--line);margin:34px 0 22px}
</style></head><body><main><a class="home" href="/studio/console/">Console</a>%s</main></body></html>"""
LIGHT_INK = "--bg:#faf4ee;--panel:#ffffff;--line:#ead9d2;--line2:#dcc6bd;--ink:#2a1d20;--ink2:#4b3a3f;--muted:#7d6a70;--accent:#b05656;--accent-ink:#ffffff;--link:#964444;--good:#16794b;--bad:#b23f38;color-scheme:light"


def _plain_page(request, page):
    """A page that runs no script, in the console's own typefaces and in the theme chosen in the
    console: the console leaves that choice in a cookie, and with none the device's own decides."""
    from django.templatetags.static import static
    theme = request.COOKIES.get("con_theme", "")
    light = ":root{%s}" % LIGHT_INK if theme == "light" else "" if theme == "dark" else "@media (prefers-color-scheme: light){:root{%s}}" % LIGHT_INK
    page = page.replace("[THEME]", ' data-theme="%s"' % theme if theme in ("light", "dark") else "", 1)
    resp = _secure(HttpResponse(page.replace("[FONTS]", static("studio/fonts/fonts.css"), 1).replace("[LIGHT]", light, 1)))
    resp["Content-Security-Policy"] = "default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    return resp


@require_http_methods(["GET", "POST"])
def console_second_step(request):
    """Setting up, renewing and turning off the second step of the sign-in. Operator only; every
    change to something already on needs a current code."""
    denied = _admin_only(request, enrolling=True, operator=True)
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
                % (len(row.recovery), note, csrf))
    elif row:
        key = " ".join(row.secret[i:i + 4] for i in range(0, len(row.secret), 4))
        body = ('<h1>Add this console to your authenticator</h1><ol>'
                '<li>On this phone: <a href="%s">tap here to add it</a> to your password manager or authenticator.</li>'
                '<li>On another device, type this key into the authenticator instead:</li></ol><code>%s</code>%s'
                '<form method="post">%s<input name="code" inputmode="numeric" autocomplete="one-time-code" placeholder="The 6-digit code it shows" required autofocus>'
                '<button name="action" value="confirm">Turn the second step on</button></form>'
                '<p class="note">Nothing changes until a code is accepted here.</p>' % (escape(second.link(user, row.secret)), escape(key), note, csrf))
    else:
        if needs_second_step(user):
            note += '<p class="err">This console cannot be used until a second step is set up.</p>'
        body = ('<h1>Second step: off</h1>%s<p>The password is the only thing in front of this console, and the console has the run of the server. '
                'A second step asks for a six-digit code from your phone as well.</p>'
                '<form method="post">%s<button name="action" value="start">Set it up</button></form>'
                '<p class="note">It takes a minute. You need an authenticator: the phone\'s own Passwords app works.</p>' % (note, csrf))
    body += ('<hr><form method="post" action="/studio/logout">%s<input type="hidden" name="everywhere" value="1">'
             '<button class="quiet">Sign out every device</button></form>'
             '<p class="note">Ends every sign-in to this console, on every phone and computer, this one included. For a lost device.</p>' % csrf)
    return _plain_page(request, SECOND_PAGE % body)


KEY_KINDS = [("cloudflare", "Cloudflare"), ("digitalocean", "DigitalOcean"), ("github", "GitHub"), ("other", "Something else")]
KEY_NAME = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
KEY_VAR = re.compile(r"^[A-Z][A-Z0-9_]{2,60}$")


def keys_dir():
    return Path(settings.KEYS_DIR)


def _keys_state():
    try:
        d = json.loads((keys_dir() / "state.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _keys_ask(req):
    """Leave one request where only root on the box reads it (the kit's key-store takes it in
    within a second and removes it). The key itself is written nowhere else and never shown."""
    d = keys_dir()
    name = secrets.token_hex(12) + ".json"
    tmp = d / "tmp" / name
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(req, f)
    os.replace(tmp, d / "in" / name)


def console_keys(request):
    """Keys the operator gives this box so the agent can act on another service (ADR 0028): typed
    here, never in a chat. The page runs no script and never shows a key back."""
    denied = _admin_only(request, operator=True)
    if denied:
        return denied
    if not (keys_dir() / "in").is_dir():
        raise Http404
    from django.middleware.csrf import get_token as token
    from django.utils.html import escape
    csrf = '<input type="hidden" name="csrfmiddlewaretoken" value="%s">' % escape(token(request))
    note = ""
    if request.method == "POST":
        action = request.POST.get("action", "")
        kind = request.POST.get("kind", "")
        name = (request.POST.get("name", "") if kind in ("other", "") else kind).strip().lower()
        var = request.POST.get("var", "").strip().upper() if kind == "other" else ""
        value = request.POST.get("value", "").strip()
        why = ""
        if not KEY_NAME.match(name):
            why = "Give it a short name in lowercase letters, digits and dashes, such as mailgun."
        elif action == "save":
            if var and not KEY_VAR.match(var):
                why = "The variable is capital letters, digits and underscores, such as MAILGUN_API_KEY."
            elif not value or len(value) > 4096 or re.search(r"\s", value):
                why = "A key is one line with no spaces. Paste it whole."
        elif action not in ("check", "remove"):
            why = "That is not something this page does."
        if not why:
            try:
                _keys_ask({"action": action, "name": name, "var": var, "value": value if action == "save" else ""})
            except OSError:
                why = "This box could not take that in just now. Nothing was saved."
        if why:
            note = '<p class="err">%s</p>' % escape(why)
        else:
            log.info("keys: %s %s", action, name)
            return redirect("/studio/console/keys/?did=%s&name=%s&t=%d&n=0" % (action, name, int(time.time())))
    state = _keys_state()
    did, dname = request.GET.get("did", ""), request.GET.get("name", "")
    waiting = ""
    if did in ("save", "check", "remove") and KEY_NAME.match(dname):
        try:
            asked, tries = int(request.GET.get("t", "0")), int(request.GET.get("n", "0"))
        except ValueError:
            asked, tries = 0, 99
        if int(state.get("at") or 0) < asked and tries < 12:
            # Root on the box takes it in within a second; the service's own check takes a few more.
            waiting = '<meta http-equiv="refresh" content="2;url=/studio/console/keys/?did=%s&amp;name=%s&amp;t=%d&amp;n=%d">' % (did, dname, asked, tries + 1)
            note = '<p class="note">Working on the %s key…</p>' % escape(dname)
        elif int(state.get("at") or 0) < asked:
            note = '<p class="err">The box has not answered. The part of the kit that takes keys in may not be running: ask the agent to look.</p>'
        elif (state.get("refused") or {}).get(dname):
            note = '<p class="err">Not saved: %s</p>' % escape(str(state["refused"][dname]))
        elif did == "remove":
            note = '<p class="ok">The %s key is removed from this box. Revoke it at the service too if it should stop working everywhere.</p>' % escape(dname)
    rows = ""
    for k in state.get("keys") or []:
        n = str(k.get("name", ""))
        if not KEY_NAME.match(n):
            continue
        c = k.get("check") or {}
        cls = "ok" if c.get("ok") is True else ("err" if c.get("ok") is False else "note")
        saved = time.strftime("%-d %B %Y", time.gmtime(int(k.get("saved") or 0)))
        if request.GET.get("remove") == n:
            rows += ('<div class="key"><h2>Remove the %s key?</h2><p class="note">The agent will no longer be able to use it. This does not revoke it at the service.</p>'
                     '<form method="post">%s<input type="hidden" name="name" value="%s"><button name="action" value="remove">Yes, remove it</button></form>'
                     '<a class="btn quiet" href="/studio/console/keys/">Keep it</a></div>' % (escape(n), csrf, escape(n)))
            continue
        rows += ('<div class="key"><h2>%s</h2><p class="%s">%s</p><p class="note">Saved %s, read from %s.</p>'
                 '<form method="post" class="two">%s<input type="hidden" name="name" value="%s">'
                 '<button class="quiet" name="action" value="check">Check it</button>'
                 '<a class="btn quiet" href="/studio/console/keys/?remove=%s">Remove</a></form></div>'
                 % (escape(n), cls, escape(str(c.get("text") or "Not checked yet.")), escape(saved),
                    escape(", ".join(str(v) for v in (k.get("vars") or []))[:200]), csrf, escape(n), escape(n)))
    kinds = "".join('<option value="%s">%s</option>' % (v, escape(label)) for v, label in KEY_KINDS)
    body = ('<h1>Keys</h1><p>A key lets the agent act on another service for you: make a server, change a DNS record, publish a site. '
            'Type it here, never in a chat.</p>%s%s'
            '<h2 class="add">Add a key</h2><form method="post" autocomplete="off">%s'
            '<label>Which service<select name="kind">%s</select></label>'
            '<label>The key<input type="password" name="value" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" required></label>'
            '<details><summary>For "something else"</summary>'
            '<label>A short name for it<input name="name" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="mailgun"></label>'
            '<label>The variable programs read it from<input name="var" autocapitalize="characters" autocorrect="off" spellcheck="false" placeholder="MAILGUN_API_KEY"></label></details>'
            '<button name="action" value="save">Save the key</button></form>'
            '<p class="note">It is kept on this box where only root can read it. The agent can use a key but is never shown it, and it is '
            'struck out of anything a command prints. Saving one with the same name replaces it. Make each key at the service with only the '
            'permissions the job needs, and revoke it there when the job is done.</p>' % (note, rows, csrf, kinds))
    page = (SECOND_PAGE % body).replace("<title>Sign-in</title>", "<title>Keys</title>" + waiting).replace(
        "</style>", ".key{border-top:1px solid var(--line);padding:16px 0 10px}.key p{margin:0 0 6px}h2.add{border-top:1px solid var(--line);margin:0 0 14px;padding-top:26px;font-size:2rem}"
        "label{display:block;color:var(--muted);font-size:.88rem}label input,label select{font-size:1.05rem;color:var(--ink)}"
        "details{margin:0 0 16px;color:var(--muted)}summary{cursor:pointer;padding:10px 0}.two{display:flex;gap:22px}"
        ".two .quiet{flex:0 0 auto;width:auto;min-height:44px;margin:0;padding:0;border:0!important;text-align:left;text-decoration:underline;text-underline-offset:4px;text-decoration-color:var(--line2);line-height:44px}</style>")
    return _plain_page(request, page)


def box_dir():
    return Path(settings.BOX_DIR)


def _box_ask(req):
    """Leave one request where only root on the box reads it; the kit's box-state takes it in."""
    d = box_dir()
    name = secrets.token_hex(12) + ".json"
    tmp = d / "tmp" / name
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(req, f)
    os.replace(tmp, d / "in" / name)


def _ago(at, now):
    n = max(0, int(now - at))
    if n < 90:
        return "just now"
    if n < 5400:
        return "%d minutes ago" % round(n / 60)
    if n < 129600:
        return "%d hours ago" % round(n / 3600)
    return "%d days ago" % round(n / 86400)


BOX_CSS = ("main{max-width:60rem}hr+form{max-width:20rem}.app{border-top:1px solid var(--line);padding:12px 0 6px}.app .top{display:flex;align-items:baseline;justify-content:space-between;gap:12px}"
           ".app h2{margin:0}.app .at{margin:0;overflow-wrap:anywhere}.app .at a{display:inline-block;padding:9px 0 11px}"
           ".st{font-size:.86rem;font-weight:600;margin:0;text-align:right;flex:0 1 auto}"
           ".st.live{color:var(--good)}.st.down,.st.other{color:var(--bad)}.st.answers{color:var(--muted)}"
           ".sum{font-family:\"playfair\",Georgia,serif;font-size:clamp(1.7rem,7.4vw,2.6rem);line-height:1.14;letter-spacing:-.015em;margin:0 0 22px;color:var(--ink);text-wrap:balance}.sum.err{color:var(--bad)}"
           "h3{font-family:\"playfair\",Georgia,serif;font-style:italic;font-weight:400;font-size:1.3rem;color:var(--muted);margin:30px 0 8px}h3.err{color:var(--bad)}"
           "ul.plain+details>summary{cursor:pointer;color:var(--muted);padding:6px 0 10px}.well{margin-top:22px;display:grid;grid-template-columns:repeat(auto-fill,minmax(9.4rem,1fr));column-gap:22px}.well .app{padding:0}.well .app[open]{grid-column:1/-1;padding-bottom:14px}"
           ".well summary{display:flex;align-items:center;min-height:52px;list-style:none;cursor:pointer}.well summary::-webkit-details-marker{display:none}"
           ".well summary h2{font-size:1.32rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.well summary:hover h2{color:var(--link)}.well .app[open] summary h2{font-size:1.9rem}"
           ".ver{border-left:2px solid var(--line2);padding:2px 0 2px 14px;margin:12px 0;max-width:38rem}"
           ".ver p{margin:0 0 4px}.ver a.btn{width:auto;display:inline-block;min-height:44px;padding:9px 18px;font-size:.92rem;margin:4px 0 6px}ul.plain{list-style:none;padding:0;margin:0 0 6px;max-width:38rem}"
           "ul.plain li{border-left:2px solid var(--line2);padding:2px 0 2px 14px;margin:0 0 12px;color:var(--ink2)}ul.plain li.wrong{border-color:var(--bad)}"
           "details.fine{margin:0 0 30px}details.fine>summary{cursor:pointer;padding:8px 0;color:var(--muted)}details.fine>ul.plain{margin-top:10px}"
           ".app>details>summary{cursor:pointer;padding:10px 0;color:var(--muted)}.card{border:1px solid var(--line2);border-radius:18px;padding:18px 18px 8px;margin:18px 0;max-width:34rem}.again{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 14px}"
           ".again p{margin:0}.again button{width:auto;min-height:44px;padding:0;border:0;color:var(--link);background:none;margin:0}</style>")


# What each check of the machines is called on the page; the first that begins the check's own name counts.
MACHINE_NAMES = (("disk-space", "Disk space"), ("writes-", "How much is written to the disk"), ("disk-", "The disk's health"),
                 ("backup-reads", "The copy reads back"), ("backup", "The nightly copy"), ("work-copy", "Work in progress"),
                 ("droplet-copy", "The droplet's copy"), ("droplet", "The droplet's pages"), ("nas", "The NAS"),
                 ("core", "Tunnels, nginx and docker"))


def _stamp_words(m):
    """A copy's folder name (20261230T0440Z) as a date somebody can read."""
    from datetime import datetime
    try:
        t = datetime.strptime(m.group(1), "%Y%m%dT%H%M")
    except ValueError:
        return m.group(0)
    return "%d %s, %s UTC" % (t.day, t.strftime("%B"), t.strftime("%H:%M"))


def console_box(request):
    """"Your box": what runs here and whether it is up, what is waiting on the operator, an update
    to take, an earlier version of an app to put back (ADR 0034). The app knows none of this itself:
    root on the box writes what may be shown and takes what is asked, and trusts nothing sent."""
    denied = _admin_only(request, operator=True)
    if denied:
        return denied
    d = box_dir()
    if not (d / "in").is_dir():
        raise Http404
    from django.middleware.csrf import get_token as token
    from django.utils.html import escape
    csrf = '<input type="hidden" name="csrfmiddlewaretoken" value="%s">' % escape(token(request))
    now = time.time()
    try:
        state = json.loads((d / "state.json").read_text(encoding="utf-8"))
        state = state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        state = {}
    note = ""
    if request.method == "POST":
        action = request.POST.get("action", "")
        to, app = request.POST.get("to", "").strip(), request.POST.get("app", "").strip()
        req = None
        if action == "update" and re.fullmatch(r"[0-9a-f]{40}", to):
            req = {"action": "update", "to": to}
        elif action == "back" and KEY_NAME.match(app) and re.fullmatch(r"[0-9a-f]{7,40}", to):
            req = {"action": "back", "app": app, "to": to}
        elif action == "refresh":
            req = {"action": "refresh", "update": True}
        if req:
            try:
                _box_ask(req)
            except OSError:
                req = None
        if not req:
            note = '<p class="err">This box could not take that in. Nothing was changed.</p>'
        else:
            log.info("box: %s %s %s", action, app, to[:12])
            return redirect("/studio/console/box/?t=%d&n=0" % int(now))
    at = int(state.get("at") or 0)
    job = state.get("job") if isinstance(state.get("job"), dict) else None
    working = bool(job) and not job.get("done")
    head = ""
    try:
        asked, tries = int(request.GET.get("t", "0")), int(request.GET.get("n", "0"))
    except ValueError:
        asked, tries = 0, 99
    if request.method == "GET" and not asked and now - at > 180 and not working:
        # What is shown is old: ask the box to look again, once, and come back for it.
        try:
            _box_ask({"action": "refresh"})
            asked, tries = int(now), 0
        except OSError:
            pass
    if (asked and at < asked and tries < 15) or (working and tries < 400):
        head = '<meta http-equiv="refresh" content="%d;url=/studio/console/box/?t=%d&amp;n=%d">' % (4 if working else 2, asked or int(now), tries + 1)
    if working:
        what = ("Taking the update. This takes ten minutes or so: every check runs first." if job.get("action") == "update"
                else "Putting %s back on its earlier version." % escape(str(job.get("app", ""))[:40]))
        note += '<div class="card"><h2>Working</h2><p>%s</p><p class="note">Started %s. This page keeps itself up to date.</p></div>' % (what, _ago(int(job.get("started") or now), now))
    elif job and now - int(job.get("done") or 0) < 3600:
        what = "The update" if job.get("action") == "update" else "Putting %s back" % escape(str(job.get("app", ""))[:40])
        note += '<p class="%s">%s %s. <span class="note">%s</span></p>' % ("ok" if job.get("ok") else "err", what, "is done" if job.get("ok") else "did not go through; nothing was left half done",
                                                               escape(str(job.get("said") or ""))[:300])
    refused = state.get("refused") if isinstance(state.get("refused"), dict) else None
    if refused and now - int(refused.get("at") or 0) < 120:
        note += '<p class="err">%s</p>' % escape(str(refused.get("text", "")))
    apps = [a for a in (state.get("apps") or []) if isinstance(a, dict) and KEY_NAME.match(str(a.get("name", "")))]
    # What needs a look comes first, and the first line says how things stand.
    order = {"down": 0, "other": 1, "answers": 2, "live": 3}
    apps.sort(key=lambda a: (order.get(a.get("state"), 2), a["name"]))
    off = [a for a in apps if a.get("state") in ("down", "other")]
    body = '<h1>Your box</h1>%s' % note
    if apps:
        body += '<p class="sum%s">%s</p>' % (" err" if off else "", ("%d of %d apps need a look: %s." % (len(off), len(apps), ", ".join(escape(a["name"]) for a in off[:6]))) if off
                                             else ("All %d apps are up, each serving what was shipped." % len(apps) if len(apps) > 1 else "Your app is up and serving what was shipped."))
    doctor = state.get("doctor")
    if isinstance(doctor, list):
        wrong = [x for x in doctor if isinstance(x, dict) and x.get("kind") == "wrong"]
        waiting = [x for x in doctor if isinstance(x, dict) and x.get("kind") == "waiting"]
        if wrong:
            body += '<h3 class="err">Wrong</h3><ul class="plain">%s</ul>' % "".join('<li class="wrong">%s</li>' % escape(str(x.get("text", ""))) for x in wrong)
        if waiting:
            body += '<h3>Waiting on you</h3><ul class="plain">%s</ul>' % "".join("<li>%s</li>" % escape(str(x.get("text", ""))) for x in waiting)
        if not wrong and not waiting:
            body += '<p class="ok">Nothing is wrong and nothing is waiting on you.</p>'
    health = state.get("health") if isinstance(state.get("health"), dict) else {}
    found = [x for x in (health.get("found") or []) if isinstance(x, dict) and x.get("level") in ("ok", "warn", "bad")]
    if found:
        def line(x):
            key, words = str(x.get("key", "")), str(x.get("text", ""))
            name = next((n for start, n in MACHINE_NAMES if key.startswith(start)), key.replace("-", " ").capitalize())
            words = re.sub(r"\b(\d{8}T\d{4})Z\b", _stamp_words, words)
            words = re.sub(r"\b0 hours ago\b", "within the hour", words)
            words = words[:1].upper() + words[1:]
            return '<li%s><b>%s</b><br>%s</li>' % (' class="wrong"' if x["level"] == "bad" else "", escape(name), escape(words))
        look = sorted((x for x in found if x["level"] != "ok"), key=lambda x: x["level"] != "bad")
        fine = [x for x in found if x["level"] == "ok"]
        body += "<h3>The machines</h3>"
        if now - int(health.get("at") or 0) > 7200:
            body += '<p class="err">The look at the machines has stopped: this is from %s.</p>' % _ago(int(health.get("at") or 0), now)
        body += ('<ul class="plain">%s</ul>' % "".join(line(x) for x in look)) if look else '<p class="ok">All %d checks are fine.</p>' % len(fine)
        if fine:
            body += '<details class="fine"><summary>%d fine</summary><ul class="plain">%s</ul></details>' % (len(fine), "".join(line(x) for x in fine))
    up = state.get("update") if isinstance(state.get("update"), dict) else None
    if up and up.get("behind") and re.fullmatch(r"[0-9a-f]{40}", str(up.get("version", ""))) and not working:
        n = int(up["behind"])
        lines = "".join("<li>%s</li>" % escape(str(x)) for x in (up.get("lines") or [])[:12])
        roots = len(up.get("root_files") or [])
        body += ('<div class="card"><h2>An update is ready</h2><p>%d improvement%s from where this kit came from. In its makers\' words:</p>'
                 '<ul class="plain">%s</ul><p class="note">%s Every check runs before anything goes live, and a failed update is taken back out. '
                 'It takes about ten minutes; your chats carry on.</p><form method="post">%s<input type="hidden" name="to" value="%s">'
                 '<button name="action" value="update">Take this update</button></form></div>'
                 % (n, "" if n == 1 else "s", lines, ("%d of the changed files run as root on this box." % roots) if roots else "", csrf, escape(up["version"])))
    elif up and up.get("note"):
        body += '<p class="note">Could not look for an update: %s</p>' % escape(str(up["note"]))
    elif up:
        body += '<p class="note">This kit is up to date.</p>'
    if not apps:
        body += '<p class="note">Nothing has been shipped on this box yet. Ask for an app in a chat.</p>'
    confirm = request.GET.get("back", "")
    # An app that needs a look is a line of its own with what is wrong; the rest are their names, and a
    # tap opens one: its address and its earlier versions.
    for i, a in enumerate(apps):
        if i == len(off):
            body += '%s<div class="well">' % ('<h3>Up</h3>' if off else "")
        name, url = a["name"], str(a.get("url", ""))
        shown = re.sub(r"^https://", "", url).rstrip("/")
        st = a.get("state") if a.get("state") in ("live", "down", "other", "answers") else "answers"
        link = ('<p class="at"><a href="%s" rel="noopener noreferrer" target="_blank">%s</a></p>' % (escape(url), escape(shown))
                if re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?/[^\s\"'<>]*", url) else "")
        up_now, words = i >= len(off), escape(str(a.get("words", ""))[:120])
        if up_now:
            body += '<details class="app" id="app-%s"%s><summary><h2>%s</h2></summary>%s%s' % (
                escape(name), " open" if confirm.startswith(name + ":") else "", escape(name), link, "" if st == "live" else '<p class="note">%s</p>' % words)
        else:
            body += '<div class="app" id="app-%s"><div class="top"><h2>%s</h2><p class="st %s">%s</p></div>%s' % (escape(name), escape(name), st, words, link)
        vers = [v for v in (a.get("versions") or []) if isinstance(v, dict) and re.fullmatch(r"[0-9a-f]{7,40}", str(v.get("sha", "")))]
        if confirm.startswith(name + ":") and a.get("can_back"):
            v = next((v for v in vers if v["sha"] == confirm.split(":", 1)[1] and not v.get("live")), None)
            if v:
                body += ('<div class="card"><h2>Put %s back to this version?</h2><p>%s</p><p class="note">The live site goes back to how it was then. Data is not touched. '
                         'The newer work stays in the app\'s history: tell the agent what was wrong with it, or it comes back with the next change.</p>'
                         '<form method="post">%s<input type="hidden" name="app" value="%s"><input type="hidden" name="to" value="%s">'
                         '<button name="action" value="back">Yes, put it back</button></form><a class="btn quiet" href="/studio/console/box/">Leave it</a></div>'
                         % (escape(name), escape(str(v.get("what") or "(no description)")), csrf, escape(name), escape(v["sha"])))
        if len(vers) > 1:
            rows = ""
            for v in vers:
                when = escape(str(v.get("at", ""))[:10])
                act = ('<span class="note">live now</span>' if v.get("live") else
                       ('<a class="btn quiet" href="/studio/console/box/?back=%s:%s#app-%s">Put this back</a>' % (escape(name), escape(v["sha"]), escape(name)) if a.get("can_back") and not working else ""))
                rows += '<div class="ver"><p>%s</p><p class="note">%s</p>%s</div>' % (escape(str(v.get("what") or "(no description)")), when, act)
            body += rows if up_now else "<details%s><summary>Versions</summary>%s</details>" % (" open" if confirm.startswith(name + ":") else "", rows)
        body += "</details>" if up_now else "</div>"
    if len(apps) > len(off):
        body += "</div>"
    notices = [n for n in (state.get("notices") or []) if isinstance(n, dict)]
    if notices:
        body += '<h3>Lately from your apps</h3><ul class="plain">%s</ul>' % "".join(
            '<li><b>%s</b>: %s<br><span class="note">%s · %s</span></li>' % (escape(str(n.get("app", ""))[:40]), escape(str(n.get("title", ""))[:120]),
                                                                           escape(str(n.get("message", ""))[:300]), _ago(int(n.get("at") or 0), now)) for n in notices[:10])
    body += ('<hr><form method="post">%s<button class="quiet" name="action" value="refresh">Look again now</button></form>'
             '<p class="note">%s</p>'
             % (csrf, ("Looked %s." % _ago(at, now)) if at else "This box has not been looked at yet; it will be in a moment."))
    page = (SECOND_PAGE % body).replace("<title>Sign-in</title>", "<title>Your box</title>" + head).replace("</style>", BOX_CSS)
    return _plain_page(request, page)


def upload_dir():
    return Path(settings.MEDIA_ROOT) / "uploads"


@require_POST
def console_upload(request):
    """Files from the browser land on the persistent volume, which the host agent reads directly.
    A photo may come with a small picture of itself (`thumbs`, named `<its place in files>.jpg`),
    which is what the chat shows in place of the whole file."""
    denied = _admin_only(request)
    if denied:
        return denied
    files = request.FILES.getlist("files")
    if not files:
        return JsonResponse({"ok": False, "error": "nothing was sent"})
    thumbs = {t.name: t for t in request.FILES.getlist("thumbs")}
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
    for i, f in enumerate(files):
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
        console_attach.keep_thumb(dest, name, thumbs.get(f"{i}.jpg"))
        saved.append(name)
    if not saved:
        return JsonResponse({"ok": False, "error": "nothing was sent"})
    log.info("console upload: %s", ", ".join(saved))
    return JsonResponse({"ok": True, "names": saved, "host_dir": settings.HOST_MEDIA_DIR.rstrip("/") + "/uploads"})


@require_GET
def console_upload_file(request, name):
    """One file the operator attached, for the operator only (ADR 0036): the chat shows it where it
    was sent and opens it when tapped. `?thumb=1` is the small picture of a photo, `?download=1`
    saves it. What is served, and as what, is console_attach's to say."""
    denied = _admin_only(request)
    if denied:
        return denied
    return console_attach.serve(request, upload_dir(), name)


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
    if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        nxt = "/"
    token = signing.dumps({"u": request.user.get_username(), "n": secrets.token_urlsafe(16), "a": app},
                          key=key, salt=settings.SSO_SALT)
    return _secure(HttpResponseRedirect(f"{target}?t={quote(token)}&next={quote(nxt)}"))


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
        "name": settings.CONSOLE_NAME + " console",
        "short_name": settings.CONSOLE_NAME,
        "start_url": "/studio/console/",
        "scope": "/studio/",
        "display": "standalone",
        "background_color": "#141013",
        "theme_color": "#141013",
        "icons": [
            {"src": static("studio/icons/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("studio/icons/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": static("studio/icons/maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    })
