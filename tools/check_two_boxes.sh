#!/usr/bin/env bash
# Two boxes under one parent domain (ADR 0072). The console runs with COOKIE_PREFIX=__Host- from an
# image in a throwaway container with no network; a browser beside it knows it by its own address (its
# settings' APP_HOST) and a neighbour's page at https://neighbour.<the same parent domain>, both answered
# inside the browser's container (check_two_boxes.py). The neighbour sets every cookie it can for the
# whole parent domain and posts a form to the console; the console must take none of it. Nothing live
# is touched.
#   tools/check_two_boxes.sh <image> [source dir]
#   APP_HOST=<name>   the console's address, for one whose settings read it from the environment
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
img="${1:?usage: $0 <image> [source dir]}"; src="${2:-}"
host=(); [ -z "${APP_HOST:-}" ] || host=(-e "APP_HOST=$APP_HOST")
pw=ops-pagecheck:1.49.0
sudo docker image inspect "$pw" >/dev/null 2>&1 || printf 'FROM mcr.microsoft.com/playwright/python:v1.49.0-noble\nRUN pip install -q playwright==1.49.0\n' | sudo docker build -q -t "$pw" - >/dev/null
tmp="$(mktemp -d)"; srv="two-boxes-$$"
trap 'sudo docker rm -f "$srv" >/dev/null 2>&1 || true; sudo find "$tmp" -depth -delete' EXIT
mkdir -p "$tmp/data" "$tmp/share"; chmod -R 777 "$tmp"
mount=(); [ -z "$src" ] || mount=(-v "$src:/src:ro")
sudo docker run -d --name "$srv" --network none -e SECRET_KEY=check -e DEBUG=0 -e REQUIRE_SECOND_STEP=0 -e COOKIE_PREFIX=__Host- \
  "${host[@]}" "${mount[@]}" -v "$tmp/data:/app/data" -v "$tmp/share:/share" "$img" sh -c '
if [ -d /src ]; then cp -r /src /tmp/w && cd /tmp/w && python manage.py collectstatic --noinput >/dev/null 2>&1; else cd /app; fi
python manage.py migrate --noinput >/dev/null 2>&1
python - <<PY
import json, os, secrets, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project_site.settings")
django.setup()
from importlib import import_module
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from studio import members
from studio.views import console_user_key
def session(user):
    s = import_module(settings.SESSION_ENGINE).SessionStore()
    s[SESSION_KEY] = str(user.pk); s[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
    s[HASH_SESSION_KEY] = user.get_session_auth_hash(); s.save()
    return s.session_key
u, _ = get_user_model().objects.get_or_create(username=settings.OPERATOR_USERNAME)
password = secrets.token_urlsafe(18)
u.is_superuser = u.is_staff = u.is_active = True; u.set_password(password); u.save()
rig = {"host": settings.APP_HOST, "name": settings.OPERATOR_USERNAME, "password": password, "key": console_user_key(u),
       "session_name": settings.SESSION_COOKIE_NAME, "csrf_name": settings.CSRF_COOKIE_NAME,
       "operator": session(u), "member": session(members.add("Kid"))}
json.dump(rig, open("/share/rig.json", "w"))
PY
exec uvicorn project_site.asgi:application --host 127.0.0.1 --port 8000 --workers 1 --log-level warning' >/dev/null
for _ in $(seq 1 60); do [ -s "$tmp/share/rig.json" ] && break; sleep 1; done
[ -s "$tmp/share/rig.json" ] || { echo "FAIL: the app did not start"; sudo docker logs "$srv" 2>&1 | tail -20; exit 1; }
sudo docker run --rm --tmpfs /tmp:exec --network "container:$srv" -v "$here:/tools:ro" -v "$tmp/share:/share:ro" "$pw" python /tools/check_two_boxes.py \
  || { echo "---- the app said:"; sudo docker logs "$srv" 2>&1 | tail -30; exit 1; }
