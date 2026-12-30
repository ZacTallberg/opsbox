import re
from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.models import Group
from django.core import signing
from django.db import IntegrityError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.html import escape

from .context import _sha
from .models import Message, UsedPass
from .owner import tell_owner

PER_SENDER_AN_HOUR, ALL_AN_HOUR = 5, 60

CONSOLE_GROUP = "console"  # the console's people: its operator and its members


def operator_required(view):
    """For pages only the console's people may see: its operator, and the members it was given to
    (ops ADR 0049), each arriving through the console. Anyone else is sent to sign in there."""
    @wraps(view)
    def inner(request, *args, **kwargs):
        # The name alone is not enough: an app that later lets visitors sign up must not hand these
        # pages to whoever registers a console name first. Only the console's pass puts anyone in the
        # group, and only the operator's own account is a superuser.
        u = request.user
        if u.is_authenticated and (u.groups.filter(name=CONSOLE_GROUP).exists()
                                   or (u.is_superuser and u.get_username() == settings.OPERATOR_USERNAME)):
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


def no_referrer(view):
    """Every answer of the view tells the page after it nothing of this address (the pass is in it)."""
    @wraps(view)
    def answer(request, *args, **kwargs):
        resp = view(request, *args, **kwargs)
        resp["Referrer-Policy"] = "no-referrer"
        return resp
    return answer


@no_referrer
def sso(request):
    """Arrive signed in from the console. The console hands whoever is signed in there (its operator,
    or a member) a pass signed with a key only it and this app hold, good for two minutes, once. Each
    arrives as their own account here; a member's name that this app already gave to someone of its
    own sign-in is refused rather than taken over."""
    nxt = request.GET.get("next", "/")
    if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        nxt = "/"
    try:
        d = signing.loads(request.GET.get("t", ""), key=settings.SSO_KEY, salt="opsbox.sso", max_age=120)
        ok = len(settings.SSO_KEY) >= 32 and d.get("a") == settings.APP_NAME and (d.get("u") == settings.OPERATOR_USERNAME or re.fullmatch(r"[a-z0-9]{1,30}", str(d.get("u", ""))))
    except (signing.BadSignature, AttributeError):
        ok = False
    if ok:
        try:
            UsedPass.objects.create(nonce=str(d.get("n", ""))[:64])
        except IntegrityError:
            ok = False
    if not ok:
        return HttpResponse("That sign-in link is not valid any more. Start again from the console.", status=403)
    name = d["u"]
    group = Group.objects.get_or_create(name=CONSOLE_GROUP)[0]
    op = name == settings.OPERATOR_USERNAME
    user, created = get_user_model().objects.get_or_create(username=name, defaults={"is_staff": op, "is_superuser": op})
    if created:
        user.set_unusable_password()
        user.save()
        user.groups.add(group)
    elif op and not user.is_superuser:
        # Someone else holds the operator's name in this app: the console does not sign them in as it.
        return HttpResponse("This app already has an account with the operator's name that is not the operator's. Ask the agent to look.", status=403)
    elif not op and not user.groups.filter(pk=group.pk).exists():
        return HttpResponse("That name belongs to someone else here. Ask whoever runs the console.", status=403)
    if op:
        user.groups.add(group)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    # An hour, then back through the console (silently, while its sign-in lasts): signing out of the
    # console everywhere is then signing out of this app within the hour.
    request.session.set_expiry(3600)
    return redirect(nxt)
