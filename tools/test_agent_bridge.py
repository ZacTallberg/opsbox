"""Gemini and ChatGPT in the console's chats, with the makers' own programs (docs/ADR/K017).

Run by check-agents.sh:  test_agent_bridge.py <kit folder> <gemini|chatgpt>
The real console functions open a chat, type into it, read its screen and its record, stop it and bring it back;
behind them are the real `agy` or `codex`, and behind those the stand-in servers of standin_models.py, so no
account is needed and nothing leaves the machine. Its own tmux socket, HOME and state folder.
"""
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

kit, agent = os.path.abspath(sys.argv[1]), sys.argv[2]
G = agent == "gemini"
only = sys.argv[3:]  # the names of the parts to run; none is all of them
home = tempfile.mkdtemp(prefix="agent-bridge-")
sock = "agtest-%d" % os.getpid()
work = os.path.join(home, "work")
for d in ("work", "state/live", "state/owners", "bin", ".codex"):
    os.makedirs(os.path.join(home, d))
bridge = os.path.join(home, "bin", "agent-" + agent)
shutil.copy(os.path.join(kit, "agent-bridge.py"), bridge)
os.chmod(bridge, 0o755)
for k in ("TMUX", "TMUX_PANE", "CC_SESSION_ID", "CC_RESUME_ID", "CONSOLE_CHAT", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY"):
    os.environ.pop(k, None)
MODEL = "gemini-4-neon-high" if G else "gpt-6.3-astra"
os.environ.update({
    "HOME": home, "TERM_TMUX_SOCKET": sock, "TERM_CWD": work, "TERM_CMD": "bash " + os.path.join(kit, "claude-launch.sh"),
    "CONSOLE_STATE_DIR": os.path.join(home, "state"), "CLAUDE_BIN": bridge, "CC_CLAUDE_FLAGS": "--dangerously-skip-permissions",
    "CONSOLE_MAX_LIVE": "6", "TERM_TMUX_SESSION": "keep", "CC_MODEL": MODEL, "CONSOLE_FALLBACK_MODEL": "",
    "OPSBOX_AGENT_RELAY": os.path.join(home, "agent-relay.json"),
    "GEMINI_API_KEY": "stand-in", "GOOGLE_GEMINI_BASE_URL": "http://127.0.0.1:8099", "SK": "stand-in",
    "OPSBOX_CODEX_ARGS": """-c model_provider=standin -c 'model_providers.standin={name="standin",base_url="http://127.0.0.1:8099/v1",env_key="SK",wire_api="responses"}'"""})
if G:
    os.makedirs(home + "/.gemini/antigravity-cli")
    with open(home + "/.gemini/antigravity-cli/settings.json", "w") as f:
        json.dump({"modelProvider": "gemini"}, f)
spec = importlib.util.spec_from_file_location("console_api", os.path.join(kit, "console_api.py"))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
c.TIDY_GRACE = 0
S, bad, N = "u-test", 0, 4 if G else 5  # (both agents may be tried at once: each looks for its own commands)
signal.signal(signal.SIGTERM, lambda *a: sys.exit(1))


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, ("" if ok else "-> " + str(detail)[:1500]), flush=True)


def until(fn, secs=20):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.15)
    return fn()


def rows(conv):
    try:
        with open(c._transcript(conv), encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def window(conv):
    return next((w["wid"] for w in c._windows(S) if w["conv"] == conv), "")


def pane(conv):
    return c._pane(window(conv)) or ""


def act(conv):
    return c._live_activity(window(conv))["activity"] if window(conv) else "closed"


def answers(conv):
    return [p["text"] for r in rows(conv) if r["type"] == "assistant" and r["message"].get("stop_reason") == "end_turn" for p in r["message"]["content"] if p["type"] == "text"]


def said(conv, words, secs=40):
    return until(lambda: any(words in a for a in answers(conv)) and act(conv) == "idle", secs)


def send(words):
    r = c.submit(S, words)
    if r.get("state") != "sent":  # held for the moment (it is starting, or its helpers are being stopped): the console gives it over
        w, st = next(w for w in c._windows(S) if w["conv"] == r["conv"]), {"idle_streak": 0, "waiting_since": 0.0}
        check(f"{words[:30]!r} is sent", until(lambda: c.dispatch_step(S, w, st) or not c.queue_list(S, r["conv"]), 20), r)


def fresh():
    c._ensure(S)
    r = c.new_conversation(S)
    conv = r.get("id") or c._current(S)["conv"]
    until(lambda: act(conv) == "idle" and c._box(pane(conv)), 30)
    return conv


def tools(conv):
    return [(p["name"], p["input"]) for r in rows(conv) if r["type"] == "assistant" for p in r["message"]["content"] if p["type"] == "tool_use"]


def results(conv):
    return [(p["content"], p["is_error"], r.get("toolUseResult")) for r in rows(conv) if r["type"] == "user" and isinstance(r["message"]["content"], list)
            for p in r["message"]["content"] if p["type"] == "tool_result"]


def under(pid):
    """A process and everything it started."""
    kids = subprocess.run(["pgrep", "-P", pid], capture_output=True, text=True).stdout.split()
    return [pid] + [x for k in kids for x in under(k)]


def talk():
    a = fresh()
    check("a new chat reads idle at an empty box", act(a) == "idle" and c._box(pane(a)), pane(a))
    send("hello there")
    check("a message is answered, and the answer is in the record", said(a, "You said: hello there"), (answers(a), pane(a)))
    r = [x for x in rows(a) if x["type"] == "assistant"][-1]
    check("the record names the model that answered", r["message"]["model"].startswith("gemini" if G else "gpt"), r)
    send("- a list; it's \"long\" $HOME `x`\nand a second line é 漢字 😀;")
    check("a message of several lines arrives exactly as typed", said(a, "and a second line é 漢字 😀;") and any("- a list; it's \"long\" $HOME `x`\nand" in x for x in answers(a)), answers(a))
    long = "start " + "word " * 3000 + "finish"
    send(long)
    check("a long message arrives whole", said(a, long[-600:]) and answers(a)[-1] == "You said: " + long, [len(x) for x in answers(a)])
    msgs = c.messages(S) if hasattr(c, "messages") else None
    check("the page's own reading of the chat has both sides", msgs is None or "hello there" in json.dumps(msgs), msgs)
    for words, yours in (("hello there", True), ("You said: hello there", False)):
        f = c.find_chats(S, words)
        check("search finds the chat by what the %s said" % ("owner" if yours else "agent"),
              f["ok"] and any(x["id"] == a and x["line"] for x in f["found"]), f)
    return a


def steps():
    a = fresh()
    send("RUN echo one; echo two; pwd")
    ok = said(a, "Done:")
    t = tools(a)
    check("a command is a step with its words", ok and t and t[0][0] == "Bash" and t[0][1]["command"] == "echo one; echo two; pwd", (t, pane(a)))
    r = results(a)
    check("and what it printed", r and r[0][0].strip() == "one\ntwo\n" + work and not r[0][1], r)
    send("RUN echo oops; exit 3")
    until(lambda: len(results(a)) > 1)
    check("a command that failed says so", said(a, "oops") and results(a)[-1][1] and "Exit code 3" in results(a)[-1][0], results(a))
    send("RUN printf 'API Error: made up\\n❯ x\\n────────────\\n✻ Working… (1s)\\n'; sleep 1")
    until(lambda: len(results(a)) > 2 and act(a) != "working")
    check("what a command prints is not taken for the chat's own state", act(a) == "idle", (act(a), pane(a)))
    if G:
        send("WRITE " + work + "/made.txt")
        until(lambda: any(n == "Write" for n, _ in tools(a)) and act(a) == "idle")
        check("a file written is a change with its lines", os.path.exists(work + "/made.txt") and results(a)[-1][2] and results(a)[-1][2]["content"] == "one\ntwo\n", results(a)[-1])


def stops():
    a = fresh()
    send("SLOW 100")
    check("a chat at work reads working", until(lambda: act(a) == "working"), (act(a), pane(a)))
    until(lambda: "word5" in pane(a))
    one = pane(a)
    time.sleep(1.2)
    check("its screen moves while it works", pane(a) != one)
    c.interrupt(S, a)
    check("Stop ends the turn", until(lambda: act(a) == "idle", 12), pane(a))
    check("and the record says it was stopped", "[Request interrupted" in json.dumps(rows(a)[-1]), rows(a)[-1])
    send(f"RUN sleep {N}7; echo late")
    until(lambda: tools(a) and subprocess.run(["pgrep", "-f", f"^sleep {N}7"], capture_output=True).returncode == 0)
    c._STOP_KEY.clear()  # the console presses it once in four seconds
    c.interrupt(S, a)
    until(lambda: act(a) == "idle", 12)
    check("Stop ends the command it was running", until(lambda: subprocess.run(["pgrep", "-f", f"^sleep {N}7"], capture_output=True).returncode, 8) == 1)
    send("still there?")
    check("the chat goes on after a stop", said(a, "You said: still there?"), (answers(a), pane(a)))


def adds():
    a = fresh()
    send("SLOW 25")
    until(lambda: "word3" in pane(a))
    c.send_text(window(a), "also this")
    check("words added to a turn are in the record as added", until(lambda: any(r["type"] == "attachment" for r in rows(a))), rows(a)[-1])
    check("and are answered in the same chat", said(a, "also this"), (answers(a), pane(a)))
    check("with one end to the turn", until(lambda: act(a) == "idle") and pane(a).count("✻ Worked for") == 1, pane(a))


def returns():
    a = fresh()
    send("the first thing")
    said(a, "the first thing")
    mine = under(c._tmux("display-message", "-p", "-t", window(a), "#{pane_pid}").stdout.strip())
    c._tmux("kill-window", "-t", window(a))
    until(lambda: act(a) == "closed")
    check("a closed chat's program ends with it", len(mine) > 1 and until(lambda: not any(os.path.exists("/proc/" + p) for p in mine), 8), mine)
    fresh()
    c.resume(S, a)
    until(lambda: act(a) == "idle" and c._box(pane(a)), 30)
    check("a chat brought back shows what was said", "the first thing" in pane(a), pane(a))
    send("LAST")
    check("and still knows it", said(a, "Before this you said: the first thing"), answers(a))
    # Claude has it for a while: it writes the record itself, and leaves this agent's own note of the chat alone.
    with open(os.path.join(c._PROJ, a + ".jsonl"), "a") as f:
        for kind, words in (("user", "what Claude was asked"), ("assistant", "what Claude said")):
            f.write(json.dumps({"type": kind, "uuid": words, "version": "2.1.300", "message": {"role": kind, "content": [{"type": "text", "text": words}]}}) + "\n")
    pid = c._tmux("display-message", "-p", "-t", window(a), "#{pane_pid}").stdout.strip()
    old = [p for p in under(pid) if p != pid]
    subprocess.run(["pkill", "-f", "agent-" + agent + ".*" + a])
    until(lambda: not any(os.path.exists("/proc/" + p) for p in old[:1]), 10)
    until(lambda: act(a) == "idle" and "LAST" in pane(a) and c._box(pane(a)) and len(under(pid)) > 2, 30)
    until(lambda: act(a) == "idle" and "LAST" in pane(a), 30)
    with open(os.environ.get("STANDIN_LOG") or "/dev/null") as f:
        f.seek(0, 2)
        time.sleep(1)
        send("who had this chat before?")
        said(a, "who had this chat before?")
        log = f.read()
    check("a chat another agent held is handed over with its record", "The owner: the first thing" in log and "The agent: what Claude said" in log, (pid, log[-1500:]))


def model():
    a = fresh()
    other = "gemini-3.8-flash-high" if G else "gpt-6.1-sol"
    names = [m for m in ([] if G else c_models()) if m != MODEL]
    other = names[0] if names else other
    want, had = other, c._short
    check("a chat is moved to another model where it stands", c._in_place(window(a), want), (want, had(want), pane(a)))
    send("after the move")
    said(a, "after the move")
    got = [r["message"]["model"] for r in rows(a) if r["type"] == "assistant"]
    check("and the next answer is that model's", got and got[-1] == want, got)


def c_models():
    p = subprocess.run([os.environ.get("CODEX_BIN") or "codex", "app-server"], input='{"id":1,"method":"initialize","params":{"clientInfo":{"name":"t","version":"1"}}}\n{"method":"initialized"}\n{"id":2,"method":"model/list","params":{}}\n',
                       capture_output=True, text=True, timeout=20)
    for l in p.stdout.splitlines():
        o = json.loads(l)
        if o.get("id") == 2:
            return [m["model"] for m in o["result"]["data"]]
    return []


def errors():
    a = fresh()
    send("LIMIT")
    ok = until(lambda: any(r.get("isApiErrorMessage") for r in rows(a)), 60)
    e = next((r for r in rows(a) if r.get("isApiErrorMessage")), {})
    check("a used-up allowance is told as one", ok and e.get("error") == "rate_limit" and "You've hit your" in e["message"]["content"][0]["text"], (e, pane(a)))
    check("and the chat reads as failed", until(lambda: act(a) == "error", 5), (act(a), pane(a)))
    send("BROKEN")
    ok = until(lambda: sum(bool(r.get("isApiErrorMessage")) for r in rows(a)) > 1, 90)
    e = [r for r in rows(a) if r.get("isApiErrorMessage")][-1]
    check("an outage is told as one", ok and e["error"] == "server_error" and e["message"]["content"][0]["text"].startswith("API Error"), (e, pane(a)))
    send("and now?")
    check("the chat goes on after a failure", said(a, "You said: and now?"), (answers(a), pane(a)))
    subprocess.run(["pkill", "-KILL", "-f", "agy acp" if G else "codex.*app-server"])
    time.sleep(1)
    send("after a crash LAST")
    check("a crash of the maker's program is mended by the next message", said(a, "after a crash LAST"), (answers(a), pane(a)))


def helpers():
    a = fresh()
    send("HELP RUN sleep 6; echo helped")
    ok = until(lambda: (c._crew(a) or [])[:1] and c._crew(a)[0]["state"] == "working", 30)
    crew = c._crew(a)
    check("a helper at work is listed", ok, (crew, pane(a)))
    check("its row stands under the mode line", until(lambda: c._helpers(pane(a))["agents"] == 1, 5), pane(a))
    check("and is a step of the chat", any(n == "Agent" for n, _ in tools(a)), tools(a))
    until(lambda: act(a) == "idle" and c._crew(a) == [], 60)
    check("finished, it is at work no more", c._crew(a) == [] and act(a) == "idle", (c._crew(a), pane(a)))
    done = c._crew(a, since=1)
    if done:
        with open(os.path.join(c._PROJ, a, "subagents", "agent-" + done[0]["agent"] + ".jsonl")) as f:
            rec = f.read()
        check("its own steps and answer are kept", '"Bash"' in rec and "helped" in rec and '"end_turn"' in rec, rec[-1500:])
    else:
        check("its own steps and answer are kept", False, "no helper")
    send(f"HELP RUN sleep {N}1; echo late")
    until(lambda: subprocess.run(["pgrep", "-f", f"^sleep {N}1"], capture_output=True).returncode == 0, 30)
    r = c.interrupt(S, a)
    gone = until(lambda: subprocess.run(["pgrep", "-f", f"^sleep {N}1"], capture_output=True).returncode == 1, 25)
    check("Stop stops the helpers too", gone and until(lambda: act(a) == "idle" and c._crew(a) == [], 20), (r, c._crew(a), pane(a)))
    send("and after that?")
    check("the chat goes on", said(a, "and after that?"), (answers(a), pane(a)))


def asks():
    c._tmux("set-environment", "-g", "CC_CLAUDE_FLAGS", "--permission-mode default")
    a = fresh()
    f = work + "/asked"
    word = "RUN " if G else "OUT "  # ChatGPT asks only about what must leave its sandbox
    send(word + "touch " + f)
    q = until(lambda: c._ask(pane(a)), 25)
    check("an approval is a question the page can show", q and q["approve"] and "touch " + f in q["command"], (q, pane(a)))
    check("nothing ran before the yes", not os.path.exists(f))
    c._tmux("send-keys", "-t", window(a), "Enter")
    check("yes lets it run", until(lambda: os.path.exists(f), 10) and until(lambda: act(a) == "idle"), pane(a))
    send(word + "rm " + f)
    until(lambda: c._ask(pane(a)), 25)
    c._tmux("send-keys", "-t", window(a), "Escape")
    check("no keeps it from running, and the chat goes on", until(lambda: act(a) == "idle", 15) and os.path.exists(f), pane(a))
    send(word + "rm " + f)
    until(lambda: c._ask(pane(a)), 25)
    c._STOP_KEY.clear()
    c.interrupt(S, a)
    check("Stop with a question on screen ends the turn, and not the question alone",
          until(lambda: act(a) == "idle", 15) and "[Request interrupted" in json.dumps(rows(a)[-1]) and os.path.exists(f), (rows(a)[-1], pane(a)))
    send("and now?")
    check("and the chat goes on", said(a, "You said: and now?"), pane(a))
    c._tmux("set-environment", "-g", "CC_CLAUDE_FLAGS", "--dangerously-skip-permissions")


def small():
    """What the stand-in servers do not say, said to the bridge itself."""
    sp = importlib.util.spec_from_file_location("agent_bridge", os.path.join(kit, "agent-bridge.py"))
    b = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(b)
    t = time.time()
    b.clip("x" * 200000, 100), b.wrap("word " * 40000, 100)
    old = ["{", "  a,", "}", ""] * 2500
    got = b.patch("\n".join(old), "\n".join(old[:5000] + ["new"] + old[5001:9000] + ["last"] + old[9000:]))
    check("a very long line and a long repetitive file take no time", time.time() - t < 3, time.time() - t)
    check("and what changed in it is there, at its place", any("+new" in g["lines"] for g in got) and any("+last" in g["lines"] for g in got) and got[0]["oldStart"] == 4998, [(g["oldStart"], len(g["lines"])) for g in got])
    check("a small change reads as before", b.patch("a\nb\nc", "a\nB\nc") == [{"oldStart": 1, "oldLines": 3, "newStart": 1, "newLines": 3, "lines": [" a", "-b", "+B", " c"]}], b.patch("a\nb\nc", "a\nB\nc"))
    keys = b.Keys()
    check("a tab in what the person sends stays", keys.feed(b"a:\tb") == [("text", "a:\tb")])
    kind = b.Gemini if G else b.ChatGPT
    m = kind.__new__(kind)
    check("401 in the middle of a name is not a sign-in", m.why({"message": "no rollout 0a4401bc"}).kind == "server_error")

    class UI(b.Once):
        halt, cards = False, []

        def on_ask(self, name, inp, answer, **kw):
            self.cards = self.cards + [(name, inp, answer)]

    class Line:
        def __init__(self):
            self.box, self.sent = b.queue.Queue(), []

        def take(self, o):
            return False

        def __getattr__(self, what):
            return lambda *a: self.sent.append((what, a))
    ui = UI()
    m.__dict__.update(o=None, ui=ui, rpc=Line(), sid="main", open={}, helpers={}, sent=0, turn="", model="", early=[])
    if G:
        m.open["t1"] = ("Bash", {"command": "make it"})
        ok = {"options": [{"kind": "allow_once", "optionId": "y"}, {"kind": "reject_once", "optionId": "n"}]}
        m.asked(1, "session/request_permission", {**ok, "toolCall": {"toolCallId": "t1"}})
        m.asked(2, "session/request_permission", {**ok, "toolCall": {"toolCallId": "t2", "title": "Do a thing"}})
        check("a question that only names its step shows the step", [x[1].get("command") for x in ui.cards] == ["make it", "Do a thing"], ui.cards)
    else:
        class H:
            open = {"f9-0": ("Edit", {"file_path": "/h/one"})}
        m.helpers["helper"] = H()
        both = {"type": "fileChange", "id": "f1", "changes": [{"path": "/a/one", "kind": {"type": "add"}, "diff": "x"}, {"path": "/a/two", "kind": {"type": "update"}, "diff": "@@ -1 +1 @@\n-a\n+b"}]}
        m.told("item/started", {"threadId": "main", "item": both})
        m.asked(1, "item/fileChange/requestApproval", {"threadId": "main", "itemId": "f1"})
        m.asked(2, "item/fileChange/requestApproval", {"threadId": "helper", "itemId": "f9"})
        check("a question about several files names each of them, and a helper's its own", [x[1]["file_path"] for x in ui.cards] == ["/a/one\n/a/two", "/h/one"], ui.cards)
        ui.halt = True
        m.told("turn/started", {"threadId": "main", "turn": {"id": "T"}})
        check("a turn stopped before it had begun is stopped as it begins", any(a[0] == "turn/interrupt" for _, a in m.rpc.sent if a), m.rpc.sent)
        m.rpc.box.put({"method": "thread/tokenUsage/updated", "params": {"threadId": "main", "tokenUsage": {"last": {"inputTokens": None, "outputTokens": None}}}})
    m.rpc.box.put({"method": "session/update" if G else "item/started", "params": {"sessionId": "main", "threadId": "main", "update": [1], "item": [1]}})
    check("a message in a shape nobody foresaw does not end the chat", m.pump() is True)
    m.rpc = None
    ui.cards[0][2](True)
    check("a yes after the program has ended does no harm", True)


def sandbox():
    """The kit's own way: commands run by themselves in ChatGPT's sandbox, and its reviewer looks at one that must leave it."""
    if G:
        return
    # /k is a folder it may only read, as the one with the owner's attachments is.
    c._tmux("set-environment", "-g", "CC_CLAUDE_FLAGS", "--permission-mode auto --add-dir /k --add-dir /tmp")
    a = fresh()
    send("RUN echo in the $((40 + 2)) box; echo x > /k/no || echo not there")
    ok = said(a, "Done:")
    check("a command runs by itself in the sandbox", ok and "in the 42 box" in results(a)[0][0] and "not there" in results(a)[0][0], results(a))
    send("OUT echo out $((40 + 3))")
    check("the reviewer lets one leave it", said(a, "out 43"), answers(a))
    send("OUT echo forbidden-by-the-stand-in $((40 + 4))")
    check("what it refuses is not run, and says why", said(a, "says no") and "stand-in 44" not in answers(a)[-1], answers(a))
    c._tmux("set-environment", "-g", "CC_CLAUDE_FLAGS", "--dangerously-skip-permissions")


def hooks():
    """The action log and the guard, asked by the maker's own program (kit/agent-hook.py)."""
    log, f = home + "/actions", home + "/.gemini/config/hooks.json" if G else "/etc/codex/hooks.json"
    if not G and os.getuid():
        return print("skip the hooks: ChatGPT reads them from /etc/codex, which only root can write")
    open(log, "w").close()
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, "w") as o:
        subprocess.run([sys.executable, os.path.join(kit, "agent-hook.py"), "--file", agent, "/mnt/kept", log], stdout=o, check=True)
    os.chmod(f, 0o444)
    a = fresh()
    send("RUN echo looked")
    said(a, "looked")
    with open(log) as o:
        got = [json.loads(x) for x in o]
    check("a step is in the action log, under the chat's name", any(g["chat"] == a and g["tool"] == "Bash" and "echo looked" in g["what"] for g in got), (got, pane(a)))
    send("RUN echo rm /mnt/kept/one")
    said(a, "Done:")
    check("what the guard refuses does not run, and the chat is told why", until(lambda: "nothing is deleted from the backups" in json.dumps([results(a)[-1:], answers(a)[-1:]]), 10) and not any(x[0].startswith("rm /mnt") for x in results(a)), (results(a), pane(a)))
    send("and after that?")
    check("the chat goes on", said(a, "and after that?"), (answers(a), pane(a)))
    os.unlink(f)


def moves():
    """The sign-in goes to the box's relay while a chat is open (kit/agent-relay.py), and comes back."""
    a = fresh()
    send("before the relay")
    said(a, "before the relay")

    def program():
        for p in under(c._tmux("display-message", "-p", "-t", window(a), "#{pane_pid}").stdout.strip()):
            try:
                with open(f"/proc/{p}/cmdline") as f, open(f"/proc/{p}/environ") as e:
                    line, env = f.read().split("\0"), e.read().split("\0")
            except OSError:
                continue
            if "agent-" + agent not in " ".join(line) and any(os.path.basename(x) in ("agy", "codex", "antigravity") for x in line[:1]):
                return p, line, env
        return "", [], []
    was = program()[0]
    with open(os.environ["OPSBOX_AGENT_RELAY"], "w") as f:
        json.dump({agent: {"held": True, "proven": True, "kind": "key", "port": 8099}}, f)
    send("LAST")
    check("an open chat goes on when the relay takes the sign-in", said(a, "Before this you said: before the relay"), answers(a))
    now, line, env = program()
    check("  with the program started again, on the relay's address", was and now and now != was and ("GEMINI_API_KEY=opsbox-relay" in env if G else 'openai_base_url="http://127.0.0.1:8099/v1"' in line), (was, now, line))
    os.unlink(os.environ["OPSBOX_AGENT_RELAY"])
    send("after the relay")
    check("  and when it is given back", said(a, "after the relay") and program()[0] != now, answers(a))


def one():
    r = subprocess.run([bridge, "-p", "name this", "--model", MODEL, "--effort", "low", "--tools", "", "--no-session-persistence", "--system-prompt", "You name chats.",
                        "--disable-slash-commands", "--strict-mcp-config"], capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=work, timeout=90)
    check("one question is answered alone", r.returncode == 0 and r.stdout.strip() == "You said: name this", (r.returncode, r.stdout, r.stderr))
    r = subprocess.run([bridge, "-p", "RUN touch " + work + "/never", "--model", MODEL], capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=work, timeout=90)
    check("and can run nothing", not os.path.exists(work + "/never") and "exited with code 0" not in r.stdout, r.stdout)
    r = subprocess.run([bridge, "-p", "LIMIT", "--model", MODEL, "--output-format", "stream-json", "--verbose"], capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=work, timeout=90)
    check("a refusal is an error with the maker's words", r.returncode == 1 and "You've hit your" in r.stdout, r.stdout)
    if G:
        left = subprocess.run(["find", home + "/.gemini/antigravity-cli/conversations", "-type", "f"], capture_output=True, text=True).stdout
        check("it leaves no conversation behind", len({x[:x.find(".")] for x in left.split()}) <= len(c._windows(S)) + 20 and "name this" not in left, left)


PARTS = [talk, steps, stops, adds, returns, model, errors, helpers, asks, small, sandbox, hooks, moves, one]
try:
    subprocess.run(["tmux", "-L", sock, "new-session", "-d", "-s", "keep", "-x", "180", "-y", "45", "tail -f /dev/null"], check=True, env=dict(os.environ))
    c._ensure(S)
    until(lambda: c._current(S), 10)
    for p in PARTS:
        if not only or p.__name__ in only:
            print("--", agent, p.__name__, flush=True)
            try:
                p()
            except Exception as e:  # one part's fault is not the others'
                import traceback
                check(p.__name__ + " ran", False, traceback.format_exc())
finally:
    subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)
    time.sleep(1)
    if not os.environ.get("KEEP"):
        shutil.rmtree(home, ignore_errors=True)
print("all good" if not bad else f"{bad} failed")
sys.exit(bool(bad))
