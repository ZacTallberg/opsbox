import secrets
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie

from studio.views import may_use

from .context import _sha


def landing_page():
    """The page a console given to someone new opens on (ADR 0045): `landing.html` in the media folder,
    one self-contained page written by the box's owner, with a link to `/?signin` for the form."""
    try:
        return (Path(settings.MEDIA_ROOT) / "landing.html").read_bytes()[:3_000_000]
    except OSError:
        return None


@ensure_csrf_cookie
def home(request):
    """The front door: the operator's sign-in. A signed-in operator goes straight to the console."""
    if may_use(request.user):
        return redirect("/studio/console/")
    landing = None if "signin" in request.GET else landing_page()
    if landing:
        # The page is the owner's; the build it is served by is said after it, where `ship` looks
        # for it on the front page (a comment at the end changes nothing the page shows).
        resp = HttpResponse(landing + b"\n<!-- build-%s -->\n" % _sha().encode(), content_type="text/html; charset=utf-8")
        # Moves with CSS, never a script: the page cannot reach the sign-in or anything else.
        resp["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
            "media-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        resp["Cache-Control"] = "no-store"
        return resp
    nonce = secrets.token_urlsafe(16)
    resp = render(request, "app/home.html", {"app_name": "ops", "csp_nonce": nonce, "console_name": settings.CONSOLE_NAME,
                                             "back": "signin" in request.GET and landing_page() is not None,
                                             "csrf_cookie": settings.CSRF_COOKIE_NAME})
    # The sign-in form runs one script and talks to this site only; its picture and its
    # typefaces are this site's own (ADR 0030, 0105).
    resp["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'nonce-" + nonce + "'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self'; "
        "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    resp["Cache-Control"] = "no-store"
    return resp


def health(request):
    """Up, and which build: an open console page compares the build with the one it saw last, and
    that is how it learns to take a new page and a new service worker (ADR 0030, amendment)."""
    return JsonResponse({"status": "ok", "app": "ops", "build": _sha()})
