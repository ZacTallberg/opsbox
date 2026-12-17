"""Marks a site admin's browser so the front page knows to look for the studio panel.

The front page itself is identical for every visitor. `studio/dock.js` does nothing unless this hint
cookie is present, and even then it shows the panel only after `/studio/console/auth` answers 204
for the current session. The cookie carries no authority; it only spares everyone else that check.
"""
from django.conf import settings

HINT = "studio_hint"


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
                                secure=not settings.DEBUG, httponly=False)
        if operator:
            # A browser the operator is signed in on is one he has signed in from: it is never shut
            # out of sign-in by other people's wrong guesses (studio.views.known_device).
            from .views import KNOWN, mark_known
            from .views import known_device
            if not known_device(request):
                mark_known(response)
        return response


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

