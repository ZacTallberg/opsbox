#!/usr/bin/env python3
"""The relay to Claude (ADR 0076) against a fake upstream: it puts in the sign-in in force at each
request, a swap reaches the next request with nothing started again, it puts the stand-in model in for
the console's own and for nothing else, a stream comes through whole, and a dead upstream is a clean 502.

  test_claude_relay.py <claude-relay.py>
"""
import http.client
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

RELAY = sys.argv[1]
seen = []
refuse = {}  # model -> the headers its 429 carries


class Up(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        seen.append((dict((k.lower(), v) for k, v in self.headers.items()), body))
        if json.loads(body)["model"] in refuse:
            out = b'{"type":"error","error":{"type":"rate_limit_error","message":"spent"}}'
            self.send_response(429)
            for k, v in refuse[json.loads(body)["model"]].items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for part in (b"event: a\ndata: 1\n\n", b"event: b\ndata: 2\n\n"):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def put(path, text):
    tmp = path + ".new"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def ask(port, model, auth="Bearer sk-ant-oat01-console-relay"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("POST", "/v1/messages?beta=true", body=json.dumps({"model": model, "stream": True}),
              headers={"authorization": auth, "x-api-key": "stale", "content-type": "application/json"})
    r = c.getresponse()
    out = (r.status, r.read())
    c.close()
    return out


fails = []


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


d = tempfile.mkdtemp()
login, over, own = (os.path.join(d, n) for n in ("oauth.env", "model-override", "console-model"))
put(login, "CLAUDE_CODE_OAUTH_TOKEN=tok-first\n")
put(own, "claude-opus-5-5\n")
put(over, "")
up_port, port = free_port(), free_port()
srv = http.server.ThreadingHTTPServer(("127.0.0.1", up_port), Up)
threading.Thread(target=srv.serve_forever, daemon=True).start()
env = dict(os.environ, RELAY_UPSTREAM=f"http://127.0.0.1:{up_port}", RELAY_OWN_MODEL="claude-opus-5-5")
p = subprocess.Popen([sys.executable, "-I", RELAY, str(port), login, over, own], env=env,
                     stderr=subprocess.PIPE, text=True)
try:
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    status, body = ask(port, "claude-opus-5-5")
    h, b = seen[-1]
    check("the sign-in in force is the one sent", h.get("authorization") == "Bearer tok-first")
    check("the agent's own key is not sent", "x-api-key" not in h)
    check("no stand-in set: the model goes as asked", json.loads(b)["model"] == "claude-opus-5-5")
    check("the stream comes through whole", status == 200 and body == b"event: a\ndata: 1\n\nevent: b\ndata: 2\n\n")

    put(login, "CLAUDE_CODE_OAUTH_TOKEN='tok-second-longer'\n")
    put(over, "claude-fable-5-2\n")
    ask(port, "claude-opus-5-5")
    h, b = seen[-1]
    check("a swap of sign-in reaches the next request", h.get("authorization") == "Bearer tok-second-longer")
    check("the stand-in goes in for the console's model", json.loads(b)["model"] == "claude-fable-5-2")
    ask(port, "claude-haiku-5-5")
    check("a model the agent chose itself is left alone", json.loads(seen[-1][1])["model"] == "claude-haiku-5-5")
    put(own, "claude-opus-5-6\n")
    ask(port, "claude-opus-5-5")
    check("an earlier version of the console's model takes the stand-in too", json.loads(seen[-1][1])["model"] == "claude-fable-5-2")
    put(over, "")
    ask(port, "claude-opus-5-5")
    check("an earlier version of the console's model goes on the console's model", json.loads(seen[-1][1])["model"] == "claude-opus-5-6")
    ask(port, "claude-opus-5-6")
    check("the console's model itself goes as asked", json.loads(seen[-1][1])["model"] == "claude-opus-5-6")
    put(own, "claude-fable-5-2\n")
    for asked in ("claude-opus-5-6", "claude-opus-5-5", "claude-fable-5-2"):
        ask(port, asked)
        check("Fable first: a request for %s is answered by Fable" % asked, json.loads(seen[-1][1])["model"] == "claude-fable-5-2")
    ask(port, "claude-haiku-5-5")
    check("Fable first: another model is left alone", json.loads(seen[-1][1])["model"] == "claude-haiku-5-5")
    put(over, "claude-opus-5-6\n")
    ask(port, "claude-fable-5-2")
    check("Fable spent: a request for it is answered by Opus", json.loads(seen[-1][1])["model"] == "claude-opus-5-6")
    put(own, "claude-opus-5-5\n")
    put(over, "claude-fable-5-2\n")

    with open(login, "w") as f:
        f.write("CLAUDE_CODE_OAUTH")
    ask(port, "claude-opus-5-5")
    check("a sign-in file caught half written keeps the last sign-in", seen[-1][0].get("authorization") == "Bearer tok-second-longer")

    os.remove(own)
    put(login, "CLAUDE_CODE_OAUTH_TOKEN='tok-second-longer'\n")
    ask(port, "claude-opus-5-5")
    check("a studio's relay (no console-model file) swaps its unit's model", json.loads(seen[-1][1])["model"] == "claude-fable-5-2")

    put(over, "")
    ask(port, "claude-opus-5-5")
    check("the stand-in taken out reaches the next request", json.loads(seen[-1][1])["model"] == "claude-opus-5-5")

    # A studio's relay with a stand-in, as bring-up writes it (ADR 0095). The refusal's header is the
    # one Fable's real refusal carried on 2026-12-30.
    SPENT = {"anthropic-ratelimit-unified-status": "rejected", "retry-after": "267254"}
    shared, port2 = os.path.join(d, "console-override"), free_port()
    q = subprocess.Popen([sys.executable, "-I", RELAY, str(port2), login, over, own], stderr=subprocess.DEVNULL,
                         env=dict(env, RELAY_OWN_MODEL="claude-fable-5-2", RELAY_STAND_IN="claude-opus-5-6",
                                  RELAY_SHARED_OVERRIDE=shared))
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port2), 0.2).close()
                break
            except OSError:
                time.sleep(0.05)

        def models(n):
            return [json.loads(b)["model"] for _, b in seen[n:]]
        refuse["claude-fable-5-2"] = {"retry-after": "1"}
        n = len(seen)
        status, _ = ask(port2, "claude-fable-5-2")
        check("asked too fast is not spent: the agent gets the 429", status == 429 and models(n) == ["claude-fable-5-2"])
        refuse.update({"claude-fable-5-2": SPENT, "claude-opus-5-6": SPENT})
        n = len(seen)
        status, body = ask(port2, "claude-fable-5-2")
        check("both spent: the agent gets the refusal whole", status == 429 and b"spent" in body and len(models(n)) == 2)
        refuse["claude-opus-5-6"] = {"retry-after": "7"}
        c = http.client.HTTPConnection("127.0.0.1", port2, timeout=10)
        c.request("POST", "/v1/messages", body=json.dumps({"model": "claude-fable-5-2"}))
        r = c.getresponse()
        check("Fable spent and Opus asked too fast: the agent is told to wait, not that all is spent",
              r.status == 429 and r.getheader("retry-after") == "7" and not r.getheader("anthropic-ratelimit-unified-status"))
        c.close()
        del refuse["claude-opus-5-6"]
        n = len(seen)
        status, body = ask(port2, "claude-fable-5-2")
        check("Fable spent in the middle of a chat: Opus answers the same request and no refusal is seen",
              status == 200 and body.endswith(b"data: 2\n\n") and models(n) == ["claude-fable-5-2", "claude-opus-5-6"])
        n = len(seen)
        ask(port2, "claude-fable-5-2")
        check("the next request goes straight to Opus", models(n) == ["claude-opus-5-6"])
        refuse.clear()
        put(login, "CLAUDE_CODE_OAUTH_TOKEN=tok-second-and-third\n")
        n = len(seen)
        ask(port2, "claude-fable-5-2")
        check("another sign-in has Fable asked again", models(n) == ["claude-fable-5-2"])
        put(shared, "claude-opus-5-6\n")
        n = len(seen)
        ask(port2, "claude-fable-5-2")
        check("the console knows Fable is spent: the studio goes to Opus unasked", models(n) == ["claude-opus-5-6"])
        os.remove(shared)
        n = len(seen)
        ask(port2, "claude-fable-5-2")
        check("the console has Fable back: so has the studio", models(n) == ["claude-fable-5-2"])
    finally:
        q.terminate()
        q.wait(5)

    srv.shutdown()
    srv.server_close()
    status, body = ask(port, "claude-opus-5-5")
    check("upstream down is a 502 the agent retries", status == 502 and json.loads(body)["error"]["type"] == "api_error")
finally:
    p.terminate()
    err = p.communicate(timeout=5)[1]
check("the journal names no token", "tok-first" not in err and "tok-second" not in err)
sys.exit(1 if fails else 0)
