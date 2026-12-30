"""The console's notices, in its image (docs/ADR/K011): THIRD-PARTY.md and every licence text it names
are there and are served to anyone, unchanged; any other name is refused.
Run like check_console_app.py: in the image, with this file mounted and PYTHONPATH=/app."""
import os
import re

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project_site.settings")
django.setup()
from django.test.utils import setup_test_environment  # noqa: E402
setup_test_environment()
from django.test.runner import DiscoverRunner  # noqa: E402
r = DiscoverRunner(verbosity=0)
old = r.setup_databases()
from django.test import Client  # noqa: E402

from app.notices import FOLDER  # noqa: E402

bad = 0


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else "-> " + str(detail)[:300])


anon = Client()
page = anon.get("/notices/")
body = page.content.decode("utf-8", "replace")
check("the notices page answers anyone, and is THIRD-PARTY.md", page.status_code == 200 and "Third-party notices" in body
      and "Carried in the kit" in body, (page.status_code, body[:200]))
named = sorted(set(re.findall(r"`licenses/([^`]+)`", (FOLDER / "THIRD-PARTY.md").read_text(encoding="utf-8")))) if page.status_code == 200 else []
texts = sorted(os.listdir(FOLDER / "licenses")) if (FOLDER / "licenses").is_dir() else []
check("every licence text THIRD-PARTY.md names is in the image", bool(named) and named == texts, (named, texts))


def served(name):
    a = anon.get("/notices/licenses/" + name)
    return a.status_code == 200 and a["Content-Type"].startswith("text/plain") and a.content == (FOLDER / "licenses" / name).read_bytes()


check("each licence text is served as it is, as plain text", bool(texts) and all(served(n) for n in texts),
      [n for n in texts if not served(n)])
refused = [anon.get(p).status_code for p in ("/notices/licenses/settings.py", "/notices/licenses/..%2fTHIRD-PARTY.md",
                                             "/notices/licenses/%2e%2e%2f%2e%2e%2fproject_site%2fsettings.py")]
check("nothing else is served from there", all(c == 404 for c in refused), refused)
r.teardown_databases(old)
raise SystemExit(1 if bad else 0)
