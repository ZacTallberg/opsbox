from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core import signing
from django.db import IntegrityError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render

from .context import _sha
from .models import Message, UsedPass
from .owner import tell_owner

PER_SENDER_AN_HOUR, ALL_AN_HOUR = 5, 60


def operator_required(view):
    """For pages only the operator may see: anyone else is sent to sign in through the console."""
    @wraps(view)
    def inner(request, *args, **kwargs):
        # The name alone is not enough: an app that later lets visitors sign up must not hand its
        # operator pages to whoever registers that name first.
        if request.user.is_authenticated and request.user.is_superuser and request.user.get_username() == settings.OPERATOR_USERNAME:
            return view(request, *args, **kwargs)
        return redirect(settings.SSO_START + "?next=" + quote(request.get_full_path()))
    return inner


def home(request):
    return render(request, "app/home.html", {"sso_on": bool(settings.SSO_KEY)})


def _sender(request):
    """Who is sending, as a salted hash: behind the tunnel every visitor arrives from the same
    machine, and the visitor's own address is in the header Cloudflare sets."""
    import hashlib
    addr = request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")
    return hashlib.sha256((settings.SECRET_KEY + "|" + addr).encode()).hexdigest()[:32]


def message(request):
    """The message form (templates/app/parts/message_form.html). What is sent is kept for the owner's
    inbox and said on their phone. A hidden field catches robots, and sends are limited per visitor
    and in total, so the form cannot be used to flood the owner."""
    from datetime import timedelta

    from django.utils import timezone
    back = request.POST.get("page", "/") if request.method == "POST" else "/"
    if not back.startswith("/") or back.startswith("//") or "\\" in back:
        back = "/"

    def answer(ok, why="", status=200):
        return render(request, "app/message_sent.html", {"ok": ok, "why": why, "back": back}, status=status)
    if request.method != "POST":
        return redirect("/")
    if request.POST.get("website"):
        return answer(True)  # a robot filled the field people cannot see: told yes, nothing kept
    name, contact, body = (request.POST.get(k, "").strip() for k in ("name", "contact", "body"))
    if not (name and contact and body):
        return answer(False, "Please fill in your name, how to reach you, and a message.", 400)
    hour = timezone.now() - timedelta(hours=1)
    who = _sender(request)
    if Message.objects.filter(sender=who, at__gte=hour).count() >= PER_SENDER_AN_HOUR or Message.objects.filter(at__gte=hour).count() >= ALL_AN_HOUR:
        return answer(False, "Too many messages just now. Please try again in an hour.", 429)
    Message.objects.create(name=name[:120], contact=contact[:200], body=body[:5000], page=back[:200], sender=who)
    tell_owner("New message from %s" % name[:50], body[:200])
    return answer(True)


@operator_required
def inbox(request):
    """Only the owner: every message the form took, newest first."""
    return render(request, "app/inbox.html", {"messages_list": Message.objects.all()[:200]})


def robots(request):
    """Search engines are told to stay out while NOINDEX=1, and are welcome otherwise."""
    return HttpResponse("User-agent: *\n" + ("Disallow: /\n" if settings.NOINDEX else "Allow: /\n"), content_type="text/plain")


def health(request):
    return JsonResponse({"status": "ok", "app": settings.APP_NAME, "build": "build-" + _sha()})


def sso(request):
    """Arrive signed in from the operator console. The console hands the operator a pass signed with
    a key only it and this app hold; it is good for two minutes, once, for the operator's name only."""
    nxt = request.GET.get("next", "/")
    if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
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
    elif not user.is_superuser:
        # Someone else holds the operator's name in this app: the console does not sign them in as it.
        return HttpResponse("This app already has an account with the operator's name that is not the operator's. Ask the agent to look.", status=403)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    # An hour, then back through the console (silently, while its sign-in lasts): signing out of the
    # console everywhere is then signing out of this app within the hour.
    request.session.set_expiry(3600)
    return redirect(nxt)
