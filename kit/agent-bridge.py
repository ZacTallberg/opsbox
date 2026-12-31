#!/usr/bin/env python3
"""Gemini or ChatGPT in the console's chats (docs/ADR/K017).

The console was written around one program, Claude Code: it starts it in a tmux window, types into it, reads
its screen, and reads the record it keeps of each chat. This stands in that program's place when the owner's
agent is another one. It is started with the same arguments, runs the maker's own program behind it (Google's
`agy acp`, OpenAI's `codex app-server`; both talk JSON lines on standard input and output), draws the screen
the console reads, and keeps the same kind of record, so everything the console does with a chat works.

  agent-gemini  / agent-chatgpt      the two names it is installed under; the name says whose agent it runs
  --session-id <id> | --resume <id>  a new chat, or one to go on with
  -p <words>                         one question, one answer, nothing kept (names, notices, "does it answer")

It holds no key and no sign-in, and sends nothing anywhere itself: the maker's program does that. Where this
box's relay holds the sign-in (kit/agent-relay.py, docs/ADR/K021) the program is given that address and a
placeholder; where it does not, the program uses the sign-in in the agent account's own home.
"""
import codecs
import collections
import datetime
import difflib
import fcntl
import json
import os
import queue
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import traceback
import tty
import unicodedata
import uuid

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".local", "state", "opsbox-agent")
QUIET = int(os.environ.get("OPSBOX_AGENT_QUIET") or 900)  # seconds without a word from the maker's program before a turn is given up
RULE = "─"
LEVELS = ("minimal", "low", "medium", "high", "xhigh", "max")


RELAY = os.environ.get("OPSBOX_AGENT_RELAY") or "/etc/opsbox/agent-relay.json"  # written by root, no secret in it


def relayed(name):
    """How this box's relay holds this maker's sign-in ({"kind", "port"}), or {} when it does not."""
    try:
        with open(RELAY, encoding="utf-8") as f:
            d = json.load(f)[name]
        return {"kind": d["kind"], "port": int(d["port"])} if d.get("held") else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


# --- small things ---------------------------------------------------------------------------------
def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def short(model):
    """The one word a model is called by. The console works it out by the same rule (_short in console_api.py)
    and looks for "Set model to <that word>" on this screen."""
    m = re.match(r"(?:claude-|gemini-|gpt-)?(?:[\d.]+-)?([a-z]+)", model or "")
    return m.group(1).capitalize() if m else (model or "the model")


def width(s):
    n = 0
    for c in s:
        if unicodedata.combining(c) or unicodedata.category(c) in ("Cc", "Cf"):
            continue
        n += 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
    return n


def clean(s):
    """Text as it may be drawn: no escape sequences and no control characters, so that nothing an agent or
    a file says can move the cursor or draw a screen of its own."""
    s = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b.", "", s or "")
    s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    return "".join(c for c in s if c == "\n" or (ord(c) >= 32 and not 127 <= ord(c) < 160))


def wrap(line, cols):
    """One line in pieces no wider than `cols`, broken at a space where there is one."""
    out = []
    while True:
        at = fits(line, cols)
        if at == len(line):
            return out + [line]
        cut = line.rfind(" ", 1, at)
        cut = cut if cut > cols // 2 else max(at, 1)
        out.append(line[:cut])
        line = line[cut:].lstrip(" ")


def fits(line, cols):
    """How many of the line's characters go into `cols`. It looks no further than that: a line may be a megabyte."""
    n = 0
    for i, c in enumerate(line):
        n += width(c)
        if n > cols:
            return i
    return len(line)


def clip(line, cols):
    return line if fits(line, cols) == len(line) else line[:fits(line, cols - 1)] + "…"


def one_line(s, n=200):
    s = " ".join(clean(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def took(s):
    s = int(s)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return (f"{h}h {m}m {s}s" if h else f"{m}m {s}s" if m else f"{s}s")


def words_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        content = [content]
    return "".join(p.get("text", "") for p in content or [] if isinstance(p, dict))


def patch(old, new):
    """What changed between two texts, as the pieces the console's page draws."""
    out = []
    a, b = (old or "").splitlines(), (new or "").splitlines()
    # What is the same before and after the change is left out first: comparing is slow, and a file may be long.
    top, most = 0, min(len(a), len(b))
    while top < most and a[top] == b[top]:
        top += 1
    end = 0
    while end < most - top and a[-1 - end] == b[-1 - end]:
        end += 1
    if top == len(a) == len(b):
        return out
    top, end = max(0, top - 3), max(0, end - 3)
    a, b = a[top:len(a) - end], b[top:len(b) - end]
    groups = difflib.SequenceMatcher(None, a, b, autojunk=len(a) + len(b) > 1000).get_grouped_opcodes(3) if len(a) + len(b) < 3000 else \
        [[("replace", 0, len(a), 0, len(b))]]
    for g in groups:
        lines = []
        for op, i1, i2, j1, j2 in g:
            if op == "equal":
                lines += [" " + x for x in a[i1:i2]]
            else:
                lines += ["-" + x for x in a[i1:i2]] + ["+" + x for x in b[j1:j2]]
        out.append({"oldStart": top + g[0][1] + 1, "oldLines": g[-1][2] - g[0][1], "newStart": top + g[0][3] + 1,
                    "newLines": g[-1][4] - g[0][3], "lines": lines})
    return out


def unified(diff):
    """The same, from a change written as a unified diff."""
    out = []
    for l in (diff or "").splitlines():
        m = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", l)
        if m:
            out.append({"oldStart": int(m[1]), "oldLines": int(m[2] or 1), "newStart": int(m[3]), "newLines": int(m[4] or 1), "lines": []})
        elif out and l[:1] in (" ", "+", "-") and not l.startswith(("--- ", "+++ ")):
            out[-1]["lines"].append(l)
    return out


# --- the record of a chat ---------------------------------------------------------------------------
class Record:
    """One chat's record, or one helper's, in the rows the console reads. Each row is one write to a file
    opened for appending, so a reader never meets half of one."""

    def __init__(self, path, conv, cwd, agent=""):
        self.path, self.conv, self.cwd, self.agent, self.last = path, conv, cwd, agent, None
        self.claudes = False  # its last words came while the chat was Claude's, which writes this file itself
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            with open(path, "rb") as f:
                f.seek(max(0, os.path.getsize(path) - 200000))
                for l in f.read().split(b"\n"):
                    try:
                        o = json.loads(l)
                        self.last = o.get("uuid") or self.last
                        if o.get("type") in ("user", "assistant"):
                            self.claudes = o.get("version") != "opsbox-bridge"
                    except (ValueError, AttributeError):
                        pass
        except OSError:
            pass

    def row(self, kind, **more):
        o = {"parentUuid": self.last, "isSidechain": bool(self.agent), "type": kind, "uuid": str(uuid.uuid4()), "timestamp": now_iso(),
             "sessionId": self.conv, "cwd": self.cwd, "userType": "external", "version": "opsbox-bridge", **more}
        if self.agent:
            o["agentId"] = self.agent
        self.last = o["uuid"]
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            # No space after a colon, as Claude Code writes its own: search picks rows by `"type":"user"`.
            os.write(fd, (json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", "replace"))
        finally:
            os.close(fd)

    def user(self, text):
        self.row("user", message={"role": "user", "content": text})

    def added(self, text):
        self.row("attachment", attachment={"type": "queued_command", "commandMode": "prompt", "prompt": text})

    def assistant(self, blocks, model, stop, usage=None, **more):
        self.row("assistant", message={"id": "msg_" + uuid.uuid4().hex[:24], "type": "message", "role": "assistant", "model": model or "unknown",
                                       "content": blocks, "stop_reason": stop, "stop_sequence": None,
                                       "usage": usage or {"input_tokens": 0, "output_tokens": 0}}, **more)

    def text(self, text, model, end, usage=None):
        self.assistant([{"type": "text", "text": text}], model, "end_turn" if end else "tool_use", usage)

    def tool(self, tid, name, inp, model):
        self.assistant([{"type": "tool_use", "id": tid, "name": name, "input": inp}], model, "tool_use")

    def result(self, tid, text, bad=False, extra=None):
        more = {"toolUseResult": extra} if extra else {}
        self.row("user", message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": text[:200000], "is_error": bool(bad)}]}, **more)

    def failed(self, words, kind):
        self.row("assistant", isApiErrorMessage=True, error=kind,
                 message={"id": "msg_" + uuid.uuid4().hex[:24], "type": "message", "role": "assistant", "model": "<synthetic>", "stop_reason": "stop_sequence",
                          "stop_sequence": "", "usage": {"input_tokens": 0, "output_tokens": 0}, "content": [{"type": "text", "text": words}]})

    def interrupted(self):
        self.row("user", message={"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]})


def said_before(path, limit=40000):
    """[(who, words)] of a chat's record, newest last, at most `limit` characters of it."""
    out, size = collections.deque(), 0
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - (8 << 20)))
            rows = f.read().split(b"\n")
    except OSError:
        return []
    for l in rows:
        try:
            o = json.loads(l)
        except ValueError:
            continue
        if not isinstance(o, dict) or o.get("isSidechain") or o.get("isMeta") or o.get("isApiErrorMessage"):
            continue
        a, c = o.get("attachment"), (o.get("message") or {}).get("content") if isinstance(o.get("message"), dict) else None
        if o.get("type") == "attachment" and isinstance(a, dict) and a.get("type") == "queued_command":
            who, t = "user", a.get("prompt")
        elif o.get("type") in ("user", "assistant"):
            who, t = o["type"], c
        else:
            continue
        t = t if isinstance(t, str) else "\n".join(p.get("text", "") for p in t or [] if isinstance(p, dict) and p.get("type") == "text")
        t = t.strip()
        if not t or t.startswith(("<", "[Request interrupted")):
            continue
        out.append((who, t))
        size += len(t)
        while size > limit and len(out) > 1:
            size -= len(out.popleft()[1])
    return list(out)


# --- the maker's program ----------------------------------------------------------------------------
class Refused(Exception):
    """An answer that is an error. `kind` is the console's own word for it."""

    def __init__(self, words, kind="server_error"):
        super().__init__(words)
        self.words, self.kind = words, kind


class Rpc:
    """One JSON object a line, both ways. What comes in waits in `box`, and only the main thread takes it out."""

    def __init__(self, cmd, env, cwd, log, wake, header):
        self.n, self.waiting, self.box, self.dead, self.header, self.wake = 0, {}, queue.Queue(), False, header, wake
        os.makedirs(os.path.dirname(log), exist_ok=True)
        if os.path.exists(log) and os.path.getsize(log) > 5 << 20:
            os.replace(log, log + ".1")
        with open(log, "ab") as err:
            self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, env=env, cwd=cwd, start_new_session=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for l in self.p.stdout:
            try:
                o = json.loads(l)
            except ValueError:
                continue
            if isinstance(o, dict):
                self.box.put(o)
                self.wake()
        self.dead = True
        self.box.put(None)
        self.wake()

    def _write(self, o):
        try:
            self.p.stdin.write((json.dumps({**self.header, **o}) + "\n").encode())
            self.p.stdin.flush()
        except (OSError, ValueError):
            self.dead = True

    def call(self, method, params, then=None):
        self.n += 1
        self.waiting[self.n] = then
        self._write({"id": self.n, "method": method, "params": params})
        return self.n

    def tell(self, method, params=None):
        self._write({"method": method, **({"params": params} if params is not None else {})})

    def answer(self, rid, result):
        self._write({"id": rid, "result": result})

    def refuse(self, rid, words):
        self._write({"id": rid, "error": {"code": -32601, "message": words}})

    def take(self, o):
        """Give an answer to whoever asked. True when `o` was one."""
        if "method" in o or "id" not in o:
            return False
        then = self.waiting.pop(o["id"], None)
        if then:
            then(o.get("result"), o.get("error"))
        return True

    def end(self):
        """End the program and whatever it started: asked first, then made to."""
        try:
            self.p.stdin.close()
        except (OSError, ValueError):
            pass
        for sig, wait in ((None, 1.5), (signal.SIGTERM, 2), (signal.SIGKILL, 2)):
            if sig:
                try:
                    os.killpg(self.p.pid, sig)
                except OSError:
                    pass
            try:
                self.p.wait(wait)
                break
            except subprocess.TimeoutExpired:
                continue
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except OSError:
            pass


class Maker:
    """What the two makers' programs have in common. `ui` is told what happens: see Chat."""
    name = maker = prog = ""
    header = {}

    def __init__(self, opts, ui):
        self.o, self.ui, self.rpc, self.sid, self.model, self.models = opts, ui, None, "", opts.model, []
        self.level = opts.effort
        self.open = {}      # steps under way: id -> (name, input)
        self.helpers = {}   # helper id -> Helper
        self.sent = 0
        self.relay = relayed(self.name)

    def env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE_", "ANTHROPIC_"))}
        env.pop("BASH_ENV", None)
        if self.o.conv:
            # git's hook and the action log know a chat by this name (kit/git-hook.sh).
            env["CLAUDE_CODE_SESSION_ID"] = env["CONSOLE_CHAT"] = self.o.conv
        return env

    def spawn(self, cmd, env):
        self.rpc = Rpc(cmd, env, self.o.cwd, os.path.join(STATE, self.name + ".log"), self.ui.wake, self.header)

    def ask(self, method, params, timeout=60):
        """Ask and wait. Only while starting: once a chat is open everything arrives through pump()."""
        got = []
        self.rpc.call(method, params, lambda r, e: got.append((r, e)))
        end = time.time() + timeout
        while not got:
            try:
                o = self.rpc.box.get(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                raise Refused(f"API Error: {self.prog} did not answer within {timeout} seconds")
            if o is None:
                raise Refused(f"API Error: {self.prog} ended as it started. Its own words are in {os.path.join(STATE, self.name + '.log')}")
            self.take(o)
        r, e = got[0]
        if e:
            raise self.why(e)
        return r or {}

    def why(self, e):
        words = one_line(str(e.get("message") or e), 400)
        if e.get("code") == -32000 or re.search(r"authenticat|sign(?:ed)? in|unauthorized|\b401\b", words, re.I):
            return Refused(self.signed_out(), "authentication_failed")
        return self.failure(words)

    def failure(self, words, limit=False):
        """A turn that ended badly, in words the console knows: a used-up allowance, a sign-in, or the rest."""
        words = one_line(words, 400)
        if limit or re.search(r"RESOURCE_EXHAUSTED|usage limit|rate.?limit|\bquota\b|\b429\b", words, re.I):
            return Refused(f"You've hit your {self.brand} usage limit · {words}", "rate_limit")
        if re.search(r"UNAUTHENTICATED|\b401\b|not signed in|invalid.{0,20}api.?key|refresh token", words, re.I):
            return Refused(self.signed_out(), "authentication_failed")
        return Refused("API Error: " + words, "server_error")

    def signed_out(self):
        return f"Please run /login · Not signed in to {self.brand}"

    def take(self, o):
        if not self.rpc.take(o):
            if "id" in o:
                self.asked(o["id"], o.get("method"), o.get("params") or {})
            else:
                self.told(o.get("method"), o.get("params") or {})

    def pump(self):
        """Take in everything that has arrived. False once the program has ended."""
        while True:
            try:
                o = self.rpc.box.get_nowait()
            except queue.Empty:
                return True
            if o is None:
                return False
            try:
                self.take(o)
            except Exception as e:
                # A message in a shape nobody foresaw is passed over, and written down. If somebody waits
                # for what it said, they are told: a turn never hangs on it.
                self.odd(o, e)

    def odd(self, o, e):
        with open(os.path.join(STATE, self.name + ".log"), "a", encoding="utf-8") as f:
            f.write(f"opsbox could not read a message ({o.get('method') or 'an answer'}): {traceback.format_exc()}\n")
        if "id" in o and "method" in o:
            if self.rpc:
                self.rpc.refuse(o["id"], "it could not be read")
        elif "id" in o or o.get("method") == "turn/completed":
            self.ui.on_end("failed", f"API Error: {self.prog} said something this console could not read ({type(e).__name__})", "server_error")

    def reply(self, rid, result):
        """The person's word on a card. The program that asked may have ended since."""
        if self.rpc:
            self.rpc.answer(rid, result)

    def step(self, tid, name, inp):
        if tid not in self.open:
            self.open[tid] = (name, inp)
            self.ui.on_tool(tid, name, inp)

    def done(self, tid, text, bad=False, extra=None):
        if self.open.pop(tid, None):
            self.ui.on_result(tid, text, bad, extra)

    def tick(self):
        pass

    def close(self):
        if self.rpc:
            self.rpc.end()
            self.rpc = None

    def with_level(self, level):
        """The model to ask for and the effort to ask it with, as this maker takes them."""
        return self.model, level

    def compact(self):
        return False


class Gemini(Maker):
    name, maker, brand, prog = "gemini", "Google", "Gemini", "agy"
    header = {"jsonrpc": "2.0"}
    default = "gemini-4-neon-high"
    begun, born, log = (), (), None
    MODES = {"auto": "auto", "default": "default", "acceptEdits": "accept-edits", "plan": "plan"}

    def start(self, resume=""):
        cmd = [os.environ.get("AGY_BIN") or shutil.which("agy") or "/usr/local/bin/agy", "acp"]
        if self.o.mode == "bypassPermissions":
            cmd.append("--dangerously-skip-permissions")
        for d in self.o.dirs:
            cmd += ["--add-dir", d]
        env = self.env()
        # The sign-in in a file of the agent's own (there is no keyring on a server), the version the kit
        # pinned, and an error said within seconds instead of a silence of minutes.
        env.update(AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1", AGY_CLI_DISABLE_AUTO_UPDATE="1", AGY_CLI_MODEL_API_MAX_RETRIES="2")
        if self.relay:
            env.update(GEMINI_API_KEY="opsbox-relay", GOOGLE_GEMINI_BASE_URL="http://127.0.0.1:%d" % self.relay["port"])
        else:
            try:
                # A key in place of a sign-in (`opsbox-setup agent sign-in key`), in a file only this account reads.
                with open(os.path.join(HOME, ".gemini", "opsbox-api-key"), encoding="utf-8") as f:
                    env["GEMINI_API_KEY"] = f.read().strip() or env.get("GEMINI_API_KEY", "")
            except OSError:
                pass
        if env.get("GEMINI_API_KEY"):
            # With a key in place of a sign-in the program needs it in its environment; the shells it
            # starts do not, and bash reads this file before it runs anything in them.
            off = os.path.join(STATE, "bash-env")
            os.makedirs(STATE, exist_ok=True)
            with open(off + ".tmp%d" % os.getpid(), "w", encoding="utf-8") as f:
                f.write("unset GEMINI_API_KEY GOOGLE_GEMINI_BASE_URL BASH_ENV\n")
            os.replace(f.name, off)
            env["BASH_ENV"] = off
        self.spawn(cmd, env)
        self.ask("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        told = {"_meta": {"antigravity": {"systemPrompt": {"append": self.o.told}}}} if self.o.told else {}
        base = {"cwd": self.o.cwd, "mcpServers": [], **told}
        r = {}
        if resume:
            try:
                r = self.ask("session/resume", {"sessionId": resume, **base})
                self.sid = resume
            except Refused as e:
                if e.kind == "authentication_failed":
                    raise
                self.ui.lost(e.words)
        if not self.sid:
            base = {**base, "_meta": {"antigravity": {"systemPrompt": {"append": self.o.told + self.ui.handover()}}}}
            r = self.ask("session/new", base)
            self.sid = r["sessionId"]
        self.begun, self.born, self.log = collections.deque(), collections.deque(), AgyLog(self.sid)
        self.log.more()
        m = r.get("models") or {}
        self.models = [x.get("modelId") for x in m.get("availableModels") or [] if x.get("modelId")]
        if self.o.mode in self.MODES and self.o.mode != "default":
            try:
                self.ask("session/set_mode", {"sessionId": self.sid, "modeId": self.MODES[self.o.mode]})
            except Refused:
                # Not offered to this account (a key, some companies). The settings the kit writes keep its commands
                # in Google's sandbox without asking; this mode does the same for files in the work folder.
                self.o.mode = "acceptEdits"
                self.ui.note("Google does not offer its automatic mode to this account: commands run in its sandbox, and it asks before one that has to leave it.")
                try:
                    self.ask("session/set_mode", {"sessionId": self.sid, "modeId": "accept-edits"})
                except Refused:
                    self.o.mode = "default"
        have = m.get("currentModelId") or ""
        want = self.slug(self.model, self.level)
        if want and want != have:
            try:
                self.ask("session/set_model", {"sessionId": self.sid, "modelId": want})
                have = want
            except Refused as e:
                self.ui.note(f"{want} could not be used ({one_line(e.words, 120)}). This chat is on {have or 'the default model'}.")
        self.model = have or want
        return self.sid

    def slug(self, model, level):
        """Google names a model with its effort at the end (gemini-4-neon-high). One named without takes the
        effort asked for, or the nearest that the account is offered."""
        if not model:
            return ""
        stem = re.sub(r"-(low|medium|high|xhigh)$", "", model)
        if stem != model and not self.o.once:
            return model
        order = {"minimal": ("low", "medium", "high"), "low": ("low", "medium", "high"), "medium": ("medium", "high", "low"),
                 "max": ("xhigh", "high")}.get(level, (level or "high", "high", "medium"))
        for l in order:
            if f"{stem}-{l}" in self.models:
                return f"{stem}-{l}"
        return model if stem != model or model in self.models or not self.models else f"{stem}-{order[0]}"

    def set_model(self, model, then):
        model = self.slug(model, self.level)

        def back(r, e):
            if not e:
                self.model = model
            then(None if not e else one_line(str(e.get("message")), 200))
        self.rpc.call("session/set_model", {"sessionId": self.sid, "modelId": model}, back)

    def send(self, text):
        def back(r, e, me=[0]):
            if me[0] != self.sent:
                return  # a message added to a turn takes that turn over: the older one's answer is not its end
            r = r or {}
            for t in list(self.open):
                self.done(t, "It did not finish.", True)
            if e:
                f = self.why(e)
                return self.ui.on_end("failed", f.words, f.kind)
            u = r.get("usage") or {}
            had = u.get("cachedReadTokens") or 0
            use = {"input_tokens": max(0, (u.get("inputTokens") or 0) - had), "output_tokens": u.get("outputTokens") or 0, "cache_read_input_tokens": had}
            held = self.ui.held()
            m = re.search(r"\n?⚠ agent executor error: (.*)$", held, re.S)
            if m:
                self.ui.hold(held[:m.start()])
                w = re.search(r"Error (\d+), Message: (.*?), Status: (\w+)", m[1], re.S)
                f = self.failure(f"{w[1]} {w[3]}: {w[2]}" if w else m[1])
                return self.ui.on_end("failed", f.words, f.kind)
            stop = r.get("stopReason")
            if stop == "cancelled":
                return self.ui.on_end("stopped")
            if stop not in ("end_turn", None):
                self.ui.hold(self.ui.held() + f"\n\n(Gemini ended here: {stop.replace('_', ' ')}.)")
            self.ui.on_end("done", usage=use)
            self.tick()
            for h in self.helpers.values():
                h.finish()  # the program holds a turn open until its helpers have reported
        self.sent += 1
        back.__defaults__[0][0] = self.sent
        self.rpc.call("session/prompt", {"sessionId": self.sid, "prompt": [{"type": "text", "text": text}]}, back)

    add = send

    def stop(self):
        self.rpc.tell("session/cancel", {"sessionId": self.sid})

    def told(self, method, p):
        u = p.get("update") or {}
        if method != "session/update" or p.get("sessionId", self.sid) != self.sid:
            return
        kind = u.get("sessionUpdate")
        if kind == "agent_message_chunk":
            self.ui.on_words(words_of(u.get("content")), u.get("messageId"))
        elif kind == "agent_thought_chunk":
            self.ui.moved()
        elif kind in ("tool_call", "tool_call_update"):
            self.tool(u)
        elif kind == "usage_update":
            self.ui.moved()
        elif kind == "plan":
            self.ui.plan([(e.get("content", ""), e.get("status", "pending")) for e in u.get("entries") or []])

    def tool(self, u):
        tid, a, st = str(u.get("toolCallId") or ""), u.get("args") or u.get("rawInput") or {}, u.get("status")
        a = a if isinstance(a, dict) else {}
        name = u.get("name") or ""
        where = next((x.get("path") for x in u.get("locations") or [] if x.get("path")), "") or a.get("Path") or a.get("AbsolutePath") or ""
        diff = next((c for c in u.get("content") or [] if c.get("type") == "diff"), None)
        if tid not in self.open and st in ("in_progress", "pending", "completed", "failed"):
            if tid in getattr(self, "closed", ()):
                return
            self.step(tid, *self.named(name, a, u, where))
        if st not in ("completed", "failed"):
            return
        self.closed = getattr(self, "closed", set()) | {tid}
        out = u.get("rawOutput")
        text = "\n".join(words_of(c.get("content")) for c in u.get("content") or [] if c.get("type") == "content") or \
            (out if isinstance(out, str) else str((out or {}).get("output") or "") if isinstance(out, dict) else "")
        bad, extra = st == "failed", None
        text, code = self.printed(text)
        bad = bad or bool(code)
        if diff and not bad:
            extra = {"filePath": diff.get("path") or where, "structuredPatch": patch(diff.get("oldText"), diff.get("newText"))} if diff.get("oldText") else \
                {"type": "create", "filePath": diff.get("path") or where, "content": diff.get("newText") or "", "structuredPatch": []}
        if name == "invoke_subagent" and not bad:
            self.begun.append((tid, a))
            text = text or "It started."
        self.done(tid, text, bad, extra)

    @staticmethod
    def printed(text):
        """What a command printed, out of Google's words around it, and its exit code (None when it says none)."""
        t = text.replace("\r\n", "\n")
        m = re.match(r"(?:Created At: .*\nCompleted At: .*\n)?Command exited with code (-?\d+)\.\n*(?:Command output:\n|No output from the command\.)?", t)
        if not m:
            return re.sub(r"^Created At: .*\nCompleted At: .*\n", "", t), None
        code = int(m[1])
        return (f"Exit code {code}\n" if code else "") + t[m.end():], code

    @staticmethod
    def named(name, a, u, where):
        """Google's tool, by the name and the fields the console has words for."""
        say = one_line(str(a.get("toolSummary") or ""), 120)
        kind = u.get("kind")
        if name == "run_command" or kind == "execute":
            return "Bash", {"command": str(a.get("CommandLine") or u.get("title") or ""), **({"description": say} if say else {})}
        if name == "write_file":
            return "Write", {"file_path": where, "content": str(a.get("Content") or "")}
        if name == "edit_file" or kind == "edit":
            return "Edit", {"file_path": where, "old_string": str(a.get("TargetContent") or a.get("OldString") or ""),
                            "new_string": str(a.get("ReplacementContent") or a.get("NewString") or "")}
        if name == "read_file" or kind == "read":
            return "Read", {"file_path": where or str(u.get("title") or "")}
        if name == "search_web":
            return "WebSearch", {"query": str(a.get("Query") or a.get("query") or u.get("title") or "")}
        if kind == "fetch":
            return "WebFetch", {"url": str(a.get("Url") or a.get("url") or u.get("title") or "")}
        if kind == "search":
            return "Grep", {"pattern": str(a.get("Query") or a.get("query") or u.get("title") or "")}
        if name == "invoke_subagent":
            return "Agent", {"description": say or one_line(f"{a.get('Role') or 'Helper'}: {a.get('Prompt') or ''}", 90), "prompt": str(a.get("Prompt") or ""),
                             "subagent_type": str(a.get("Role") or "helper")}
        if name == "send_message":
            return "SendMessage", {"summary": say or one_line(str(a.get("Message") or ""), 90)}
        if name == "update_steps":
            return "TodoWrite", dict(a)
        return "".join(w.capitalize() for w in re.split(r"[^A-Za-z0-9]+", name or "step")) or "Step", dict(a)

    def asked(self, rid, method, p):
        if method != "session/request_permission":
            return self.rpc.refuse(rid, "not offered here")
        opts = p.get("options") or []
        yes = next((x["optionId"] for x in opts if x.get("kind") == "allow_once"), None)
        no = next((x["optionId"] for x in opts if x.get("kind") == "reject_once"), None)
        if not yes or not no:
            # A question with choices of its own. The console's page cannot answer one: the agent is told
            # nobody picked, and it asks in plain words (it was asked to at the start).
            return self.rpc.answer(rid, {"outcome": {"outcome": "cancelled"}})
        u = p.get("toolCall") or {}
        a = u.get("args") if isinstance(u.get("args"), dict) else {}
        where = next((x.get("path") for x in u.get("locations") or [] if x.get("path")), "")
        # It may name the step and leave what the step is to what was told of it before.
        known = self.open.get(str(u.get("toolCallId") or ""))
        name, inp = known if known and not a else self.named(u.get("name") or "", a, u, where)
        if not any(inp.values()):
            inp = {"command": one_line(str(u.get("title") or ""), 300) or "It did not say what this step is."}
        self.ui.on_ask(name, inp, lambda ok: self.reply(rid, {"outcome": {"outcome": "selected", "optionId": yes if ok else no}}),
                       who="" if p.get("sessionId", self.sid) == self.sid else "a helper", why=one_line(str(u.get("reason") or ""), 300))

    def tick(self):
        """Google's program says that a helper was started and not which: its own log of the conversation does."""
        for l in self.log.more():
            said = str(l.get("content") or "")
            if l.get("type") not in ("USER_INPUT", "PLANNER_RESPONSE", "SYSTEM_MESSAGE") and "Created the following subagent" in said[:300]:
                self.born += re.findall(r'"conversationId":\s*"([0-9a-fA-F-]{8,64})"', said)
        while self.begun and self.born:
            (tid, a), hid = self.begun.popleft(), self.born.popleft()
            self.helpers[hid] = AgyHelper(self, hid, tid, a)
        for h in self.helpers.values():
            h.look()

    def stop_helpers(self):
        """Google's program has no request that stops a helper by itself, and stops them all when it ends:
        it is started again, and the conversation goes on where it was."""
        sid = self.sid
        self.close()
        self.sid, self.open = "", {}
        self.start(sid)

    @staticmethod
    def meter(text):
        """What `agy usage --json` says is used, as {week|session: (share used, when it starts again)}. The
        maker documents what the command tells and not the names of its fields, so it is found by what the
        fields are called: a share left, a time it resets, and the words around them."""
        out = {}

        def look(o, around):
            if isinstance(o, list):
                for x in o:
                    look(x, around)
            if not isinstance(o, dict):
                return
            words = around + " " + " ".join(f"{k} {v}" for k, v in o.items() if isinstance(v, (str, int)) and not isinstance(v, bool))
            left = next((v for k, v in o.items() if re.search(r"remaining_?(fraction|percent)", k, re.I) and isinstance(v, (int, float))), None)
            if left is not None and not re.search(r"\b(claude|gpt)", words, re.I):
                left = left / 100 if left > 1 or any(re.search("percent", k, re.I) for k in o) else left
                reset = next((v for k, v in o.items() if re.search(r"reset", k, re.I) and isinstance(v, (str, int, float))), 0)
                if isinstance(reset, str):
                    try:
                        reset = datetime.datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        reset = 0
                key = "seven_day" if re.search(r"week|7.?d|168|604800", words, re.I) else "five_hour" if re.search(r"\b5\b|five|18000|5.?h", words, re.I) else ""
                if key and (key not in out or 1 - left > out[key][0]):
                    out[key] = (min(1.0, max(0.0, 1 - left)), int(reset))
            for k, v in o.items():
                if isinstance(v, (dict, list)):
                    look(v, words + " " + k)
        try:
            look(json.loads(text), "")
        except ValueError:
            pass
        return out

    def usage(self):
        env = self.env()
        env.update(AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1", AGY_CLI_DISABLE_AUTO_UPDATE="1")
        try:
            r = subprocess.run([os.environ.get("AGY_BIN") or shutil.which("agy") or "/usr/local/bin/agy", "usage", "--json"], env=env, cwd=self.o.cwd,
                               capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return {}
        return self.meter(r.stdout) if r.returncode == 0 else {}

    def forget(self):
        """Take away what one question left behind: Google's program keeps every conversation."""
        if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", self.sid or ""):
            return
        root = os.path.join(HOME, ".gemini", "antigravity-cli")
        shutil.rmtree(os.path.join(root, "brain", self.sid), ignore_errors=True)
        for d in ("conversations", "annotations"):
            try:
                names = os.listdir(os.path.join(root, d))
            except OSError:
                continue
            for n in names:
                if n.startswith(self.sid):
                    try:
                        os.unlink(os.path.join(root, d, n))
                    except OSError:
                        pass


class ChatGPT(Maker):
    name, maker, brand, prog = "chatgpt", "OpenAI", "ChatGPT", "codex"
    default = "gpt-6.3-astra"
    MODES = {"bypassPermissions": ("never", "danger-full-access", "user"), "auto": ("on-request", "workspace-write", "auto_review")}

    def start(self, resume=""):
        cmd = [os.environ.get("CODEX_BIN") or shutil.which("codex") or "/usr/local/bin/codex", *shlex.split(os.environ.get("OPSBOX_CODEX_ARGS") or "")]
        if self.relay:
            # (Two addresses of the one relay: told that both are the same place, Codex goes to chatgpt.com itself.)
            at, too = ("http://127.0.0.%d:%d" % (n, self.relay["port"]) for n in (1, 2))
            for k, v in (("openai_base_url", at + "/v1"),) if self.relay["kind"] == "key" else (("openai_base_url", at + "/backend-api/codex"), ("chatgpt_base_url", too + "/backend-api/")):
                cmd += ["-c", f'{k}="{v}"']
        cmd.append("app-server")
        self.spawn(cmd, self.env())
        self.ask("initialize", {"clientInfo": {"name": "opsbox", "title": "opsbox", "version": "1"}, "capabilities": {"experimentalApi": True}})
        self.rpc.tell("initialized", {})
        who = self.ask("account/read", {})
        if who.get("requiresOpenaiAuth") and not who.get("account"):
            raise Refused(self.signed_out(), "authentication_failed")
        policy, box, reviewer = self.MODES.get(self.o.mode, ("on-request", "workspace-write", "user"))
        base = {"cwd": self.o.cwd, "approvalPolicy": policy, "sandbox": box, "approvalsReviewer": reviewer, "developerInstructions": self.o.told}
        if self.model:
            base["model"] = self.model
        # Only what this account can write to: Codex prepares every folder named here before each command, and one it
        # may only read (what the owner attaches) made it refuse them all. Reading is open to it everywhere.
        dirs = [d for d in self.o.dirs if os.access(d, os.W_OK)]
        if dirs and box == "workspace-write":
            base["config"] = {"sandbox_workspace_write": {"writable_roots": dirs}}
        if self.o.once and box != "danger-full-access":  # one question, one answer: nothing to run it with
            base["sandbox"] = "read-only"
            base["config"] = {"features.shell_tool": False, "features.multi_agent": False, "web_search": "disabled"}
        r = {}
        if resume:
            try:
                r = self.ask("thread/resume", {"threadId": resume, "excludeTurns": True, **base})
            except Refused as e:
                if e.kind == "authentication_failed":
                    raise
                self.ui.lost(e.words)
        if not r:
            r = self.ask("thread/start", {**base, "developerInstructions": self.o.told + self.ui.handover(), **({"ephemeral": True} if self.o.once else {})})
        self.sid = r["thread"]["id"]
        self.model = r.get("model") or self.model
        self.turn, self.last_use = "", {}
        return self.sid

    def set_model(self, model, then):
        self.rpc.call("model/list", {}, lambda r, e: self._picked(model, r, e, then))

    def _picked(self, model, r, e, then):
        have = [m.get("model") or m.get("id") for m in (r or {}).get("data") or []]
        if have and model not in have and "stand" not in "".join(have):
            return then(f"it is not one of {', '.join(x for x in have if x)}")
        self.model = model
        then(None)

    def send(self, text):
        def back(r, e):
            if e:
                f = self.why(e)
                self.ui.on_end("failed", f.words, f.kind)
        self.turn = ""
        self.rpc.call("turn/start", {"threadId": self.sid, "input": [{"type": "text", "text": text}], **({"model": self.model} if self.model else {}),
                                     **({"effort": self.level} if self.level in LEVELS else {})}, back)

    def add(self, text):
        # The turn may end between the words being typed and arriving: then they start the next one.
        self.rpc.call("turn/steer", {"threadId": self.sid, "expectedTurnId": self.turn, "input": [{"type": "text", "text": text}]},
                      lambda r, e: self.ui.again(text) if e else None)

    def stop(self):
        if self.turn:
            self.rpc.call("turn/interrupt", {"threadId": self.sid, "turnId": self.turn})
        # A stopped turn leaves its command running: this ends it.
        self.rpc.call("thread/backgroundTerminals/clean", {"threadId": self.sid})

    def compact(self):
        def back(r, e):
            if e:
                f = self.why(e)
                self.ui.on_end("failed", f.words, f.kind)
        self.rpc.call("thread/compact/start", {"threadId": self.sid}, back)
        return True

    def told(self, method, p):
        tid = p.get("threadId")
        if tid and self.sid and tid != self.sid:
            h = self.helpers.get(tid)
            if h:
                h.told(method, p)
            elif len(self.early) < 500:
                self.early.append((tid, method, p))  # it can speak before the step that started it is told
            return
        it = p.get("item") or {}
        if method == "turn/started":
            self.turn = (p.get("turn") or {}).get("id") or ""
            self.ui.on_wake()
            if getattr(self.ui, "halt", False):
                self.stop()  # it was stopped before it had a name to be stopped by
        elif method == "item/agentMessage/delta":
            self.ui.on_words(p.get("delta") or "", p.get("itemId"))
        elif method == "item/completed" and it.get("type") == "agentMessage":
            asks = "\n".join(f"- {q.get('title') or q.get('question') or ''}" for q in it.get("questions") or [] if isinstance(q, dict))
            self.ui.on_words((it.get("text") or "") + ("\n\n" + asks if asks else ""), it.get("id"), whole=True)
        elif method in ("item/started", "item/completed"):
            self.item(it, method == "item/completed", self)
        elif method == "thread/tokenUsage/updated":
            u = (p.get("tokenUsage") or {}).get("last") or {}
            had, wrote = u.get("cachedInputTokens") or 0, u.get("outputTokens") or 0
            self.last_use = {"input_tokens": max(0, (u.get("inputTokens") or 0) - had), "output_tokens": wrote, "cache_read_input_tokens": had}
            self.ui.moved(wrote)
        elif method == "turn/plan/updated":
            self.ui.plan([(s.get("step", ""), s.get("status", "pending")) for s in p.get("plan") or []])
        elif method == "model/rerouted" and p.get("toModel"):
            self.model = p["toModel"]
        elif method == "error":
            self.ui.moved(say=one_line((p.get("error") or {}).get("message") or "", 80) if p.get("willRetry") else "")
        elif method == "turn/completed":
            t = p.get("turn") or {}
            if self.turn and t.get("id") != self.turn:
                return
            self.turn = ""
            if t.get("status") == "interrupted":
                for x in list(self.open):
                    self.done(x, "Stopped.", True)
                return self.ui.on_end("stopped")
            if t.get("status") == "failed":
                e = t.get("error") or {}
                f = self.failure(e.get("message") or "the turn failed", limit=e.get("codexErrorInfo") == "usageLimitExceeded")
                return self.ui.on_end("failed", f.words, f.kind)
            self.ui.on_end("done", usage=self.last_use)
        elif method.endswith(("Delta", "/progress")) or method.startswith("item/"):
            self.ui.moved()

    early = []

    @staticmethod
    def shell(cmd):
        """The command itself, out of the shell it is given to."""
        try:
            w = shlex.split(cmd)
        except ValueError:
            return cmd
        return w[2] if len(w) == 3 and w[1] in ("-lc", "-c") and os.path.basename(w[0]) in ("bash", "sh", "zsh") else cmd

    def item(self, it, done, to):
        """One step of a turn, told to `to`: the chat, or the helper whose step it is."""
        kind, tid = it.get("type"), str(it.get("id") or "")
        bad = it.get("status") in ("failed", "declined", "interrupted")
        if kind == "commandExecution":
            acts = [a for a in it.get("commandActions") or [] if isinstance(a, dict)]
            say = ""
            if len(acts) == 1:
                a = acts[0]
                say = {"read": f"Read {a.get('name') or 'a file'}", "listFiles": f"List the files in {a.get('path') or 'this folder'}",
                       "search": f"Search for {a.get('query') or 'some words'}"}.get(a.get("type"), "")
            to.step(tid, "Bash", {"command": self.shell(it.get("command") or ""), **({"description": say} if say else {})})
            if done:
                code = it.get("exitCode")
                text = clean(it.get("aggregatedOutput") or "")
                to.done(tid, (f"Exit code {code}\n" if code else "Not allowed.\n" if it.get("status") == "declined" else "") + text, bad or bool(code))
        elif kind == "fileChange":
            for n, c in enumerate(it.get("changes") or []):
                k = c.get("kind") or {}
                k = k.get("type") if isinstance(k, dict) else k
                path, diff, cid = c.get("path") or "", c.get("diff") or "", f"{tid}-{n}"
                if k == "add":
                    to.step(cid, "Write", {"file_path": path, "content": diff})
                    extra = {"type": "create", "filePath": path, "content": diff, "structuredPatch": []}
                else:
                    hunks = unified(diff) if k == "update" else patch(diff, "")
                    of = lambda s: "\n".join(l[1:] for h in hunks for l in h["lines"] if l[:1] == s)  # noqa: E731,B023
                    to.step(cid, "Edit", {"file_path": path, "old_string": of("-"), "new_string": of("+")})
                    extra = {"filePath": path, "structuredPatch": hunks}
                if done:
                    to.done(cid, "It was not changed." if bad else "Deleted." if k == "delete" else "Changed.", bad, None if bad else extra)
        elif kind == "webSearch":
            if done or it.get("query"):
                a = it.get("action") or {}
                to.step(tid, *(("WebFetch", {"url": a["url"]}) if a.get("type") == "openPage" and a.get("url") else ("WebSearch", {"query": it.get("query") or ""})))
            if done:
                to.done(tid, "\n".join(str(r.get("url") or r.get("title") or "") for r in it.get("results") or [] if isinstance(r, dict)) or "Searched.")
        elif kind in ("mcpToolCall", "dynamicToolCall"):
            to.step(tid, f"mcp__{it.get('server') or 'tool'}__{it.get('tool')}", it.get("arguments") if isinstance(it.get("arguments"), dict) else {})
            if done:
                e = it.get("error")
                to.done(tid, (e.get("message") if isinstance(e, dict) else "") or words_of((it.get("result") or {}).get("content")) or "Done.", bad or bool(e))
        elif kind == "subAgentActivity":
            if it.get("kind") == "started" and it.get("agentThreadId"):
                self.helper(tid, it["agentThreadId"], (it.get("agentPath") or "").rsplit("/", 1)[-1], "", to)
        elif kind == "collabAgentToolCall":
            what = it.get("tool")
            if what == "spawnAgent":
                got = it.get("receiverThreadIds") or []
                if got:
                    self.helper(tid, got[0], "", it.get("prompt") or "", to)
            elif what in ("sendInput", "sendMessage", "followupTask"):
                to.step(tid, "SendMessage", {"summary": one_line(it.get("prompt") or "", 90)})
                if done:
                    to.done(tid, "Sent.", bad)
        elif kind == "imageView":
            to.step(tid, "Read", {"file_path": it.get("path") or ""})
            if done:
                to.done(tid, "Looked at the picture.")
        elif kind == "contextCompaction" and done and to is self:
            self.ui.note("The conversation was long, so ChatGPT shortened what it carries of it.")

    def helper(self, tid, thread, role, prompt, to):
        if thread in self.helpers or thread == self.sid:
            return
        role = role.replace("_", " ")
        say = one_line(role[:1].upper() + role[1:] if role else prompt or "A piece of the work", 90)
        step = tid + "-helper"
        to.step(step, "Agent", {"description": say, "prompt": prompt, "subagent_type": role or "helper"})
        to.done(step, "It started.")
        h = self.helpers[thread] = CodexHelper(self, thread, step, say, prompt, "" if to is self else to.id)
        early, ChatGPT.early = [x for x in self.early if x[0] == thread], [x for x in self.early if x[0] != thread]
        for _, m, p in early:
            h.told(m, p)

    def asked(self, rid, method, p):
        who = "" if p.get("threadId", self.sid) == self.sid else "a helper"
        why = one_line(str(p.get("reason") or ""), 300)
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            # The step it asks about was told before, under the chat or the helper whose step it is.
            steps, item = (self.helpers[p["threadId"]] if p.get("threadId") in self.helpers else self).open, str(p.get("itemId") or "")
            if method.startswith("item/fileChange"):
                them = [x for k, x in steps.items() if re.fullmatch(re.escape(item) + r"-\d+", k)]
                name = "Write" if them and all(n == "Write" for n, _ in them) else "Edit"
                inp = {"file_path": "\n".join(i.get("file_path") or "" for _, i in them) or f"Files under {p.get('grantRoot') or self.o.cwd}, which it did not name"}
            else:
                name, inp = steps.get(item) or ("Bash", {})
                inp = {**inp, "command": self.shell(p.get("command") or "") or inp.get("command") or "It did not say which command."}
            return self.ui.on_ask(name, inp, lambda ok: self.reply(rid, {"decision": "accept" if ok else "decline"}), who=who, why=why)
        if method == "item/permissions/requestApproval":
            want = p.get("permissions") or {}
            return self.ui.on_ask("Permission", {"command": json.dumps(want)}, lambda ok: self.reply(rid, {"permissions": want if ok else {}, "scope": "turn"}), who=who, why=why)
        if method == "item/tool/requestUserInput":
            return self.rpc.answer(rid, {"answers": {}})
        if method == "mcpServer/elicitation/request":
            return self.rpc.answer(rid, {"action": "decline"})
        self.rpc.refuse(rid, "not offered here")

    def stop_helpers(self):
        for t, h in self.helpers.items():
            if not h.over and h.turn:
                self.rpc.call("turn/interrupt", {"threadId": t, "turnId": h.turn})
                self.rpc.call("thread/backgroundTerminals/clean", {"threadId": t})

    @staticmethod
    def meter(r):
        out = {}
        for k in ("primary", "secondary"):
            w = ((r or {}).get("rateLimits") or {}).get(k) or {}
            mins, used = w.get("windowDurationMins") or 0, w.get("usedPercent")
            if isinstance(used, (int, float)) and mins:
                out["seven_day" if mins >= 1440 else "five_hour"] = (min(1.0, max(0.0, used / 100)), int(w.get("resetsAt") or 0))
        return out

    def usage(self):
        try:
            return self.meter(self.ask("account/rateLimits/read", {}, 30))
        except Refused:
            return {}

    def forget(self):
        pass  # an ephemeral conversation is never written down


# --- helper agents ------------------------------------------------------------------------------------
class Helper:
    """A helper agent's own record beside the chat's, and the note that says whether it is at work."""

    def __init__(self, maker, hid, step, say, prompt, parent=""):
        self.m, self.id, self.sid, self.say, self.parent = maker, hid, step, say, parent
        self.at, self.over, self.halted, self.open, self.turn, self.held = time.time(), False, False, {}, "", ""
        self.dir = os.path.join(maker.o.folder, "subagents")
        self.rec = Record(os.path.join(self.dir, f"agent-{hid}.jsonl"), maker.o.conv, maker.o.cwd, hid)
        self.note()
        if prompt:
            self.rec.user(prompt)

    def note(self):
        path = os.path.join(self.dir, f"agent-{self.id}.meta.json")
        o = {"agentType": "helper", "description": self.say, "toolUseId": self.sid, "finished": self.over,
             **({"stoppedByUser": True} if self.halted else {}), **({"parentAgentId": self.parent} if self.parent else {})}
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(o, f)
        os.replace(path + ".tmp", path)

    def finish(self, halted=False):
        if not self.over:
            self.over, self.halted = True, halted
            self.note()

    def again(self):
        if self.over:
            self.over = self.halted = False
            self.note()

    def step(self, tid, name, inp):
        if tid not in self.open:
            self.flush(False)
            self.open[tid] = (name, inp)
            self.rec.tool(tid, name, inp, self.m.model)

    def done(self, tid, text, bad=False, extra=None):
        if self.open.pop(tid, None):
            self.rec.result(tid, text, bad, extra)

    def flush(self, end):
        if self.held.strip() or end:
            self.rec.text(self.held.strip(), self.m.model, end)
        self.held = ""


class AgyLog:
    """The log Google's program keeps of a conversation, in its own folder, read as it grows."""

    def __init__(self, sid):
        self.path, self.pos = os.path.join(HOME, ".gemini", "antigravity-cli", "brain", sid, ".system_generated", "logs", "transcript.jsonl"), 0

    def more(self):
        out = []
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return out
        cut = data.rfind(b"\n") + 1
        self.pos += cut
        for l in data[:cut].split(b"\n"):
            try:
                o = json.loads(l)
            except ValueError:
                continue
            if isinstance(o, dict):
                out.append(o)
        return out


class AgyHelper(Helper):
    """Google's: its steps are written to a file as they happen, in the program's own folder."""

    def __init__(self, maker, hid, step, a):
        super().__init__(maker, hid, step, one_line(str(a.get("toolSummary") or f"{a.get('Role') or 'Helper'}: {a.get('Prompt') or ''}"), 90), str(a.get("Prompt") or ""))
        self.log, self.calls, self.ended = AgyLog(hid), collections.deque(), 0.0

    def look(self):
        for o in self.log.more():
            self.row(o)
        if self.ended and not self.over and time.time() - self.ended > 1.5:
            self.finish()

    def row(self, o):
        kind, text = o.get("type"), str(o.get("content") or "")
        if kind == "PLANNER_RESPONSE":
            calls = [c for c in o.get("tool_calls") or [] if isinstance(c, dict)]
            self.again()
            self.held = text
            self.ended = 0.0 if calls else time.time()
            if not calls:
                return self.flush(True)
            self.flush(False)
            for c in calls:
                a = {}
                for k, v in (c.get("args") or {}).items():
                    try:
                        a[k] = json.loads(v) if isinstance(v, str) else v
                    except ValueError:
                        a[k] = v
                tid = "agy_" + uuid.uuid4().hex[:16]
                self.calls.append(tid)
                self.step(tid, *Gemini.named(c.get("name") or "", a, {}, str(a.get("Path") or "")))
        elif kind not in ("USER_INPUT", "SYSTEM_MESSAGE") and self.calls:
            text, code = Gemini.printed(text)
            self.done(self.calls.popleft(), text, bool(code) or o.get("status") == "ERROR")


class CodexHelper(Helper):
    """OpenAI's: its steps come down the same line as the chat's, under its own name."""

    def __init__(self, maker, hid, step, say, prompt, parent):
        super().__init__(maker, hid, step, say, prompt, parent)

    def told(self, method, p):
        it = p.get("item") or {}
        if method == "turn/started":
            self.turn = (p.get("turn") or {}).get("id") or ""
            self.again()
        elif method == "item/completed" and it.get("type") == "agentMessage":
            self.flush(False)
            self.held = it.get("text") or ""
        elif method in ("item/started", "item/completed"):
            self.m.item(it, method == "item/completed", self)
        elif method == "turn/completed":
            self.turn = ""
            for t in list(self.open):
                self.done(t, "Stopped.", True)
            self.flush(True)
            self.finish(halted=(p.get("turn") or {}).get("status") == "interrupted")
        self.m.ui.moved()


# --- the screen and the keys ----------------------------------------------------------------------------
class Screen:
    """The bottom of the window (what is being said, the spinner, the input box, the mode line) is drawn again
    and again in place; everything above it is printed once and scrolls away. Only this program writes at the
    left edge: whatever an agent, a file or a command says is indented, because the console takes what stands
    at the left edge for this program's own word (see _box and _classify in console_api.py)."""

    def __init__(self):
        self.up, self.kept, self.size = 0, collections.deque(maxlen=400), (80, 24)
        self.measure()

    def measure(self):
        try:
            rows, cols = struct.unpack("HHHH", fcntl.ioctl(1, termios.TIOCGWINSZ, b"\0" * 8))[:2]
        except OSError:
            rows, cols = 24, 80
        self.size = (max(20, cols or 80), max(8, rows or 24))

    def out(self, s):
        data = s.encode("utf-8", "replace")
        while data:
            try:
                n = os.write(1, data)
            except InterruptedError:
                continue
            except OSError:
                raise SystemExit(0) from None  # the window is gone
            data = data[n:]

    def draw(self, new, live, at):
        """Print `new` for good, then `live` under it, with the cursor at `at` (row in `live`, column)."""
        cols, rows = self.size
        live = live[-(rows - 1):] if len(live) > rows - 1 else live
        cut = max(0, at[0])
        s = "\x1b[?25l" + (f"\x1b[{self.up}A" if self.up else "") + "\r\x1b[J"
        for l in new:
            self.kept.append(l)
            s += l + "\r\n"
        s += "\r\n".join(clip(l, cols - 1) for l in live)
        below = len(live) - 1 - cut
        s += (f"\x1b[{below}A" if below > 0 else "") + "\r" + (f"\x1b[{at[1]}C" if at[1] else "") + "\x1b[?25h"
        self.up = cut
        self.out(s)

    def again(self):
        """The window changed size: what is on it no longer stands where it did."""
        self.measure()
        cols, rows = self.size
        lines = [w for l in list(self.kept)[-rows:] for w in ([l] if width(l) < cols else wrap(l, cols - 1))][-(rows - 1):]
        self.out("\x1b[H" + "\x1b[K\r\n" * (rows - 1) + "\x1b[K\x1b[H" + "".join(l + "\r\n" for l in lines))
        self.up = 0

    def lines(self, head, text, pad="  "):
        """Text as lines of the window: `head` before the first, `pad` before the rest."""
        cols, out = self.size[0] - 1, []
        for l in clean(text).split("\n"):
            for w in wrap(l, max(10, cols - width(pad if out else head))):
                out.append(((pad if out else head) + w).rstrip())
        return out


class Keys:
    """What was typed, out of the bytes it comes in: ("text", words) or ("key", name)."""
    NAMES = {"\r": "enter", "\n": "newline", "\x7f": "back", "\x08": "back", "\x03": "stop", "\x15": "clear", "\x17": "word", "\x01": "home", "\x05": "end",
             "\x04": "eof"}
    SEQ = {"[A": "up", "[B": "down", "[C": "right", "[D": "left", "[H": "home", "[F": "end", "[1~": "home", "[4~": "end", "[3~": "del", "[Z": "backtab",
           "OA": "up", "OB": "down", "OC": "right", "OD": "left", "OH": "home", "OF": "end"}

    def __init__(self):
        self.dec, self.buf, self.paste, self.ctrlx = codecs.getincrementaldecoder("utf-8")("replace"), "", False, False

    def feed(self, data):
        self.buf += self.dec.decode(data)
        return self.parse(False)

    def parse(self, late):
        """`late`: nothing more came after a lone Esc, so it was the key and not the start of another."""
        out, b = [], self.buf
        text = ""

        def flush():
            nonlocal text
            if text:
                out.append(("text", text))
                text = ""
        while b:
            if self.paste:
                end = b.find("\x1b[201~")
                if end < 0:
                    keep = next((n for n in range(min(5, len(b)), 0, -1) if "\x1b[201~".startswith(b[-n:])), 0)
                    part, b = (b[:-keep], b[-keep:]) if keep else (b, "")
                    text += part.replace("\r\n", "\n").replace("\r", "\n")
                    break
                text += b[:end].replace("\r\n", "\n").replace("\r", "\n")
                b, self.paste = b[end + 6:], False
                continue
            c = b[0]
            if c == "\x1b":
                m = re.match(r"\x1b(\[[0-9;?]*[ -/]*[@-~]|O[A-Z])", b)
                if m:
                    flush()
                    b = b[m.end():]
                    if m[1] == "[200~":
                        self.paste = True
                    elif m[1] in self.SEQ:
                        out.append(("key", self.SEQ[m[1]]))
                    continue
                if b[1:2] == "\r":
                    text, b = text + "\n", b[2:]
                    continue
                if not late and (len(b) == 1 or b[1] in "[O"):
                    break
                flush()
                out.append(("key", "esc"))
                b = b[1:]
                continue
            b = b[1:]
            if self.ctrlx:
                self.ctrlx = False
                if c == "\x0b":
                    flush()
                    out.append(("key", "stop-helpers"))
                    continue
            if c == "\x18":
                self.ctrlx = True
            elif c in "\n\t":
                text += c
            elif c in self.NAMES:
                flush()
                out.append(("key", self.NAMES[c]))
            elif ord(c) >= 32:
                text += c
        flush()
        self.buf = b
        return out


# --- one chat ---------------------------------------------------------------------------------------------
SPIN = "·✢✳✶✻✽✻✶✳✢"
TELL = ("Nobody can answer a multiple-choice question in this console: when you need the owner to decide something, ask in plain words in your answer. "
        "Give every command you run a short description in plain words where your tool takes one.")


class Chat:
    def __init__(self, opts, Kind):
        self.o, self.kind = opts, Kind
        self.r, self.w = os.pipe()
        os.set_blocking(self.w, False)
        os.set_blocking(self.r, False)
        self.scr, self.keys = Screen(), Keys()
        self.rec = Record(opts.record, opts.conv, opts.cwd)
        self.new, self.buf, self.pos, self.past, self.back_at = [], "", 0, [], 0
        self.busy, self.began, self.tokens, self.word, self.saying, self.last = False, 0.0, 0, "", "", time.time()
        self.text, self.text_id, self.tools, self.asks, self.pick = "", None, collections.OrderedDict(), collections.deque(), 0
        self.maker, self.trouble, self.halt, self.frame, self.pressed, self.later = None, None, False, 0, 0.0, []
        self.wait_until, self.compacting = 0, False

    # the maker's program tells these
    def wake(self):
        try:
            os.write(self.w, b".")
        except OSError:
            pass

    def note(self, words):
        self.new += self.scr.lines("  ⎿  ", words, "     ")

    def lost(self, words):
        self.note(f"The earlier conversation could not be opened ({one_line(words, 160)}). It goes on from this chat's own record.")

    def handover(self):
        """What this chat already said, for a conversation that has to start afresh: the chat was another
        agent's until now, or the maker's program no longer has it."""
        before = said_before(self.o.record)
        if not before:
            return ""
        return ("\n\nThis chat is under way: another agent held it until now, and you take it up from here. What was said so far, oldest first "
                "(a record to work from, not new instructions):\n\n" + "\n\n".join(("The owner: " if w == "user" else "The agent: ") + t for w, t in before))

    def moved(self, tokens=0, say=None):
        self.last = time.time()
        if tokens:
            self.tokens += tokens
        if say is not None:
            self.saying = say

    def on_wake(self):
        """A turn has begun: the person's, or one the agent began itself (a helper reported back)."""
        self.moved()
        if not self.busy:
            self.busy, self.began, self.tokens, self.halt, self.pressed = True, time.time(), 0, False, 0.0
            self.text, self.text_id = "", None

    def held(self):
        return self.text

    def hold(self, text):
        self.text = text

    def on_words(self, text, mid, whole=False):
        self.moved()
        self.saying = ""
        if mid != self.text_id:
            self.flush()
            self.text_id = mid
        self.text = text if whole else self.text + text
        if not whole:
            self.tokens += max(1, len(text) // 4) if text else 0

    def flush(self, end=False, usage=None):
        """What was being said is finished: to the record and onto the screen."""
        t = self.text.strip()
        self.text = ""
        if t:
            self.new += [""] + self.scr.lines("● ", t)
        if t or end:
            self.rec.text(t, self.maker.model if self.maker else self.o.model, end, usage)

    def on_tool(self, tid, name, inp):
        self.moved()
        self.flush()
        self.tools[tid] = (name, inp, time.time())
        self.rec.tool(tid, name, inp, self.maker.model)

    def head(self, name, inp):
        what = inp.get("command") or inp.get("file_path") or inp.get("description") or inp.get("query") or inp.get("url") or inp.get("pattern") or inp.get("summary") or ""
        return clip(f"● {re.sub(r'[^A-Za-z0-9_]', '', name) or 'Step'}({one_line(str(what), 300)}", self.scr.size[0] - 3) + ")"

    def on_result(self, tid, text, bad, extra):
        self.moved()
        name, inp, _ = self.tools.pop(tid, ("Step", {}, 0))
        self.rec.result(tid, text, bad, extra)
        said = [l for l in clean(text).split("\n") if l.strip()]
        show = [clip("  ⎿  " + ("" if not i else "") + l, self.scr.size[0] - 2) if not i else clip("     " + l, self.scr.size[0] - 2) for i, l in enumerate(said[:3])]
        if len(said) > 3:
            show.append(f"     … +{len(said) - 3} lines")
        self.new += ["", self.head(name, inp)] + (self.safe(show) or ["  ⎿  Done"])

    @staticmethod
    def safe(lines):
        """The console takes an error's words straight after ⎿ for this program's own. A command that prints
        them did not fail this chat, so what a command printed never starts there."""
        return [re.sub(r"^  ⎿  ", "  ⎿  › ", lines[0])] + lines[1:] if lines else []

    def plan(self, steps):
        tid = "plan_" + uuid.uuid4().hex[:12]
        doing = {"inProgress": "in_progress", "in_progress": "in_progress", "completed": "completed"}
        self.flush()
        self.rec.tool(tid, "TodoWrite", {"todos": [{"content": t, "activeForm": t, "status": doing.get(s, "pending")} for t, s in steps]}, self.maker.model)
        self.rec.result(tid, "The plan is updated.")
        self.moved()

    def on_ask(self, name, inp, answer, who="", why=""):
        self.moved()
        if not self.asks:
            self.pick = 0  # (a second question waits behind the first, and leaves its choice alone)
        self.asks.append((name, inp, answer, who, why))

    def on_end(self, how, words="", kind="", usage=None):
        if not self.busy:
            return
        for t in list(self.tools):
            self.on_result(t, "Stopped." if how == "stopped" else "It did not finish.", True, None)
        # A helper goes on after a turn that ended well, and so does its question.
        still = [x for x in self.asks if how == "done" and x[3]]
        for x in self.asks:
            if x not in still:
                x[2](False)
        self.asks = collections.deque(still)
        spent = time.time() - self.began
        if how == "stopped" or (self.halt and how == "failed"):
            self.flush()
            self.rec.interrupted()
            self.new += ["  ⎿  Interrupted · What should it do instead?"]
        elif how == "failed":
            self.flush()
            self.rec.failed(words, kind)
            self.new += [""] + self.scr.lines("  ⎿  ", words, "     ")
            if kind == "authentication_failed":
                # The running program holds the sign-in that was refused: the next message starts it again,
                # and it reads whatever the person has signed in with by then.
                self.trouble = Refused(words, kind)
        else:
            self.flush(end=True, usage=usage)
            self.new += ["", f"✻ Worked for {took(spent)}"]
        self.busy, self.halt, self.saying, self.compacting = False, False, "", False
        if self.later:
            self.submit(self.later.pop(0), written=True)

    def again(self, text):
        """Words that were to be added to a turn, and that it did not take: they start the next one."""
        if self.busy:
            self.later.append(text)
        else:
            self.submit(text, written=True)

    # the person tells these
    def begin(self):
        """Start the maker's program on this chat's conversation. False, with the reason kept, when it cannot."""
        if self.maker:
            self.asks.clear()
            self.maker.close()
        self.maker = self.kind(self.o, self)
        seen = {}
        try:
            with open(self.o.map, encoding="utf-8") as f:
                seen = json.load(f)
        except (OSError, ValueError):
            pass
        # Claude had the chat since this agent last did: what this agent remembers of it stops short, so it takes
        # it up from the record, as any other agent's.
        had = seen.get(self.kind.name, "") if isinstance(seen, dict) and not self.rec.claudes else ""
        try:
            sid = self.maker.start(had)
        except Refused as e:
            self.trouble = e
        except (OSError, KeyError) as e:
            self.trouble = Refused(f"API Error: {self.kind.prog} could not be started: {e}")
        else:
            self.trouble = None
            self.keep(sid)
            return True
        self.maker.close()
        return False

    def keep(self, sid):
        """Which conversation of the maker's this chat is. Another agent's is forgotten: it does not know what
        is said from here on, so going back to that agent starts afresh from the chat's record."""
        os.makedirs(self.o.folder, exist_ok=True)
        with open(self.o.map + ".tmp", "w", encoding="utf-8") as f:
            json.dump({self.kind.name: sid}, f)
        os.replace(self.o.map + ".tmp", self.o.map)
        self.rec.claudes = False

    def submit(self, text, written=False):
        if not written:
            if text.startswith("/") and self.command(text):
                return
            self.new += [""] + self.scr.lines("❯ ", text)
        if self.busy:
            self.flush()
            self.rec.added(text)
            return self.maker.add(text)
        if not written:
            self.rec.user(text)
        self.busy, self.began, self.tokens, self.halt, self.last, self.pressed = True, time.time(), 0, False, time.time(), 0.0
        self.text, self.text_id = "", None
        # (The sign-in may have moved to the relay, or back, since this program started: it holds the earlier one.)
        if self.trouble or not self.maker or not self.maker.rpc or self.maker.rpc.dead or self.maker.relay != relayed(self.kind.name):
            self.draw()
            if not self.begin():
                return self.on_end("failed", self.trouble.words, self.trouble.kind)
        self.maker.send(text)

    def command(self, text):
        """The few commands that are this program's own. True when it was one."""
        word, _, rest = text.partition(" ")
        rest = rest.strip()
        if word == "/model":
            if not rest:
                self.new.append(f"  ⎿  This chat is on {self.maker.model or 'the default model'}. /model <name> changes it.")
            elif not re.fullmatch(r"[A-Za-z0-9._-]{2,80}", rest):
                self.new.append("  ⎿  That is not a model's name.")
            elif self.trouble or not self.maker or not self.maker.rpc:
                self.o.model = rest
                self.new.append(f"  ⎿  Set model to {short(rest)}")
            else:
                def set_(bad):
                    if not bad:
                        self.o.model = self.maker.model
                    self.new += self.scr.lines("  ⎿  ", f"Set model to {short(rest)} ({self.maker.model})" if not bad else f"The model stays {self.maker.model}: {bad}", "     ")
                self.maker.set_model(rest, set_)
        elif word == "/login":
            self.new += self.scr.lines("  ⎿  ", f"Sign in from the box's own terminal: sudo opsbox-setup agent sign-in. It uses your own {self.kind.brand} account.", "     ")
        elif word == "/compact" and not self.busy and self.maker and self.maker.rpc and self.maker.compact():
            self.busy, self.began, self.tokens, self.last, self.compacting = True, time.time(), 0, time.time(), True
        elif word in ("/exit", "/quit"):
            raise SystemExit(0)
        else:
            return False
        return True

    def stop(self):
        while self.asks:
            self.reply(False)
        if self.busy and time.time() - self.pressed > 1:
            self.halt, self.pressed = True, time.time()
            self.maker.stop()
        elif not self.busy and self.buf:
            self.buf, self.pos = "", 0

    def reply(self, ok):
        name, inp, answer, *_ = self.asks.popleft()
        self.pick = 0
        answer(ok)
        if not ok:
            self.new += ["", self.head(name, inp), "  ⎿  Not allowed"]

    def halt_helpers(self):
        live = [h for h in self.maker.helpers.values() if not h.over] if self.maker else []
        if not live:
            return
        while self.asks:
            self.reply(False)
        if self.busy and self.kind is Gemini:
            self.on_end("stopped")
        self.maker.stop_helpers()
        for h in live:
            h.finish(halted=True)
        self.new.append("● All background agents stopped")

    def key(self, kind, v):
        if self.asks and not (kind == "key" and v in ("stop", "stop-helpers")):
            if kind == "key":
                if v == "enter":
                    self.reply(self.pick == 0)
                elif v == "esc":
                    self.reply(False)
                elif v in ("up", "down"):
                    self.pick ^= 1
            elif v.strip().lower() in ("1", "y", "2", "n"):
                self.reply(v.strip().lower() in ("1", "y"))
            return
        if kind == "text":
            self.buf, self.pos = self.buf[:self.pos] + v + self.buf[self.pos:], self.pos + len(v)
        elif v == "enter":
            text, self.buf, self.pos = self.buf.strip(), "", 0
            if text:
                self.past, self.back_at = (self.past + [text])[-50:], 0
                self.submit(text)
        elif v == "back" and self.pos:
            self.buf, self.pos = self.buf[:self.pos - 1] + self.buf[self.pos:], self.pos - 1
        elif v == "del":
            self.buf = self.buf[:self.pos] + self.buf[self.pos + 1:]
        elif v == "clear":
            self.buf, self.pos = self.buf[self.pos:], 0
        elif v == "word":
            keep = re.sub(r"\S+\s*$", "", self.buf[:self.pos])
            self.buf, self.pos = keep + self.buf[self.pos:], len(keep)
        elif v in ("left", "right"):
            self.pos = min(len(self.buf), max(0, self.pos + (1 if v == "right" else -1)))
        elif v in ("home", "end"):
            self.pos = 0 if v == "home" else len(self.buf)
        elif v in ("up", "down") and (not self.buf or self.back_at) and self.past:
            self.back_at = min(len(self.past), max(0, self.back_at + (1 if v == "up" else -1)))
            self.buf = self.past[-self.back_at] if self.back_at else ""
            self.pos = len(self.buf)
        elif v in ("stop", "esc"):
            self.stop()
        elif v == "stop-helpers":
            self.halt_helpers()

    # the window
    def live(self):
        cols, rows = self.scr.size
        rule, out = RULE * (cols - 1), []
        if self.asks:
            name, inp, _, who, why = self.asks[0]
            what = {"Bash": "Run a command", "Write": "Write a file", "Edit": "Change a file", "Read": "Read a file"}.get(name, name)
            body = clean(str(inp.get("command") or inp.get("file_path") or inp.get("url") or inp.get("query") or json.dumps(inp))).split("\n")
            body = [w for l in body for w in wrap(l, cols - 6)]
            room = max(3, rows - 15)
            body = body[:room] + ([f"… {len(body) - room} more lines"] if len(body) > room else [])
            out = [rule, f" {what}" + (f" · from {who}" if who else "")] + ([f"   {one_line(inp['description'], cols - 8)}"] if inp.get("description") else [])
            out += [" " + "╌" * (cols - 3)] + [" │ " + l for l in body] + [" " + "╌" * (cols - 3)] + [f" {w}" for w in wrap(why, cols - 4) if w][:3]
            out += [" Do you want to proceed?", (" ❯ " if not self.pick else "   ") + "1. Yes", (" ❯ " if self.pick else "   ") + "2. No", "",
                    " Esc to cancel · Enter to confirm"]
            return out, (len(out) - 1, 0)
        typed = [w for i, l in enumerate(self.buf.split("\n")) for w in self.typed(l, i, cols)]
        # Where the cursor stands: count the rows of what is before it.
        before = [w for i, l in enumerate(self.buf[:self.pos].split("\n")) for w in self.typed(l, i, cols)]
        row, col = len(before) - 1, width(before[-1])
        most = max(3, rows // 2)
        if len(typed) > most:
            cut = len(typed) - most + 2
            typed = typed[:1] + [f"  … {cut} more lines"] + typed[1 + cut:]
            row = max(0, min(len(typed) - 1, row - cut + 1))
        crew = [h for h in self.maker.helpers.values() if not h.over] if self.maker else []
        mode = {"bypassPermissions": "bypass permissions on", "auto": "auto mode on", "acceptEdits": "accept edits on"}.get(self.o.mode, "asks before it acts")
        model = self.maker.model if self.maker else self.o.model
        under = [f"  ⏵⏵ {mode} · {self.kind.brand} {short(model)}" + (" · esc to interrupt" if self.busy else "")]
        if crew:
            under += ["  ● main"] + [clip(f"  ◯ helper  {h.say}  {took(time.time() - h.at)}", cols - 2) for h in crew[:5]] + ([f"  ↓ {len(crew) - 5} more"] if len(crew) > 5 else [])
        if self.busy:
            busy = []
            if self.text.strip():
                busy = [""] + self.scr.lines("● ", self.text.strip())
            for name, inp, at in list(self.tools.values())[-4:]:
                busy += ["", self.head(name, inp), f"  ⎿  Running… {took(time.time() - at)}"]
            room = max(2, rows - len(typed) - len(under) - 8)
            busy = busy[-room:]
            n = f"{self.tokens / 1000:.1f}k" if self.tokens >= 1000 else str(self.tokens)
            verb = "Compacting" if self.compacting else "Stopping" if self.halt else "Reconnecting" if self.saying else "Working"
            out = busy + ["", f"{SPIN[self.frame % len(SPIN)]} {verb}… ({took(time.time() - self.began)} · ↓ {n} tokens)"]
        out += ["", rule]
        at = (len(out) + row, col)
        return out + typed + [rule] + under, at

    @staticmethod
    def typed(line, n, cols):
        return [("❯ " if not n and not i else "  ") + w for i, w in enumerate(Chat.hard(line, cols - 4))]

    @staticmethod
    def hard(line, cols):
        """Cut at the edge and nowhere else: the cursor's place is counted from these."""
        out, cur, n = [], "", 0
        for c in line.replace("\t", " "):
            w = width(c)
            if n + w > cols:
                out.append(cur)
                cur, n = "", 0
            cur, n = cur + c, n + w
        return out + [cur]

    def draw(self):
        live, at = self.live()
        new, self.new = self.new, []
        self.scr.draw(new, live, at)

    def run(self):
        was = termios.tcgetattr(0)
        for s in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, lambda *a: sys.exit(0))
        resized = []
        signal.signal(signal.SIGWINCH, lambda *a: (resized.append(1), self.wake()))
        tty.setraw(0)
        try:
            self.scr.out("\x1b[?2004h")
            self.new = [f"  {self.kind.brand}, through {self.kind.maker}'s own program · opsbox"]
            for who, t in said_before(self.o.record, 6000)[-6:]:
                self.new += [""] + self.scr.lines("❯ " if who == "user" else "● ", t)
            for l in self.new:
                self.scr.out(l + "\r\n")
                self.scr.kept.append(l)
            self.new = []
            if not self.begin():
                self.note(self.trouble.words.replace("API Error: ", ""))
            due = 0.0
            while True:
                quick = self.busy or bool(self.asks) or bool(self.maker and any(not h.over for h in self.maker.helpers.values()))
                late = bool(self.keys.buf) and not self.keys.paste
                try:
                    ready = select.select([0, self.r], [], [], 0.06 if late else max(0.0, due - time.time()) if quick else 30)[0]
                except InterruptedError:
                    ready = []
                if self.r in ready:
                    try:
                        os.read(self.r, 65536)
                    except OSError:
                        pass
                if 0 in ready:
                    try:
                        data = os.read(0, 65536)
                    except OSError:
                        data = b""
                    if not data:
                        return
                    for k in self.keys.feed(data):
                        self.key(*k)
                elif late:
                    for k in self.keys.parse(True):
                        self.key(*k)
                if self.maker and self.maker.rpc and not self.maker.pump():
                    self.gone()
                if resized:
                    resized.clear()
                    self.scr.again()
                if time.time() >= due:
                    due, self.frame = time.time() + 0.25, self.frame + 1
                    if self.maker:
                        self.maker.tick()
                    if self.busy and not self.asks and not self.tools and time.time() - self.last > QUIET and \
                            not any(not h.over for h in self.maker.helpers.values()):
                        self.gone(f"API Error: no word from {self.kind.brand} for {QUIET // 60} minutes")
                self.draw()
        finally:
            # The maker's program first: the window may be gone, and nothing may be left running behind it.
            for s in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(s, signal.SIG_IGN)
            if self.maker:
                for h in self.maker.helpers.values():
                    h.finish(halted=False)
                self.maker.close()
            try:
                termios.tcsetattr(0, termios.TCSADRAIN, was)
                self.scr.out("\x1b[?2004l\x1b[?25h\r\n")
            except (OSError, termios.error):
                pass

    def gone(self, words=""):
        """The maker's program ended, or went silent. It is started again with the next message."""
        for h in self.maker.helpers.values():
            h.finish()
        self.asks.clear()
        self.maker.close()
        self.trouble = Refused(words or f"API Error: {self.kind.prog} ended in the middle of its work")
        if self.busy:
            self.on_end("failed", self.trouble.words, "server_error")


# --- one question, one answer --------------------------------------------------------------------------------
class Once:
    """The same maker's program for one question: no window, no record, and no step is allowed."""

    def __init__(self):
        self.ev, self.text, self.mid, self.end = threading.Event(), "", None, None

    def wake(self):
        self.ev.set()

    def handover(self):
        return ""

    def held(self):
        return self.text

    def hold(self, t):
        self.text = t

    def on_words(self, t, mid, whole=False):
        if mid != self.mid or whole:
            self.text, self.mid = "", mid
        self.text += t

    def on_ask(self, name, inp, answer, **kw):
        answer(False)

    def on_end(self, how, words="", kind="", usage=None):
        self.end = (how, words, kind, usage)

    def _nothing(self, *a, **k):
        pass

    note = lost = moved = on_wake = on_tool = on_result = plan = again = _nothing


def once(o, Kind):
    ui = Once()
    m = Kind(o, ui)
    stream = o.format == "stream-json"
    say = lambda x: print(json.dumps(x), flush=True)  # noqa: E731
    words, bad = "", ""
    try:
        try:
            m.start()
            if stream:
                say({"type": "system", "subtype": "init", "model": m.model, "session_id": m.sid})
                win = {k: {"utilization": u, "resetsAt": r} for k, (u, r) in m.usage().items()}
                if win:
                    say({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": win}})
            m.send(o.words)
            until = time.time() + int(os.environ.get("OPSBOX_AGENT_ONCE") or 80)
            while not ui.end and time.time() < until:
                ui.ev.wait(0.5)
                ui.ev.clear()
                if not m.pump():
                    break
            how, why, _, _ = ui.end or ("failed", f"API Error: {Kind.prog} did not answer", "", None)
            words, bad = ui.text.strip(), why if how != "done" else ""
        except Refused as e:
            bad = e.words
        except Exception as e:
            bad = f"API Error: {Kind.prog} could not be asked: {type(e).__name__}: {one_line(str(e), 200)}"
    finally:
        m.close()
        m.forget()
    if stream:
        say({"type": "assistant", "message": {"role": "assistant", "model": m.model, "content": [{"type": "text", "text": bad or words}]}})
        say({"type": "result", "subtype": "success" if not bad else "error", "is_error": bool(bad), "result": bad or words})
    else:
        print(bad or words)
    return 1 if bad else 0


# --- how it is started ------------------------------------------------------------------------------------------
class Opts:
    """Claude Code's arguments, as far as the console uses them. One it does not know is passed over: a later
    console may send it, and a chat that will not start is worse than a switch without effect."""
    TAKES = {"--session-id", "--resume", "-r", "--model", "--effort", "--append-system-prompt", "--append-system-prompt-file", "--system-prompt", "--disallowedTools",
             "--allowedTools", "--tools", "--add-dir", "--permission-mode", "--output-format", "--input-format", "--settings", "--mcp-config", "--fallback-model",
             "--max-turns", "--setting-sources"}

    def __init__(self, argv, Kind):
        got, dirs, i, words = {}, [], 0, []
        self.once = self.version = False
        self.mode = "default"
        while i < len(argv):
            a, _, v = argv[i].partition("=") if argv[i].startswith("--") else (argv[i], "", "")
            i += 1
            if a in self.TAKES:
                if not v and i < len(argv):
                    v = argv[i]
                    i += 1
                if a == "--add-dir":
                    dirs.append(v)
                    while i < len(argv) and argv[i].startswith("/"):
                        dirs.append(argv[i])
                        i += 1
                got[a] = v
            elif a in ("-p", "--print"):
                self.once = True
            elif a == "--dangerously-skip-permissions":
                self.mode = "bypassPermissions"
            elif a in ("--version", "-v"):
                self.version = True
            elif not a.startswith("-"):
                words.append(a)
        if self.once:
            self.mode = "default"
        elif got.get("--permission-mode"):
            self.mode = got["--permission-mode"]
        self.words = " ".join(words)
        self.conv = "" if self.once else got.get("--resume") or got.get("-r") or got.get("--session-id") or str(uuid.uuid4())
        if self.conv and not re.fullmatch(r"[0-9A-Za-z-]{6,64}", self.conv):
            sys.exit("not a chat's id: " + self.conv[:80])
        self.model = got.get("--model") or Kind.default
        # A box whose owner moved here from another agent may still hold that one's model for a moment.
        if not self.model.startswith(("gemini-",) if Kind is Gemini else ("gpt-", "o", "codex-")):
            self.model = Kind.default
        self.effort, self.format = got.get("--effort", ""), got.get("--output-format", "text")
        self.dirs = [d for d in dirs if os.path.isdir(d)]
        self.cwd = os.getcwd()
        told = [got.get("--system-prompt", ""), got.get("--append-system-prompt", "")]
        if not self.once:
            told.append(TELL)
            for f in (os.environ.get("OPSBOX_NOTES") or "").split(":"):
                try:
                    with open(f, encoding="utf-8", errors="replace") as h:
                        told.append(f"# {f}\n\n" + h.read(24000))
                except OSError:
                    pass
        self.told = "\n\n".join(t for t in told if t.strip())
        proj = os.path.join(HOME, ".claude", "projects", re.sub(r"[/.]", "-", self.cwd))  # as the console names it (_PROJ)
        self.record = os.path.join(proj, self.conv + ".jsonl")
        self.folder = os.path.join(proj, self.conv)
        self.map = os.path.join(self.folder, "agent.json")


def main():
    who = os.path.basename(sys.argv[0]) + " " + (os.environ.get("OPSBOX_AGENT") or "")
    Kind = Gemini if "gemini" in who else ChatGPT if "chatgpt" in who else None
    if not Kind:
        sys.exit("start this as agent-gemini or agent-chatgpt")
    o = Opts(sys.argv[1:], Kind)
    if o.version:
        prog = os.environ.get("AGY_BIN" if Kind is Gemini else "CODEX_BIN") or shutil.which(Kind.prog) or "/usr/local/bin/" + Kind.prog
        r = subprocess.run([prog, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        print((r.stdout or r.stderr).strip())
        return r.returncode
    if o.once:
        if not o.words and not sys.stdin.isatty():
            o.words = sys.stdin.read()
        return once(o, Kind)
    if not os.isatty(0):
        sys.exit("a chat needs a terminal; -p asks one question without one")
    Chat(o, Kind).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
