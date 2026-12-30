"""The browser half of tools/check_two_boxes.sh (ADR 0072). One browser knows the console by its own
https address and a neighbour at https://neighbour.<the same parent domain>: the console's requests go
to the app in the container beside this one, and the neighbour is a page made here. The neighbour sets
every cookie it can for the whole parent domain, by header and by script, under the names the console
used before and the ones it uses now, and posts a form to it; the console must take none of it."""
import html
import http.client
import json
import socket
import sys
import time
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

rig = json.load(open("/share/rig.json"))
HOST = rig["host"]
PARENT = HOST.split(".", 1)[1] if HOST.count(".") > 1 else HOST
OPS, NEIGHBOUR = "https://" + HOST, "https://neighbour." + PARENT
WIDE = "; Domain=%s; Path=/; Secure; SameSite=Lax" % PARENT
PLANTS = ["sessionid=" + rig["member"], "csrftoken=" + "p" * 32, "ops_known=planted", "studio_hint=1",
          "__Host-ops_session=" + rig["member"], "__Host-ops_csrf=" + "p" * 32, "__Host-ops_known=planted", "__Host-studio_hint=1"]
PAGE = ("<!doctype html><title>A neighbour</title><script>"
        + "".join("document.cookie = %s;" % json.dumps(c + WIDE) for c in PLANTS) + "</script>")
FORM = ('<!doctype html><title>A neighbour\'s form</title><form method=post action="%s/studio/logout">'
        '<input name=csrfmiddlewaretoken value="%s"></form>' % (OPS, "p" * 32))
SENT = {}
bad = 0


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else "-> " + str(detail)[:400], flush=True)


def to_app(route):
    """The console's answer, as nginx would pass it: the browser's own request headers, cookies included."""
    req, url = route.request, urlsplit(route.request.url)
    head = {k: v for k, v in req.all_headers().items()
            if not k.startswith(":") and k.lower() not in ("host", "accept-encoding", "content-length", "connection")}
    head["Host"] = HOST
    SENT[url.path] = head.get("cookie", "")
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=30)
    conn.request(req.method, url.path + ("?" + url.query if url.query else ""), body=req.post_data_buffer, headers=head)
    resp = conn.getresponse()
    body, out, cookies = resp.read(), {}, []
    for k, v in resp.getheaders():
        k = k.lower()
        if k == "set-cookie":
            cookies.append(v)
        elif k not in ("content-length", "content-encoding", "transfer-encoding", "connection"):
            out[k] = out[k] + ", " + v if k in out else v
    conn.close()
    status = resp.status
    if 300 <= status < 400 and req.is_navigation_request():
        # Chromium does not route the request a fulfilled redirect leads to (it goes to the network,
        # which this container has none of), so a page the console sends elsewhere says where.
        status, out = 200, {"content-type": "text/html; charset=utf-8"}
        body = "<!doctype html><title>Sent on</title><p id=sent-to>%s</p>" % html.escape(resp.getheader("location", ""))
    if cookies:
        out["set-cookie"] = "\n".join(cookies)
    route.fulfill(status=status, headers=out, body=body)


def serve(route):
    host = urlsplit(route.request.url).hostname
    if host == HOST:
        to_app(route)
    elif host == "neighbour." + PARENT and urlsplit(route.request.url).path == "/form":
        route.fulfill(status=200, headers={"content-type": "text/html; charset=utf-8"}, body=FORM)
    elif host == "neighbour." + PARENT:
        route.fulfill(status=200, headers={"content-type": "text/html; charset=utf-8", "set-cookie": "\n".join(c + WIDE for c in PLANTS)},
                      body=PAGE)
    else:
        route.abort()


def who(page):
    """What the console's own sign-in check (nginx's auth_request) says of this browser."""
    return page.evaluate("fetch('/studio/console/auth').then(r => [r.status, r.headers.get('X-Console-User')])")


def post(page):
    """A POST with the token read from the cookie of the name the console gives the page."""
    return page.evaluate("""async () => {
      const name = document.documentElement.getAttribute('data-csrf-cookie') || 'csrftoken'; let v = '';
      document.cookie.split('; ').forEach(c => { if (c.slice(0, c.indexOf('=')) === name) v = c.slice(c.indexOf('=') + 1); });
      const fd = new FormData(); fd.append('files', new Blob(['two boxes'], {type: 'text/plain'}), 'two-boxes.txt');
      const r = await fetch('/studio/console/upload', {method: 'POST', headers: {'X-CSRFToken': v}, body: fd});
      return [r.status, r.status === 200 && (await r.json()).ok === true];
    }""")


def wide(ctx):
    return sorted(c["name"] for c in ctx.cookies() if c["domain"].lstrip(".") == PARENT)


for _ in range(60):
    try:
        socket.create_connection(("127.0.0.1", 8000), 1).close()
        break
    except OSError:
        time.sleep(0.5)

with sync_playwright() as p:
    browser = p.chromium.launch()

    def context():
        ctx = browser.new_context(service_workers="block", viewport={"width": 390, "height": 844})
        ctx.route("**/*", serve)
        return ctx

    his = context()
    page = his.new_page()
    page.goto(OPS + "/")
    page.fill("input[name=username]", rig["name"])
    page.click("#b")
    page.wait_for_selector("#i-pw", state="visible")
    page.fill("#i-pw", rig["password"])
    page.click("#b")
    page.wait_for_url(lambda u: urlsplit(u).path.startswith("/studio/console/"), timeout=20000)
    own = his.cookies(OPS)
    check("the operator signs in through the front page's own form", who(page) == [204, rig["key"]], who(page))
    check("every cookie the console gave him is a __Host- one: Secure, path /, his host's alone",
          {rig["session_name"], rig["csrf_name"]} <= {c["name"] for c in own}
          and all(c["name"].startswith("__Host-") and c["secure"] and c["path"] == "/" and c["domain"] == HOST for c in own),
          [(c["name"], c["domain"], c["path"], c["secure"]) for c in own])
    page.goto(NEIGHBOUR + "/")
    check("a neighbour's page can set the old names for the whole parent domain (the rig is real)",
          {"sessionid", "csrftoken"} <= set(wide(his)), wide(his))
    check("and no __Host- cookie at all, by header or by script", not any(n.startswith("__Host-") for n in wide(his)), wide(his))
    page.goto(OPS + "/studio/console/")
    check("back on the console he is still himself, not the neighbour's member",
          not page.locator("#sent-to").count() and who(page) == [204, rig["key"]], (page.url, who(page)))
    check("and his page's POST still carries the token the console gave it", post(page) == [200, True], post(page))
    page.goto(NEIGHBOUR + "/form")
    with page.expect_response(lambda r: urlsplit(r.url).path == "/studio/logout") as went:
        page.evaluate("document.forms[0].submit()")
    page.wait_for_url(lambda u: urlsplit(u).path == "/studio/logout")
    page.goto(OPS + "/studio/console/")
    check("a form the neighbour posts to the console arrives with his sign-in (SameSite lets it) and is refused by its Origin and token",
          rig["session_name"] + "=" in SENT.get("/studio/logout", "") and went.value.status == 403 and who(page) == [204, rig["key"]],
          (went.value.status, who(page)))

    other = context()
    page = other.new_page()
    page.goto(NEIGHBOUR + "/")
    page.goto(OPS + "/studio/console/")
    sent = page.locator("#sent-to").all_inner_texts()
    check("a browser that has only been to the neighbour is sent to the sign-in, not let in as the member it planted",
          [urlsplit(s).path for s in sent] == ["/"] and who(page)[0] == 403, (sent, who(page)))

    before = context()
    before.add_cookies([{"name": "sessionid", "value": rig["operator"], "domain": HOST, "path": "/", "secure": True,
                         "httpOnly": True, "sameSite": "Lax"},
                        {"name": "csrftoken", "value": "o" * 32, "domain": HOST, "path": "/", "secure": True, "sameSite": "Lax"}])
    page = before.new_page()
    page.goto(OPS + "/studio/console/")
    jar = {c["name"]: c["value"] for c in before.cookies(OPS)}
    check("a browser signed in before the rename opens the console signed in, and holds the new names with the same sign-in",
          not page.locator("#sent-to").count() and who(page) == [204, rig["key"]]
          and jar.get(rig["session_name"]) == rig["operator"] and jar.get(rig["csrf_name"]) == "o" * 32, (page.url, sorted(jar)))
    check("and the page posts with the token carried over", post(page) == [200, True], post(page))
    browser.close()

sys.exit(1 if bad else 0)
