#!/usr/bin/env bash
# Load the console page of a built image in a real browser at phone size (tools/check_console_page.py).
#   tools/check_console_page.sh ops:<sha>      screenshots land in tools/out/
# The first run pulls the Playwright image (about 2 GB) and keeps a small image built on it.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
img="${1:?usage: $0 <image>}"
D() { if [ "$(id -u)" = 0 ] || docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
# The Playwright image ships the browsers but not the Python package; add it once and keep the result.
pw=opsbox-pagecheck:1.49.0
D image inspect "$pw" >/dev/null 2>&1 || printf 'FROM mcr.microsoft.com/playwright/python:v1.49.0-noble\nRUN pip install -q playwright==1.49.0\n' | D build -q -t "$pw" - >/dev/null
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
mkdir -p "$here/out" "$tmp/page"
D run --rm -e SECRET_KEY=check -e DEBUG=0 -e APP_HOST=ops.check.test -e ALLOWED_HOSTS='*' -w /app -v "$tmp/page:/page" "$img" sh -c '
cp -r /app/staticfiles /page/static 2>/dev/null || cp -r /app/studio/static /page/static
PYTHONPATH=/app python - <<PY
import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project_site.settings"); django.setup()
from django.test.utils import setup_test_environment; setup_test_environment()
from django.test.runner import DiscoverRunner
r = DiscoverRunner(verbosity=0); old = r.setup_databases()
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
u, _ = get_user_model().objects.get_or_create(username=settings.OPERATOR_USERNAME)
u.is_superuser = u.is_staff = u.is_active = True; u.save()
c = Client(); c.force_login(u)
pg = c.get("/studio/console/"); assert pg.status_code == 200, pg.status_code
open("/page/console.html", "wb").write(pg.content)
r.teardown_databases(old)
PY
chmod -R a+rwX /page'
D run --rm --network none -v "$here:/tools:ro" -v "$tmp/page:/page:ro" -v "$here/out:/out" "$pw" \
  python /tools/check_console_page.py
