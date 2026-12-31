#!/usr/bin/env bash
# Load the console page in a real browser at phone size (check_console_page.py beside this file),
# against a stand-in control service. The page is rendered for an admin inside a throwaway
# container; nothing live is touched. The same check serves every console (ADR 0016).
#   check_console_page.sh <image> [source dir]
#     <image>        an image that can run the site's Django app (for ops: the image built from the commit)
#     [source dir]   a working copy to render from, for a site whose image does not hold its code
#   CONSOLE_CHECK_SIGNIN=1   also drive the front page's sign-in form (a console whose front page is one)
#   CONSOLE_MENU_ROWS=a,b    the menu rows this console adds to the shared page
#   CONSOLE_CHECK_DEBUG=1    render with DEBUG on (a site whose settings need more than this gives them)
#   CONSOLE_RENDER_TO=<dir>  only render the page into <dir> and stop (for tools/look_console.sh)
# Screenshots land in out/ beside this file.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
img="${1:?usage: $0 <image> [source dir]}"; src="${2:-}"
pw=ops-pagecheck:1.49.0
sudo docker image inspect "$pw" >/dev/null 2>&1 || printf 'FROM mcr.microsoft.com/playwright/python:v1.49.0-noble\nRUN pip install -q playwright==1.49.0\n' | sudo docker build -q -t "$pw" - >/dev/null
tmp="$(mktemp -d)"; trap 'sudo find "$tmp" -depth -delete' EXIT
mkdir -p "$here/out" "$tmp/page"; chmod 777 "$tmp/page"
mount=(); [ -z "$src" ] || mount=(-v "$src:/src:ro" --tmpfs /tmp)
sudo docker run --rm -e SECRET_KEY=check -e DEBUG="${CONSOLE_CHECK_DEBUG:-0}" -e ALLOWED_HOSTS='*' -e CONSOLE_CHECK_SIGNIN="${CONSOLE_CHECK_SIGNIN:-}" -e CONSOLE_CHECK_USER="${CONSOLE_CHECK_USER:-}" -e REQUIRE_SECOND_STEP=0 \
  "${mount[@]}" -v "$tmp/page:/page" "$img" sh -c '
if [ -d /src ]; then cp -r /src /tmp/w && cd /tmp/w; else cd /app; fi
python - <<PY
import os, shutil, sys, django
sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", next(d for d in sorted(os.listdir(".")) if os.path.isfile(os.path.join(d, "settings.py"))) + ".settings")
django.setup()
from django.test.utils import setup_test_environment, override_settings; setup_test_environment()
from django.test.runner import DiscoverRunner
r = DiscoverRunner(verbosity=0); old = r.setup_databases()
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
name = os.environ.get("CONSOLE_CHECK_USER") or getattr(settings, "OPERATOR_USERNAME", None) or "pagecheck"
u, _ = get_user_model().objects.get_or_create(username=name)
u.is_superuser = u.is_staff = u.is_active = True; u.save()
c = Client(); c.force_login(u)
plain = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
         "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
with override_settings(STORAGES=plain):
    pg = c.get("/studio/console/")
    assert pg.status_code == 200, pg.status_code
    open("/page/console.html", "wb").write(pg.content)
    open("/page/console.csp", "w").write(pg.get("Content-Security-Policy", ""))
    if os.environ.get("CONSOLE_CHECK_SIGNIN") == "1":
        front = Client().get("/"); assert front.status_code == 200, front.status_code
        open("/page/home.html", "wb").write(front.content)
        open("/page/home.csp", "w").write(front.get("Content-Security-Policy", ""))
r.teardown_databases(old)
for d in sorted(os.listdir(".")):
    if os.path.isdir(os.path.join(d, "static")):
        shutil.copytree(os.path.join(d, "static"), "/page/static", dirs_exist_ok=True)
# A site may keep static files of its own outside its apps (a theme font, a logo).
for d in list(getattr(settings, "STATICFILES_DIRS", [])):
    d = d[1] if isinstance(d, (tuple, list)) else d
    if os.path.isdir(str(d)):
        shutil.copytree(str(d), "/page/static", dirs_exist_ok=True)
PY
chmod -R a+rX /page'
# CONSOLE_RENDER_TO=<dir>: stop here and leave the rendered page there (tools/look_console.sh takes pictures of it).
if [ -n "${CONSOLE_RENDER_TO:-}" ]; then mkdir -p "$CONSOLE_RENDER_TO"; cp -r "$tmp/page/." "$CONSOLE_RENDER_TO/"; exit 0; fi
sudo docker run --rm --tmpfs /tmp:exec --network none -e CONSOLE_MENU_ROWS="${CONSOLE_MENU_ROWS:-}" -v "$here:/tools:ro" -v "$tmp/page:/page:ro" -v "$here/out:/out" "$pw" \
  python /tools/check_console_page.py
