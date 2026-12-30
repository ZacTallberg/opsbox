"""Marks a site admin's browser so the front page knows to look for the studio panel.

The front page itself is identical for every visitor. `studio/dock.js` does nothing unless this hint
cookie is present, and even then it shows the panel only after `/studio/console/auth` answers 204
for the current session. The cookie carries no authority; it only spares everyone else that check.
"""
from django.conf import settings

HINT = getattr(settings, "COOKIE_PREFIX", "") + "studio_hint"


class StudioHintMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        operator = (settings.SESSION_COOKIE_NAME in request.COOKIES
                    and getattr(request, "user", None) is not None
                    and request.user.is_authenticated and request.user.is_superuser
                    and request.user.get_username() == settings.OPERATOR_USERNAME)
        if operator and HINT not in request.COOKIES:
            response.set_cookie(HINT, "1", max_age=60 * 60 * 24 * 30, samesite="Lax",
                                secure=HINT.startswith("__Host-") or not settings.DEBUG, httponly=False)
        if operator:
            # A browser the operator is signed in on is one he has signed in from: it is never shut
            # out of sign-in by other people's wrong guesses (studio.views.known_device).
            from .views import KNOWN, mark_known
            from .views import known_device
            if not known_device(request):
                mark_known(response)
        return response


# The names the console's cookies had before ADR 0072.
OLD_SESSION, OLD_CSRF, OLD_KNOWN = "sessionid", "csrftoken", "ops_known"


def sent_once(request, name):
    """The cookie `name` when the request carries exactly one of that name, else "". An old name is
    one a neighbour can plant beside the real one, and two of them is a reason to take neither."""
    count = sum(1 for part in request.META.get("HTTP_COOKIE", "").split(";") if part.split("=", 1)[0].strip() == name)
    return request.COOKIES.get(name, "") if count == 1 else ""


class CookieCarryMiddleware:
    """Takes the operator's sign-in over from the cookie names before ADR 0072, so the rename signs
    him out of nothing.

    A browser that comes with the old session cookie and not the new one keeps that session under the
    new name, and its CSRF token with it, so a page opened before the rename still posts. Only the
    operator's own session is taken: an old name is one a neighbour under the same parent domain can
    plant, and a member could plant their own session in his browser that way, so a member signs in
    once instead. A known-device mark is taken when its signature holds. The old cookies are left in
    the browser, where the build before this one still finds them if it is put back.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .views import KNOWN, set_known
        if settings.SESSION_COOKIE_NAME != OLD_SESSION and settings.SESSION_COOKIE_NAME not in request.COOKIES:
            self.take_session(request)
        known = self.take_known(request) if KNOWN != OLD_KNOWN and KNOWN not in request.COOKIES else ""
        response = self.get_response(request)
        if known and KNOWN not in response.cookies:
            set_known(response, known)
        return response

    def take_session(self, request):
        key = sent_once(request, OLD_SESSION)
        if not key:
            return
        from importlib import import_module
        from types import SimpleNamespace
        from django.contrib.auth import get_user
        from .views import is_operator
        store = import_module(settings.SESSION_ENGINE).SessionStore(key)
        if not is_operator(get_user(SimpleNamespace(session=store))):
            return
        # The session middleware saves a modified session and sets its cookie, under the new name.
        request.session = store
        store.modified = True
        request.COOKIES[settings.SESSION_COOKIE_NAME] = store.session_key
        token = sent_once(request, OLD_CSRF)
        if token and settings.CSRF_COOKIE_NAME not in request.COOKIES:
            request.COOKIES[settings.CSRF_COOKIE_NAME] = token
            request.META["CSRF_COOKIE_NEEDS_UPDATE"] = True

    def take_known(self, request):
        from .views import KNOWN, known_device
        raw = sent_once(request, OLD_KNOWN)
        if not raw:
            return ""
        request.COOKIES[KNOWN] = raw
        if known_device(request):
            return raw
        del request.COOKIES[KNOWN]
        return ""


class OwnPagesOnlyMiddleware:
    """Headers every page of this site carries (ADR 0011).

    - HSTS. Django's own setting sends it only when it sees the request as https, and behind the
      tunnel nginx hands every request over as http, so it never did.
    - A content policy on any HTML page that did not set its own: scripts, styles and connections
      from this site only. The edge in front of this site adds a third-party analytics script to
      HTML pages; on a page with no policy it would run with the operator's session.
    - `no-transform`, which asks the edge not to rewrite the page at all.
    """
    DEFAULT = ("default-src 'self' 'unsafe-inline' data: blob:; object-src 'none'; base-uri 'self'; "
               "frame-ancestors 'self'")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not settings.DEBUG:
            response.setdefault("Strict-Transport-Security", "max-age=31536000")
        if response.get("Content-Type", "").startswith("text/html"):
            response.setdefault("Content-Security-Policy", self.DEFAULT)
            cc = response.get("Cache-Control", "")
            if "no-transform" not in cc:
                response["Cache-Control"] = (cc + ", " if cc else "") + "no-transform"
        return response

