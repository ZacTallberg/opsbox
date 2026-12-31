"""Inside a test machine: be the owner's browser at the console, talking to nginx as the tunnel would.

It signs in with the password, sets up the second step the first time, and drives chats by the console's own
interface. The makers' real programs answer, from the stand-in servers of tools/standin_models.py.
    PW=... python3 drive.py <claude|gemini|chatgpt> <part> [<part>...]      the parts are the functions named part_*
tools/five-apps/ask.py uses its hands on any box: HOSTN is the console's web name, OWNER who signs in there.
"""
import base64, hashlib, hmac, http.client, json, os, re, struct, subprocess, sys, time
HOSTN = os.environ.get("HOSTN", "ops.example.test"); OWNER = os.environ.get("OWNER", "friend"); PW = os.environ["PW"]; jar = {}; SECRET_FILE = os.path.expanduser("~/.totp")
def req(method, path, body=None, form=None, raw=False):
    h = {"Host": HOSTN, "X-Forwarded-Proto": "https", "Origin": "https://" + HOSTN, "Referer": "https://" + HOSTN + "/"}
    if jar: h["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
    tok = jar.get("__Host-ops_csrf") or jar.get("csrftoken")
    if tok: h["X-CSRFToken"] = tok
    data = None
    if body is not None: data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    if form is not None:
        from urllib.parse import urlencode
        data = urlencode(form).encode(); h["Content-Type"] = "application/x-www-form-urlencoded"
    c = http.client.HTTPConnection("127.0.0.1", 80, timeout=30); c.request(method, path, data, h); r = c.getresponse(); out = r.read()
    for k, v in r.getheaders():
        if k.lower() == "set-cookie":
            n, val = v.split(";")[0].split("=", 1); jar[n] = val
    hd = dict((k.lower(), v) for k, v in r.getheaders())
    if raw: return r.status, out, hd
    try: return r.status, json.loads(out)
    except ValueError: return r.status, out[:160].decode("utf-8", "replace")
def totp(secret, at=None):
    key = base64.b32decode(secret.replace(" ", "").upper() + "=" * (-len(secret.replace(" ", "")) % 8))
    n = int((at or time.time()) // 30)
    d = hmac.new(key, struct.pack(">Q", n), hashlib.sha1).digest(); o = d[-1] & 15
    return "%06d" % ((struct.unpack(">I", d[o:o + 4])[0] & 0x7FFFFFFF) % 1000000)
def fresh_code(secret):
    time.sleep(30 - time.time() % 30 + 1)  # a code is good once: wait for the next one
    return totp(secret)
def page_token(path):
    s, out, hd = req("GET", path, raw=True)
    m = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', out)
    return s, out, (m.group(1).decode() if m else "")
def sign_in():
    secret = open(SECRET_FILE).read().strip() if os.path.exists(SECRET_FILE) else ""
    req("GET", "/", raw=True)  # the sign-in page hands out the token every form needs
    s, d = req("POST", "/studio/login", {"username": OWNER, "password": PW})
    if s == 401 and isinstance(d, dict) and d.get("need") == "code":
        s, d = req("POST", "/studio/login", {"username": OWNER, "password": PW, "code": fresh_code(secret) if secret else input("The six numbers from your authenticator: ").strip()})
    print("sign-in:", s, "ok" if s == 200 else d)
    s, out, hd = req("GET", "/studio/console/", raw=True)
    if s == 302 and "second-step" in hd.get("location", ""):
        print("the console sends a password-only sign-in to the second-step page:", hd["location"])
        print("and its services refuse it meanwhile: auth", req("GET", "/studio/console/auth", raw=True)[0], "| api", req("GET", "/console-api/status", raw=True)[0])
        s, out, tok = page_token("/studio/console/second-step/")
        s, out, hd = req("POST", "/studio/console/second-step/", form={"csrfmiddlewaretoken": tok, "action": "start"}, raw=True)
        key = re.search(rb"<code>([A-Z2-7 ]+)</code>", out).group(1).decode().replace(" ", "")
        open(os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w").write(key)
        tok = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', out).group(1).decode()
        s, out, hd = req("POST", "/studio/console/second-step/", form={"csrfmiddlewaretoken": tok, "action": "confirm", "code": fresh_code(key)}, raw=True)
        print("second step set up:", b"recovery" in out.lower())
        s, out, hd = req("GET", "/studio/console/", raw=True)
    print("console:", s)
    return s == 200

AGENT, WHAT, bad = sys.argv[1], sys.argv[2:], 0


def sh(c):
    return subprocess.run(["sudo", "bash", "-c", c], capture_output=True, text=True).stdout.strip()


def check(name, ok, more=""):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else " -> " + str(more)[-1500:]), flush=True)
    return ok


def until(f, n=60):
    end = time.time() + n
    while time.time() < end:
        v = f()
        if v:
            return v
        time.sleep(1)
    return f()


def status():
    d = req("GET", "/console-api/status")[1]
    return d if isinstance(d, dict) else {}


def msgs():
    d = req("GET", "/console-api/messages")[1]
    return d.get("messages", []) if isinstance(d, dict) else []


def flat():
    return json.dumps(msgs())


def last():
    m = msgs()
    return json.dumps(m[max([k for k, x in enumerate(m) if x.get("role") == "user"] or [0]):])


def asked():
    return status().get("activity") == "needs-you"


def idle(n=90):
    time.sleep(2)
    return until(lambda: status().get("activity") == "idle", n)


def send(t):
    return req("POST", "/console-api/submit", {"text": t, "cid": "rig-%f" % time.time()})[1]


def new():
    d = req("POST", "/console-api/new", {})[1]
    until(lambda: status().get("activity") in ("idle", "ready", "waiting"), 40)
    return d


def ask(text, n=90):
    """Send it, and press Allow if a card comes. -> (what came back, whether a card came)"""
    idle()
    send(text)
    until(lambda: "Done:" in last() or "sorry" in last() or asked(), n)
    card = asked()
    if card:
        print("     card:", json.dumps(status().get("permission"))[:240])
        req("POST", "/console-api/respond", {"decision": "approve"})
        until(lambda: "Done:" in last(), 60)
    return last(), card


def part_chat():
    new()
    d = send("hello from the page")
    check("a message is sent", d.get("ok"), d)
    check("and answered on the page", until(lambda: "You said: hello from the page" in flat(), 90), (status(), flat()))


def part_carried():
    """After an update: the chat that was open before it goes on, knowing what was said."""
    until(lambda: status().get("activity") == "idle", 120)
    check("the chat from before the update is still there", "You said: hello from the page" in flat(), flat())
    send("LAST")
    check("and goes on, knowing what was said", until(lambda: "Before this you said: hello from the page" in last(), 120), (status(), last()))


def part_first():
    new()
    send("something first")
    check("a new chat answers", until(lambda: "You said: something first" in flat(), 90), (status(), flat()))
    idle()
    send("LAST")
    check("and knows the message before", until(lambda: "Before this you said: something first" in flat()), flat())


def part_steps():
    r, a = ask("RUN touch ~/work/made-by-chat && echo wrote it")
    check("a command writes in the work folder without a question", not a and "wrote it" in r, (a, r))
    check("and the file is there", sh("ls ~opsagent/work/made-by-chat"), sh("ls -la ~opsagent/work"))
    r, a = ask(("RUN" if AGENT == "claude" else "OUT") + " sudo -n id -un")
    check("a command that needs root gets it", "root" in r.split("Done:")[-1], (a, r))


def part_unchecked():
    """Anthropic gives no safety verdict (an account or a region that has none yet): the question comes to the page."""
    if AGENT != "claude":
        return
    new()
    r, a = ask("BLIND sudo -n id -un")
    check("a command nobody could check is asked about, and Allow runs it", a and "root" in r.split("Done:")[-1], (a, r))


def part_stop():
    idle()
    send("SLOW 200")
    check("a long answer reads as working", until(lambda: status().get("activity") == "working", 15), status())
    req("POST", "/console-api/interrupt", {})
    check("Stop stops it", until(lambda: status().get("activity") == "idle", 20), status())
    send("and now?")
    check("and the chat goes on", until(lambda: "You said: and now?" in flat()), flat()[-800:])


def part_limit():
    idle()
    send("LIMIT")
    time.sleep(12)
    st = status()
    print("     at a limit the page says:", json.dumps({k: v for k, v in st.items() if k in ("activity", "limit", "notice", "error", "words")})[:300])
    d = send("after the limit")
    check("a message after a limit is taken", d.get("ok"), d)


def part_log():
    check("each step is in the action log", "made-by-chat" in sh("cat /var/log/opsbox/*"), sh("ls -la /var/log/opsbox"))


if not sign_in():
    sys.exit(1)
if __name__ == "__main__":
    for w in WHAT:
        globals()["part_" + w]()
    sys.exit(bool(bad))
