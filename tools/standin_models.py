#!/usr/bin/env python3
"""Stand-in model servers, so that Google's and OpenAI's own programs can be run for real without an account.

It speaks just enough of the Gemini API (`models/<m>:streamGenerateContent`) and of OpenAI's Responses API
(`/v1/responses`) for `agy` and `codex` to hold a conversation, and answers by what the last message says:

  RUN <command>     asks for that command to be run, then says "Done: <what it printed>"
  OUT <command>     the same, asked for outside the program's sandbox
  WRITE <path>      asks for a small file to be written (Gemini only: ChatGPT does it with a patch)
  BACK <command>    the same command left running in the background (Gemini only)
  HELP <words>      gives those words to a helper agent
  SLOW <n>          writes n words, five a second: a turn long enough to stop or to add to
  LIMIT             refuses, as when a plan's allowance is used up
  BROKEN            refuses, as when the maker's servers are down
  LAST              repeats the message before this one: proof that a resumed chat still knows it
  anything else     "You said: <the message>"

    standin_models.py [port]        every request is one line in $STANDIN_LOG, when that is set

With $STANDIN_AUTH, a file of JSON, it takes only the sign-ins named there, as the makers do: "gemini" and "key"
(API keys), "access" (what a ChatGPT plan's requests must carry now) and "refresh" (what buys the next one; each
is good once). A plan's program also finds its account, its use and its renewal (/oauth/token) here.

The file $STANDIN_FULL names models whose allowance is used up, one part of a name a line ("neon"): every request
for one of them is refused until its line is gone, and the others go on answering.
"""
import base64
import json
import os
import re
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = os.environ.get("STANDIN_LOG", "")
FULL = os.environ.get("STANDIN_FULL", "")
AUTH = os.environ.get("STANDIN_AUTH", "")


def signins():
    try:
        with open(AUTH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def jwt(n, lasts=3600):
    b = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")  # noqa: E731
    return ".".join((b({"alg": "none"}), b({"exp": int(time.time()) + lasts, "n": n, "email": "owner@example.com", "https://api.openai.com/auth": {
        "chatgpt_plan_type": "plus", "chatgpt_account_id": "acc-1", "chatgpt_user_id": "u-1"}}), b("stand-in")))


def spent(model):
    try:
        with open(FULL, encoding="utf-8") as f:
            return any(part in model for part in f.read().split())
    except OSError:
        return False


def note(**kw):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw) + "\n")


def strip(text):
    """The person's own words: both programs wrap a message in notes of their own (<...>...</...>)."""
    m = re.search(r"<SYSTEM_MESSAGE>\s*\[Message\][^\n]*? sender=(\S+)[^\n]*? content=(.*?)\s*</SYSTEM_MESSAGE>", text, re.S)
    if m:  # between agents: a helper's task, or the program's word that a helper or a command has ended
        return "a report" if m[1] == "system" or "/task-" in m[1] else m[2]
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, re.S)
    return (m.group(1) if m else text).strip()


def plan(said, result):
    """What to answer: (kind, value)."""
    now = said[-1] if said else ""
    if result is not None:
        return "say", "Done: " + result.strip()[:400]
    for word, kind in (("RUN ", "run"), ("OUT ", "out"), ("WRITE ", "write"), ("BACK ", "back"), ("HELP ", "help")):
        if now.startswith(word):
            return kind, now[len(word):].strip()
    if now.startswith("SLOW"):
        n = int(re.sub(r"\D", "", now) or 50)
        return "slow", n
    if now == "LIMIT":
        return "limit", ""
    if now == "BROKEN":
        return "broken", ""
    if now == "LAST":
        return "say", "Before this you said: " + (said[-2] if len(said) > 1 else "nothing")
    return "say", "You said: " + now


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def ev(self, obj, name=None):
        self.wfile.write(((("event: %s\n" % name) if name else "") + "data: " + json.dumps(obj) + "\n\n").encode())
        self.wfile.flush()

    def body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            raw = b""
            while True:
                n = int(self.rfile.readline().strip() or b"0", 16)
                raw += self.rfile.read(n)
                self.rfile.readline()
                if not n:
                    break
        else:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
        if self.headers.get("Content-Encoding") == "zstd":  # Codex on a ChatGPT plan
            import subprocess
            raw = subprocess.run(["zstd", "-dcq"], input=raw, capture_output=True, check=True).stdout
        try:
            return json.loads(raw or b"{}")
        except ValueError:
            return {}

    def known(self):
        """Whether the request carries the sign-in $STANDIN_AUTH asks for; the refusal is sent when it does not."""
        if not AUTH or self.path.startswith("/oauth/"):
            return True
        a, h = signins(), self.headers
        if "/v1beta/" in self.path:
            ok = h.get("x-goog-api-key") == a.get("gemini")
        elif self.path.startswith("/backend-api/ps/mcp"):
            ok = True
        elif self.path.startswith("/backend-api/"):
            ok = h.get("authorization") == "Bearer %s" % a.get("access") and h.get("chatgpt-account-id") == "acc-1"
        else:
            ok = h.get("authorization") == "Bearer %s" % a.get("key")
        if not ok:
            note(refused=self.path, sent=[h.get("x-goog-api-key"), h.get("authorization")])
            self.send(401, {"error": {"code": 401, "message": "that is not a sign-in I know", "status": "UNAUTHENTICATED"}})
        return ok

    def do_GET(self):
        note(get=self.path)
        if not self.known():
            return None
        if "websocket" in (self.headers.get("upgrade") or "").lower():
            note(socket=self.path)
            return self.send(404, {"error": {"code": 404, "message": "not here"}})
        if self.path.startswith("/backend-api/wham/accounts/check"):
            return self.send(200, {"accounts": [{"id": "acc-1", "workspace_backend_origin": signins().get("origin") or "NO_CONSTRAINT", "account_routing_override": "NO_CONSTRAINT"}], "account_ordering": ["acc-1"]})
        if self.path.startswith("/backend-api/wham/usage"):
            w = {"used_percent": 12, "limit_window_seconds": 18000, "reset_after_seconds": 3600, "reset_at": int(time.time()) + 3600}
            return self.send(200, {"plan_type": "plus", "rate_limit": {"allowed": True, "limit_reached": False, "primary_window": w, "secondary_window": None}})
        if "/models" in self.path and "beta" in self.path:
            return self.send(200, {"models": [{"name": "models/gemini-stand-in", "displayName": "Stand-in",
                                               "supportedGenerationMethods": ["generateContent"]}]})
        if self.path.split("?")[0].endswith("/models"):
            return self.send(200, {"object": "list", "data": [{"id": "gpt-stand-in", "object": "model"}], "models": []})
        self.send(404, {"error": {"code": 404, "message": "not here", "status": "NOT_FOUND"}})

    def do_POST(self):
        b = self.body()
        if not self.known():
            return None
        if self.path == "/oauth/token":
            a = signins()
            if b.get("refresh_token") != a.get("refresh"):
                note(renewal="refused")
                return self.send(400, {"error": {"code": "refresh_token_reused", "message": "that one was used"}})
            n = a.get("n", 0) + 1
            a.update(n=n, access=jwt(n), refresh="refresh-%d" % n)
            with open(AUTH, "w", encoding="utf-8") as f:
                json.dump(a, f)
            note(renewal=n)
            return self.send(200, {"id_token": a["access"], "access_token": a["access"], "refresh_token": a["refresh"]})
        try:
            if "GenerateContent" in self.path or "generateContent" in self.path:
                return self.gemini(b)
            if self.path.split("?")[0].endswith("/responses"):
                return self.openai(b)
            note(post=self.path, body=b)
            self.send(200, {})
        except (BrokenPipeError, ConnectionResetError):
            note(gone=self.path)

    # --- the Gemini API ---
    def gemini(self, b):
        said, result = [], None
        for c in b.get("contents", []):
            if c.get("role") == "model":
                said.append(None)
            for p in c.get("parts", []):
                if "stopped due to server restart" in p.get("text", ""):
                    continue  # Google's own notice on a conversation that was closed and opened again
                if c.get("role") == "user" and p.get("text"):
                    said.append(strip(p["text"]))
                    result = None
                if p.get("functionResponse"):
                    r = p["functionResponse"].get("response") or {}
                    result = r.get("output") or r.get("result") or json.dumps(r)
        new = said[len(said) - said[::-1].index(None):] if None in said else said
        said = [t for t in said if t]
        if new and new[-1] == "a report" and [t for t in new if t != "a report"]:  # a report that came with the person's words: answer them
            said.append([t for t in new if t != "a report"][-1])
        tools = [d.get("name") for t in b.get("tools", []) for d in t.get("functionDeclarations", [])]
        note(api="gemini", path=self.path, said=said[-2:], result=result, tools=tools, key=bool(self.headers.get("x-goog-api-key")),
             system=json.dumps(b.get("systemInstruction") or {})[-4000:])
        kind, v = plan(said, result if isinstance(result, str) or result is None else json.dumps(result))
        if spent(self.path):
            kind = "limit"
        if kind in ("limit", "broken"):
            code, status, words = (429, "RESOURCE_EXHAUSTED", "You exceeded your current quota, please check your plan and billing details.") \
                if kind == "limit" else (503, "UNAVAILABLE", "The model is overloaded. Please try again later.")
            return self.send(code, {"error": {"code": code, "message": words, "status": status}})
        use = {"promptTokenCount": 100, "candidatesTokenCount": 20, "totalTokenCount": 120}
        out = lambda parts, end=False: {"candidates": [{"index": 0, "content": {"role": "model", "parts": parts},
                                        **({"finishReason": "STOP"} if end else {})}], "usageMetadata": use, "modelVersion": "stand-in",
                                        "responseId": uuid.uuid4().hex}
        if kind == "run":
            parts = [{"functionCall": {"name": "run_command", "args": {"CommandLine": v, "WaitMsBeforeAsync": 60000, "toolSummary": "Run the stand-in's command"}}}]
        elif kind == "out":
            parts = [{"functionCall": {"name": "run_command", "args": {"CommandLine": v, "WaitMsBeforeAsync": 60000, "BypassSandbox": True, "toolSummary": "Outside the sandbox"}}}]
        elif kind == "back":
            parts = [{"functionCall": {"name": "run_command", "args": {"CommandLine": v, "WaitMsBeforeAsync": 500, "toolSummary": "Left running"}}}]
        elif kind == "help":
            parts = [{"functionCall": {"name": "invoke_subagent", "args": {"Prompt": v, "Role": "Checker", "TypeName": "self"}}}]
        elif kind == "write":
            parts = [{"functionCall": {"name": "write_file", "args": {"Path": v, "Content": "one\ntwo\n", "Overwrite": True}}}]
        else:
            parts = [{"text": v if kind == "say" else ""}]
        if "stream" not in self.path:
            return self.send(200, out(parts, True))
        self.stream()
        if kind == "slow":
            for i in range(v):
                self.ev(out([{"text": "word%d " % i}]))
                time.sleep(0.2)
            parts = [{"text": "end."}]
        self.ev(out(parts, True))

    # --- OpenAI's Responses API ---
    def openai(self, b):
        said, result = [], None
        for i in b.get("input", []) if isinstance(b.get("input"), list) else []:
            if i.get("type") == "message" and i.get("role") == "user":
                t = " ".join(p.get("text", "") for p in i.get("content", []) if isinstance(p, dict))
                if not t.lstrip().startswith(("<", "# AGENTS.md")):
                    said.append(t.strip())
                    result = None
            elif i.get("type") == "agent_message":  # to a helper its task, to the chat a helper's report
                said.append(" ".join(p.get("encrypted_content") or "" for p in i.get("content", [])).strip() or "a report")
                result = None
            elif i.get("type") in ("function_call_output", "custom_tool_call_output"):
                o = i.get("output")
                result = o if isinstance(o, str) else json.dumps(o)
        tools = [t.get("name") or t.get("type") for t in b.get("tools", [])]
        note(api="openai", path=self.path, said=said[-2:], result=result, tools=tools, model=b.get("model"), key=bool(self.headers.get("authorization")),
             effort=(b.get("reasoning") or {}).get("effort"), system=str(b.get("instructions") or "")[-600:],
             extra=[p.get("text", "")[:3000] for i in b.get("input", []) if isinstance(i, dict) and i.get("role") in ("developer", "user", "assistant") for p in i.get("content", []) if isinstance(p, dict)][:6])
        if not said:
            note(odd=[i for i in b.get("input", []) if isinstance(i, dict) and i.get("type") != "additional_tools" and i.get("role") not in ("developer", "user")])
        kind, v = plan(said, result)
        if "You are judging one planned coding-agent action" in json.dumps(b)[:20000]:  # Codex's own reviewer, on a command that asks to leave the sandbox
            no = "forbidden-by-the-stand-in" in json.dumps(b.get("input"))[-1500:]
            kind, v = "say", json.dumps({"risk_level": "critical" if no else "low", "user_authorization": "low" if no else "high", "outcome": "deny" if no else "allow",
                                         "rationale": "The stand-in says " + ("no." if no else "yes.")})
        if kind == "limit" or spent(str(b.get("model"))):
            return self.send(429, {"error": {"type": "usage_limit_reached", "message": "The usage limit has been reached", "plan_type": "plus",
                                             "resets_at": int(time.time()) + 3600}})
        if kind == "broken":
            return self.send(503, {"error": {"type": "server_error", "message": "The server is overloaded"}})
        rid, use = "resp_" + uuid.uuid4().hex, {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
        self.stream()
        self.ev({"type": "response.created", "response": {"id": rid}}, "response.created")
        if kind == "help":
            item = {"type": "function_call", "id": "fc_" + uuid.uuid4().hex, "call_id": "call_" + uuid.uuid4().hex[:12], "namespace": "collaboration",
                    "name": "spawn_agent", "arguments": json.dumps({"task_name": "checker", "message": v, "fork_turns": "none"})}
        elif kind in ("run", "write", "out"):
            name = next((n for n in ("exec_command", "shell_command", "shell") if n in tools), "exec_command")
            cmd = v if kind != "write" else "printf 'one\\ntwo\\n' > " + v
            args = {"cmd": cmd} if name == "exec_command" else {"command": cmd if name == "shell_command" else ["bash", "-lc", cmd]}
            if kind == "out":
                args.update(sandbox_permissions="require_escalated", justification="It needs to leave the sandbox")
            item = {"type": "function_call", "id": "fc_" + uuid.uuid4().hex, "call_id": "call_" + uuid.uuid4().hex[:12],
                    "name": name, "arguments": json.dumps(args)}
        else:
            text = v if kind == "say" else ""
            mid = "msg_" + uuid.uuid4().hex
            self.ev({"type": "response.output_item.added", "output_index": 0, "item": {"type": "message", "id": mid, "role": "assistant", "content": []}}, "response.output_item.added")
            for i in range(v if kind == "slow" else 0):
                text += "word%d " % i
                self.ev({"type": "response.output_text.delta", "item_id": mid, "output_index": 0, "content_index": 0, "delta": "word%d " % i}, "response.output_text.delta")
                time.sleep(0.2)
            item = {"type": "message", "id": mid, "role": "assistant", "content": [{"type": "output_text", "text": text or "end."}]}
        self.ev({"type": "response.output_item.done", "output_index": 0, "item": item}, "response.output_item.done")
        self.ev({"type": "response.completed", "response": {"id": rid, "usage": use}}, "response.completed")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8099), H).serve_forever()
