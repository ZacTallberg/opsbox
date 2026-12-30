#!/usr/bin/env python3
"""The console's relay to Claude (ADR 0076). Every agent and every helper the console starts sends
its requests here (ANTHROPIC_BASE_URL), and the relay sends each one on with the sign-in in force,
read from its file at that moment, and with the model in force: Fable, or Opus while the console has
put it in because Fable is spent (ADR 0092). So a swap of sign-in or of model reaches every chat and every helper at their next request,
and nothing is started again. Runs as root: the token is never in an agent's process or shell.

A refusal because Fable is spent never reaches a chat (ADR 0095): the same request goes again at once
on the stand-in, and a site studio's relay also goes by what the operator's console knows of Fable.

  claude-relay.py <port> <oauth.env> <model-override file> <console-model file>
"""
import hashlib
import http.client
import json
import os
import re
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOGIN_ENV, OVERRIDE, OWN_FILE = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
UPSTREAM = os.environ.get("RELAY_UPSTREAM", "api.anthropic.com")
CONN = http.client.HTTPSConnection
if UPSTREAM.startswith("http://"):
    UPSTREAM, CONN = UPSTREAM[7:], http.client.HTTPConnection
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length"}
_CACHE = {"tok": (None, ""), "model": (None, ""), "own": (None, ""), "shared": (None, "")}
# The model that stands in when the console's own is refused as spent, and, for a site studio, the
# operator's console's model-override: the sign-in is the same one, so what is spent there is spent here.
STAND_IN = re.sub(r"[^A-Za-z0-9._-]", "", os.environ.get("RELAY_STAND_IN", ""))
SHARED = os.environ.get("RELAY_SHARED_OVERRIDE", "")
SPENT_HOLD = 600  # seconds the stand-in answers after a refusal before the console's own is asked again
_SPENT = {"tok": "", "until": 0.0}
_LOCK = threading.Lock()


def _read(key, path, parse):
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return ""
    with _LOCK:
        if _CACHE[key][0] == stamp:
            return _CACHE[key][1]
    try:
        with open(path, encoding="utf-8") as f:
            val = parse(f.read())
    except OSError:
        return _CACHE[key][1]
    if key == "tok" and not val:
        return _CACHE[key][1]  # a sign-in file caught half written: the last one, read again next time
    with _LOCK:
        was = _CACHE[key][1]
        _CACHE[key] = (stamp, val)
    if val != was:
        shown = hashlib.sha256(val.encode()).hexdigest()[:12] if key == "tok" and val else val
        print(f"{key} in force now: {shown or '(none)'}", file=sys.stderr, flush=True)
    return val


def token():
    def parse(text):
        m = re.search(r"^\s*(?:export\s+)?CLAUDE_CODE_OAUTH_TOKEN=['\"]?([^'\"\s]+)", text, re.M)
        return m.group(1) if m else ""
    return _read("tok", LOGIN_ENV, parse)


def _name(text):
    return re.sub(r"[^A-Za-z0-9._-]", "", text.strip()[:80])


def model_in_force():
    return _read("model", OVERRIDE, _name) or (_read("shared", SHARED, _name) if SHARED else "")


def own_model():
    """The console's own model: its console-model file, else the unit's CC_MODEL (RELAY_OWN_MODEL), the
    same order the launcher uses. A site studio has no such file (ADR 0079)."""
    return _read("own", OWN_FILE, _name) or _name(os.environ.get("RELAY_OWN_MODEL", ""))


def spent(tok):
    """Was the console's own model refused as spent on this sign-in in the last ten minutes?"""
    return bool(tok) and _SPENT["tok"] == tok and time.time() < _SPENT["until"]


def refused_as_spent(r):
    """A 429 that says the allowance is used up, by its header and not its words, which change with the
    CLI. A 429 for asking too fast has no such header and goes back to the agent, which waits and asks again."""
    return r.status == 429 and (r.getheader("anthropic-ratelimit-unified-status") or "").lower() == "rejected"


def on_stand_in(body):
    """The same request on the stand-in, when it was going to the console's own model; else None."""
    if not STAND_IN or not body or b'"model"' not in body:
        return None
    try:
        d = json.loads(body)
    except ValueError:
        return None
    if not isinstance(d, dict) or d.get("model") != own_model() or d["model"] == STAND_IN:
        return None
    d["model"] = STAND_IN
    return json.dumps(d, separators=(",", ":")).encode()


def _family(m):
    """claude-opus-5-6 -> claude-opus: the model without its version (and any date after it)."""
    return re.sub(r"(-\d+)+$", "", m)


# The two models the console runs, one standing in for the other. Which of them a request names was
# settled when its chat or helper started; which of them answers is settled here, at each request.
PAIR = ("claude-fable", "claude-opus")


def rewrite(body, headers):
    """The model in force, in a JSON request for either model of the pair or for the console's own; else
    the body as it came. So a chat started on Opus, or a helper asked for by that name, runs on Fable
    while Fable has any left (ADR 0092; Zac, 2026-12-28: "we only use opus when fable is exhausted"), and
    an earlier version of either goes on the newest (ADR 0080), with no restart and nothing typed."""
    want, own = model_in_force(), own_model()
    if not own or not body or headers.get("content-encoding") or b'"model"' not in body:
        return body
    target = want or own
    try:
        d = json.loads(body)
    except ValueError:
        return body
    m = d.get("model") if isinstance(d, dict) else None
    if not isinstance(m, str) or m == target or _family(m) not in PAIR + (_family(own),):
        return body
    d["model"] = target
    return json.dumps(d, separators=(",", ":")).encode()


class Relay(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _go(self):
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n) if n else b""
        heads = {k.lower(): v for k, v in self.headers.items() if k.lower() not in HOP}
        if self.path.startswith("/v1/messages"):
            body = rewrite(body, heads)
        tok = token()
        other = on_stand_in(body) if self.path.startswith("/v1/messages") else None
        if other and spent(tok):
            body, other = other, None
        if tok:
            heads.pop("x-api-key", None)
            heads["authorization"] = "Bearer " + tok
        heads["host"] = UPSTREAM
        if body or self.command in ("POST", "PUT", "PATCH"):
            heads["content-length"] = str(len(body))
        up, started = CONN(UPSTREAM, timeout=900), False
        try:
            up.request(self.command, self.path, body=body or None, headers=heads)
            r = up.getresponse()
            if other and refused_as_spent(r):
                # Asked again on the stand-in before the agent hears of it. If that is spent too, the
                # agent is given the first refusal, which is the one the console knows how to act on.
                # Anything passing (asked too fast, no connection) goes back as itself: the agent waits
                # and asks again, where a refusal as spent would have stopped its chat.
                second = CONN(UPSTREAM, timeout=900)
                try:
                    second.request(self.command, self.path, body=other, headers=dict(heads, **{"content-length": str(len(other))}))
                    r2 = second.getresponse()
                except (OSError, http.client.HTTPException):
                    second.close()
                    raise
                if not refused_as_spent(r2):
                    up.close()
                    up, r = second, r2
                    if r2.status == 200:
                        _SPENT.update(tok=tok, until=time.time() + SPENT_HOLD)
                        print(f"{own_model()} refused as spent: {STAND_IN} answers", file=sys.stderr, flush=True)
                else:
                    second.close()
            self.send_response_only(r.status, r.reason)
            for k, v in r.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            length = r.getheader("content-length")
            if length is not None:
                self.send_header("Content-Length", length)
            else:
                self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            started, sent = True, 0
            while True:
                chunk = r.read1(65536)
                if not chunk:
                    if length is not None and sent < int(length):
                        self.close_connection = True  # cut short by upstream: the agent sees the end
                    break
                sent += len(chunk)
                if length is None:
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                else:
                    self.wfile.write(chunk)
                self.wfile.flush()
            if length is None:
                self.wfile.write(b"0\r\n\r\n")
        except (OSError, http.client.HTTPException) as e:
            if started:
                self.close_connection = True  # cut mid-answer: the agent sees the stream end and retries
                return
            try:
                msg = json.dumps({"type": "error", "error": {"type": "api_error", "message": "relay: " + str(e)[:200]}}).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
            except OSError:
                self.close_connection = True
        finally:
            up.close()

    do_GET = do_HEAD = do_OPTIONS = do_POST = do_PUT = do_PATCH = do_DELETE = _go


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256


if __name__ == "__main__":
    socketserver.TCPServer.allow_reuse_address = True
    Server(("127.0.0.1", PORT), Relay).serve_forever()
