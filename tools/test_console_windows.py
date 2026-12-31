"""One window per chat (ADR 0006), proven on a scratch tmux server with a stand-in for the CLI.

Run by check-console.sh:  test_console_windows.py <console_api.py> <claude-launch.sh>
Nothing here touches the live console: its own tmux socket, HOME and state directory.
"""
import hashlib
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
    "FAKE_DIALOG": os.path.join(here, "fixtures", "claude-2.1.358-bash-approval.txt"),
    "CC_CLAUDE_FLAGS": "--dangerously-skip-permissions", "CONSOLE_MAX_LIVE": "3", "TERM_TMUX_SESSION": "keep",
    # The tmux unit names every model, as it did before ADR 0078: the launcher takes them all out.
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "pinned-model", "ANTHROPIC_DEFAULT_SONNET_MODEL": "pinned-model",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "pinned-model", "ANTHROPIC_SMALL_FAST_MODEL": "pinned-model",
    "CLAUDE_CODE_SUBAGENT_MODEL": "pinned-model",
}
os.environ.update(env)
# Nothing of the chat that runs this check reaches its scratch server: its own id least of all.
for k in ("TMUX", "TMUX_PANE", "CC_SESSION_ID", "CC_RESUME_ID", "CONSOLE_CHAT", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY"):
    os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("console_api", api_path)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
c.TIDY_GRACE = 0  # chats here finish within seconds of each other (ADR 0075)

S = "u-test"
bad = 0
# Told to stop (the check that runs this failed elsewhere), it still closes its tmux server below.
import signal
signal.signal(signal.SIGTERM, lambda *a: sys.exit(1))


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
    c.submit(S, "work 20")  # still working after three new chats have started, on a busy box too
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
    c.resume(S, a)
    asking = c.status(S).get("asking")
    c.resume(S, cur)
    check("a chat that has stopped to ask is named while another chat is on screen, and not while it is the one on screen (ADR 0018)",
          asking == [{"id": cur, "title": c._chat_name(cur)}] and c.status(S).get("asking") == [], (asking, c.status(S).get("asking")))
    r = c.respond(S, "deny")
    check("Don't cancels it", r.get("ok") and until(lambda: "denied" in record(cur)), (r, record(cur)))
    # A question nobody answers (ADR 0021): held for its time, then answered no in its own window,
    # whichever chat is on screen. A plain yes typed under it is the answer.
    c.submit(S, "ask")
    until(lambda: act(cur) == "needs-you")
    c.resume(S, a)
    w_cur = next(w for w in c._windows(S) if w["conv"] == cur)
    c.ASK_WAIT, t0 = 60, time.time()
    c._ASKING.clear()
    first = c.ask_step(S, w_cur, act(cur), c._pane(w_cur["wid"]), now=t0)
    held = c.ask_step(S, w_cur, act(cur), c._pane(w_cur["wid"]), now=t0 + 59)
    said = c.ask_step(S, w_cur, act(cur), c._pane(w_cur["wid"]), now=t0 + 61)
    check("an unanswered question is answered no after its time, in a chat that is not on screen",
          first is None and held is None and said and until(lambda: record(cur).count("denied") == 2) and record(cur).count("approved") == 1,
          (first, held, said, record(cur)))
    c.resume(S, cur)
    c.submit(S, "ask")
    until(lambda: act(cur) == "needs-you")
    c._ASKING[w_cur["wid"]] = (c._ask_key(c._pane(w_cur["wid"])), time.time() - 20)
    r = c.submit(S, "ok")
    check("a plain ok typed under a question allows it and is not typed into the chat",
          r.get("state") == "answered" and until(lambda: record(cur).count("approved") == 2) and "ok" not in record(cur), (r, record(cur)))
    c.ASK_WAIT = 0

    # --- a chat cut off mid-step is picked up again; one the admin stopped or left long ago is not ----
    def win(conv):
        return next(w for w in c._windows(S) if w["conv"] == conv)

    def looks(conv, k, n, ahead=120):
        return [c.keeper_step(S, win(conv), k, now=time.time() + ahead) for _ in range(n)]

    # --- a chat with helpers, and a screen the console cannot read (2026-12-17) ---------------
    # Claude Code lists helper agents under its mode line, a row each. With five or more the mode
    # line fell out of the lines the console read: the chat read as idle while it worked, messages
    # went into its work unannounced, the page called it cut off and the keeper told it to continue (ADR 0017, ADR 0018).
    ready(cur)
    c.submit(S, "team 9")
    until(lambda: "Helper 9" in (c._pane(win(cur)["wid"]) or ""), 4)
    time.sleep(0.3)
    check("a chat at work with nine helpers listed under its mode line reads working", act(cur) == "working", (act(cur), c._pane(win(cur)["wid"])[-400:]))
    st = c.status(S)
    check("status says it is working and how many helpers it has", st["activity"] == "working" and (st.get("helpers") or {}).get("agents") == 9, (st["activity"], st.get("helpers")))
    r = c.submit(S, "after the team")
    check("a message to it is held for when it is free, not typed into its work", r.get("state") == "queued", r)
    c.queue_remove(S, r.get("id", ""))
    check("the keeper does not tell it to continue", looks(cur, {"saw": True}, 6) == [""] * 6 and not any(c.KEEP_TEXT in x for x in record(cur)), record(cur)[-2:])
    check("it finishes and reads idle", until(lambda: "done team 9" in record(cur) and act(cur) == "idle", 12), (record(cur)[-1:], act(cur)))
    c.submit(S, "odd 30")
    until(lambda: any("odd 30" in x for x in record(cur)[-2:]))
    time.sleep(1.5)
    pane = c._pane(win(cur)["wid"])
    early = act(cur)
    check("a chat at work on a screen the console cannot read reads working once its window has been written to for a while",
          c._classify(pane) == "idle" and until(lambda: act(cur) == "working", 14) and c._live_activity(win(cur)["wid"]).get("by") == "writes", (c._classify(pane), early, act(cur)))
    kept = os.path.join(home, "state", "live", "misread")
    check("the keeper leaves it alone, and a message to it is held", looks(cur, {"saw": True}, 6) == [""] * 6 and c.submit(S, "after the odd one").get("state") == "queued")
    c._q_save(S, [])
    check("the screen it could not read is kept to learn from, once that has lasted", until(lambda: act(cur) == "working" and os.path.isdir(kept) and len(os.listdir(kept)) == 1, 16), kept)
    check("when it finishes it reads idle at once",
          until(lambda: "done odd 30" in record(cur), 20) and until(lambda: act(cur) == "idle", 1.5), (record(cur)[-1:], act(cur)))
    check("neither was told to continue", not any(c.KEEP_TEXT in x for x in record(cur)), record(cur))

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
    helpers = os.path.join(c._PROJ, cur, "subagents")
    os.makedirs(helpers)
    with open(os.path.join(helpers, "agent-a1.jsonl"), "w", encoding="utf-8") as f:
        f.write("{}\n")
    os.utime(os.path.join(helpers, "agent-a1.jsonl"), (time.time() + 100, time.time() + 100))
    check("a chat whose helper agents wrote to their records 20 seconds ago is not told to continue, whatever its screen reads (ADR 0017)",
          looks(cur, k, 8) == [""] * 8 and c.KEEP_TEXT not in " ".join(record(cur)), record(cur)[-3:])
    os.utime(os.path.join(helpers, "agent-a1.jsonl"), (time.time() - 600, time.time() - 600))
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
    # tmux counts a window as written to when it is opened or put on screen, and the agent draws as
    # it starts. None of that is work: looked at on the real clock from the moment it is opened, an old
    # unfinished chat never reads working and never becomes the keeper's (ADR 0018).
    c._show(S, old)
    k, seen_as = {}, set()
    for _ in range(14):
        w_old = next((w for w in c._windows(S) if w["conv"] == old), None)
        if w_old:
            c.keeper_step(S, w_old, k)
            seen_as.add(c._live_activity(w_old["wid"])["activity"])
        time.sleep(0.5)
    check("an old unfinished chat reads idle from the moment it is opened, and the keeper does not take it for one it saw at work",
          "working" not in seen_as and not k.get("saw") and len(record(old)) == 2, (seen_as, k))
    ready(old)
    c.resume(S, cur)
    time.sleep(6)
    c.resume(S, old)
    seen_as = {act(old) for _ in range(8) if not time.sleep(0.4)}
    check("nor when it is put on screen again", seen_as == {"idle"} and len(os.listdir(kept)) == 1, (seen_as, os.listdir(kept)))
    k = {}
    check("an old unfinished chat that was only opened is left for the admin", looks(old, k, 6) == [""] * 6 and k.get("state") == "" and len(record(old)) == 2, (k, record(old)))
    k = {"saw": True, "tries": 4}
    did = looks(old, k, 6)
    check("after its tries are spent the keeper gives up, once, and says so", did == ["gave-up"] + [""] * 5 and len(record(old)) == 2, did)
    # Everything says this chat is the keeper's and overdue. Its window wrote a moment ago (a key
    # typed and rubbed out): it is not told to continue until its screen has been still for 30 seconds.
    c._tmux("send-keys", "-t", win(old)["wid"], "x", "BSpace")
    time.sleep(0.3)
    k = {"saw": True}
    wrote = looks(old, k, 6, ahead=20)
    check("a chat whose window wrote a moment ago is not told to continue", wrote == [""] * 6 and len(record(old)) == 2, (wrote, record(old)))
    still = looks(old, k, 5, ahead=40)
    check("and is, once its screen has been still", still.count("continued") == 1 and until(lambda: any(c.KEEP_TEXT in x for x in record(old))), (still, record(old)[-2:]))
    # --- an agent that freezes (ADR 0023) -------------------------------------------------------
    # A chat at work writes its screen every second. This one's screen says working and nothing
    # writes to it: the status says so, looking at it changes nothing, and the keeper starts its
    # agent again in the same window, with its conversation, and tells it to carry on. The frozen
    # one here does not hear tmux hang up on it either, and is ended all the same.
    until(lambda: c.chat(S)["tail"]["open"] is False)
    ready(old)
    c.submit(S, "deaf 600")
    until(lambda: act(old) == "working", 6)
    wid = win(old)["wid"]
    moving = c._live_activity(wid).get("still")
    was = c.STUCK, c.STUCK_RESTART, c.STUCK_WATCHED
    c.STUCK, c.STUCK_RESTART, c.STUCK_WATCHED = 2, 7, 1
    time.sleep(2.6)
    k = {}
    early = c.keeper_step(S, win(old), k)
    st = c.status(S)
    check("a chat whose screen says working and has not moved is still called working, and the status says for how long and when it is started again",
          moving is None and st["activity"] == "working" and st.get("stuck", 0) >= 2 and st.get("restart_in", 0) > 0 and early == "", (moving, st["activity"], st.get("stuck"), st.get("restart_in"), early))
    c._show(S, cur)
    c._show(S, old)
    seen = c._live_activity(wid).get("still", 0)
    check("putting it on screen does not make it look alive", seen >= 2, seen)
    before = pid_of(old)
    until(lambda: c._live_activity(wid).get("still", 0) >= 7, 12)
    did = c.keeper_step(S, win(old), k)
    check("the keeper starts a frozen agent again in its own window, with its conversation",
          did == "restarted" and until(lambda: act(old) == "idle" and pid_of(old) and pid_of(old) != before
                                       and "FAKE claude resume" in (c._pane(wid) or ""), 30)  # (an empty new window reads idle before its agent has drawn: wait for the agent, as ready() does)
          and c.chat(S)["tail"]["open"] is True, (did, before, pid_of(old), act(old), (c._pane(wid) or "")[-200:]))
    check("and the frozen one, which did not hear the hang-up, is ended", bool(before) and until(lambda: not os.path.exists("/proc/" + before), 8), before)
    did = looks(old, k, 6, ahead=60)
    check("and tells the new one to carry on, once", did.count("continued") == 1 and until(lambda: any(c.KEEP_TEXT in x for x in record(old)[-2:])), (did, record(old)[-2:]))
    until(lambda: c.chat(S)["tail"]["open"] is False)
    # Stop and Send now on a frozen chat: a frozen agent reads no keys, so the message is held for
    # the agent started in its place, and Stop starts it afresh and leaves the turn stopped.
    ready(old)
    c.submit(S, "work 600")
    until(lambda: act(old) == "working", 6)
    until(lambda: c._live_activity(wid).get("still", 0) >= 2, 8)
    before, rows_then = pid_of(old), len(record(old))
    r = c.submit(S, "read this now", now=True)
    again = c.queue_send_now(S, r.get("id", ""))
    check("a message sent now into a frozen chat is held, not typed into an agent about to be closed",
          r.get("state") == "queued" and again.get("ok") is False and len(record(old)) == rows_then, (r, again))
    c.queue_remove(S, r.get("id", ""))
    r = c.interrupt(S)
    check("Stop on a frozen chat starts its agent afresh",
          r.get("restarted") is True and until(lambda: act(old) == "idle" and pid_of(old) and pid_of(old) != before, 15), (r, act(old)))
    left = looks(old, {"saw": True}, 6, ahead=300)
    check("and the keeper leaves it stopped", left == [""] * 6 and c.chat(S)["tail"]["open"] is True and len(record(old)) == rows_then, (left, record(old)[-2:]))
    c.STUCK, c.STUCK_RESTART, c.STUCK_WATCHED = was
    # Any Stop is the admin's decision. A turn stopped before its first answer leaves a record that
    # ends on the request alone, with no stopped mark: the keeper took that for a cut-off chat.
    with open(c._transcript(old), "a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()), "message": {"content": "a request stopped at once"}}) + "\n")
    keys, c._tmux = c._tmux, lambda *a, **kw: None if "C-c" in a else keys(*a, **kw)  # the stand-in would exit on it
    c.interrupt(S)
    c._tmux = keys
    time.sleep(2.6)
    left = looks(old, {"saw": True}, 6, ahead=300)
    check("a turn the admin stopped before its first answer is not told to continue", left == [""] * 6 and c.KEEP_TEXT not in record(old)[-1], (left, record(old)[-2:]))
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
        # The service types the message, then takes it off the list a moment later; wait for that, so the
        # service is not stopped in between (which is the case dispatch_step's `sending` mark covers).
        check("a delivered message is taken off the list", until(lambda: not c._q_load(S), 8), c._q_load(S))
        lst = {x["id"]: x for x in call("/conversations").get("conversations", [])}
        check("GET /conversations lists the chat running off screen", lst.get(cur, {}).get("running") and not lst[cur]["live"], lst.get(cur))
        r = call("/resume", {"id": cur})
        check("POST /resume shows it again with its record", r.get("ok") and any("held over http" in json.dumps(m) for m in call("/messages").get("messages", [])), r)
        check("POST /respond with nothing asked is refused", call("/respond", {"decision": "approve"}).get("error") == "no-prompt")
        check("POST /notify takes word from the box's own watch, and refuses an empty one",
              call("/notify", {"title": "Box: disk", "message": "90% full", "priority": "high"}).get("ok") is True
              and call("/notify", {"message": "no title"}).get("ok") is False)
        gone = "0000bbbb-0000-4000-8000-00000000000e"
        with open(c._transcript(gone), "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "user", "timestamp": "2026-12-10T03:00:00.000Z", "message": {"content": "a chat to delete"}}) + "\n")
            f.write(json.dumps({"type": "assistant", "timestamp": "2026-12-10T03:00:09.000Z", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}}) + "\n")
        ids = lambda: [x["id"] for x in call("/conversations").get("conversations", [])]
        had = gone in ids()
        r = call("/delete", {"id": gone})
        after = gone in ids()
        r2 = call("/restore", {"id": gone})
        check("POST /delete takes a chat out of the list and POST /restore puts it back",
              had and r.get("ok") and not after and r2.get("ok") and gone in ids(), (had, r, after, r2))
        # Asking to read under a name nobody has signed in with starts nothing. On 2026-12-18 a check
        # that asked for one step as "nobody" left a session, with an agent in it, on the live server.
        def as_ghost(path, body=None):
            req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), headers={"X-Console-User": "ghost", "Content-Type": "application/json"},
                                         data=None if body is None else json.dumps(body).encode())
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return json.loads(resp.read())
            except Exception as exc:  # noqa: BLE001
                return {"error": str(exc)}
        for path in ("/messages", "/conversations", "/queue", "/reply", "/wait?since=x", "/step?id=x"):
            as_ghost(path)
        for path in ("/interrupt", "/respond", "/notify", "/dismiss", "/queue/remove"):
            as_ghost(path, {"id": "x", "title": "t", "decision": "deny"})
        check("reading, or an action that needs no session, never starts a session for the name it is asked under",
              c._tmux("has-session", "-t", "u-ghost").returncode != 0, c._tmux("list-sessions", "-F", "#S").stdout.split())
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
          back and set(back) <= set(convs) and until(lambda: set(convs) <= {w["conv"] for w in c._windows(S)}, 15)
          and all(c._KEEPER.get(x, {}).get("revive") for x in convs), (back, c._windows(S)))

    # --- the same, when the open page asked first and the session is already back ----------------
    # The page asks every few seconds. After a restart its first request starts the session again
    # with one chat in it; the others must still come back, and the list of them must not be lost.
    convs = [w["conv"] for w in c._windows(S)][:2]
    for x in convs:
        c._KEEPER.pop(x, None)
    with open(c._open_note(S), "w", encoding="utf-8") as f:
        json.dump({"working": convs}, f)
    c._tmux("kill-session", "-t", S)
    c._ensure(S)  # what any request from the page does
    seen = {}
    back = c.reconcile(seen)
    check("with the page open, the chats at work still come back after a restart",
          back.get(S) and set(back[S]) <= set(convs) and until(lambda: set(convs) <= {w["conv"] for w in c._windows(S)}, 15)
          and all(c._KEEPER.get(x, {}).get("revive") for x in convs), (back, c._windows(S)))
    n = len(c._windows(S))
    check("a second look at the same session opens nothing more", c.reconcile(seen) == {} and len(c._windows(S)) == n, c._windows(S))
    check("a restart of the service alone, with every chat still running, reopens nothing and says nothing", c.revive(S) == [] and c.reconcile({}) == {} and len(c._windows(S)) == n, c._windows(S))
    # A chat whose own turn was over while its helpers were still at work: after a restart it used to
    # sit finished-looking for ever, waiting for helpers that were gone. It comes back and is told.
    wa, wb = convs
    for x in convs:
        c._KEEPER.pop(x, None)
    with open(c._transcript(wb), "a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                            "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Three helpers are on it. I will report when they do."}]}}) + "\n")
    with open(c._open_note(S), "w", encoding="utf-8") as f:
        json.dump({"working": [], "waiting": [wb]}, f)
    c._tmux("kill-session", "-t", S)
    c._ensure(S)
    back = c.revive(S)
    until(lambda: any(w["conv"] == wb for w in c._windows(S)), 10)
    ready(wb)
    did = []
    for _ in range(5):
        did.append(c.keeper_step(S, next(w for w in c._windows(S) if w["conv"] == wb), c._KEEPER.setdefault(wb, {})))
        time.sleep(0.3)
    check("a chat that was waiting on its helpers when the box went down comes back and is told they are gone, once",
          back == [wb] and did.count("told-lost") == 1 and until(lambda: any(c.LOST_TEXT[:60] in r for r in record(wb)), 6) and not c._KEEPER[wb].get("lost"), (back, did, record(wb)[-2:]))

    # --- out of usage on the console's model: the chat carries on with another (ADR 0014) --------
    c.FALLBACK = "other-model"
    # (The real move types /model into Claude Code's box, which the stand-in does not draw: test_console_chats has it.)
    keep_in_place, moves = c._in_place, []
    def in_place(wid, model):
        moves.append(model)
        c._tmux("set-option", "-w", "-t", wid, "@model", model)
        return True
    c._in_place = in_place
    lim = c.new_conversation(S)["id"]
    ready(lim)
    primary = c._window_model(win(lim)["wid"])
    pid = lambda: c._tmux("display-message", "-p", "-t", win(lim)["wid"], "#{pane_pid}").stdout.strip()
    born = pid()
    check("no name in the agent's environment holds it or its helpers to one model, though the backbone's names them all (ADR 0078)",
          os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL") == "pinned-model" and "pins=none" in (c._pane(win(lim)["wid"]) or ""), (c._pane(win(lim)["wid"]) or "")[:200])
    open(os.path.join(home, "out-of-usage"), "w").write(c.MODEL + "\n")
    c.submit(S, "limit")
    until(lambda: c.chat(S)["tail"].get("failed"))
    k = {"saw": True}
    did = [x for x in looks(lim, k, 1) if x]
    check("a chat whose answer failed for lack of usage takes the other model where it stands, its agent not started again",
          primary == c.MODEL and did == ["fell-back"] and c.model_now() == "other-model" and moves == ["other-model"]
          and c._window_model(win(lim)["wid"]) == "other-model" and pid() == born, (primary, did, c.model_now(), moves, pid(), born))
    did = [x for x in looks(lim, k, 3) if x]
    check("it is not moved a second time", did in ([], ["continued"]) and moves == ["other-model"] and pid() == born, (did, moves))
    # (Moved since its answer failed, it is carried on as soon as its agent is at its prompt: two
    # looks, not the 45 seconds a cut-off chat is given. On the real thing that was 40 s of a minute.)
    did += [x for x in looks(lim, k, 8) if x]
    check("and is asked to carry on there, once, without the wait a cut-off chat is given", did == ["continued"] and until(lambda: any(c.KEEP_TEXT in r for r in record(lim)))
          and sum(c.KEEP_TEXT == r for r in record(lim)) == 1, (did, record(lim)[-3:]))
    until(lambda: c.chat(S)["tail"]["open"] is False)
    fresh = c.new_conversation(S)["id"]
    ready(fresh)
    check("a new chat starts on the other model while the override is in force, with no name holding it there", "model=other-model pins=none" in (c._pane(win(fresh)["wid"]) or ""), c._pane(win(fresh)["wid"]))
    check("while the console's own model still does not answer, nothing changes", c.recover_step(now=time.time() + 3600) is None and c.model_now() == "other-model")
    os.remove(os.path.join(home, "out-of-usage"))
    said = c.recover_step(now=time.time() + 7200)
    check("when it answers again the override goes, and a chat sitting finished takes it back where it stands",
          bool(said) and c.model_now() == c.MODEL and until(lambda: c._window_model(win(lim)["wid"]) == c.MODEL and not c._AHEAD["busy"], 15)
          and pid() == born, (said, moves, pid(), born))
    open(os.path.join(home, "out-of-usage"), "w").write(c.MODEL + "\nother-model\n")
    c._FB.update(asked=0.0, told=False)
    c._show(S, lim)
    ready(lim)
    c.submit(S, "limit")
    until(lambda: c.chat(S)["tail"].get("failed"))
    k = {"saw": True}
    did = [x for x in looks(lim, k, 3) if x]
    check("when the other model has no usage either, it says so once and changes nothing", did == ["usage-out"] and c.model_now() == c.MODEL, (did, c.model_now()))
    # And it is not told to continue into the same refusal (on 2026-12-18 thirteen chats were, three
    # times each): it waits, says so, and is carried on by itself once the model answers again.
    rows_then = sum(c.KEEP_TEXT == r for r in record(lim))
    waited = [x for x in looks(lim, k, 8, ahead=3000) if x]
    check("with nothing answering, the chat is not told to continue: it waits and says it is out of usage",
          waited == [] and k.get("state") == "out" and sum(c.KEEP_TEXT == r for r in record(lim)) == rows_then, (waited, k.get("state"), record(lim)[-2:]))
    os.remove(os.path.join(home, "out-of-usage"))
    c._PROBE.update(asked=0.0, bad=0)
    back = [x for x in looks(lim, k, 8, ahead=3000) if x]
    check("and once the model answers again it is carried on, once", back == ["continued"] and until(lambda: sum(c.KEEP_TEXT == r for r in record(lim)) == rows_then + 1), (back, record(lim)[-3:]))
    until(lambda: c.chat(S)["tail"]["open"] is False)
    open(os.path.join(home, "out-of-usage"), "w").write(c.MODEL + "\n")
    os.remove(os.path.join(home, "out-of-usage"))
    # The same, in words nobody has seen (the CLI changed its wording between 17 and 18 December
    # and the console stood still): the console asks the model in force, and at the second refusal moves.
    open(os.path.join(home, "out-of-usage"), "w").write(c.MODEL + "\n")
    open(os.path.join(home, "out-of-usage-words"), "w").write("Something this console has never read before.")
    c._FB.update(asked=0.0, told=False)
    c._PROBE.update(at=0.0, bad=0)
    c._show(S, lim)
    ready(lim)
    c._tmux("clear-history", "-t", win(lim)["wid"])
    c.submit(S, "limit")
    until(lambda: "never read" in (c.chat(S)["tail"].get("why") or "") and "never read" in (c._pane(win(lim)["wid"]) or ""))
    k = {"saw": True}
    first = [x for x in looks(lim, k, 2, ahead=120) if x]
    then = [x for x in looks(lim, k, 1, ahead=160) if x]
    check("a failure in words the console has never read still moves the chat to the other model, once the model in force has refused twice",
          first == [] and then == ["fell-back"] and c.model_now() == "other-model" and moves[-1] == "other-model"
          and c._window_model(win(lim)["wid"]) == "other-model", (first, then, c.model_now(), moves))
    os.remove(os.path.join(home, "out-of-usage"))
    os.remove(os.path.join(home, "out-of-usage-words"))
    os.remove(c.OVERRIDE)
    c.FALLBACK, c._in_place = "", keep_in_place
    c._show(S, convs[0])

    # --- deleting a chat (ADR 0013) ----------------------------------------------------------
    def listed():
        return {x["id"]: x for x in c.conversations(S)}

    keep = c._current(S)["conv"]
    ready(keep)
    d = c.new_conversation(S)["id"]
    ready(d)
    c.submit(S, "keep me")
    until(lambda: "echo keep me" in record(d))
    c.submit(S, "work 30")
    until(lambda: act(d) == "working")
    c.queue_add(S, "held for the deleted chat", d)
    pane = pid_of(d)
    procs = [pane] + subprocess.run(["pgrep", "-P", pane], capture_output=True, text=True).stdout.split()
    c.resume(S, keep)
    check("the chat to delete is working off screen", act(d) == "working" and d in listed() and c.status(S)["live_id"] == keep, act(d))
    r = c.delete_conversation(S, d)
    check("deleting a working chat stops it: window closed, its launcher and agent gone",
          r.get("ok") and r.get("was_live") is False and act(d) == "closed" and not any(os.path.exists("/proc/" + p) for p in procs[:2]), (r, act(d), procs))
    check("it leaves the list, and the chat on screen stays on screen", d not in listed() and c.status(S)["live_id"] == keep, list(listed()))
    kept = os.path.join(c.DELETED_DIR, d + ".jsonl")
    time.sleep(1.5)
    check("its record is moved aside, not destroyed, and nothing writes a new one",
          os.path.exists(kept) and not os.path.exists(c._transcript(d)) and "keep me" in open(kept, encoding="utf-8").read())
    check("the message held for it is not left to go to another chat", c.queue_list(S, d) == [] and c.queue_list(S) == [], c.queue_list(S, d))
    check("a deleted chat cannot be opened", not c.resume(S, d).get("ok"))
    r = c.restore_conversation(S, d)
    check("Undo puts it back in the list with its record and its held message, not running",
          r.get("ok") and d in listed() and not listed()[d]["running"] and "keep me" in record(d)
          and [i["text"] for i in c.queue_list(S, d)] == ["held for the deleted chat"] and not os.path.exists(kept), (r, listed().get(d)))
    check("a second Undo is refused", not c.restore_conversation(S, d).get("ok"))
    for i in c.queue_list(S, d):
        c.queue_remove(S, i["id"])
    c.resume(S, d)
    ready(d)
    n_before = len(c._windows(S))
    r = c.delete_conversation(S, d)
    wins = c._windows(S)
    check("deleting the chat on screen puts another running chat on screen",
          r.get("ok") and r.get("was_live") is True and r.get("live_id") in {w["conv"] for w in wins} and r["live_id"] != d
          and c.status(S)["live_id"] == r["live_id"] and c._sidecar(S) == r["live_id"] and len(wins) == n_before - 1, (r, wins))
    last = c._current(S)
    for w in c._windows(S):
        if w["wid"] != last["wid"]:
            c._tmux("kill-window", "-t", w["wid"])
    until(lambda: len(c._windows(S)) == 1)
    if not os.path.exists(c._transcript(last["conv"])):
        c.submit(S, "a word")
        until(lambda: record(last["conv"]))
    r = c.delete_conversation(S, last["conv"])
    wins = c._windows(S)
    check("deleting the only chat leaves a new, empty one on screen",
          r.get("ok") and len(wins) == 1 and wins[0]["conv"] not in ("", last["conv"]) and r.get("live_id") == wins[0]["conv"]
          and not os.path.exists(c._transcript(wins[0]["conv"])) and ready(wins[0]["conv"]), (r, wins))
    theirs = "0000cccc-0000-4000-8000-00000000000f"
    with open(c._transcript(theirs), "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "timestamp": "2026-12-10T03:00:00.000Z", "message": {"content": "someone else's"}}) + "\n")
    with open(os.path.join(c.OWNERS_DIR, theirs), "w") as f:
        f.write("u-other\n")
    check("another admin's chat, a bad id and an unknown id are refused",
          not c.delete_conversation(S, theirs).get("ok") and os.path.exists(c._transcript(theirs))
          and not c.delete_conversation(S, "../../etc").get("ok") and not c.delete_conversation(S, "0" * 8 + "-dead").get("ok"))
    month = time.time() - c.KEEP_DELETED - 60
    os.utime(c._deleted_note(d), (month, month))
    note_last = c._deleted_note(last["conv"])
    gone = c.purge_deleted()
    check("deleted chats are kept where the service may write (the kit's own folder is root's)", os.path.dirname(c.DELETED_DIR) == c.LIVE_DIR, c.DELETED_DIR)
    check("what was deleted over 30 days ago is removed for good, and nothing newer",
          gone == 1 and not os.path.exists(os.path.join(c.DELETED_DIR, d + ".jsonl")) and not os.path.exists(c._deleted_note(d))
          and os.path.exists(note_last) and os.path.exists(os.path.join(c.DELETED_DIR, last["conv"] + ".jsonl")), (gone, os.listdir(c.DELETED_DIR)))

    # --- a request is about the chat its page names (ADR 0026) -------------------------------
    import uuid

    def find(conv):
        return next((w for w in c._windows(S) if w["conv"] == conv), None)

    def pump(conv, text, secs=15):
        states, end = {}, time.time() + secs
        while time.time() < end and text not in record(conv):
            for w in c._windows(S):
                c.dispatch_step(S, w, states.setdefault(w["wid"], {"idle_streak": 0, "waiting_since": 0.0}))
            time.sleep(0.3)
        return text in record(conv)

    p1 = str(uuid.uuid4())
    r = c.new_conversation(S, p1)
    check("a new chat takes the id its page gave it, and is the chat on screen", r == {"ok": True, "id": p1} and c._current(S)["conv"] == p1, (r, c._windows(S)))
    ready(p1)
    c.submit(S, "work 6", conv=p1)
    until(lambda: act(p1) == "working")
    # The page of another device is still on a chat it made a moment ago, whose "new chat" never
    # reached the service. Its first words name that chat.
    p2 = str(uuid.uuid4())
    r = c.submit(S, "first words of p2", conv=p2)
    w2 = find(p2)
    check("a first message for a chat the service had not heard of opens it in the background and is held for its agent",
          r.get("state") == "queued" and r.get("conv") == p2 and w2 and not w2["active"] and c._current(S)["conv"] == p1, (r, c._windows(S)))
    check("it goes to that chat once its agent is up, and to no other", pump(p2, "first words of p2") and "first words of p2" not in record(p1), (record(p2), record(p1)))
    st1, st2 = c.status(S, p1), c.status(S, p2)
    check("each page is told the state of the chat it names", st1["live_id"] == p1 and st1["activity"] == "working" and st2["live_id"] == p2 and st2["activity"] == "idle"
          and st2["screen"] == p1 and st2["background"]["working"] == 1, (st1["activity"], st2["activity"], st2["background"]))
    m2 = c.chat(S, conv=p2)
    check("and the messages of that chat", m2["id"] == p2 and [m.get("text") for m in m2["messages"] if m["role"] == "user"] == ["first words of p2"] and m2["first"] == 0, m2)
    r = c.interrupt(S, p2)
    check("Stop for a chat with nothing running presses no key: its agent is still there", r == {"ok": True, "idle": True} and act(p2) == "idle" and act(p1) == "working", (r, act(p2), act(p1)))
    pressed, real = [], c._tmux
    c._tmux = lambda *a, **kw: (pressed.append(a) or real("display-message", "-p", "")) if "C-c" in a else real(*a, **kw)  # the stand-in would exit on the key
    r = c.interrupt(S, p1)
    c._tmux = real
    check("Stop for the named chat presses the key in that chat's window, whichever is on screen",
          r == {"ok": True} and pressed == [("send-keys", "-t", find(p1)["wid"], "C-c")], (r, pressed))
    until(lambda: act(p1) != "working", 10)
    # A chat that was closed is opened again, in the background, by a message for it.
    c._tmux("kill-window", "-t", w2["wid"])
    until(lambda: find(p2) is None)
    st = c.status(S, p2)
    r = c.submit(S, "words for a closed chat", conv=p2)
    check("a closed chat reads idle and closed, and a message for it opens it and is held",
          st["closed"] is True and st["activity"] == "idle" and "gone" not in st and r.get("state") == "queued" and find(p2) and not find(p2)["active"], (st.get("closed"), r))
    check("it is delivered to it when its agent is back", pump(p2, "words for a closed chat"), record(p2))
    gone = c.status(S, str(uuid.uuid4()))
    check("a chat that does not exist is said to be gone, with the chat on screen named", gone.get("gone") is True and gone["screen"] == p1, gone.get("gone"))

    # --- two requests for one chat at the same moment start one agent -------------------------
    # A first message can reach the service in the same instant as the "new chat" it belongs to.
    twins = []
    for n in range(3):
        x = str(uuid.uuid4())
        both = [threading.Thread(target=c.new_conversation, args=(S, x)), threading.Thread(target=c.submit, args=(S, "first words", False, x)),
                threading.Thread(target=c._window_for, args=(S, x))]
        for t in both:
            t.start()
        for t in both:
            t.join()
        twins.append(len([w for w in c._windows(S) if w["conv"] == x]))
    check("a new chat and its first message arriving together start one agent for it, not two", twins == [1, 1, 1], twins)

    # --- the backbone's own session is put back if it goes ------------------------------------
    c._tmux("set-hook", "-gu", "session-closed")  # (the service run over HTTP above set tmux's own hook: this is the watch from outside)
    chats = len(c._windows(S))
    c._tmux("kill-session", "-t", "keep")
    c._admin_sessions()
    put = c.keep_primary()
    c._admin_sessions()
    check("the backbone's own session, gone while chats run, is put back at once and the chats are untouched",
          put and c._tmux("has-session", "-t", "keep").returncode == 0 and len(c._windows(S)) == chats and not c.keep_primary(), (put, c._SESSIONS))

    # --- a message is typed whole, whatever it begins or ends with ----------------------------
    p3 = str(uuid.uuid4())
    c.new_conversation(S, p3)
    ready(p3)
    texts = ["- fix the header", "--help me with this", "run it; then stop;"]
    for t in texts:
        r = c.submit(S, t, conv=p3)
        until(lambda: any(t[:40] in row for row in record(p3)), 8)
        until(lambda: act(p3) == "idle", 8)
    got = record(p3)
    # (The stand-in reads a line at a time, which the terminal caps at 4 KB: a long one is typed into
    # a window that takes it raw.)
    long_file = os.path.join(home, "long.txt")
    raw = c._tmux("new-window", "-d", "-P", "-F", "#{window_id}", "-t", S + ":", "stty raw -echo; exec cat > " + long_file).stdout.strip()
    time.sleep(0.6)
    long_text = ("é- " + "x" * 97) * 200 + ";"
    typed_ok = c._type(raw, long_text)
    until(lambda: os.path.exists(long_file) and os.path.getsize(long_file) >= len(long_text.encode()), 8)
    c._tmux("kill-window", "-t", raw)
    with open(long_file, encoding="utf-8") as f:
        arrived = f.read()
    check("a message that begins with a dash or ends with a semicolon reaches the agent whole, and one of 20,000 characters is typed whole",
          all(t in got for t in texts) and typed_ok and arrived == long_text, ([g[:30] + "…%d" % len(g) for g in got], typed_ok, len(arrived), len(long_text)))
    # A held message's agent is not ready: the try leaves no mark, so it goes in the moment the agent is.
    qid = c.queue_add(S, "held for a moment", p3)["id"]
    real_box = c._box
    c._box = lambda pane: None
    states = {"idle_streak": 5, "waiting_since": 0.0}
    c.dispatch_step(S, find(p3), states)
    c._box = real_box
    marked = [i.get("sending") for i in c._q_load(S) if i["id"] == qid]
    first = c.queue_send_now(S, qid)
    second = c.queue_send_now(S, qid)
    check("a held message whose agent was not ready carries no mark from the try, and 'Send now' tapped twice types it once",
          marked == [None] and first.get("ok") and second.get("ok") is False and until(lambda: record(p3).count("held for a moment") == 1, 6)
          and not until(lambda: record(p3).count("held for a moment") > 1, 2), (marked, first, second, record(p3)[-3:]))
    # --- which sign-in a chat starts on, and its agent's shells without it (ADR 0071) -----------
    note = os.path.join(home, "state", "live", "signin")
    with open(note, "w") as f:
        f.write('{"kind": "plan", "mark": "0123456789ab", "at": 1}\n')
    s1 = str(uuid.uuid4())
    c.new_conversation(S, s1)
    ready(s1)
    from_file = until(lambda: c._window_tok((find(s1) or {}).get("wid", "@0")), 30)
    c._tmux("set-environment", "-g", "CLAUDE_CODE_OAUTH_TOKEN", "stand-in-plan-token")
    c._tmux("set-environment", "-g", "ANTHROPIC_API_KEY", "stand-in-api-key")
    s2 = str(uuid.uuid4())
    c.new_conversation(S, s2)
    ready(s2)
    c.submit(S, "shell", conv=s2)
    until(lambda: os.path.exists(os.path.join(home, "handed")), 30)
    from_env = until(lambda: c._window_tok((find(s2) or {}).get("wid", "@0")), 30)
    c._tmux("set-environment", "-gu", "CLAUDE_CODE_OAUTH_TOKEN")
    c._tmux("set-environment", "-gu", "ANTHROPIC_API_KEY")
    os.remove(note)
    try:
        with open(os.path.join(home, "shell-env")) as f:
            shell_env = f.read()
        with open(os.path.join(home, "handed")) as f:
            handed = f.read().strip()
    except OSError as e:
        shell_env, handed = "", str(e)
    held = [l.split("=")[0] for l in shell_env.splitlines() if l.startswith(("CLAUDE_CODE_OAUTH_TOKEN=", "ANTHROPIC_API_KEY=", "BASH_ENV="))]
    check("a chat is marked with the sign-in it starts on (live/signin's when it holds none), and its agent's shells hold neither sign-in",
          from_file == "0123456789ab" and from_env == hashlib.sha256(b"stand-in-plan-token").hexdigest()[:12]
          and "HOME=" in shell_env and not held and handed == "handed", (from_file, from_env, held, handed))
    # tmux itself puts that session back the instant it closes, while chats are there: nothing has to
    # be looking. And a deliberate stop of the server still stops it.
    c._HOOKED["at"] = 0
    c.hook_primary()
    chats = len(c._windows(S))
    c._tmux("kill-session", "-t", "keep")
    back_at_once = c._tmux("has-session", "-t", "keep").returncode == 0
    primary_pid = c._tmux("list-panes", "-t", "keep", "-F", "#{pane_pid}").stdout.strip()
    os.kill(int(primary_pid), 15)
    back_again = until(lambda: c._tmux("has-session", "-t", "keep").returncode == 0, 2)
    server_pid = c._tmux("display-message", "-p", "#{pid}").stdout.strip()
    still = len(c._windows(S))
    c._tmux("kill-server")
    stopped = until(lambda: not os.path.exists("/proc/" + server_pid), 5)
    check("tmux puts the backbone's session back the moment it closes or its process dies, the chats untouched; and stopping the server still stops it",
          back_at_once and back_again and still == chats and stopped, (back_at_once, back_again, still, chats, stopped))
finally:
    subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)
    shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if bad else 0)
