import os, tempfile, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project_site.settings")
django.setup()
from django.test.utils import setup_test_environment; setup_test_environment()
from django.test.runner import DiscoverRunner
r = DiscoverRunner(verbosity=0); old = r.setup_databases()
from django.conf import settings
settings.MEDIA_ROOT = tempfile.mkdtemp()
from django.contrib.auth import get_user_model
from django.test import Client
from django.core.files.uploadedfile import SimpleUploadedFile
U = get_user_model(); u, _ = U.objects.get_or_create(username=settings.OPERATOR_USERNAME)
u.is_superuser = u.is_staff = u.is_active = True; u.save()
bad = 0
def check(name, ok, detail=""):
    global bad; bad += not ok; print(("ok  " if ok else "FAIL"), name, "" if ok else "-> " + str(detail)[:300])
anon = Client()
front = anon.get("/")
check("front page answers with the sign-in and its build stamp", front.status_code == 200 and b'name="build" content="build-' in front.content and b'name="password"' in front.content)
check("health names the build", anon.get("/health/").json().get("build", "").startswith("build-"))
check("there is no second sign-in form: the Django admin is not installed", anon.get("/admin/login/").status_code == 404)
check("console asks a stranger to sign in", anon.get("/studio/console/").status_code in (302, 403))
check("upload refuses a stranger", anon.post("/studio/console/upload").status_code == 403)
c = Client(); c.force_login(u)
pg = c.get("/studio/console/")
check("console page renders for the operator", pg.status_code == 200 and b'id="msg"' in pg.content)
check("console page has what its script writes to on every status poll",
      all(('id="%s"' % i).encode() in pg.content for i in ("dot", "statetext", "brandname", "bgbadge", "drawer", "convlist", "newconv", "newbtn", "pushrow")))
up = c.post("/studio/console/upload", {"files": SimpleUploadedFile("photo.jpg", b"x" * (5 * 1024 * 1024))})
check("a 5 MB photo uploads", up.status_code == 200 and up.json().get("ok"))
import os
os.makedirs(os.path.join(settings.MEDIA_ROOT, "outbox"), exist_ok=True)
open(os.path.join(settings.MEDIA_ROOT, "outbox", "packet.pdf"), "wb").write(b"%PDF-1.4 test")
open(os.path.join(settings.MEDIA_ROOT, "secret.txt"), "w").write("outside the outbox")
check("outbox refuses a stranger", anon.get("/studio/console/files/").status_code in (302, 403)
      and anon.get("/studio/console/files/packet.pdf").status_code in (302, 403))
ob = c.get("/studio/console/files/")
check("outbox lists for the operator", ob.status_code == 200 and b"packet.pdf" in ob.content)
dl = c.get("/studio/console/files/packet.pdf")
check("outbox file downloads", dl.status_code == 200 and b"".join(dl.streaming_content).startswith(b"%PDF")
      and "attachment" in dl.get("Content-Disposition", ""))
check("outbox refuses paths outside it", c.get("/studio/console/files/../secret.txt").status_code == 404
      and c.get("/studio/console/files/%2e%2e/secret.txt").status_code == 404)
os.environ["SSO_KEY_SHOP"] = "k" * 40
check("sso refuses a stranger", anon.get("/studio/console/sso/shop").status_code in (302, 403)
      and "shop.check.test" not in anon.get("/studio/console/sso/shop").get("Location", ""))
so = c.get("/studio/console/sso/shop?next=/out/")
check("sso hands the operator a pass to the listed app only", so.status_code == 302
      and so["Location"].startswith("https://shop.check.test/sso/?t=") and "next=/out/" in so["Location"])
from django.core import signing
from urllib.parse import urlparse, parse_qs
tok = parse_qs(urlparse(so["Location"]).query)["t"][0]
check("sso pass is signed for that app", signing.loads(tok, key="k" * 40, salt="opsbox.sso", max_age=120)["u"] == settings.OPERATOR_USERNAME)
check("sso refuses unknown apps and off-site next", c.get("/studio/console/sso/evil").status_code == 404
      and "next=%2F%2F" not in c.get("/studio/console/sso/shop?next=//evil.com").get("Location", ""))
# The second step of the sign-in (docs/ADR/0010), and the one sign-in form.
import json, re, time
from django.core.cache import caches
from django.core.management import call_command
from studio import second
from studio.models import SecondStep
u.set_password("a long test password"); u.save()
c.force_login(u)  # a new password ends the sessions that were open
caches["throttle"].clear()
def sign_in(code=None, password="a long test password"):
    cl = Client()
    body = {"username": settings.OPERATOR_USERNAME, "password": password}
    if code is not None:
        body["code"] = code
    resp = cl.post("/studio/login", json.dumps(body), content_type="application/json")
    return resp, cl.get("/studio/console/").status_code == 200
resp, inside = sign_in()
check("with no second step set up, the password signs in", resp.status_code == 200 and inside)
check("the second-step page refuses a stranger", anon.get("/studio/console/second-step/").status_code in (302, 403)
      and anon.post("/studio/console/second-step/", {"action": "start"}).status_code == 403)
pg = c.get("/studio/console/second-step/")
check("the page says the second step is off and offers to set it up", pg.status_code == 200 and b"Second step: off" in pg.content and b'value="start"' in pg.content)
pg = c.post("/studio/console/second-step/", {"action": "start"})
row = SecondStep.objects.get(user=u)
check("starting shows the key and changes nothing yet", " ".join(row.secret[i:i + 4] for i in range(0, 32, 4)).encode() in pg.content
      and b"otpauth://totp/" in pg.content and not row.confirmed and sign_in()[1])
c.post("/studio/console/second-step/", {"action": "confirm", "code": "000000" if second.matching_step(row.secret, "000000") == 0 else "111111"})
check("a wrong code does not turn it on", not second.is_on(u))
now = int(time.time() // 30)
pg = c.post("/studio/console/second-step/", {"action": "confirm", "code": second.code_at(row.secret, now)})
codes = re.findall(rb"[a-z2-9]{5}-[a-z2-9]{5}", (re.search(rb"<code>(.*?)</code>", pg.content, re.S) or [b"", b""])[1])
check("the right code turns it on and shows eight recovery codes once", second.is_on(u) and len(codes) == 8
      and codes[0] not in c.get("/studio/console/second-step/").content, len(codes))
check("the console's menu says it is on", b"Sign-in second step: on" in c.get("/studio/console/").content)
resp, inside = sign_in()
check("the password alone no longer signs in: a code is asked for", resp.status_code == 401 and resp.json().get("need") == "code" and not inside)
wrong = "000000" if second.matching_step(row.secret, "000000") == 0 else "111111"
resp, inside = sign_in(wrong)
check("a wrong code is refused", resp.status_code == 400 and not inside)
good = second.code_at(row.secret, now + 1)
resp, inside = sign_in(good)
check("the password and the current code sign in", resp.status_code == 200 and inside, resp.content[:200])
resp, inside = sign_in(good)
check("the same code does not work a second time", resp.status_code == 400 and not inside)
resp, inside = sign_in(codes[0].decode())
again, inside2 = sign_in(codes[0].decode())
check("a recovery code signs in, once", resp.status_code == 200 and inside and again.status_code == 400 and not inside2)
caches["throttle"].clear()
for _ in range(5):
    sign_in(password="wrong")
resp, inside = sign_in(codes[1].decode())
check("five wrong tries from an address stop even a right one, and the count is kept on disk",
      resp.status_code == 429 and not inside and settings.CACHES["throttle"]["BACKEND"].endswith("FileBasedCache")
      and any(f.endswith(".djcache") for f in os.listdir(settings.CACHES["throttle"]["LOCATION"])))
caches["throttle"].clear()
for _ in range(second.CODE_TRIES):
    second.check(u, wrong)
check("ten wrong codes lock code entry for the account, whatever address they came from", second.locked(u) and not second.check(u, codes[2].decode()))
caches["throttle"].clear()
c.post("/studio/console/second-step/", {"action": "off", "code": wrong})
check("turning it off needs a current code", second.is_on(u))
SecondStep.objects.filter(user=u).update(last_step=0)
c.post("/studio/console/second-step/", {"action": "off", "code": second.code_at(SecondStep.objects.get(user=u).secret, int(time.time() // 30))})
check("with a code it turns off, and the password signs in again", not second.is_on(u) and sign_in()[1])
SecondStep.objects.create(user=u, secret=second.new_secret(), confirmed=True)
import io
call_command("secondstep", "off", stdout=io.StringIO())
check("from a shell on the box, `secondstep off` removes it (a lost phone)", not second.is_on(u) and sign_in()[1])
r.teardown_databases(old)
raise SystemExit(1 if bad else 0)
