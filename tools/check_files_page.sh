#!/usr/bin/env bash
# The Files page (ADR 0037), run for real: the app from an image in a throwaway container, with a
# database and an outbox of its own, and a browser signed in as the operator driving it. Nothing
# live is touched and nothing is stood in for but the console's chat list.
#   tools/check_files_page.sh <image> [source dir]      the checks, on a made-up outbox
#   LOOK=<name> tools/check_files_page.sh <image> [source dir] [look options]
#       pictures only (tools/out/files-<name>-*.png), of this box's own outbox and chat names:
#       --theme dark|light   --open <file name>   --sheet <file name>   --find <words>   --all
#   OUTBOX=<dir>   the outbox to look at instead (default: this box's, copied)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
img="${1:?usage: $0 <image> [source dir]}"; shift
src=""; if [ -n "${1:-}" ] && [ -d "$1" ]; then src="$1"; shift; fi
pw=ops-pagecheck:1.49.0
sudo docker image inspect "$pw" >/dev/null 2>&1 || printf 'FROM mcr.microsoft.com/playwright/python:v1.49.0-noble\nRUN pip install -q playwright==1.49.0\n' | sudo docker build -q -t "$pw" - >/dev/null
tmp="$(mktemp -d)"; srv="files-check-$$"
trap 'sudo docker rm -f "$srv" >/dev/null 2>&1 || true; sudo find "$tmp" -depth -delete' EXIT
mkdir -p "$here/out" "$tmp/data/media/outbox" "$tmp/share"; chmod -R 777 "$tmp"
echo '{"conversations": []}' > "$tmp/share/conversations.json"
if [ -n "${LOOK:-}" ]; then
  from="${OUTBOX:-/var/lib/dokku/data/storage/ops/media/outbox}"
  sudo cp -a "$from/." "$tmp/data/media/outbox/"
  curl -s -m 10 -H "X-Console-User: ${CONSOLE_USER:-zac}" "http://127.0.0.1:${API_PORT:-7796}/conversations" -o "$tmp/share/conversations.json" || true
fi
mount=(); [ -z "$src" ] || mount=(-v "$src:/src:ro")
# Served over plain http, where no browser takes a __Host- cookie: the cookies go by their plain names (ADR 0072).
sudo docker run -d --name "$srv" -e SECRET_KEY=check -e DEBUG=0 -e ALLOWED_HOSTS='*' -e REQUIRE_SECOND_STEP=0 -e COOKIE_PREFIX= \
  "${mount[@]}" -v "$tmp/data:/app/data" -v "$tmp/share:/share" "$img" sh -c '
if [ -d /src ]; then cp -r /src /tmp/w && cd /tmp/w && python manage.py collectstatic --noinput >/dev/null 2>&1; else cd /app; fi
python manage.py migrate --noinput >/dev/null 2>&1
python - <<PY
import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project_site.settings")
django.setup()
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.sessions.backends.db import SessionStore
u, _ = get_user_model().objects.get_or_create(username=settings.OPERATOR_USERNAME)
u.is_superuser = u.is_staff = u.is_active = True; u.save()
s = SessionStore()
s[SESSION_KEY] = str(u.pk); s[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"; s[HASH_SESSION_KEY] = u.get_session_auth_hash()
s.save()
open("/share/session-name", "w").write(settings.SESSION_COOKIE_NAME)
open("/share/session", "w").write(s.session_key)
PY
exec uvicorn project_site.asgi:application --host 127.0.0.1 --port 8000 --workers 1 --log-level warning' >/dev/null
for _ in $(seq 1 60); do [ -s "$tmp/share/session" ] && break; sleep 1; done
[ -s "$tmp/share/session" ] || { echo "FAIL: the app did not start"; sudo docker logs "$srv" 2>&1 | tail -20; exit 1; }
sudo docker run --rm --tmpfs /tmp:exec --network "container:$srv" -e LOOK="${LOOK:-}" -v "$here:/tools:ro" -v "$tmp/share:/share:ro" \
  -v "$tmp/data/media/outbox:/outbox" -v "$here/out:/out" "$pw" python /tools/check_files_page.py "$@" \
  || { echo "---- the app said:"; sudo docker logs "$srv" 2>&1 | tail -30; exit 1; }
