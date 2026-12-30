"""An installed box, end to end, with no subscription: be a browser talking to nginx (as the tunnel
would), sign in, drive a chat, upload, download, open the terminal socket.

For a test machine only (docs/INSTALL.md, "Proving an install without a subscription"). It needs the
stand-in CLI in place of claude (OPSBOX_CLAUDE_BIN=/usr/local/bin/fake-claude, from tools/fake_claude.sh,
then the kit's bring-up, which ends every live conversation) and the operator's password:

    PW='the console password' python3 tools/test_installed_box.py
"""
import http.client, json, os, re, subprocess, time
conf = dict(l.strip().split("=", 1) for l in open("/etc/opsbox/opsbox.env") if "=" in l and not l.startswith("#"))
DOMAIN = conf["OPSBOX_DOMAIN"].strip('"'); APP = conf.get("OPSBOX_OPS_APP", "ops").strip('"')
HOSTN = conf.get("OPSBOX_OPS_HOST", APP + "." + DOMAIN).strip('"'); OPERATOR = conf.get("OPSBOX_OPERATOR", "operator").strip('"')
AGENT = conf.get("OPSBOX_AGENT_USER", "opsagent").strip('"'); MEDIA = f"/var/lib/dokku/data/storage/{APP}/media"
PW = os.environ["PW"]; jar = {}
CSRF = ("__Host-ops_csrf", "csrftoken")  # the console's form token with COOKIE_PREFIX=__Host- and without
def req(method, path, body=None, headers=None, origin=True, cookies=True, raw=False, files=None):
    h = {"Host": HOSTN, "X-Forwarded-Proto": "https"}
    if origin: h["Origin"] = "https://" + HOSTN; h["Referer"] = "https://" + HOSTN + "/"
    if cookies and jar: h["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
    tok = next((jar[n] for n in CSRF if n in jar), None)
    if tok and cookies: h["X-CSRFToken"] = tok
    data = None
    if files:
        b = "xBOUNDARYx"; data = (f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="note.txt"\r\nContent-Type: text/plain\r\n\r\n{files}\r\n--{b}--\r\n').encode()
        h["Content-Type"] = "multipart/form-data; boundary=" + b
    elif body is not None:
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    h.update(headers or {})
    c = http.client.HTTPConnection("127.0.0.1", 80, timeout=25); c.request(method, path, data, h); r = c.getresponse(); out = r.read()
    for k, v in r.getheaders():
        if k.lower() == "set-cookie":
            n, val = v.split(";")[0].split("=", 1); jar[n] = val
    if raw: return r.status, out
    try: return r.status, json.loads(out)
    except ValueError: return r.status, out[:80].decode("utf-8", "replace")
bad = 0
def check(name, ok, detail=""):
    global bad; bad += not ok; print(("ok  " if ok else "FAIL"), name, "" if ok else "-> " + str(detail)[:300])
s, page = req("GET", "/", raw=True)
check("front page carries the build stamp and a CSRF cookie", s == 200 and b"build-" in page and any(n in jar for n in CSRF))
s, d = req("POST", "/studio/login", {"username": OPERATOR, "password": "nope"}); check("a wrong password is refused", s == 400, (s, d))
s, d = req("POST", "/studio/login", {"username": OPERATOR, "password": PW}); check("the right password signs in", s == 200 and d.get("ok"), (s, d))
s, page = req("GET", "/studio/console/", raw=True); check("the console page renders", s == 200 and b'id="msg"' in page, s)
s, d = req("GET", "/console-api/status"); check("status through nginx names the operator and the live build", s == 200 and d.get("admin") and d.get("site") == "ok" and d.get("build", "").startswith("build-"), (s, d))
s, _ = req("GET", "/console-api/status", headers={"Origin": "https://evil.example"}); check("a foreign origin is refused", s == 403, s)
s, _ = req("GET", "/console-api/status", cookies=False); check("no session is refused", s == 403, s)
s, d = req("POST", "/console-api/new", {}); check("a new chat opens", s == 200 and d.get("ok"), (s, d)); time.sleep(4)
s, d = req("POST", "/console-api/submit", {"text": "work 3", "cid": "e2e-%d-0001" % time.time()}); check("a message is sent", s == 200 and d.get("state") == "sent", (s, d)); time.sleep(1.5)
s, d = req("GET", "/console-api/status"); check("the chat reads as working", d.get("activity") == "working", d.get("activity"))
s, d2 = req("POST", "/console-api/submit", {"text": "hello after", "cid": "e2e-%d-0002" % time.time()}); check("a message sent meanwhile is held", d2.get("state") == "queued", d2)
time.sleep(9)
s, d = req("GET", "/console-api/messages"); texts = [(m["role"], m.get("text") or " ".join(b.get("text", b.get("label", "")) for b in m["blocks"])) for m in d.get("messages", [])]
check("the answer and the held message both arrive, in order", [t for _, t in texts] [-2:] == ["hello after", "echo hello after"] and "done work 3" in [t for _, t in texts], texts)
s, d = req("POST", "/studio/console/upload", files="from the browser", headers={"Referer": "https://" + HOSTN + "/studio/console/"}); check("a file uploads", s == 200 and d.get("ok"), (s, d))
name = (d.get("names") or ["?"])[0] if isinstance(d, dict) else "?"
r = subprocess.run(["sudo", "-u", AGENT, "cat", f"{MEDIA}/uploads/{name}"], capture_output=True, text=True)
check("the agent can read it where the page says it is", r.stdout.strip() == "from the browser" and str(d.get("host_dir", "")) == MEDIA + "/uploads", (r.stdout, r.stderr[:100], d))
subprocess.run(["sudo", "-u", AGENT, "sh", "-c", f"echo hello > {MEDIA}/outbox/report.txt"])
s, page = req("GET", "/studio/console/files/", raw=True); check("the outbox lists a file the agent left", s == 200 and b"report.txt" in page, s)
s, out = req("GET", "/studio/console/files/report.txt", raw=True); check("and it downloads", s == 200 and out.strip() == b"hello", (s, out[:40]))
ws = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
s, _ = req("GET", "/console-ws/?cols=80&rows=24", headers=ws, raw=True); check("the terminal socket upgrades for the operator", s == 101, s)
s, _ = req("GET", "/console-ws/?cols=80&rows=24", headers=ws, cookies=False, raw=True); check("and is refused to a stranger", s == 403, s)
check("the action log exists and has the bring-up line", "bring-up check" in subprocess.run(["sudo", "sh", "-c", "cat /var/log/opsbox/actions-*.jsonl"], capture_output=True, text=True).stdout)
raise SystemExit(1 if bad else 0)
