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
check("front page answers", anon.get("/").status_code in (200, 302))
check("console asks a stranger to sign in", anon.get("/studio/console/").status_code in (302, 403))
if "hub" in settings.INSTALLED_APPS:
    hubs = [anon.get(u_).status_code for u_ in ("/hub/", "/hub/hub.json", "/hub/audit.json")]
    check("the hub is behind the sign-in too: a stranger sees only the sign-in form", all(x in (302, 401, 403) for x in hubs), hubs)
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
page = b'<!doctype html><title>Report</title><h1>Report</h1><script>document.title="ran"</script>'
open(os.path.join(settings.MEDIA_ROOT, "outbox", "report.html"), "wb").write(page)
shown = c.get("/studio/console/files/report.html?open=1")
policy = shown.get("Content-Security-Policy", "")
check("an outbox page opens in the browser when asked to", shown.status_code == 200 and b"".join(shown.streaming_content) == page
      and shown["Content-Type"].startswith("text/html") and "attachment" not in shown.get("Content-Disposition", ""),
      (shown.status_code, shown.get("Content-Type"), shown.get("Content-Disposition")))
check("and it is paper, not a program: no scripts, no forms, no requests, not this site's origin",
      policy.startswith("sandbox;") and "allow-" not in policy and "default-src 'none'" in policy and "form-action 'none'" in policy
      and "script-src" not in policy and shown.get("X-Content-Type-Options") == "nosniff", policy)
check("an outbox page still downloads when not asked to open", "attachment" in c.get("/studio/console/files/report.html").get("Content-Disposition", ""))
check("a stranger cannot open one", anon.get("/studio/console/files/report.html?open=1").status_code in (302, 403))
open(os.path.join(settings.MEDIA_ROOT, "outbox", "drawing.svg"), "w").write('<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>')
open(os.path.join(settings.MEDIA_ROOT, "outbox", "data.bin"), "wb").write(b"<html><script>1</script>")
check("a kind of file that is not known to be safe to show is a download whatever is asked",
      all("attachment" in c.get("/studio/console/files/%s?open=1" % n).get("Content-Disposition", "") for n in ("drawing.svg", "data.bin")))
shownpdf = c.get("/studio/console/files/packet.pdf?open=1")
check("a PDF opens in the browser's own reader", shownpdf["Content-Type"] == "application/pdf" and "attachment" not in shownpdf.get("Content-Disposition", "")
      and "Content-Security-Policy" not in shownpdf, (shownpdf["Content-Type"], shownpdf.get("Content-Disposition")))
body = c.get("/studio/console/files/").content.decode()
check("the outbox list opens what can be shown and offers the download beside it",
      'href="/studio/console/files/report.html?open=1"' in body and 'href="/studio/console/files/report.html">download' in body
      and 'href="/studio/console/files/data.bin"' in body and "data.bin?open" not in body, body[-600:])
check("outbox refuses paths outside it", c.get("/studio/console/files/../secret.txt").status_code == 404
      and c.get("/studio/console/files/%2e%2e/secret.txt").status_code == 404)
os.environ["SSO_KEY_ROUNDS"] = "k" * 40
settings.SSO_TARGETS = {"rounds": "https://rounds.example.com/sso/"}; settings.SSO_SALT = "check.sso"
check("sso refuses a stranger", anon.get("/studio/console/sso/rounds").status_code in (302, 403)
      and "rounds.example.com" not in anon.get("/studio/console/sso/rounds").get("Location", ""))
so = c.get("/studio/console/sso/rounds?next=/out/")
check("sso hands the operator a pass to rounds only", so.status_code == 302
      and so["Location"].startswith("https://rounds.example.com/sso/?t=") and "next=/out/" in so["Location"])
from django.core import signing
from urllib.parse import urlparse, parse_qs
tok = parse_qs(urlparse(so["Location"]).query)["t"][0]
check("sso pass is signed for rounds", signing.loads(tok, key="k" * 40, salt="check.sso", max_age=120)["u"] == settings.OPERATOR_USERNAME)
check("sso refuses unknown apps and off-site next", c.get("/studio/console/sso/evil").status_code == 404
      and "next=%2F%2F" not in c.get("/studio/console/sso/rounds?next=//evil.com").get("Location", ""))
# The second step of the sign-in (ADR 0010), and the one sign-in form.
import json, re, time
from django.core.cache import caches
from django.core.management import call_command
from studio import second
from studio.models import SecondStep
u.set_password("a long test password"); u.save()
c.force_login(u)  # a new password ends the sessions that were open
caches["throttle"].clear()
def sign_in(code=None, password="a long test password", ip=None, cl=None):
    cl = cl or Client()
    body = {"username": settings.OPERATOR_USERNAME, "password": password}
    if code is not None:
        body["code"] = code
    extra = {"HTTP_CF_CONNECTING_IP": ip} if ip else {}
    resp = cl.post("/studio/login", json.dumps(body), content_type="application/json", **extra)
    return resp, cl.get("/studio/console/").status_code == 200
resp, inside = sign_in()
check("with no second step set up, the password signs in", resp.status_code == 200 and inside)
home = anon.get("/")
csp = home.get("Content-Security-Policy", "")
nonce = re.search(r"script-src 'nonce-([^']+)'", csp)
listing = c.get("/studio/console/files/")
check("every page says: https only, this site's scripts only, and no rewriting on the way",
      "max-age=31536000" in home.get("Strict-Transport-Security", "") and "no-transform" in home.get("Cache-Control", "")
      and "default-src 'self'" in listing.get("Content-Security-Policy", "") and "no-transform" in listing.get("Cache-Control", "")
      and "nonce-" in c.get("/studio/console/").get("Content-Security-Policy", ""),
      (dict(home.items()), listing.get("Content-Security-Policy")))
check("the sign-in page allows its own script and nothing else", bool(nonce) and ('nonce="%s"' % nonce.group(1)).encode() in home.content
      and "default-src 'none'" in csp and "frame-ancestors 'none'" in csp, csp)
# Guesses sent at the same moment each take a place in the count: the sixth is refused whether or
# not the first five have been answered yet.
caches["throttle"].clear()
import threading as _th
from studio.views import LOGIN_TRIES
codes_seen = []


def _guess():
    r, _ = sign_in(password="wrong", ip="198.51.100.99", cl=Client())
    codes_seen.append(r.status_code)


burst = [_th.Thread(target=_guess) for _ in range(LOGIN_TRIES * 4)]
[t.start() for t in burst]
[t.join() for t in burst]
check("wrong tries sent together are each counted", codes_seen.count(400) == LOGIN_TRIES and codes_seen.count(429) == LOGIN_TRIES * 3,
      (codes_seen.count(400), codes_seen.count(429)))
resp, inside = sign_in(ip="198.51.100.98")
check("a sign-in that succeeds takes none of anyone's tries", resp.status_code == 200 and inside
      and caches["throttle"].get("studio-login:198.51.100.98", 0) == 0, resp.status_code)
caches["throttle"].clear()
# A guesser who claims a new address for every try is stopped by the count of all wrong tries; a
# browser the operator has signed in from is not shut out by it.
mine = Client()
sign_in(cl=mine)
caches["throttle"].clear()
from studio.views import ALL_TRIES, KNOWN
for n in range(ALL_TRIES):
    last, _ = sign_in(password="wrong", ip="203.0.113.%d" % n)
resp, inside = sign_in(ip="198.51.100.7")
check("wrong tries from many addresses pause sign-in from a browser never seen before",
      last.status_code == 400 and resp.status_code == 429 and not inside, (last.status_code, resp.status_code))
seen = Client(); seen.cookies[KNOWN] = mine.cookies[KNOWN].value
resp, inside = sign_in(ip="198.51.100.8", cl=seen)
check("a browser the operator has signed in from still signs in", resp.status_code == 200 and inside, resp.status_code)
forged = Client(); forged.cookies[KNOWN] = "eyJ1IjoiemFjIn0:forged:signature"
resp, inside = sign_in(ip="198.51.100.9", cl=forged)
check("a forged mark is not a known browser", resp.status_code == 429 and not inside, resp.status_code)
caches["throttle"].clear()
# Someone on the box names the operator's own address and uses up its tries: his browser is counted by
# its mark, not by the address, and still signs in. His browser has its own count.
for _ in range(5):
    sign_in(password="wrong", ip="198.51.100.50")
blocked, _ = sign_in(ip="198.51.100.50")
his = Client(); his.cookies[KNOWN] = mine.cookies[KNOWN].value
resp, inside = sign_in(ip="198.51.100.50", cl=his)
check("an address used up by someone else still lets in a browser the operator has signed in on", blocked.status_code == 429 and resp.status_code == 200 and inside, (blocked.status_code, resp.status_code))
caches["throttle"].clear()
thief = Client(); thief.cookies[KNOWN] = mine.cookies[KNOWN].value
for n in range(5):
    sign_in(password="wrong", ip="203.0.113.%d" % (100 + n), cl=thief)
resp, inside = sign_in(ip="203.0.113.250", cl=thief)
check("a known browser has its own five tries, wherever it says it is", resp.status_code == 429 and not inside, resp.status_code)
caches["throttle"].clear()
bad_body = Client().post("/studio/login", "[1, 2]", content_type="application/json")
check("a body that is not a sign-in is a wrong try, not an error", bad_body.status_code == 400, bad_body.status_code)
check("the counts have room: none is thrown away at 300", settings.CACHES["throttle"]["OPTIONS"]["MAX_ENTRIES"] >= 50000)
caches["throttle"].clear()
adm = anon.get("/admin/login/?next=/admin/")
posted = Client(); posted.post("/admin/login/", {"username": settings.OPERATOR_USERNAME, "password": "a long test password"})
check("the admin's own password form is not a second way in", (adm.status_code == 404 or adm.status_code == 302 and adm["Location"].startswith("/?next="))
      and posted.get("/studio/console/").status_code != 200, (adm.status_code, adm.get("Location")))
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
check("digits that are not 0-9 are a wrong code, not an error", second.matching_step(row.secret, "\u0661\u0662\u0663\u0664\u0665\u0666") == 0)
now = int(time.time() // 30)
pg = c.post("/studio/console/second-step/", {"action": "confirm", "code": second.code_at(row.secret, now)})
codes = re.findall(rb"[a-z2-9]{5}-[a-z2-9]{5}", (re.search(rb"<code>(.*?)</code>", pg.content, re.S) or [b"", b""])[1])
check("the right code turns it on and shows eight recovery codes once", second.is_on(u) and len(codes) == 8
      and codes[0] not in c.get("/studio/console/second-step/").content, len(codes))
check("the console's menu says it is on", "second step on" in c.get("/studio/console/").content.decode())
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
# Signing out: this browser, or every device.
caches["throttle"].clear()
one, two = Client(), Client()
sign_in(cl=one); sign_in(cl=two)
check("signing out needs a sign-in, and is not done by a link", anon.post("/studio/logout").status_code == 403 and one.get("/studio/logout").status_code == 405)
one.post("/studio/logout")
check("Sign out ends this browser's sign-in and leaves the others", one.get("/studio/console/").status_code == 302 and two.get("/studio/console/").status_code == 200)
three = Client(); sign_in(cl=three)
check("the sign-in settings page offers to sign out every device", b"Sign out every device" in two.get("/studio/console/second-step/").content)
two.post("/studio/logout", {"everywhere": "1"})
check("Sign out every device ends them all", two.get("/studio/console/").status_code == 302 and three.get("/studio/console/").status_code == 302)
from studio.views import known_device
from django.test import RequestFactory
req = RequestFactory().get("/"); req.COOKIES[KNOWN] = mine.cookies[KNOWN].value
check("and a lost phone's mark no longer counts as a browser the operator has used", known_device(req) == "")
odd = "notes #3 100% done?.txt"
open(os.path.join(settings.MEDIA_ROOT, "outbox", odd), "w").write("x")
c.force_login(u)
href = re.search(r'href="([^"]*notes[^"]*)"', c.get("/studio/console/files/").content.decode()).group(1)
from html import unescape
check("an outbox file with # ? or % in its name downloads from its link", c.get(unescape(href)).status_code == 200, href)
c.force_login(u)
r.teardown_databases(old)
raise SystemExit(1 if bad else 0)
