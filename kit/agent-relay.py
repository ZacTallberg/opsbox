#!/usr/bin/env python3
"""The relay to Google's and OpenAI's models, and the sign-ins it holds (docs/ADR/K021).

What claude-relay.py is to Claude, this is to the other two. An API key, or a ChatGPT plan's sign-in, is in a
folder only root reads; the makers' own programs, which run as the agent's account, are given a placeholder and
this address, and the real one is put into each request here. Google's own sign-in (a Google AI plan) never
comes here: Google's terms keep it inside Google's program.

  agent-relay.py serve <port>             the relay itself (opsbox-agent-relay.service, as root)
  agent-relay.py hold <gemini|chatgpt>    take the sign-in found in the agent's home, prove it through the relay
                                          with one real question, and leave a placeholder there. When that fails
                                          the sign-in goes back where it was and chats go on as before.
  agent-relay.py release <agent>          the way back by hand: the sign-in returns to the agent's home, and stays
                                          there until `hold <agent> asked`
  agent-relay.py forget <agent>           drop what is held (the person signed in another way)
  agent-relay.py held <agent>             exit 0 when a sign-in of that agent's is held here
  agent-relay.py status <agent>           one line: how it is held, or why it is not

It never prints a sign-in. What is in force is in $OPSBOX_AGENT_RELAY (/etc/opsbox/agent-relay.json), which holds
no secret and which only root writes: the bridge (agent-bridge.py) reads it each time it starts a program.
"""
import base64
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import pwd
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

BOX = os.environ.get("OPSBOX_SIGNIN_DIR") or "/etc/opsbox/agent-signin"
MARK = os.environ.get("OPSBOX_AGENT_RELAY") or "/etc/opsbox/agent-relay.json"
GEMINI_KEY, CODEX_HOME = os.path.join(BOX, "gemini-key"), os.path.join(BOX, "codex")
CODEX_AUTH = os.path.join(CODEX_HOME, "auth.json")
NEXT_HOME = os.path.join(BOX, "codex-renewing")  # a renewal happens here, on a copy
NEXT_AUTH = os.path.join(NEXT_HOME, "auth.json")
CODEX = os.environ.get("CODEX_BIN") or "/usr/local/bin/codex"
STAND_IN = "opsbox-relay"  # what the agent's account holds in a sign-in's place
SIGNED = base64.urlsafe_b64encode(b'"opsbox"').decode().rstrip("=")  # the last part of a plan's placeholder
UP = {"gemini": os.environ.get("RELAY_GEMINI") or "https://generativelanguage.googleapis.com",
      "key": os.environ.get("RELAY_OPENAI") or "https://api.openai.com",
      "plan": os.environ.get("RELAY_CHATGPT") or "https://chatgpt.com"}
# What each sign-in may be used for from here: the models, and what the program itself asks about the account.
# A ChatGPT sign-in opens the person's own conversations too; those paths are not among these.
MAY = {"gemini": r"/v1(beta|alpha)/(models|cachedContents|files)(/|$)|/upload/v1beta/files$",
       "key": r"/v1/(responses|models|images|memories)(/|$)",
       "plan": r"/backend-api/(codex|wham|ps)/"}
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length"}
SOON = 300        # seconds before its end that a plan's sign-in is renewed
ROOM = 32 << 20   # bytes free on the disk, or a renewal is not begun
AGAIN = 60        # seconds between two tries to renew one that would not be
_renewing, _tried = threading.Lock(), {"at": 0.0, "why": ""}


def say(*a):
    print(*a, file=sys.stderr, flush=True)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(path, text, mode=0o600):
    """A file whole or not at all, never readable by others for a moment."""
    os.makedirs(os.path.dirname(path), mode=0o700 if path.startswith(BOX) else 0o755, exist_ok=True)
    new = path + ".new"
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(fd, mode)
        f.write(text)
        f.flush()
        os.fsync(fd)
    os.replace(new, path)


def drop(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def mark(agent, **what):
    d = load(MARK)
    d[agent] = what
    keep(MARK, json.dumps(d, indent=1) + "\n", 0o644)


def claims(token):
    """What a token says about itself. Not checked: its own maker does that."""
    try:
        part = token.split(".")[1]
        d = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return d if isinstance(d, dict) else {}
    except (AttributeError, IndexError, ValueError):
        return {}


def kind(auth):
    """Which kind of sign-in a Codex auth.json is: "key", "plan", "" for none, or its own name for another."""
    t = auth.get("tokens") if isinstance(auth.get("tokens"), dict) else {}
    how = str(auth.get("auth_mode") or "").lower()
    if how == "apikey" or (not how and auth.get("OPENAI_API_KEY")):
        return "key" if auth.get("OPENAI_API_KEY") else ""
    if how == "chatgpt" or (not how and t):
        return "plan" if t.get("access_token") and t.get("refresh_token") else ""
    return how


def is_placeholder(auth):
    t = auth.get("tokens") if isinstance(auth.get("tokens"), dict) else {}
    return STAND_IN in (auth.get("OPENAI_API_KEY"), t.get("refresh_token"))


def placeholder(auth):
    """The same shape with nothing in it that opens anything. A plan's says whose it is, which Codex shows and
    sends along, and that it lasts, so that Codex leaves renewing to the relay."""
    if kind(auth) == "key":
        return {"auth_mode": "apikey", "OPENAI_API_KEY": STAND_IN}
    t = auth["tokens"]
    was = claims(t.get("id_token") or "")
    own = {k: v for k, v in (was.get("https://api.openai.com/auth") or {}).items()
           if k in ("chatgpt_plan_type", "chatgpt_account_id", "chatgpt_user_id", "user_id", "chatgpt_account_is_fedramp")}
    b = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")  # noqa: E731
    jwt = b({"alg": "none", "typ": "JWT"}) + "." + b({"exp": 4102444800, "email": was.get("email") or "", "https://api.openai.com/auth": own}) + "." + SIGNED
    return {"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": "2099-01-01T00:00:00Z",
            "tokens": {"id_token": jwt, "access_token": jwt, "refresh_token": STAND_IN, "account_id": t.get("account_id")}}


# --- a plan's sign-in is renewed by OpenAI's own program ------------------------------------------------------
@contextlib.contextmanager
def alone():
    """Nobody renews the sign-in, or moves it, but the one inside. (`hold` and `release` are other processes than
    the relay, and a bring-up takes the same lock before it restarts the relay.) Not to be taken twice."""
    os.makedirs(BOX, mode=0o700, exist_ok=True)
    with _renewing, open(os.path.join(BOX, ".renewing"), "w") as turn:
        fcntl.flock(turn, fcntl.LOCK_EX)
        yield


def settle():
    """What a renewal left becomes the sign-in, in one step: also one whose own end was cut off, by a power cut or
    a full disk. The one before it is used up by then. Only a whole one counts, and it is inside `alone`."""
    new = load(NEXT_AUTH)
    if kind(new) == "plan" and kind(load(CODEX_AUTH)) == "plan" and new["tokens"] != load(CODEX_AUTH)["tokens"]:
        keep(CODEX_AUTH, json.dumps(new, indent=2))
    drop(NEXT_AUTH)


def renew(stale):
    """Have the pinned `codex`, run by root on a copy in root's own folder, renew the sign-in. True when there is
    a newer one than `stale` afterwards. One at a time: a sign-in is good for one renewal."""
    with alone():
        try:
            settle()
        except OSError as e:
            say("ChatGPT: a renewed sign-in could not be put in its place: " + str(e)[:200])
            return False
        now = ((load(CODEX_AUTH).get("tokens") or {}).get("access_token") or "")
        if now != stale:
            return bool(now)
        if time.time() - _tried["at"] < AGAIN and _tried["why"]:
            return False
        _tried.update(at=time.time(), why="")
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "CODEX_REFRESH_TOKEN_URL_OVERRIDE", "HTTPS_PROXY", "https_proxy", "SSL_CERT_FILE")}
        env.update(HOME=NEXT_HOME, CODEX_HOME=NEXT_HOME)
        why = "OpenAI gave no newer sign-in"
        p = None
        try:
            os.makedirs(NEXT_HOME, mode=0o700, exist_ok=True)
            room = os.statvfs(NEXT_HOME)
            if room.f_bavail * room.f_frsize < ROOM:  # renewed and not written down, it would be lost
                raise OSError("this computer's disk is full")
            keep(NEXT_AUTH, json.dumps(load(CODEX_AUTH), indent=2))
            # With ChatGPT itself out of its reach (nothing answers at that address) it renews once and does nothing
            # else: anything more could be a second renewal, cut off half way below with the sign-in used up.
            p = subprocess.Popen([CODEX, "-c", 'cli_auth_credentials_store="file"', "-c", 'chatgpt_base_url="http://127.0.0.1:1/backend-api/"', "app-server"], env=env, cwd=NEXT_HOME, text=True,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, umask=0o077)
            stop = threading.Timer(45, p.kill)
            stop.start()
            for i, (m, a) in enumerate((("initialize", {"clientInfo": {"name": "opsbox", "title": "opsbox", "version": "1"}}), ("account/read", {"refreshToken": True}))):
                p.stdin.write(json.dumps({"id": i, "method": m, "params": a}) + "\n")
                p.stdin.flush()
                for line in p.stdout:
                    o = json.loads(line)
                    if o.get("id") == i and "method" not in o:
                        if o.get("error") and "routing" not in str(o["error"]):
                            why = str(o["error"].get("message") or "it refused")[:200]
                        break
            stop.cancel()
        except (OSError, ValueError) as e:
            why = str(e)[:200]
        finally:
            if p:
                p.kill()
                p.wait()
        try:
            settle()
        except OSError as e:  # it stays beside, whole, and the next try puts it in its place
            why = str(e)[:200]
        now = ((load(CODEX_AUTH).get("tokens") or {}).get("access_token") or "")
        ok = bool(now) and now != stale
        _tried["why"] = "" if ok else why
        say("ChatGPT: the sign-in was renewed" if ok else "ChatGPT: the sign-in could not be renewed: " + why)
        return ok


# --- the relay ------------------------------------------------------------------------------------------------
class Relay(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def tell(self, code, words, **more):
        body = json.dumps({"error": {"code": code, "message": words, **more}}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        if "chunked" not in (self.headers.get("transfer-encoding") or "").lower():
            return self.rfile.read(int(self.headers.get("content-length") or 0))
        out = b""
        while True:
            n = int(self.rfile.readline(100).split(b";")[0].strip() or b"0", 16)
            if not n:
                while self.rfile.readline(1000).strip():
                    pass
                return out
            out += self.rfile.read(n)
            self.rfile.readline(10)

    def stranger(self):
        """A web page open in a browser on this box could send requests here too, as the agent's account. A browser
        says so in a header, or, led here under another name, asks for that name; the programs do neither."""
        names = {"%s:%d" % (ip, self.server.server_address[1]) for ip in ("127.0.0.1", "127.0.0.2")}
        return (self.headers.get("host") or "") not in names or any(self.headers.get(h) for h in ("origin", "referer", "sec-fetch-mode", "sec-fetch-site"))

    def shown(self, heads, query):
        """Whether the request came with what the agent's account holds in a sign-in's place."""
        word = re.sub(r"(?i)^bearer\s+", "", heads.get("authorization") or "").strip()
        return STAND_IN in (word, heads.get("x-goog-api-key")) or word.endswith("." + SIGNED) or "key=" + STAND_IN in query.split("&")

    def signin(self, path):
        """Whose request this is, by its path, and what goes into it: (which, heads). which is "" when nobody's."""
        if re.match(MAY["gemini"], path):
            try:
                with open(GEMINI_KEY, encoding="utf-8") as f:
                    return "gemini", {"x-goog-api-key": f.read().strip()}
            except OSError:
                return "gemini", None
        auth = load(CODEX_AUTH)
        if re.match(MAY["key"], path):
            return "key", {"authorization": "Bearer " + auth["OPENAI_API_KEY"]} if kind(auth) == "key" else None
        if re.match(MAY["plan"], path):
            if kind(auth) != "plan":
                return "plan", None
            t = auth["tokens"]
            return "plan", {"authorization": "Bearer " + t["access_token"], **({"chatgpt-account-id": t["account_id"]} if t.get("account_id") else {})}
        return "", None

    def _go(self):
        try:
            body = self.body()
        except (ValueError, OSError):
            self.close_connection = True
            return
        at = urlsplit(self.path)
        if at.path == "/opsbox-relay":  # the doctor and the self-check look here; it says nothing secret
            return self.tell(200, _tried["why"] or "answering")
        if self.stranger():
            say("refused, from a web page:", self.command, re.sub(r"[^\w/.:-]", "?", at.path)[:200])
            return self.tell(403, "this box's relay answers the agent's programs only")
        plain = unquote(at.path)
        odd = "%" in plain or "\\" in plain or "//" in plain or any(p in (".", "..") for p in plain.split("/"))
        which, own = ("", None) if odd else self.signin(plain)
        if not which:
            say("refused:", self.command, re.sub(r"[^\w/.:-]", "?", at.path)[:200])
            return self.tell(403, "this box's relay does not pass that on")
        if own is None:
            return self.tell(401, "nobody is signed in on this box's relay: sudo opsbox-setup agent sign-in", status="UNAUTHENTICATED")
        if "websocket" in (self.headers.get("upgrade") or "").lower():
            return self.tell(426, "over HTTPS only")
        heads = {k.lower(): v for k, v in self.headers.items() if k.lower() not in HOP}
        # Only a request that came with the placeholder is given the sign-in: Codex sends some without, on purpose.
        bare = which == "plan" and "authorization" not in heads
        query = at.query
        if not bare and not self.shown(heads, query):
            return self.tell(401, "that request did not come from the agent's programs", status="UNAUTHENTICATED")
        if which == "gemini":
            heads.pop("authorization", None)
            query = "&".join(q for q in query.split("&") if q and not q.lower().startswith("key="))
        if body or self.command in ("POST", "PUT", "PATCH"):
            heads["content-length"] = str(len(body))
        up = started = None
        try:
            for again in (False, True):
                if which == "plan" and not bare:
                    ends = claims(own["authorization"][7:]).get("exp")
                    if not again and isinstance(ends, (int, float)) and ends - time.time() < SOON and renew(own["authorization"][7:]):
                        own = self.signin(plain)[1] or own
                if not bare:
                    heads.update(own)
                to = urlsplit(UP[which])
                heads["host"] = to.netloc
                up = (http.client.HTTPSConnection if to.scheme == "https" else http.client.HTTPConnection)(to.netloc, timeout=900)
                up.request(self.command, at.path + ("?" + query if query else ""), body=body or None, headers=heads)
                r = up.getresponse()
                if again or bare or which != "plan" or r.status != 401 or not renew(own["authorization"][7:]):
                    break
                own = self.signin(plain)[1] or own  # refused, renewed: the same request once more
                up.close()
            self.pass_on(r, which, plain)
            started = True
        except (OSError, http.client.HTTPException) as e:
            if started is None and not getattr(self, "begun", False):
                try:
                    self.tell(502, "relay: " + str(e)[:200])
                except OSError:
                    pass
            self.close_connection = True
        finally:
            self.begun = False
            if up:
                up.close()

    def pass_on(self, r, which, path):
        length, whole = r.getheader("content-length"), None
        if which == "plan" and path == "/backend-api/wham/accounts/check" and r.status == 200 and not r.getheader("content-encoding"):
            # Codex asks here which address serves its workspace. "The usual one" it reads as this relay's own, and
            # refuses it for not being https, so the usual one is named.
            whole = re.sub(rb'("workspace_backend_origin"\s*:\s*)"NO_CONSTRAINT"', rb'\1"https://chatgpt.com"', r.read())
            length = str(len(whole))
        self.begun = True
        self.send_response_only(r.status, r.reason)
        for k, v in r.getheaders():
            if k.lower() not in HOP:
                self.send_header(k, v)
        none = self.command == "HEAD" or r.status in (204, 304)
        if length is not None:
            self.send_header("Content-Length", length)
        elif not none:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        if none:
            return
        sent = 0
        while True:
            chunk = r.read1(65536) if whole is None else whole
            if whole is not None:
                whole = b""
            if not chunk:
                break
            sent += len(chunk)
            self.wfile.write(chunk if length is not None else b"%x\r\n%s\r\n" % (len(chunk), chunk))
            self.wfile.flush()
        if length is None:
            self.wfile.write(b"0\r\n\r\n")
        elif sent < int(length):
            self.close_connection = True  # cut short on the other side: the program sees the end and asks again

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _go


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 256


# --- taking a sign-in over, and giving it back ------------------------------------------------------------------
class Agent:
    """The agent's account: everything in its home is read and written as that account, never as root."""

    def __init__(self, name):
        self.name = name
        self.user = os.environ.get("OPSBOX_AGENT_USER") or "opsagent"
        self.home = pwd.getpwnam(self.user).pw_dir
        self.file = os.path.join(self.home, ".gemini/opsbox-api-key" if name == "gemini" else ".codex/auth.json")

    def run(self, cmd, give=None, timeout=20):
        env = {"HOME": self.home, "USER": self.user, "LOGNAME": self.user, "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
               **{k: v for k, v in os.environ.items() if k in ("OPSBOX_AGENT_RELAY", "AGY_BIN", "CODEX_BIN", "OPSBOX_AGENT_ONCE")}}
        return subprocess.run(["/usr/sbin/runuser", "-u", self.user, "--", *cmd], input=give, stdin=None if give is not None else subprocess.DEVNULL,
                              capture_output=True, text=True, env=env, cwd="/", timeout=timeout)

    def read(self):
        return self.run(["cat", self.file]).stdout

    def write(self, text):
        r = self.run(["sh", "-c", 'umask 077; mkdir -p "$(dirname "$1")" && cat > "$1.new" && mv "$1.new" "$1"', "-", self.file], text)
        if r.returncode:
            raise OSError(r.stderr.strip()[:200] or "the agent's home could not be written")

    def remove(self):
        self.run(["rm", "-f", self.file])

    def leave(self):
        """What stands in the sign-in's place. Google's program takes its key from the bridge, so there it is nothing."""
        if self.name == "gemini":
            self.remove()
        else:
            self.write(json.dumps(placeholder(load(CODEX_AUTH)), indent=2))

    def back(self):
        """The sign-in as it is now (a plan's changes at each renewal) into the agent's home again. Inside `alone`."""
        if self.name == "chatgpt":
            settle()
        try:
            with open(GEMINI_KEY if self.name == "gemini" else CODEX_AUTH, encoding="utf-8") as f:
                self.write(f.read())
        except FileNotFoundError:
            pass

    def asks(self):
        """One word from the model, asked as a chat asks it. Empty when it came, else what was said instead."""
        why, by = "there is no bridge to ask it with", time.time() + 90
        for m in dict.fromkeys(x for x in (os.environ.get("OPSBOX_MODEL"), os.environ.get("OPSBOX_FALLBACK_MODEL")) if x):
            try:
                r = self.run([os.environ.get("AI_BRIDGE") or "/usr/local/lib/opsbox/agent-" + self.name, "-p", "Reply with the single word READY.", "--model", m, "--effort", "low"], timeout=max(15, min(60, by - time.time())))
            except subprocess.TimeoutExpired:
                why = "no answer came"
                continue
            if "READY" in r.stdout:
                return ""
            why = ((r.stdout.strip() or r.stderr.strip()).splitlines() or ["no answer came"])[-1][:200]
        return why


def elsewhere(port):
    """Why a plan's workspace cannot be served from here, or "": OpenAI keeps some workspaces on servers of their
    own, where only Codex itself can follow them."""
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        c.request("GET", "/backend-api/wham/accounts/check", headers={"authorization": "Bearer " + STAND_IN, "user-agent": "codex_cli_rs"})
        accounts = json.loads(c.getresponse().read())["accounts"]
        own = next(x for x in accounts if x.get("id") == load(CODEX_AUTH)["tokens"].get("account_id"))
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return ""  # Codex goes on without an answer to this too; the question asked next decides
    usual = own.get("workspace_backend_origin") in (None, "NO_CONSTRAINT", "https://chatgpt.com") and own.get("account_routing_override") in (None, "NO_CONSTRAINT")
    return "" if usual else "OpenAI keeps this workspace on servers of its own"


def held(agent):
    return os.path.exists(GEMINI_KEY if agent == "gemini" else CODEX_AUTH)


def forget(agent, why=""):
    """Nothing of it is held from here on. The mark goes first: the bridge goes by it."""
    d = load(MARK)
    d.pop(agent, None)
    if why:
        d[agent] = {"held": False, "why": why}
    keep(MARK, json.dumps(d, indent=1) + "\n", 0o644)
    drop(GEMINI_KEY if agent == "gemini" else CODEX_AUTH)
    if agent == "chatgpt":
        drop(NEXT_AUTH)
    drop(os.path.join(BOX, "." + agent + "-taken"))


def hold(agent, port, asked=False):
    if (load(MARK).get(agent) or {}).get("stay") and not asked:
        print("the sign-in stays in the agent's home, where it was put by hand")
        return 0
    a = Agent(agent)
    there = a.read()
    if agent == "gemini":
        found, how, fresh = there.strip(), "key", bool(there.strip())
    else:
        try:
            found = json.loads(there or "{}")
            found = found if isinstance(found, dict) else {}
        except ValueError:
            found = {}
        how = kind(found)
        fresh = bool(how) and not is_placeholder(found)
    taken, sum_ = os.path.join(BOX, "." + agent + "-taken"), hashlib.sha256(there.encode()).hexdigest()
    try:  # cut off half way last time: the one here is the newer, and the one in the home may be used up
        with open(taken, encoding="utf-8") as f:
            fresh = fresh and not (held(agent) and f.read() == sum_)
    except OSError:
        pass
    now = load(MARK).get(agent) or {}
    if not fresh:
        if not held(agent):
            forget(agent)
            print("there is no key or ChatGPT sign-in to hold" if agent == "chatgpt" else "there is no API key to hold (a Google sign-in stays in Google's own program)")
            return 0
        how = "key" if agent == "gemini" else kind(load(CODEX_AUTH))
        if now.get("held") and now.get("proven") and now.get("port") == port:
            if agent == "chatgpt" and not is_placeholder(found):
                a.leave()
            print("held already")
            return 0
    elif how not in ("key", "plan"):
        forget(agent, f"a sign-in of the kind '{how}' is not one the relay knows")
        print(load(MARK)[agent]["why"])
        return 3
    else:
        with alone():
            if agent == "chatgpt":
                drop(NEXT_AUTH)  # of the sign-in before this one
            keep(GEMINI_KEY if agent == "gemini" else CODEX_AUTH, found + "\n" if agent == "gemini" else json.dumps(found, indent=2))
            keep(taken, sum_)
    unit = os.environ.get("OPSBOX_RELAY_UNIT", "opsbox-agent-relay.service")
    if unit:
        subprocess.run(["systemctl", "enable", "-q", "--now", unit], check=False)
    why = ""
    for _ in range(50):
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", "/opsbox-relay")
            c.getresponse().read()
            break
        except OSError:
            time.sleep(0.2)
    else:
        why = "the relay did not start"
    if not why and unit and subprocess.run(["/usr/sbin/runuser", "-u", "nobody", "--", "bash", "-c", f"exec 3<>/dev/tcp/127.0.0.1/{port}"],
                                           stdin=subprocess.DEVNULL, capture_output=True, cwd="/").returncode == 0:
        why = "other accounts on this box can reach the relay's port"
    if not why and how == "plan" and not renew(load(CODEX_AUTH)["tokens"]["access_token"]):
        why = "OpenAI's program could not renew the sign-in from there: " + _tried["why"]
    if not why and how == "plan":
        why = elsewhere(port)
    if not why:
        # The bridge goes by the mark, so it comes before the sign-in leaves the agent's home: cut off at any step,
        # chats have a way that works, and the next bring-up carries on from what it finds.
        mark(agent, held=True, proven=False, kind=how, port=port)
        a.leave()
        why = a.asks()
    if why:
        with alone():
            a.back()
            forget(agent, why)
        print("the sign-in stays in the agent's home, as before. The relay was tried: " + why)
        return 3
    mark(agent, held=True, proven=True, kind=how, port=port)
    print("held by the relay: the agent's account has a placeholder, and one real question was answered through it")
    return 0


def status(agent):
    d = load(MARK).get(agent) or {}
    if d.get("held") and held(agent):
        print({"key": "an API key", "plan": "a ChatGPT plan"}.get(d.get("kind"), "a sign-in") + ", held by the relay" + ("" if d.get("proven") else ", not proven yet"))
        return 0
    why = (d.get("why") or "").strip(" .\u26a0")
    print("in the agent's home" + (": " + why if d.get("stay") else ". The relay was tried: " + why if why else ""))
    return 1


def main():
    do, agent = (sys.argv[1:] + ["", ""])[:2]
    os.umask(0o077)
    if do == "serve":
        say("sign-ins held:", ", ".join(k for k in ("gemini", "chatgpt") if held(k)) or "none")
        # Two addresses for a ChatGPT plan: Codex leaves its models where it was told to find them only while they
        # and the rest of ChatGPT are not at the same one (agent-bridge.py, ChatGPT.start).
        two = Server(("127.0.0.2", int(agent)), Relay)
        threading.Thread(target=two.serve_forever, daemon=True).start()
        Server(("127.0.0.1", int(agent)), Relay).serve_forever()
    if do not in ("hold", "release", "forget", "held", "status") or agent not in ("gemini", "chatgpt"):
        sys.exit(__doc__)
    if do == "held":
        return 0 if held(agent) and (load(MARK).get(agent) or {}).get("held") else 1
    if do == "status":
        return status(agent)
    os.makedirs(BOX, mode=0o700, exist_ok=True)
    with open(os.path.join(BOX, ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # a bring-up and a sign-in at the same moment take turns
        if do == "hold":
            return hold(agent, int(os.environ.get("OPSBOX_AGENT_RELAY_PORT") or 7789), "asked" in sys.argv[3:])
        with alone():  # a renewal under way ends first: what goes home is the one in force
            if do == "release" and held(agent):
                Agent(agent).back()
            forget(agent)
        if do == "release":
            mark(agent, held=False, why="it was given back by hand", stay=True)
    print("the sign-in is in the agent's home again" if do == "release" else "nothing of it is held now")
    return 0


if __name__ == "__main__":
    sys.exit(main())
