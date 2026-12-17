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
    return render(request, "app/home.html")


def health(request):
    return JsonResponse({"status": "ok", "app": "ops", "build": "build-" + _sha()})
