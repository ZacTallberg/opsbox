from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core import signing
from django.db import IntegrityError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.html import escape

from .context import _sha
from .models import UsedPass


def operator_required(view):
    """For pages only the operator may see: anyone else is sent to sign in through the console."""
    @wraps(view)
    def inner(request, *args, **kwargs):
        if request.user.is_authenticated and request.user.get_username() == settings.OPERATOR_USERNAME:
            return view(request, *args, **kwargs)
        return redirect(settings.SSO_START + "?next=" + quote(request.get_full_path()))
    return inner


def home(request):
    return render(request, "app/home.html", {"sso_on": bool(settings.SSO_KEY)})


def robots(request):
    """Search engines are told to stay out while NOINDEX=1, and are welcome otherwise."""
    return HttpResponse("User-agent: *\n" + ("Disallow: /\n" if settings.NOINDEX else "Allow: /\n"), content_type="text/plain")


def manifest(request):
    """Lets a phone keep the app on its home screen and open it full screen, like an app of its own."""
    return JsonResponse({"name": settings.APP_TITLE, "short_name": settings.APP_TITLE[:12], "start_url": "/", "display": "standalone",
                         "background_color": "#ffffff", "theme_color": settings.APP_COLOR,
                         "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}]},
                        content_type="application/manifest+json")


def icon(request):
    """The app's icon: its first letter on its colour. Replace it with a drawing of its own when there is one."""
    letter = escape((settings.APP_TITLE.strip() or "A")[0].upper())
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
           '<stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s" stop-opacity=".72"/></linearGradient></defs>'
           '<rect width="512" height="512" rx="112" fill="%s"/><rect width="512" height="512" rx="112" fill="url(#g)"/>'
           '<text x="256" y="338" text-anchor="middle" font-family="Georgia,serif" font-size="280" font-weight="700" fill="#fff">%s</text></svg>'
           % (settings.APP_COLOR, settings.APP_COLOR, "#1b1416", letter))
    resp = HttpResponse(svg, content_type="image/svg+xml")
    resp["Cache-Control"] = "public, max-age=86400"
    return resp


def media(request, path):
    """Pictures people added (an ImageField saves under /app/data/media). For a private app, wrap this in
    operator_required like its pages, so a stranger cannot fetch them by address."""
    from django.views.static import serve
    resp = serve(request, path, document_root=settings.MEDIA_ROOT)
    resp["Cache-Control"] = "private, max-age=86400"
    return resp


def health(request):
    return JsonResponse({"status": "ok", "app": settings.APP_NAME, "build": "build-" + _sha()})


def sso(request):
    """Arrive signed in from the operator console. The console hands the operator a pass signed with
    a key only it and this app hold; it is good for two minutes, once, for the operator's name only."""
    nxt = request.GET.get("next", "/")
    if not nxt.startswith("/") or nxt.startswith("//"):
        nxt = "/"
    try:
        d = signing.loads(request.GET.get("t", ""), key=settings.SSO_KEY, salt="opsbox.sso", max_age=120)
        ok = len(settings.SSO_KEY) >= 32 and d.get("a") == settings.APP_NAME and d.get("u") == settings.OPERATOR_USERNAME
    except (signing.BadSignature, AttributeError):
        ok = False
    if ok:
        try:
            UsedPass.objects.create(nonce=str(d.get("n", ""))[:64])
        except IntegrityError:
            ok = False
    if not ok:
        return HttpResponse("That sign-in link is not valid any more. Start again from the console.", status=403)
    user, created = get_user_model().objects.get_or_create(
        username=settings.OPERATOR_USERNAME, defaults={"is_staff": True, "is_superuser": True})
    if created:
        user.set_unusable_password()
        user.save()
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect(nxt)
