from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core import signing
from django.db import IntegrityError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render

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
