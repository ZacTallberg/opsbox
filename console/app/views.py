import secrets

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie

from studio.views import is_operator

from .context import _sha


@ensure_csrf_cookie
def home(request):
    """The front door: the operator's sign-in. A signed-in operator goes straight to the console."""
    if is_operator(request.user):
        return redirect("/studio/console/")
    nonce = secrets.token_urlsafe(16)
    resp = render(request, "app/home.html", {"csp_nonce": nonce})
    # The sign-in form runs one script and talks to this site only.
    resp["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'nonce-" + nonce + "'; style-src 'unsafe-inline'; "
        "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    resp["Cache-Control"] = "no-store"
    return resp


def health(request):
    return JsonResponse({"status": "ok", "app": "ops", "build": "build-" + _sha()})
