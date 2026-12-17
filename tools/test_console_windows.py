"""One window per chat (docs/ADR/0006), proven on a scratch tmux server with a stand-in for the CLI.

Run by check-console.sh:  test_console_windows.py <console_api.py> <claude-launch.sh>
Nothing here touches the live console: its own tmux socket, HOME and state directory.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
api_path, launch_path = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
home = tempfile.mkdtemp(prefix="console-windows-")
sock = "optest-%d" % os.getpid()
work = os.path.join(home, "work")
os.makedirs(work)
os.makedirs(os.path.join(home, "state", "live"))
os.makedirs(os.path.join(home, "state", "owners"))
env = {
    "HOME": home, "TERM_TMUX_SOCKET": sock, "TERM_CWD": work, "TERM_CMD": "bash " + launch_path,
    "CONSOLE_STATE_DIR": os.path.join(home, "state"), "CLAUDE_BIN": os.path.join(here, "fake_claude.sh"),
    "FAKE_DIALOG": os.path.join(here, "fixtures", "claude-2.1.322-bash-approval.txt"),
    "CC_CLAUDE_FLAGS": "--dangerously-skip-permissions", "CONSOLE_MAX_LIVE": "3", "TERM_TMUX_SESSION": "keep",
}
os.environ.update(env)
for k in ("TMUX", "TMUX_PANE"):
    os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("console_api", api_path)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

S = "u-test"
bad = 0


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, ("" if ok else "-> " + str(detail)))


def until(fn, secs=10):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.15)
    return fn()


def record(conv):
    try:
        with open(c._transcript(conv), encoding="utf-8") as f:
            rows = [json.loads(l)["message"]["content"] for l in f if l.strip()]
            return [r if isinstance(r, str) else " ".join(p.get("text", "") for p in r) for r in rows]
    except OSError:
        return []


def act(conv):
    w = next((w for w in c._windows(S) if w["conv"] == conv), None)
    return c._live_activity(w["wid"])["activity"] if w else "closed"


def pid_of(conv):
    w = next((w for w in c._windows(S) if w["conv"] == conv), None)
    return c._tmux("display-message", "-p", "-t", w["wid"], "#{pane_pid}").stdout.strip() if w else ""


def ready(conv):
    return until(lambda: act(conv) == "idle" and "FAKE claude" in (c._pane(next(
        w["wid"] for w in c._windows(S) if w["conv"] == conv)) or ""))


try:
    # The tmux server holds the environment every window starts with, as the backbone unit does.
    subprocess.run(["tmux", "-L", sock, "new-session", "-d", "-s", "keep", "-x", "180", "-y", "45", "tail -f /dev/null"],
                   check=True, env=dict(os.environ))
    c._ensure(S)
    # A phone-sized browser terminal stays attached throughout, as the bridge attaches one.
    import fcntl
    import pty
    import struct
    import termios
    import threading
    client, fd = pty.fork()
    if client == 0:
        os.execvpe("tmux", ["tmux", "-L", sock, "attach-session", "-t", S], dict(os.environ, TERM="xterm-256color"))
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 48, 0, 0))

    def drain():
        try:
            while os.read(fd, 65536):
                pass
        except OSError:
            pass
    threading.Thread(target=drain, daemon=True).start()
    a = until(lambda: (c._current(S) or {}).get("conv"))
    check("the session's first window names its conversation", bool(a), c._windows(S))
    ready(a)
    check("a chat at its prompt reads idle", act(a) == "idle", act(a))

    # --- a chat keeps working when another is opened ---------------------------------------
    r = c.submit(S, "work 5")
    check("a message to a free chat is sent at once", r.get("state") == "sent", r)
    check("the chat reads working", until(lambda: act(a) == "working"), act(a))
    pid_a = pid_of(a)
    r = c.new_conversation(S)
    b = r.get("id")
    check("New chat opens a second window", r.get("ok") and b and b != a and len(c._windows(S)) == 2, (r, c._windows(S)))
    check("the new chat is the one on screen", c.status(S)["live_id"] == b, c.status(S)["live_id"])
    sizes = c._tmux("list-windows", "-t", S, "-F", "#{window_width}x#{window_height}").stdout.split()
    clients = c._tmux("list-clients", "-t", S, "-F", "#{client_width}").stdout.split()
    check("every chat's window keeps the fixed size with a narrow browser attached", sizes == ["180x45", "180x45"] and clients == ["48"], (sizes, clients))
    check("the first chat is still the same process, still working", pid_of(a) == pid_a and act(a) == "working", (pid_of(a), pid_a, act(a)))
    ready(b)
    st = c.status(S)
    check("status counts the chat working in the background", st["background"] == {"working": 1, "needs_you": 0, "running": 1}, st["background"])
    check("the new chat reads idle while the other works", st["activity"] == "idle", st["activity"])

    r = c.submit(S, "hello from b")
    check("a message goes to the chat on screen only",
          until(lambda: "hello from b" in record(b)) and "hello from b" not in record(a), (record(a), record(b)))
    check("the chat left behind finishes its work unwatched", until(lambda: "done work 5" in record(a), 12), record(a))
    convs = {x["id"]: x for x in c.conversations(S)}
    check("the chat list shows both, the one on screen marked",
          convs.get(a, {}).get("running") and not convs[a]["live"] and convs.get(b, {}).get("live"), convs)

    # --- held messages stay with their chat -------------------------------------------------
    c.resume(S, a)
    check("opening a running chat selects its window, same process", c.status(S)["live_id"] == a and pid_of(a) == pid_a and len(c._windows(S)) == 2)
    c.submit(S, "work 3")
    until(lambda: act(a) == "working")
    r = c.submit(S, "after the work")
    check("a message to a busy chat is held", r.get("state") == "queued" and len(c.queue_list(S)) == 1, r)
    c.resume(S, b)
    check("the held message is not shown in another chat", c.queue_list(S) == [] and len(c.queue_list(S, a)) == 1, c.queue_list(S))
    states = {}
    end = time.time() + 15
    while time.time() < end and "after the work" not in record(a):
        for w in c._windows(S):
            c.dispatch_step(S, w, states.setdefault(w["wid"], {"idle_streak": 0, "waiting_since": 0.0}))
        time.sleep(0.3)
    check("it is sent to its own chat once that chat is free, though another is on screen",
          "after the work" in record(a) and "after the work" not in record(b) and c.queue_list(S, a) == [], (record(a), record(b)))

    # --- new chats nobody used are not kept -------------------------------------------------
    r1 = c.new_conversation(S)
    ready(r1["id"])
    r2 = c.new_conversation(S)
    check("New chat on an unused new chat stays on it", r1["id"] == r2["id"] and len(c._windows(S)) == 3, (r1, r2, c._windows(S)))
    c.resume(S, a)
    check("leaving an unused new chat closes it", until(lambda: len(c._windows(S)) == 2) and act(r1["id"]) == "closed", c._windows(S))

    # --- a closed chat comes back from its record -------------------------------------------
    wid_b = next(w["wid"] for w in c._windows(S) if w["conv"] == b)
    c._tmux("kill-window", "-t", wid_b)
    until(lambda: act(b) == "closed")
    r = c.resume(S, b)
    ready(b)
    pane_b = c._pane(next(w["wid"] for w in c._windows(S) if w["conv"] == b))
    check("opening a closed chat resumes it in a new window", r.get("ok") and ("FAKE claude resume " + b) in pane_b, pane_b[-300:])
    check("a conversation that does not exist is refused", not c.resume(S, "0" * 8 + "-dead").get("ok"))

    # --- only finished chats are closed to stay under the limit ----------------------------
    c.resume(S, a)
    c.submit(S, "work 8")
    until(lambda: act(a) == "working")
    more = []
    for i in range(3):
        r = c.new_conversation(S)
        ready(r["id"])
        c.submit(S, "note %d" % i)
        until(lambda: record(r["id"]))
        more.append(r["id"])
        time.sleep(1.1)
    wins = {w["conv"] for w in c._windows(S)}
    check("past the limit the longest-finished chat is closed, never the working one",
          a in wins and act(a) == "working" and more[-1] in wins and b not in wins and len(wins) == 3, (wins, a, b, more))

    # --- words on screen are not state, a dialog is ----------------------------------------
    cur = more[-1]
    c.submit(S, "words")
    until(lambda: "words" in record(cur)[1:])
    time.sleep(0.5)
    check("prompt wording printed as output does not read as a question or as working", act(cur) == "idle", act(cur))
    check("Allow is refused when nothing is being asked", c.respond(S, "approve").get("error") == "no-prompt")
    c.submit(S, "ask")
    check("the approval dialog reads as needs-you", until(lambda: act(cur) == "needs-you"), act(cur))
    st = c.status(S)
    check("status describes it", (st.get("permission") or {}).get("approve") is True and st["permission"]["command"] == "touch probe.txt", st.get("permission"))
    check("a message is not typed into a dialog", c.send_text(S, "typed over").get("error") == "waiting-on-approval")
    r = c.respond(S, "approve")
    check("Allow answers it and says so only once it has gone", r.get("ok") and until(lambda: "approved" in record(cur)) and act(cur) == "idle", (r, record(cur), act(cur)))
    check("a second Allow does nothing", c.respond(S, "approve").get("error") == "no-prompt" and record(cur).count("approved") == 1)
    c.submit(S, "ask")
    until(lambda: act(cur) == "needs-you")
    r = c.respond(S, "deny")
    check("Don't cancels it", r.get("ok") and until(lambda: "denied" in record(cur)), (r, record(cur)))

    # --- a chat cut off mid-step is picked up again; one the admin stopped or left long ago is not ----
    def win(conv):
        return next(w for w in c._windows(S) if w["conv"] == conv)

    def looks(conv, k, n, ahead=120):
        return [c.keeper_step(S, win(conv), k, now=time.time() + ahead) for _ in range(n)]

    ready(cur)
    c.submit(S, "work 40")
    until(lambda: act(cur) == "working")
    k = {}
    check("the keeper leaves a working chat alone and notes that it saw it at work", looks(cur, k, 2) == ["", ""] and k.get("saw") is True, k)
    agent = subprocess.run(["pgrep", "-P", pid_of(cur), "-f", "fake_claude"], capture_output=True, text=True).stdout.split()
    subprocess.run(["kill", "-9"] + agent)
    check("its agent dies mid-step and comes back idle with the step unfinished",
          bool(agent) and until(lambda: act(cur) == "idle" and "FAKE claude resume" in (c._pane(win(cur)["wid"]) or ""), 15)
          and c.chat(S)["tail"]["open"] is True, (agent, act(cur), c.chat(S)["tail"]))
    did = looks(cur, k, 3, ahead=10) + looks(cur, k, 5)
    check("the keeper waits, then asks it once to carry on", did.count("continued") == 1 and "continued" not in did[:3]
          and until(lambda: any(c.KEEP_TEXT in r for r in record(cur))) and record(cur).count(c.KEEP_TEXT) == 1, (did, record(cur)[-3:]))
    until(lambda: c.chat(S)["tail"]["open"] is False)
    check("once it has answered, the keeper is done with it", looks(cur, k, 5) == [""] * 5 and k.get("tries") == 0, k)
    with open(c._transcript(cur), "a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "timestamp": "2026-12-17T03:00:00.000Z", "message": {"content": "do a thing"}}) + "\n")
        f.write(json.dumps({"type": "user", "timestamp": "2026-12-17T03:00:05.000Z", "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}) + "\n")
    check("a chat the admin stopped is never restarted", looks(cur, {"saw": True}, 6) == [""] * 6 and c.KEEP_TEXT not in record(cur)[-1], record(cur)[-2:])
    old = "0000aaaa-0000-4000-8000-00000000000d"
    with open(c._transcript(old), "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "timestamp": "2026-12-10T03:00:00.000Z", "message": {"content": "an old request"}}) + "\n")
        f.write(json.dumps({"type": "assistant", "timestamp": "2026-12-10T03:00:09.000Z", "message": {"stop_reason": "tool_use", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}}) + "\n")
    c._show(S, old)
    ready(old)
    k = {}
    check("an old unfinished chat that was only opened is left for the admin", looks(old, k, 6) == [""] * 6 and k.get("state") == "" and len(record(old)) == 2, (k, record(old)))
    k = {"saw": True, "tries": 4}
    did = looks(old, k, 6)
    check("after its tries are spent the keeper gives up, once, and says so", did == ["gave-up"] + [""] * 5 and len(record(old)) == 2, did)
    c._show(S, cur)
    c.PRIMARY = "absent"
    c._ensure("u-guard")
    check("a session is never started outside the backbone's tmux server", c._tmux("has-session", "-t", "u-guard").returncode != 0)
    c.PRIMARY = "keep"

    # --- the service itself, over HTTP, with its own dispatcher running ----------------------
    import socket
    import urllib.request
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    srv = subprocess.Popen([sys.executable, api_path], env=dict(os.environ, API_PORT=str(port), HEALTH_HOST="check.invalid", CONSOLE_NAMES="0", CONSOLE_KEEPER="0"),
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    def call(path, body=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), headers={"X-Console-User": "test"},
                                     data=None if body is None else json.dumps(body).encode())
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read())
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    try:
        st = until(lambda: (lambda r: r if r.get("live_id") else None)(call("/status")), 15) or {}
        check("the service answers /status for the chat on screen", st.get("live_id") == cur and st.get("activity") == "idle", st)
        r = call("/submit", {"text": "work 4", "cid": "cid-work-0001"})
        again = call("/submit", {"text": "work 4", "cid": "cid-work-0001"})
        check("POST /submit sends, and the same message sent twice is delivered once", r.get("state") == "sent" and again.get("again"), (r, again))
        until(lambda: call("/status").get("activity") == "working")
        r = call("/submit", {"text": "held over http", "cid": "cid-held-0001"})
        check("a message to the busy chat is held", r.get("state") == "queued", r)
        n = call("/new", {})
        check("POST /new opens another chat and leaves the busy one working",
              n.get("ok") and call("/status").get("live_id") == n.get("id") and act(cur) == "working", (n, act(cur)))
        check("the service's own dispatcher delivers the held message to its chat, off screen",
              until(lambda: "held over http" in record(cur), 20) and "held over http" not in record(n["id"]), record(cur))
        lst = {x["id"]: x for x in call("/conversations").get("conversations", [])}
        check("GET /conversations lists the chat running off screen", lst.get(cur, {}).get("running") and not lst[cur]["live"], lst.get(cur))
        r = call("/resume", {"id": cur})
        check("POST /resume shows it again with its record", r.get("ok") and any("held over http" in json.dumps(m) for m in call("/messages").get("messages", [])), r)
        check("POST /respond with nothing asked is refused", call("/respond", {"decision": "approve"}).get("error") == "no-prompt")
    finally:
        srv.terminate()
        err = srv.stderr.read().decode(errors="replace")
        check("the service ran without errors", "Traceback" not in err, err[-600:])

    # --- after the tmux server or the box restarts, the chats that were at work come back ---------
    convs = [w["conv"] for w in c._windows(S)][:2]
    with open(c._open_note(S), "w", encoding="utf-8") as f:
        json.dump({"working": convs}, f)
    c._tmux("kill-session", "-t", S)
    back = c.revive(S)
    check("the chats at work when the session went down are reopened, each in its own window",
          sorted(back) == sorted(convs) and until(lambda: set(convs) <= {w["conv"] for w in c._windows(S)}, 15)
          and all(c._KEEPER.get(x, {}).get("revive") for x in convs), (back, c._windows(S)))
finally:
    subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)
    shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if bad else 0)
