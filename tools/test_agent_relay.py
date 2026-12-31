"""The relay to Google's and OpenAI's models (kit/agent-relay.py, docs/ADR/K021), with the makers' own programs.

Run by check-agents.sh as root in a container:  test_agent_relay.py <kit folder> <gemini|chatgpt>
A sign-in is put in the agent account's home as the program itself keeps it, the relay takes it over, and the
real `agy` or `codex` is asked a question as that account. Behind the relay is standin_models.py, which refuses
every sign-in but the one in force, so an answer is proof that the relay put the right one in.
"""
import base64
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time

kit, agent = os.path.abspath(sys.argv[1]), sys.argv[2]
USER, HOME, PORT, BACK = "agrelay", "/home/agrelay", 7789, 8097
BOX, MARK, AUTH, LOG = "/etc/opsbox/agent-signin", "/etc/opsbox/agent-relay.json", "/root/standin-auth.json", "/root/standin-relay.log"
FILE = HOME + ("/.gemini/opsbox-api-key" if agent == "gemini" else "/.codex/auth.json")
MODEL = "gemini-4-neon-high" if agent == "gemini" else "gpt-6.3-astra"
relay, bad, up = os.path.join(kit, "agent-relay.py"), 0, []
AT = "http://127.0.0.1:%d" % BACK
env = {**{k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_GEMINI_BASE_URL", "OPSBOX_CODEX_ARGS")},
       "OPSBOX_AGENT_USER": USER, "OPSBOX_RELAY_UNIT": "", "OPSBOX_AGENT_RELAY_PORT": str(PORT), "OPSBOX_MODEL": MODEL, "OPSBOX_AGENT_ONCE": "60",
       "RELAY_GEMINI": AT, "RELAY_OPENAI": AT, "RELAY_CHATGPT": AT, "CODEX_REFRESH_TOKEN_URL_OVERRIDE": AT + "/oauth/token",
       "STANDIN_AUTH": AUTH, "STANDIN_LOG": LOG}


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", name, "" if ok else "-> " + str(detail)[:1500], flush=True)


def jwt(n, lasts=3600):
    b = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")  # noqa: E731
    return ".".join((b({"alg": "none"}), b({"exp": int(time.time()) + lasts, "n": n, "email": "owner@example.com", "https://api.openai.com/auth": {
        "chatgpt_plan_type": "plus", "chatgpt_account_id": "acc-1", "chatgpt_user_id": "u-1"}}), b("stand-in")))


def put(path, text, own=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))
    if own:
        subprocess.run(["chown", "-R", USER, HOME], check=True)
        os.chmod(path, 0o600)


def get(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def do(*a):
    r = subprocess.run([sys.executable, relay, a[0], agent, *a[1:]], env=env, capture_output=True, text=True, timeout=240)
    return r.returncode, (r.stdout + r.stderr).strip()


def ask(words, mode=()):
    r = subprocess.run(["runuser", "-u", USER, "--", "env", "HOME=" + HOME, "OPSBOX_AGENT_ONCE=60", "/usr/local/lib/opsbox/agent-" + agent, "-p", words, "--model", MODEL, "--effort", "low"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd="/", timeout=120, env={"PATH": os.environ["PATH"]})
    return r.stdout.strip() or r.stderr.strip()


def call(path, method="POST", heads=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    c.request(method, path, body="{}" if method == "POST" else None, headers=heads or {})
    r = c.getresponse()
    return r.status, r.read().decode(errors="replace")


def log(since=0):
    return [json.loads(x) for x in get(LOG).splitlines()[since:]]


def nowhere(*secrets):
    """None of these in the agent's home, nor readable by that account in root's folder, nor in the mark."""
    seen = [s for s in secrets if subprocess.run(["grep", "-rqF", s, HOME, MARK]).returncode == 0]
    r = subprocess.run(["runuser", "-u", USER, "--", "sh", "-c", f"cat {BOX}/gemini-key {BOX}/codex/auth.json; ls {BOX}"], capture_output=True, text=True)
    return not seen and not r.stdout, (seen, r.stdout)


def serve():
    up.append(subprocess.Popen([sys.executable, relay, "serve", str(PORT)], env=env, stderr=open("/root/relay.log", "a")))
    time.sleep(1)


def key_way():
    real = "REAL-KEY-0123456789abcdef"
    put(AUTH, {"gemini": real, "key": real})
    if agent == "gemini":
        put(HOME + "/.gemini/antigravity-cli/settings.json", {"modelProvider": "gemini"})
        put(FILE, real + "\n", own=True)
    else:
        put(FILE, {"auth_mode": "apikey", "OPENAI_API_KEY": real}, own=True)
    rc, words = do("hold")
    check("key: it is taken over once a question was answered through the relay", rc == 0 and "held by the relay" in words, words)
    check("key: the agent's account cannot find or read it", *nowhere(real))
    check("key: a question is answered with it", ask("hello") == "You said: hello", log()[-3:])
    check("key: no request carried the placeholder out", not [x for x in log() if "refused" in x], [x for x in log() if "refused" in x])
    n = len(log())
    path = "/v1beta/models/%s:generateContent" % MODEL if agent == "gemini" else "/v1/responses"
    shown = {"x-goog-api-key": "opsbox-relay"} if agent == "gemini" else {"authorization": "Bearer opsbox-relay"}
    got = [call(path, heads=h)[0] for h in ({**shown, "Origin": "https://example.com"}, {**shown, "Host": "example.com:%d" % PORT}, {**shown, "Sec-Fetch-Mode": "no-cors"}, {})]
    check("key: a web page open on this box cannot spend it", got == [403, 403, 403, 401] and len(log()) == n, (got, log(n)))
    check("key: taking it over again changes nothing", do("hold") == (0, "held already"))
    model = "/v1beta/models/x:generateContent" if agent == "gemini" else "/v1/responses"
    check("  what the program needs is passed on", call(model, heads={"x-goog-api-key": "opsbox-relay", "authorization": "Bearer opsbox-relay"})[0] == 200)
    other = ["/v1/organization/api_keys", "/v1/responses/../organization", "/v1/responses/%2e%2e/files", "/v1/%252e%252e/x", "/", "/v1beta/tunedModels", "/backend-api/conversations"]
    check("  and nothing else is", [call(p)[0] for p in other] == [403] * len(other), [call(p)[0] for p in other])
    if agent == "gemini":
        n = len(log())
        call(model + "?key=opsbox-relay&alt=json", heads={"authorization": "Bearer x"})
        check("  a key in the address is left out", log(n)[-1]["path"].endswith("?alt=json"), log(n))
    # A key the maker refuses through the relay: everything is put back as it was.
    fake = "OTHER-KEY-0123456789abcdef"
    put(FILE, fake if agent == "gemini" else {"auth_mode": "apikey", "OPENAI_API_KEY": fake}, own=True)
    rc, words = do("hold")
    check("a key that does not answer goes back to the agent's home", rc == 3 and fake in get(FILE) and not os.path.exists(BOX + "/gemini-key") and not os.path.exists(BOX + "/codex/auth.json"), (rc, words, get(FILE)))
    check("  and the reason is kept", json.loads(get(MARK))[agent].get("why") and do("status")[1].startswith("in the agent's home. The relay was tried: "), get(MARK))
    put(FILE, real if agent == "gemini" else {"auth_mode": "apikey", "OPENAI_API_KEY": real}, own=True)
    do("hold")
    rc, words = do("release")
    check("given back by hand, it is in the agent's home and nowhere else", rc == 0 and real in get(FILE) and not os.path.exists(BOX + "/gemini-key") and do("held")[0] == 1, (words, get(FILE)))
    check("  and an update leaves it there", do("hold")[0] == 0 and do("held")[0] == 1 and real in get(FILE))


def plan_way():
    def signed(access, refresh):
        return {"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": "2026-12-31T00:00:00Z",
                "tokens": {"id_token": jwt(0), "access_token": access, "refresh_token": refresh, "account_id": "acc-1"}}
    first = jwt(0)
    put(AUTH, {"access": first, "refresh": "refresh-zero"})
    put(LOG, "")
    put(FILE, signed(first, "refresh-zero"), own=True)
    rc, words = do("hold", "asked")
    now = json.loads(get(AUTH))
    check("plan: it is renewed from root's folder and taken over", rc == 0 and now["n"] == 1 and now["refresh"] in get(BOX + "/codex/auth.json"), (words, log()[-12:]))
    check("plan: the agent's account cannot find or read it", *nowhere(first, now["access"], "refresh-zero", now["refresh"]))
    n = len(log())
    check("plan: a question is answered with it", ask("hello") == "You said: hello", log(n))
    check("plan: every request Codex made went through the relay with the sign-in in force", not [x for x in log() if "refused" in x and "ps/mcp" not in x["refused"]], [x for x in log() if "refused" in x])
    check("plan: it is asked over HTTPS, with no socket tried on OpenAI", not [x for x in log() if "socket" in x], log(n))
    use = subprocess.run(["runuser", "-u", USER, "--", "env", "HOME=" + HOME, "/usr/local/lib/opsbox/agent-chatgpt", "-p", "hello", "--model", MODEL, "--output-format", "stream-json", "--verbose"],
                         capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd="/", timeout=120, env={"PATH": os.environ["PATH"]}).stdout
    check("plan: how much of it is used is still known", '"utilization": 12' in use or '"utilization": 0.12' in use, use)
    # OpenAI ends the sign-in in force early: refused once, renewed, asked again, and the chat hears nothing of it.
    now = json.loads(get(AUTH))
    put(AUTH, {**now, "access": "ended"})
    n = len(log())
    check("plan: one that OpenAI ended is renewed in the middle of a question", ask("again") == "You said: again" and json.loads(get(AUTH))["n"] == 2, log(n))
    check("  once", len([x for x in log(n) if "renewal" in x]) == 1, log(n))
    # One about to end is renewed before it is refused.
    soon = jwt(9, 60)
    put(AUTH, {**json.loads(get(AUTH)), "access": soon})
    d = json.loads(get(BOX + "/codex/auth.json"))
    d["tokens"]["access_token"] = soon
    put(BOX + "/codex/auth.json", d)
    n = len(log())
    check("plan: one about to end is renewed first", ask("soon") == "You said: soon" and [x for x in log(n) if "renewal" in x] and not [x for x in log(n) if "refused" in x and "ps/mcp" not in x["refused"]], log(n))
    # A renewal whose own end was cut off (a full disk, a power cut): the new one lies beside the used-up one.
    now, held = json.loads(get(AUTH)), get(BOX + "/codex/auth.json")
    d = json.loads(held)
    d["tokens"].update(access_token="used-up", refresh_token="refresh-used-up")
    put(BOX + "/codex/auth.json", d)
    put(BOX + "/codex-renewing/auth.json", held)
    n = len(log())
    check("plan: a renewal cut off before its end is finished by the next question", ask("carry on") == "You said: carry on" and json.loads(get(AUTH))["n"] == now["n"], log(n))
    put(BOX + "/codex-renewing/auth.json", held[:200])
    put(AUTH, {**now, "access": "ended"})
    check("plan: half a file from one is not taken for a sign-in", ask("and on") == "You said: and on" and not os.path.exists(BOX + "/codex-renewing/auth.json"), log(n))
    mine = {"authorization": "Bearer opsbox-relay"}
    others = ["/backend-api/conversations", "/backend-api/me", "/backend-api/codex/../conversations", "/backend-api/codex/%2e%2e/me"]
    check("plan: the person's own conversations are not reachable through it", [call(p, "GET", mine)[0] for p in others] == [403] * 4, [call(p, "GET", mine)[0] for p in others])
    # Given back in the middle of a renewal: what goes home is the new one, not the one just used up.
    put(AUTH, {**json.loads(get(AUTH)), "access": "ended"})
    was = json.loads(get(AUTH))["n"]
    asking = threading.Thread(target=call, args=("/backend-api/codex/responses", "POST", mine))
    asking.start()
    time.sleep(0.2)
    rc, words = do("release")
    asking.join()
    now = json.loads(get(AUTH))
    check("  (a renewal was under way)", now["n"] == was + 1, (was, now["n"]))
    check("plan: given back, it is the one in force now", rc == 0 and now["refresh"] in get(FILE), (words, get(FILE)))
    # Cut off after the renewal, before the placeholder: the home still has the one that was used up.
    old = get(FILE)
    do("hold", "asked")
    put(FILE, old, own=True)
    put(MARK, {agent: {**json.loads(get(MARK))[agent], "proven": False}})
    rc, words = do("hold")
    check("plan: cut off half way, the next try goes on with the newer one", rc == 0 and "held by the relay" in words, (rc, words))
    do("release")
    now = json.loads(get(AUTH))
    put(AUTH, {**now, "origin": "https://eu.chatgpt.example"})
    rc, words = do("hold", "asked")
    now = json.loads(get(AUTH))
    check("plan: a workspace OpenAI keeps elsewhere stays with Codex, renewed", rc == 3 and "servers of its own" in words and now["refresh"] in get(FILE), (rc, words))
    # One that cannot be renewed from there stays with Codex.
    put(AUTH, {**now, "origin": "", "refresh": "another"})
    rc, words = do("hold")
    check("plan: one that cannot be renewed from there stays with Codex", rc == 3 and now["refresh"] in get(FILE) and do("held")[0] == 1 and "could not renew" in words, (rc, words))
    put(FILE, {"auth_mode": "agentIdentity", "agent_identity": "x"}, own=True)
    check("a kind the relay does not know is left alone", do("hold")[0] == 3 and "agentIdentity" in get(FILE) and not os.path.exists(BOX + "/codex/auth.json"))


subprocess.run(["userdel", "-rf", USER], capture_output=True)
subprocess.run(["useradd", "-m", USER], check=True)
os.chmod(HOME, 0o750)
shutil.rmtree(BOX, ignore_errors=True)
for f in (MARK, LOG, "/root/relay.log"):
    if os.path.exists(f):
        os.unlink(f)
os.makedirs("/usr/local/lib/opsbox", exist_ok=True)
shutil.copy(os.path.join(kit, "agent-bridge.py"), "/usr/local/lib/opsbox/agent-" + agent)
os.chmod("/usr/local/lib/opsbox/agent-" + agent, 0o755)
os.chmod("/etc/opsbox", 0o755) if os.path.isdir("/etc/opsbox") else os.makedirs("/etc/opsbox", 0o755)
try:
    up.append(subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "standin_models.py"), str(BACK)], env=env))
    serve()
    key_way()
    if agent == "chatgpt":
        plan_way()
finally:
    for p in up:
        p.kill()
print("all good" if not bad else f"{bad} failed\n" + get("/root/relay.log")[-1500:])
sys.exit(bool(bad))
