"""Offline checks of ADR 0026 (run by check-console.sh): a request is about the chat its page names,
a chat's messages are numbered and handed over in parts, and what the admin typed is shown as typed.

    python3 tools/test_console_chats.py _ops/console/console_api.py
"""
import importlib.util
import json
import os
import sys
import tempfile
import time
import uuid

# Nothing here reaches a real tmux server. A chat's own shell names the live one (TERM_TMUX_SOCKET),
# and this file used to inherit that: any call it had not stood in for went to the live chats.
os.environ["TERM_TMUX_SOCKET"] = "offline-%d" % os.getpid()
for name in ("TERM_TMUX_SESSION", "TMUX", "TMUX_PANE", "CC_SESSION_ID", "CC_RESUME_ID", "CONSOLE_CHAT", "CONSOLE_STATE_DIR"):
    os.environ.pop(name, None)
os.environ["HOME"] = tempfile.mkdtemp()
os.makedirs(os.path.join(os.environ["HOME"], "claude-control", "live"))
spec = importlib.util.spec_from_file_location("console_api", sys.argv[1])
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
c.LIVE_DIR = os.path.join(os.environ["HOME"], "claude-control", "live")
c.OWNERS_DIR = os.path.join(os.environ["HOME"], "claude-control", "owners")
c._PROJ = os.path.join(os.environ["HOME"], "proj")
os.makedirs(c._PROJ)
c.DISMISSED = os.path.join(os.environ["HOME"], "dismissed.json")
c.DELETED_DIR = os.path.join(c.LIVE_DIR, "deleted")
c.TITLES = os.path.join(os.environ["HOME"], "titles.json")
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-bash-approval.txt"), encoding="utf-8") as f:
    DIALOG = f.read()
RULE = "─" * 60
IDLE = f"\n❯ earlier\n\n● done\n\n{RULE}\n❯ \n{RULE}\n  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
bad = 0


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else "-> " + str(detail)[:400])


# --- what the admin typed is shown as typed ---------------------------------------------------
shown = ["/srv/git/ops.git is behind, pull it", '<div class="hero"> is cut off on a phone', "<p>this paragraph</p> reads badly", "a plain message"]
hidden = ["<task-notification>\n<task-id>a1</task-id>", "<command-name>/model</command-name>\n<command-message>model</command-message>",
          "<local-command-stdout>Set model to Fable</local-command-stdout>", "<system-reminder>\nnote</system-reminder>",
          "<bash-input>ls</bash-input>", "<user-prompt-submit-hook>x</user-prompt-submit-hook>", "Caveat: the messages below", "[Request interrupted by user]", "", "   "]
got = ([c._clean_user(t) for t in shown], [c._clean_user(t) for t in hidden])
check("a message that begins with a path or a piece of a page is shown; Claude Code's own bookkeeping rows are not",
      got == (shown, [""] * len(hidden)), got)


# --- a chat's messages, numbered and in parts -------------------------------------------------
def row(kind, text, n, stop=None):
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1797600000 + n))
    if kind == "user":
        return {"type": "user", "timestamp": at, "message": {"role": "user", "content": text}}
    part = {"type": "text", "text": text} if kind == "text" else {"type": "tool_use", "name": "Read", "input": {"file_path": text}}
    return {"type": "assistant", "timestamp": at, "message": {"role": "assistant", "model": "m", "stop_reason": stop or ("end_turn" if kind == "text" else "tool_use"), "content": [part]}}


def turn(n):
    return [row("user", f"question {n}", n * 10), row("tool", f"/x/file-{n}.py", n * 10 + 1), row("tool", f"/x/other-{n}.py", n * 10 + 2), row("text", f"Answer {n}.", n * 10 + 3)]


LONG = str(uuid.uuid4())
path = os.path.join(c._PROJ, LONG + ".jsonl")
with open(path, "w") as f:
    for n in range(30):
        for r in turn(n):
            f.write(json.dumps(r) + "\n")
S = "u-test"
c._live_key = lambda s: LONG
first = c.chat(S, limit=10, conv=LONG)
m = first["messages"]
ok = first["total"] == 120 and first["first"] == 108 and len(m) == 12 and m[0] == {"role": "user", "text": "question 27", "at": 1797600270} \
    and m[-1]["blocks"][0]["text"] == "Answer 29." and first["gen"] and "more" not in first
check("a chat is sent from the start of a turn, numbered: the request is never cut from above its own work", ok, (first["total"], first["first"], len(m), m[:1]))
same = c.chat(S, limit=10, conv=LONG, have=first["stamp"])
none = c.chat(S, limit=10, conv=LONG, after=f"{first['gen']}:120")
with open(path, "a") as f:
    f.write(json.dumps(row("user", "question 30", 300)) + "\n")
more = c.chat(S, limit=10, conv=LONG, have=first["stamp"], after=f"{first['gen']}:120")
other = c.chat(S, limit=10, conv=LONG, have=first["stamp"], after="not-this-reading:120")
ahead = c.chat(S, limit=10, conv=LONG, after=f"{first['gen']}:500")
ok = same.get("same") is True and "messages" not in same and same["total"] == 120 \
    and none.get("more") is True and none["messages"] == [] \
    and more.get("more") is True and more["first"] == 120 and [x.get("text") for x in more["messages"]] == ["question 30"] and more["total"] == 121 \
    and "more" not in other and other["first"] == 108 and len(other["messages"]) == 13 and "more" not in ahead and ahead["first"] == 108
check("a page that holds a chat is sent only what was added; one whose numbers are from another reading is sent the chat afresh", ok,
      (same.get("same"), none.get("more"), more.get("first"), other.get("first"), ahead.get("first")))
before = c.chat(S, limit=10, conv=LONG, before=108)
ok = before["first"] == 96 and before["before"] == 108 and len(before["messages"]) == 12 and before["messages"][0]["text"] == "question 24" \
    and before["messages"][-1]["blocks"][0]["text"] == "Answer 26."
top = c.chat(S, limit=10, conv=LONG, before=4)
ok = ok and top["first"] == 0 and len(top["messages"]) == 4 and top["messages"][0]["text"] == "question 0"
check("the messages before those are sent when asked for, a turn at a time, back to the first", ok, (before["first"], len(before["messages"]), top["first"]))
# The reader lets go of the oldest messages of a very long chat. Their numbers do not change, and
# they are still there to be asked for (read again from the record).
keep = c._KEEP
c._KEEP = 440
with c._READ_LOCK:
    c._READERS.clear()
with open(path, "a") as f:
    f.write(json.dumps(row("text", "Answer 30.", 301)) + "\n")
    for n in range(31, 140):
        for r in turn(n):
            f.write(json.dumps(r) + "\n")
late = c.chat(S, limit=10, conv=LONG)
with c._READ_LOCK:
    held = (c._READERS[path]["base"], len(c._READERS[path]["out"]))
old = c.chat(S, limit=10, conv=LONG, before=12)
ok = late["total"] == 558 and held[0] > 0 and held[0] + held[1] == 558 and late["messages"][0]["text"] == "question 137" and late["first"] == 546 \
    and old["first"] == 0 and [x.get("text") for x in old["messages"] if x["role"] == "user"] == ["question 0", "question 1", "question 2"]
check("a very long chat keeps its numbering when the reader lets go of its oldest messages, and those are still handed over", ok, (late["total"], held, late["first"], old["first"]))
c._KEEP = keep

# --- a request is about the chat its page names -----------------------------------------------
A, B, C = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
for conv in (A, B, C):
    with open(os.path.join(c._PROJ, conv + ".jsonl"), "w") as f:
        for r in turn(1):
            f.write(json.dumps(r) + "\n")
wins = [{"wid": "@1", "conv": A, "active": True}, {"wid": "@2", "conv": B, "active": False}]
c._windows = lambda s: list(wins)
c._sidecar = lambda s: A
c._live_key = lambda s: A
c._site_health = lambda: ("ok", "")
c._admin_sessions = lambda: [S]
panes = {"@1": IDLE, "@2": IDLE, S: IDLE}
c._pane = lambda t, lines=0: panes.get(t)
c._writing = lambda t: (0.0, 1e9, "")
c._still = lambda t: (0.0, "", 0)
typed, keys, opened = [], [], []
c.send_text = lambda t, text, claim=None: (typed.append((t, text)) or {"ok": True}) if t not in ("@7", "@8") else {"ok": False, "error": "starting"}


class R:
    returncode, stdout = 0, ""


c._tmux = lambda *a, **kw: keys.append(a) or R()


def fake_open(s, sid, background=False):
    wid = "@%d" % (7 + len(opened))
    opened.append((sid, background))
    wins.append({"wid": wid, "conv": sid, "active": False})
    panes[wid] = IDLE
    return wid


c._open = fake_open
r1 = c.submit(S, "for the chat on screen")
r2 = c.submit(S, "for the other chat", conv=B)
ok = typed == [("@1", "for the chat on screen"), ("@2", "for the other chat")] and r1["conv"] == A and r2["conv"] == B and r2["state"] == "sent"
check("a message goes to the chat its page names, whichever chat the service has on screen", ok, typed)
r3 = c.submit(S, "for a chat that was closed", conv=C)
NEW = str(uuid.uuid4())
r4 = c.submit(S, "the first words of a chat the page has just made", conv=NEW)
r5 = c.submit(S, "nowhere", conv="not-a-chat")
held = {i["conv"]: i["text"] for i in c._q_load(S)}
ok = opened == [(C, True), (NEW, True)] and r3["state"] == "queued" and r3["conv"] == C and held.get(C) == "for a chat that was closed" \
    and r4["state"] == "queued" and held.get(NEW, "").startswith("the first words") and r5 == {"ok": False, "error": "no such conversation"} and len(typed) == 2
check("a message for a closed chat, or for one the page has only just made, opens it in the background and waits for its agent; one for no chat is refused", ok, (opened, r3, r4, r5))
listed = {x["id"]: x.get("queued") for x in c.conversations(S)}
check("the chat list says how many messages are waiting for each chat", listed.get(C) == 1 and listed.get(A) == 0 and listed.get(B) == 0, listed)
wins[:] = wins[:2]
st = c.status(S, B)
shut = c.status(S, C)
ok = st["live_id"] == B and st["screen"] == A and st["activity"] == "idle" and not st["closed"] and st["background"]["running"] == 1 \
    and shut["live_id"] == C and shut["closed"] is True and shut["activity"] == "idle" and "gone" not in shut \
    and c.status(S)["live_id"] == A
with c._QLOCK:
    c._q_save(S, [])
gone = c.status(S, str(uuid.uuid4()))
ok = ok and gone.get("gone") is True and gone["screen"] == A
check("the state answered is the named chat's; a closed chat is idle and says it is closed; a chat that is not there is said to be gone", ok,
      (st["live_id"], st["screen"], shut.get("closed"), gone.get("gone")))
# A message still owed to a chat that has since been deleted does not start a chat under its old id.
os.makedirs(c.DELETED_DIR, exist_ok=True)
DEAD = str(uuid.uuid4())
with open(c._deleted_note(DEAD), "w") as f:
    f.write("{}")
before_open = len(opened)
dead = c.submit(S, "words for a chat that was deleted", conv=DEAD)
check("a message owed to a deleted chat is refused (the page puts it back in the box) and starts nothing under the old id",
      dead == {"ok": False, "error": "no such conversation"} and len(opened) == before_open, (dead, opened[before_open:]))
gone_q = c.queue_remove(S, "no-such-id", B)
now_q = c.queue_send_now(S, "no-such-id", B)
check("an answer about a held message that is already gone gives the named chat's queue, not the on-screen chat's",
      gone_q == {"ok": False, "queue": [], "error": "gone"} and now_q.get("error") == "not queued" and now_q.get("queue") == [], (gone_q, now_q))
# Stop is for the named chat, and only while it has something to stop.
keys.clear()
c._read = lambda t, pane: {"activity": "working" if t == "@2" else "idle", "doing": "", "helpers": {"agents": 0, "shells": 0}}
c.dismiss = lambda s, conv: {"ok": True}
s1 = c.interrupt(S, B)
s2 = c.interrupt(S, A)
s3 = c.interrupt(S, C)
pressed = [a for a in keys if "C-c" in a]
ok = s1 == {"ok": True} and pressed == [("send-keys", "-t", "@2", "C-c")] and s2 == {"ok": True, "idle": True} and s3 == {"ok": False, "error": "not running"}
check("Stop stops the chat its page names; a chat with nothing to stop is sent no key (a second one would end its agent)", ok, (s1, s2, s3, pressed))
# Stop presses its key once: a second tap within moments presses nothing (two would end the agent).
keys.clear()
c._STOP_KEY.clear()
t1, t2 = c.interrupt(S, B), c.interrupt(S, B)
check("two taps on Stop press the key once", t1 == {"ok": True} and t2 == {"ok": True} and [a for a in keys if "C-c" in a] == [("send-keys", "-t", "@2", "C-c")], keys)
# --- a stop stops all of it, and it stays stopped (ADR 0055) -----------------------------------
# The helpers a chat has out are stopped with its turn: Claude Code's own key for that, pressed
# twice, after the key that stops the turn. The chat is noted as stopped on its window.
CHORD = ("send-keys", "-t", "@2", "C-x", "C-k")


def settled(wid="@2"):
    end = time.time() + 5
    while time.time() < end and wid in c._STOPPING:
        time.sleep(0.05)
    time.sleep(0.5)  # the close watch for the turn their stopping starts (shortened below) has ended too
    return wid not in c._STOPPING


real_reading = (c._classify, c._helpers, c._stopped_helpers, c._read)
c.STOP_WATCH = 0.3
keys.clear()
c._STOP_KEY.clear()
c._read = lambda t, pane: {"activity": "working", "doing": "", "helpers": {"agents": 3 if t == "@2" else 0, "shells": 0}}
c._stopped_helpers = lambda conv, now=None: (3 if keys.count(CHORD) >= 2 else 0, 0)
c._classify = lambda pane: "idle"
h1 = c.interrupt(S, B)
done = settled()
pressed = [a[3:] for a in keys if a[:1] == ("send-keys",)]
noted = [a for a in keys if a[:1] == ("set-option",) and "@stopped" in a]
check("Stop stops the chat's helpers with its turn (the key for the turn, then Claude Code's key for its helpers, twice) and notes the chat as stopped",
      h1 == {"ok": True, "helpers": 3} and done and pressed == [("C-c",), ("C-x", "C-k"), ("C-x", "C-k")]
      and len(noted) == 1 and noted[0][:5] == ("set-option", "-w", "-t", "@2", "@stopped") and noted[0][5].isdigit(), (h1, done, pressed, noted))
# Its own turn over and helpers still out: there is no turn to stop, and the helpers are.
keys.clear()
c._STOP_KEY.clear()
c._read = lambda t, pane: {"activity": "idle", "doing": "", "helpers": {"agents": 2 if t == "@2" else 0, "shells": 0}}
h2 = c.interrupt(S, B)
done = settled()
pressed = [a[3:] for a in keys if a[:1] == ("send-keys",)]
check("Stop for a chat whose turn is over while helpers are out stops the helpers and presses no key at its idle prompt",
      h2 == {"ok": True, "helpers": 2} and done and pressed == [("C-x", "C-k"), ("C-x", "C-k")], (h2, done, pressed))
# Helpers that do not stop at the first try are tried again, and then left: the page still offers Stop.
keys.clear()
c._STOP_KEY.clear()
c._stopped_helpers = lambda conv, now=None: (0, 0)
c._helpers = lambda pane: {"agents": 2, "shells": 0}
c.interrupt(S, B)
end = time.time() + 12
while time.time() < end and "@2" in c._STOPPING:
    time.sleep(0.1)
check("helpers that do not stop are tried three times and no more", keys.count(CHORD) == 6 and "@2" not in c._STOPPING, keys.count(CHORD))

# A helper that was only starting when Stop was pressed is on no screen yet: it is stopped as it shows.
def late(helpers_seen, still_stopped=True):
    keys.clear()
    c._STOP_KEY.clear()
    c._read = lambda t, pane: {"activity": "working", "doing": "", "helpers": {"agents": 0, "shells": 0}}
    c._helpers = lambda pane: {"agents": helpers_seen.pop(0) if len(helpers_seen) > 1 else helpers_seen[0], "shells": 0}
    plain, c.STOP_WATCH = c._tmux, 1.0

    def tmux(*a, **kw):
        r = plain(*a, **kw)
        if a[0] == "display-message" and "@stopped" in a[-1]:
            r = R()
            r.stdout = next(k[5] for k in keys if k[:1] == ("set-option",)) if still_stopped else ""
        return r
    c._tmux = tmux
    said = c.interrupt(S, B)
    time.sleep(2.6)
    c._tmux, c.STOP_WATCH = plain, 0.3
    return said, [a[3:] for a in keys if a[:1] == ("send-keys",)]


got = [late([0, 0, 1, 0]), late([0]), late([0, 1], still_stopped=False)]
check("a helper that was starting as Stop was pressed is stopped when it shows; with none, or a chat written to again, no key is pressed for it",
      got == [({"ok": True}, [("C-c",), ("C-x", "C-k"), ("C-x", "C-k")]), ({"ok": True}, [("C-c",)]), ({"ok": True}, [("C-c",)])], got)

# A chat the admin stopped does nothing more until the admin writes to it. A turn it starts by
# itself (a helper reports, a command it left running ends) is stopped as it starts.
STOPPED_AT = int(time.time()) - 20
won = {"wid": "@2", "conv": B, "active": False, "stopped": STOPPED_AT}


def says(kind, text, ago, **more):
    at = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - ago))
    with open(os.path.join(c._PROJ, B + ".jsonl"), "a") as f:
        f.write(json.dumps(dict({"type": kind, "timestamp": at, "message": {"content": text}}, **more)) + "\n")


def looks(state="working"):
    keys.clear()
    c._classify = lambda pane: state
    did = c.stopped_step(S, won)
    return did, [a[3:] for a in keys if a[:1] == ("send-keys",)], [a for a in keys if a[:1] == ("set-option",)]


c._WOKE.clear()
quiet = looks()
says("user", "<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>", 60, origin={"kind": "task-notification"})
before_stop = looks()
says("user", "<task-notification>\n<task-id>b2</task-id>\n<status>completed</status>", 5, origin={"kind": "task-notification"})
at_prompt = looks("idle")
woke = looks()
again = looks()
says("user", "[Request interrupted by user]", 4)
halted = looks()
says("user", '2 background agents were stopped by the user: "a", "b".', 2, origin={"kind": "task-notification"})
second = looks()
says("user", "carry on with the list", 1, origin={"kind": "human"})
spoke = looks()
ok = quiet == (False, [], []) and before_stop == (False, [], []) and at_prompt == (False, [], []) and woke == (True, [("Escape",)], []) \
    and again == (False, [], []) and halted == (False, [], []) and second == (True, [("Escape",)], []) \
    and spoke[:2] == (False, []) and spoke[2] == [("set-option", "-w", "-u", "-t", "@2", "@stopped")]
check("a stopped chat that starts a turn by itself is stopped again, once, and only while a turn is on its screen; "
      "what woke it before the stop is not this; and once the admin has written to it, it is no longer a stopped chat",
      ok, (quiet, before_stop, at_prompt, woke, again, halted, second, spoke))
won_free = dict(won, stopped=0)
keys.clear()
c._classify = lambda pane: "working"
says("user", "<task-notification>\n<task-id>b3</task-id>", 0, origin={"kind": "task-notification"})
check("a chat nobody stopped is left to carry on when its helpers report", c.stopped_step(S, won_free) is False and keys == [], keys)
c._classify, c._helpers, c._stopped_helpers, c._read = real_reading

# Nothing is typed into a chat while its helpers are being stopped (the keys would be broken up),
# and a message that does go in ends its being a stopped chat.
spec3 = importlib.util.spec_from_file_location("console_api_3", sys.argv[1])
c3 = importlib.util.module_from_spec(spec3)
spec3.loader.exec_module(c3)
keys3, typed3 = [], []
c3._tmux = lambda *a, **kw: keys3.append(a) or R()
c3._pane = lambda t, lines=0: IDLE
c3._read = lambda t, pane: {"activity": "idle", "doing": "", "helpers": {"agents": 0, "shells": 0}}
c3._type = lambda t, text: typed3.append((t, text)) or True
c3._STOPPING["@5"] = time.time() + 5
held = c3.send_text("@5", "while its helpers are being stopped")
c3._STOPPING.clear()
went = c3.send_text("@5", "after they have been")
check("a message is held while a chat's helpers are being stopped, and one that goes in ends its being a stopped chat",
      held == {"ok": False, "error": "stopping"} and went == {"ok": True} and typed3 == [("@5", "after they have been")]
      and ("set-option", "-w", "-u", "-t", "@5", "@stopped") in keys3, (held, went, typed3, keys3))

# ADR 0105: on a busy machine a chat that has just started draws what was typed only later, and drops the
# Enter that came before it. The message looks gone, and sits in the box. Enter is pressed again, once it
# shows, and never for words a stop put back, a stopped chat, or somebody else's half a sentence.
def seen_off(screens, stopped=""):
    """The keys pressed for "say hello" while the box shows each of `screens` in turn."""
    left, keys = list(screens), []
    at = "\n❯ \n"
    def pane(t, lines=0):
        now = left.pop(0) if len(left) > 1 else left[0]
        return now if now.count("\n") > 2 else IDLE.replace(f"{RULE}{at}", f"{RULE}\n❯ {now}\n")
    class Got:
        returncode, stdout = 0, stopped
    c3._pane, c3._tmux = pane, lambda *a, **kw: (keys.append(a[-1]) if a[0] == "send-keys" else None) or Got()
    c3.SEE_OFF = 0.12
    c3._see_off("@5", "say hello", every=0.01)
    return keys
busy = "\n❯ say hello\n\n* Working… (1s · ↓ 1 tokens)\n\n" + f"{RULE}\n❯ \n{RULE}\n  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt\n"
got = [seen_off(["", "", "say hello", ""]), seen_off([busy, "say hello"]), seen_off(["say hello", "", "say hello"]),
       seen_off(["say hello"], stopped="1"), seen_off(["half a sentence of his"]), seen_off(["", "[Pasted text #1 +12 lines]", ""])]
check("a message a slow chat drew late, its Enter lost, is sent; one that went, was stopped or is not ours is left alone",
      got == [["Enter"], [], ["Enter"], [], [], ["Enter"]], got)

# tmux not answering which windows there are is not "there are none".
listing = c._windows
real_tmux_fake = c._tmux


class Silent:
    returncode, stdout = 124, ""


spec2 = importlib.util.spec_from_file_location("console_api_2", sys.argv[1])
c2 = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(c2)
c2._tmux = lambda *a, **kw: Silent()
c2._open = lambda *a, **kw: opened.append(("opened on silence",)) or "@99"
try:
    c2.submit(S, "words while tmux is silent", conv=A)
    raised = False
except c2.TmuxSilent:
    raised = True
check("tmux not answering which windows there are fails the request and opens nothing (it used to open a second agent)",
      raised and ("opened on silence",) not in opened and c2._agent_quiet("@1") == 0.0 and c2._has_jobs("@1") is True, opened[-2:])
c._windows = lambda s: list(wins)
# A chat told its helpers are gone is told only while that is still what its record ends on.
c._read = lambda t, pane: {"activity": "idle", "doing": "", "helpers": {"agents": 0, "shells": 0}}
said = []
c.send_text = lambda t, text, claim=None: said.append((t, text)) or {"ok": True}
with c._READ_LOCK:
    at_a = c._reader(c._transcript(A))["tail"]["at"]
k_now, k_old = {"lost": at_a}, {"lost": at_a - 500}
did_now = [c.keeper_step(S, wins[0], k_now) for _ in range(4)]
did_old = [c.keeper_step(S, wins[0], k_old) for _ in range(4)]
check("a chat whose helpers a restart took away is told once; one whose record has moved on since is not told at all",
      did_now.count("told-lost") == 1 and [t for t, _ in said] == ["@1"] and c.LOST_TEXT in said[0][1] and "told-lost" not in did_old and not k_old.get("lost"), (did_now, did_old, said))
c.send_text = lambda t, text, claim=None: (typed.append((t, text)) or {"ok": True}) if t not in ("@7", "@8") else {"ok": False, "error": "starting"}
c._read = lambda t, pane: {"activity": "working" if t == "@2" else "idle", "doing": "", "helpers": {"agents": 0, "shells": 0}}
# A question's countdown is not part of the question.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-rm-check-countdown.txt"), encoding="utf-8") as f:
    TICKING = f.read()
import re as _re
later = _re.sub(r"request in \d+:\d\d", "request in 0:07", TICKING)
check("a question with a countdown is the same question a second later", later != TICKING and c._ask_key(TICKING) == c._ask_key(later)
      and c._ask(TICKING)["command"] == c._ask(later)["command"] and c._ask(TICKING)["what"] == c._ask(later)["what"], (c._ask(TICKING), c._ask(later)))
# An answer is for the question the page showed.
asked = c._ask(DIALOG)
panes["@2"] = DIALOG
keys.clear()
a1 = c.respond("@2", "approve", {"command": "rm -rf /somewhere/else", "what": asked["what"]})
none_pressed = [a for a in keys if a[0] == "send-keys"]
shows = iter([DIALOG, IDLE, IDLE])
c._pane = lambda t, lines=0: next(shows, IDLE)
a2 = c.respond("@2", "approve", {"command": asked["command"], "what": asked["what"]})
ok = a1 == {"ok": False, "error": "changed"} and not none_pressed and a2 == {"ok": True} and ("send-keys", "-t", "@2", "Enter") in keys
check("an answer for a question that is no longer the one on screen presses nothing; for the one on screen it is given", ok, (a1, a2, keys))
c._pane = lambda t, lines=0: panes.get(t)
# A new chat under the id its page gave it.
shown_ids = []
c._show = lambda s, sid: shown_ids.append(sid) or True
n1 = c.new_conversation(S, NEW)
n2 = c.new_conversation(S, "../../etc/passwd")
n3 = c.new_conversation(S, A)
ok = n1 == {"ok": True, "id": NEW} and n2 == {"ok": False, "error": "bad id"} and n3 == {"ok": True, "id": A} and shown_ids == [NEW, A]
check("a new chat takes the id its page gave it; an id that is not one is refused", ok, (n1, n2, n3))
# Who is looking at which chat.
c._SEEN.clear()
c._saw(S, B)
ok = c._watching(S) and c._watching(S, B) and not c._watching(S, A)
check("a page is counted as looking at the chat it names, not at the one on the service's screen", ok, dict(c._SEEN))
ok = c._conv_arg(S, B) == B and c._conv_arg(S, "x") == "" and c._conv_arg(S, None) == "" and c._conv_arg(S, "../" + B) == ""
os.makedirs(c.OWNERS_DIR, exist_ok=True)
with open(os.path.join(c.OWNERS_DIR, C), "w") as f:
    f.write("u-someoneelse\n")
ok = ok and c._conv_arg(S, C) == ""
check("a name that is not a conversation id, or is another admin's chat, names no chat", ok)
# --- what the agent says between its steps (it is on its screen, not in its record) ------------
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-notes-between-steps.txt"), encoding="utf-8") as f:
    SCREEN = f.read()
found = c._screen_notes(SCREEN)
ok = [settled for _, settled in found] == [True, True, True, False] \
    and found[0][0].startswith("On it: closing every item") and found[0][0].endswith("then the remaining console work.") and "\n" not in found[0][0] \
    and found[1][0].endswith("is being built.") and "summary" not in found[1][0] \
    and found[2][0] == "Three things remain:\n- the hook that puts the session back\n- the new-line key\n1. and the banner\n\nA second paragraph of the same note, after a blank line." \
    and found[3][0].startswith("The last words on screen") and not any("background agents" in t or "finished" in t or "starts like a note" in t or "Read 3 files" in t for t, _ in found)
check("the agent's own words are read off its screen: whole, in order, without Claude Code's notices or a step's output, and the last one is known to be unfinished", ok, found)
drawn = c._screen_notes("❯ go\n\n● The page is live and one thing is left to mend. ·\u00a0summary\n\n  Read 1 file (ctrl+o to expand)\n\n● Bash(ls)\n")
check("the mark of a shortened note and the line that folds its steps are not taken for its words", drawn == [("The page is live and one thing is left to mend.", True)], drawn)
wrapped = c._screen_notes("❯ go\n\n● Two things:\n  - the first runs on past the edge\n    of the screen\n  - the second\n    does too\n\n● Bash(ls)\n")
answered = "● The whole answer of the turn before this one.\n\n✻ Cooked for 12m 4s · done 1:58 AM\n\n● Agent \"Plants\" finished · 9m\n\n"
check("a list item the screen wrapped is one item again, and the answer above a turn's closing line is not a note of the next turn (ADR 0090)",
      wrapped == [("Two things:\n- the first runs on past the edge of the screen\n- the second does too", True)] and c._screen_notes(answered) == []
      and c._live_note(answered + "● Reading what it found.\n\n✢ Roosting… (2s)\n") == "Reading what it found.", (wrapped, c._screen_notes(answered)))
c.NOTES_DIR = os.path.join(c.LIVE_DIR, "notes")
NOTED = str(uuid.uuid4())
with open(os.path.join(c._PROJ, NOTED + ".jsonl"), "w") as f:
    f.write(json.dumps(row("user", "finish the rest", 500)) + "\n")
    f.write(json.dumps(row("text", "On it: closing every item that was left open or handed back. Starting with the three that had only been reported "
                           "(the failed nightly job, the site that does not answer, the disk), then the remaining console work.", 501, stop="tool_use")) + "\n")
    f.write(json.dumps(row("tool", "/x/a.py", 502)) + "\n")
    f.write(json.dumps(row("tool", "/x/b.py", 560)) + "\n")
t0 = 1797600000 + 530
w_n = {"wid": "@5", "conv": NOTED, "active": False}
early = "\n".join(SCREEN.split("\n● Read 3 files")[0].split("\n")[:-4]) + "\n● The alert for the site that moved is retired, since it\n\n* Swooping… (1s)\n"
kept0 = c.notes_step(w_n, early, now=t0)            # the first note is complete; the second is seen while it is being written
stamp_before = c._stamp(NOTED)
kept1 = c.notes_step(w_n, SCREEN, now=t0 + 9)       # and again once its step has followed it
kept2 = c.notes_step(w_n, SCREEN, now=t0 + 12)
got = c.chat(S, conv=NOTED)
notes = got.get("notes", [])
ok = kept0 == 1 and kept1 == 2 and kept2 == 0 and c._stamp(NOTED) != stamp_before and os.path.exists(c._notes_file(NOTED)) \
    and [n["text"][:20] for n in notes] == ["The alert for the si", "Three things remain:"] and abs(notes[0]["at"] - t0) < 0.1 and notes[1]["at"] > notes[0]["at"]
check("finished words are kept beside the chat once, with the time they were first seen being written, and sent with its messages (not the ones the record holds itself)", ok, (kept1, kept2, notes))
with c._NOTES_LOCK:
    c._NOTES_MEM.clear()
again = c.notes_step(w_n, SCREEN, now=t0 + 60)
panes["@5"] = SCREEN
c._note_pane = lambda t: panes.get(t) or ""
wins.append(w_n)
c._read = lambda t, pane: {"activity": "working" if t in ("@2", "@5") else "idle", "doing": "", "helpers": {"agents": 0, "shells": 0}}
st_n, st_idle = c.status(S, NOTED), c.status(S, A)
wins.remove(w_n)
old = c.chat(S, conv=NOTED, before=1)
check("a restart of the service keeps nothing twice; the words being written now are in the chat's state while it works; earlier messages bring no later notes",
      again == 0 and st_n["note"].startswith("The last words on screen") and st_idle["note"] == "" and old.get("notes") == [], (again, st_n.get("note"), old.get("notes")))
# --- another sign-in when the one in force runs out or stops working (ADR 0031) -----------------
asked, restarted, tok = [], [], {"now": "aaaaaaaaaaaa"}
c.LOGIN_SWITCH = ["switch"]
c.LOGIN_NOTE = os.path.join(c.LIVE_DIR, "login-now")
c.OVERRIDE = os.path.join(c.LIVE_DIR, "model-override")
c.FALLBACK, c.MODEL = "other-model", "own-model"
answers = {"next own-model": "second", "next other-model": "", "home own-model": ""}


def fake_switch(verb, model):
    asked.append(verb + " " + model)
    got = answers.get(verb + " " + model, "")
    if got:
        tok["now"] = "bbbbbbbbbbbb"
    return got


real_switch, c._switch = c._switch, fake_switch
real_tok_now, c._tok_now = c._tok_now, lambda: tok["now"]
c._window_tok = lambda wid: {"@1": "aaaaaaaaaaaa", "@2": "aaaaaaaaaaaa"}.get(wid, "")
c._window_model = lambda wid: "own-model"
c._restart_chat = lambda w, really=False: restarted.append(w["wid"]) or True
c._answers = lambda model: asked.append("answers " + model) or False
c._LG.update(asked=0.0, recheck=0.0)
c._FB.update(asked=0.0, told=False, recheck=0.0)
k1, k2 = {}, {}
did1 = c._fall_back(wins[0], k1, 10000.0)   # the first chat to fail: another sign-in is found and it is started on it
did2 = c._fall_back(wins[1], k2, 10001.0)   # the next: that sign-in is in force already, so it is only moved
ok = did1 == "new-login" and did2 == "moved" and asked == ["next own-model"] and restarted == ["@1", "@2"] and k1.get("revive") and k2.get("revive")
check("out of usage: the same model on another sign-in is tried first, the chat that found it is started on it, and the others are moved to it", ok, (did1, did2, asked, restarted))
# No other sign-in answers on the console's own model: the other model on this sign-in; and if that
# does not answer either, the other model on another sign-in. Only then is there nothing left.
asked.clear(); restarted.clear(); tok["now"] = "aaaaaaaaaaaa"
answers.update({"next own-model": "", "next other-model": "third"})
c._LG.update(asked=0.0); c._FB.update(asked=0.0, told=False)
did3 = c._fall_back(wins[0], {}, 20000.0)
over = open(c.OVERRIDE).read().strip() if os.path.exists(c.OVERRIDE) else ""
answers.update({"next other-model": ""}); tok["now"] = "aaaaaaaaaaaa"; os.remove(c.OVERRIDE)
c._LG.update(asked=0.0); c._FB.update(asked=0.0, told=False)
asked2 = len(asked)
did4 = c._fall_back(wins[0], {}, 30000.0)
did5 = c._fall_back(wins[0], {}, 30005.0)   # asked again five seconds later: nothing is asked of anyone
ok = did3 == "new-login" and asked[:3] == ["next own-model", "answers other-model", "next other-model"] and over == "other-model" \
    and did4 == "usage-out" and did5 == "" and len(asked) == asked2 + 3
check("then the other model on this sign-in, then the other model on another; with nothing left it says so once and does not keep asking", ok, (did3, did4, did5, asked, over))
# The words are only the fast way. On 2026-12-18 the CLI said "You've reached your Fable limit. /model
# to switch models." where the day before it said "You're out of usage credits", the console did not
# know the words, and every chat stopped with nothing moved. Both are known now, and a failure in
# words nobody has seen is settled by asking: two refusals half a minute apart, and it moves.
known = [bool(c._USAGE.search(x)) for x in ("You've reached your Fable limit. /model to switch models.", "You're out of usage credits. /model to switch models.",
                                             "Claude usage limit reached. Your limit will reset at 5pm.", "API Error: 529 overloaded", "The agent wrote about limits in general.")]
says = {"ready": False}
probes = []
c._answers = lambda model: probes.append(model) or says["ready"]
c._PROBE.update(at=0.0, bad=0)
kp = {}
p1 = c._not_answering(kp, 500, 40000.0)       # refused once: not yet
p2 = c._not_answering(kp, 500, 40010.0)       # ten seconds later: not asked again so soon
p3 = c._not_answering(kp, 500, 40031.0)       # refused twice running: it is not answering
says["ready"] = True
p4 = c._not_answering(kp, 600, 40062.0)       # the next failure is asked about, and is answered: it was passing
p5 = c._not_answering(kp, 600, 40100.0)       # and that failure is not asked about again
n_probes = len(probes)
ok = known == [True, True, True, False, False] and (p1, p2, p3, p4, p5) == (False, False, True, False, False) and n_probes == 3 and probes[0] == "own-model"
check("today's words for a model's limit are known, and a failure in unknown words is settled by asking the sign-in in force: two refusals and it is not answering, one answer and it was passing", ok, (known, p1, p2, p3, p4, p5, probes))
c._answers = lambda model: asked.append("answers " + model) or False
# A sign-in that does not work at all (revoked, expired) is answered the same way before the admin is asked.
REVOKED = IDLE.replace("● done", "  ⎿  Invalid API key · Please run /login")
bad_tail = {"open": True, "stopped": False, "failed": True, "at": int(time.time()) - 30, "why": ""}
keep_reader, keep_pane = c._reader, c._pane
c._reader = lambda path: {"tail": dict(bad_tail), "out": []}
c._pane = lambda t, lines=0: REVOKED
c._read = lambda t, pane: {"activity": "error", "doing": "", "helpers": {"agents": 0, "shells": 0}}
answers.update({"next own-model": "second"}); asked.clear(); restarted.clear(); tok["now"] = "aaaaaaaaaaaa"
c._LG.update(asked=0.0)
ks = {"saw": True}
did6 = c.keeper_step(S, wins[0], ks)
answers.update({"next own-model": ""}); tok["now"] = "aaaaaaaaaaaa"; c._LG.update(asked=0.0)
did7 = c.keeper_step(S, wins[0], {"saw": True})
c._reader, c._pane = keep_reader, keep_pane
check("a sign-in that no longer works moves the chats to another; only with none left is the admin told to sign in",
      did6 == "new-login" and restarted == ["@1"] and did7 == "sign-in", (did6, did7, asked, restarted))
# What the independent review of 2026-12-18 found, each as it would happen:
# - a chat whose limit refusal is an hour old, looked at by a service that never saw it work (it was
#   restarted since: every change of sign-in restarts it), is still the keeper's;
# - a chat that was writing about "Please run /login" or usage limits, then failed on a 529, is not
#   taken for a broken sign-in or a used-up account: only the failure's own lines count;
# - a chat started again since its answer failed is not moved a second time, from its window's own
#   mark (which a restart of the service does not forget), whatever its screen still shows.
old_limit = {"open": True, "stopped": False, "failed": True, "at": int(time.time()) - 3600, "why": "You've reached your Fable limit.", "err": "rate_limit"}
c._reader = lambda path: {"tail": dict(old_limit), "out": []}
c._pane = lambda t, lines=0: IDLE
answers.update({"next own-model": "second"}); asked.clear(); restarted.clear(); tok["now"] = "aaaaaaaaaaaa"; c._LG.update(asked=0.0)
forgot = c.keeper_step(S, wins[0], {})
TALKED = IDLE.replace("● done", "● The page says: Please run /login when the usage limit reached message shows.\n  ⎿  API Error: 529 overloaded")
c._reader = lambda path: {"tail": {"open": True, "stopped": False, "failed": True, "at": int(time.time()) - 30, "why": "API Error: 529 overloaded"}, "out": []}
c._pane = lambda t, lines=0: TALKED
c._answers = lambda model: True
c._PROBE.update(asked=0.0, bad=0, ok=True)
asked.clear(); restarted.clear(); tok["now"] = "aaaaaaaaaaaa"; c._LG.update(asked=0.0)
talked = c.keeper_step(S, wins[0], {"saw": True}), list(asked)
c._answers = lambda model: asked.append("answers " + model) or False
c._reader = lambda path: {"tail": dict(bad_tail), "out": []}
c._pane = lambda t, lines=0: REVOKED
keep_born = c._window_born
c._window_born = lambda wid: time.time() - 5
asked.clear(); restarted.clear(); c._LG.update(asked=0.0)
again = c.keeper_step(S, wins[0], {"saw": True}), list(asked), list(restarted)
c._window_born = keep_born
check("a refused chat is carried on by a service that never saw it work; a chat's own words about limits are not a limit; a chat already started again is not moved twice",
      forgot == "new-login" and talked[0] != "sign-in" and not [x for x in talked[1] if x.startswith("next")]
      and again[0] not in ("sign-in", "new-login", "moved") and again[2] == [], (forgot, talked, again))
c._reader, c._pane = keep_reader, keep_pane
# Refused on a model that ran out, and its move to the one in force could not be typed (his words in its
# box, a question on its screen, helpers at work): it is not told to continue, which would only be
# refused on the model that ran out. It waits for the move (ADR 0078).
spent_tail = {"open": True, "stopped": False, "failed": True, "at": int(time.time()) - 120, "why": "You've reached your Opus limit.", "err": "rate_limit"}
keep = (c._reader, c._pane, c._live_activity, c._fall_back, c._off_model, c._in_force_answers, c._agent_quiet, c._window_born, c._relayed, c.send_text)
told = []
c._reader, c._pane, c._live_activity = (lambda path: {"tail": dict(spent_tail), "out": []}), (lambda t, lines=0: IDLE), (lambda wid: {"activity": "idle"})
c._fall_back, c._off_model, c._in_force_answers = (lambda w, k, now: ""), (lambda wid: True), (lambda now, at=0: True)
c._agent_quiet, c._window_born, c._relayed = (lambda wid: 999.0), (lambda wid: 0), (lambda wid: False)
c.send_text = lambda t, text, claim=None: told.append(text) or {"ok": True}
kw = {"saw": True}
waited = [c.keeper_step(S, wins[0], kw) for _ in range(5)]
(c._reader, c._pane, c._live_activity, c._fall_back, c._off_model, c._in_force_answers, c._agent_quiet, c._window_born, c._relayed, c.send_text) = keep
check("a refused chat whose move to the model in force could not be made yet is not told to continue on the model that ran out",
      waited == [""] * 5 and not told and kw.get("state") == "will", (waited, told, kw.get("state")))
# Refused because the box had no sign-in, on the relay, and one is put in by hand (setting the console up):
# nothing restarts the chat and no switch is noted, so live/signin alone says it can go on (ADR 0076). The
# service itself may have started since, so it never saw the chat at work.
none_tail = dict(spent_tail, why="Not logged in · Please run /login", err="authentication_failed", at=int(time.time()) - 900)
keep = (c._reader, c._pane, c._live_activity, c._off_model, c._relayed, c.login_now, c.send_text, c.SIGNIN_NOTE, c.OVERRIDE, c._agent_quiet, c._window_born)
told = []
c._reader, c._pane, c._live_activity = (lambda path: {"tail": dict(none_tail), "out": []}), (lambda t, lines=0: IDLE), (lambda wid: {"activity": "idle"})
c._off_model, c._relayed, c.login_now = (lambda wid: False), (lambda wid: True), (lambda: {})
c.send_text = lambda t, text, claim=None: told.append(text) or {"ok": True}
c._agent_quiet, c._window_born = (lambda wid: 999.0), (lambda wid: 0)
c.SIGNIN_NOTE, c.OVERRIDE = os.path.join(c.LIVE_DIR, "signin-by-hand"), os.path.join(c.LIVE_DIR, "no-override")
open(c.SIGNIN_NOTE, "w").write('{"kind": "plan", "mark": "bbbbbbbbbbbb"}')
os.utime(c.SIGNIN_NOTE, (none_tail["at"] - 60,) * 2)
before = ([c.keeper_step(S, wins[0], {}) for _ in range(2)], list(told))
os.utime(c.SIGNIN_NOTE, (time.time() - 5,) * 2)
kh = {}
for _ in range(6):
    c.keeper_step(S, wins[0], kh)
os.remove(c.SIGNIN_NOTE)
(c._reader, c._pane, c._live_activity, c._off_model, c._relayed, c.login_now, c.send_text, c.SIGNIN_NOTE, c.OVERRIDE, c._agent_quiet, c._window_born) = keep
check("a chat refused for want of a sign-in goes on by itself once one is put in, on the relay too", before[1] == [] and told, (before, told, kh))
# Told once for each change, from the note the switch leaves; and the way back is asked for every half hour.
with open(c.LOGIN_NOTE, "w") as f:
    json.dump({"name": "second", "place": 2, "of": 3, "at": 111, "why": "chosen"}, f)
asked.clear(); answers.update({"home own-model": "first"})
c._LG.update(recheck=0.0)
by_hand = (c.login_news(), c.recover_login(now=50000.0), list(asked))   # put in force by hand: neither announced nor undone
with open(c.LOGIN_NOTE, "w") as f:
    json.dump({"name": "second", "place": 2, "of": 3, "at": 49000, "why": "fallback"}, f)
n1, n2 = c.login_news(), c.login_news()
open(c.OVERRIDE, "w").write("other-model\n")
too_soon = c.recover_login(now=50000.0)                                  # a thousand seconds after the move: not yet
c._LG.update(recheck=0.0)
h1, h2 = c.recover_login(now=51000.0), c.recover_login(now=51600.0)
with open(c.LOGIN_NOTE, "w") as f:
    json.dump({"name": "second", "place": 2, "of": 3, "at": 51000, "why": "back"}, f)   # a step back that stopped short of the first
c._LG.update(recheck=0.0)
c.login_news()
short = (c.recover_login(now=52000.0), c.recover_login(now=53000.0), list(asked))
with open(c.LOGIN_NOTE, "w") as f:
    json.dump({"name": "first", "place": 1, "of": 3, "at": 222, "why": "back"}, f)
n3 = c.login_news()
h3 = c.recover_login(now=90000.0)
st_l = c.login_now()
ok = n1 and "another sign-in" in n1[0] and "sign-in 2 of 3 (second)" in n1[1] and n1[2] == "high" and n2 is None \
    and by_hand == (None, False, []) and too_soon is False \
    and h1 is True and h2 is False and short == (False, True, ["home own-model"] * 2) and not os.path.exists(c.OVERRIDE) \
    and n3 and "Back" in n3[0] and h3 is False and st_l["place"] == 1
check("a move to another sign-in is said once and undone only by the console that made it, not before half an hour: then the ones ahead are asked and the first that answers is put back", ok, (by_hand, too_soon, n1, n2, h1, h2, short, asked, n3, h3))
# --- before the wall (ADR 0044) ----------------------------------------------------------------
# On 2026-12-18 Fable ran out with every chat on it, and each one was refused before it was moved.
# Now the reading held says when Fable is RESERVE from the end of its week: another sign-in with room
# is put in force; with none, every chat is moved to the stand-in where it stands (a chat at work too,
# with Claude Code's own /model and its own confirm), and Fable is not asked for again that week.
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
CONFIRM = open(os.path.join(FIX, "claude-2.1.322-model-switch-confirm.txt"), encoding="utf-8").read()
SET = open(os.path.join(FIX, "claude-2.1.322-model-switch-set.txt"), encoding="utf-8").read()
cl = CONFIRM.splitlines()
top = max(i for i, l in enumerate(cl) if "Switch model?" in l) - 1
WORKING = "\n".join(cl[:top] + cl[next(i for i, l in enumerate(cl) if "No, go back" in l) + 1:])
c.MODEL, c.FALLBACK, c.RESERVE = "claude-fable-5-2", "claude-opus-5-5", 0.05
check("a model is called by one word, whoever makes it", [c._short(m) for m in ("claude-opus-5-5", "gemini-4-neon-high", "gemini-3.1-pro-low", "gpt-6.3-astra", "")]
      == ["Opus", "Neon", "Pro", "Astra", "the model"])
c.USAGE_FILE, c.SPENT_FILE = os.path.join(c.LIVE_DIR, "usage.json"), os.path.join(c.LIVE_DIR, "model-spent.json")
c.SIGNINS_FILE = os.path.join(c.LIVE_DIR, "usage-signins.json")
c._SIGNINS["held"] = None
c.MODEL = "claude-opus-5-5"
on_opus = c._own_meter()
c.MODEL = "claude-fable-5-2"
check("a console on Opus is held by the week of every model, one on Fable by Fable's own week (ADR 0061)",
      on_opus == "week" and c._own_meter() == "fable", on_opus)
for p in (c.OVERRIDE, c.SPENT_FILE):
    if os.path.exists(p):
        os.remove(p)
with open(c.LOGIN_NOTE, "w") as f:
    json.dump({"name": "second", "place": 2, "of": 3, "at": 100, "why": "chosen"}, f)
T0 = 1797600000.0
def put_in_box(screen, text):
    lines = screen.split("\n")
    i = max(j for j, l in enumerate(lines) if l.strip() == "❯")
    return "\n".join(lines[:i] + ["❯ " + text] + lines[i + 1:])
def held(used):
    c._METER["held"] = {"tok": c._tok_hash(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")),
                        "windows": {"fable": {"used": used, "resets": int(T0 + 86400), "at": int(T0)}}}
screens = {"@1": WORKING, "@2": DIALOG, "@3": IDLE.replace("❯ \n", "❯ half a message of his\n"), "@4": WORKING}
marks, typed, at4 = {}, [], []
def pane_of(t, lines=0):
    return screens[t]
def tmux_of(*a, **kw):
    if a[0] == "send-keys" and a[1:3] == ("-t", "@1"):
        typed.append(a[-1])
        if a[-1] == "Enter":
            screens["@1"] = SET if "Switch model?" in screens["@1"] else CONFIRM
        else:
            screens["@1"] = put_in_box(screens["@1"], a[-1])
    if a[0] == "send-keys" and a[1:3] == ("-t", "@4"):
        at4.append(a[-1])
        screens["@4"] = DIALOG  # a question came up between the look and the typing
    if a[0] == "set-option":
        marks[(a[3], a[4])] = a[-1]
    return R()
keep_pane, keep_tmux = c._pane, c._tmux
c._pane, c._tmux = pane_of, tmux_of
c._windows = lambda s: [{"wid": "@%d" % i, "conv": "chat-%d" % i, "active": i == 1} for i in (1, 2, 3, 4)]
c._window_model = lambda wid: marks.get((wid, "@model"), c.MODEL)
answers.clear(); asked.clear()
c._answers = lambda model: asked.append("answers " + model) or model == c.FALLBACK
held(0.90)
c._AHEAD.update(at=0.0)
early = (c.ahead_step(T0), os.path.exists(c.OVERRIDE))           # ten percent left: nothing yet
held(0.96)
# The sign-in in force was put there by hand (ADR 0031): it stays, and only the model could move. Here
# the stand-in does not answer either: nothing moves, and nothing is asked again for ten minutes.
c._answers = lambda model: asked.append("answers " + model) or False
c._AHEAD.update(at=0.0, failed=0.0)
stuck = (c.ahead_step(T0 + 5), list(asked))
c._AHEAD.update(at=0.0)
stuck2 = (c.ahead_step(T0 + 100), list(asked))
check("a sign-in put in force by hand is kept, and with nothing to move to the move is asked for again in ten minutes, not every minute",
      stuck == (None, ["answers claude-opus-5-5"]) and stuck2 == stuck and not os.path.exists(c.OVERRIDE), (stuck, stuck2))
with open(c.LOGIN_NOTE, "w") as f:
    json.dump({"name": "second", "place": 2, "of": 3, "at": 100, "why": "fallback"}, f)
asked.clear()
c._answers = lambda model: asked.append("answers " + model) or model == c.FALLBACK
c._AHEAD.update(at=0.0, failed=0.0)
said = c.ahead_step(T0 + 10)
for _ in range(100):
    if not c._AHEAD["busy"]:
        break
    time.sleep(0.1)
over = open(c.OVERRIDE).read().strip() if os.path.exists(c.OVERRIDE) else ""
spent = c._spent(T0 + 20)
check("with Fable five percent from the end and no other sign-in that has any, the stand-in is put in force before a refusal and the sign-in is written down as spent",
      early == (None, False) and said and "before Fable ran out" in said[0] and over == "claude-opus-5-5" and asked[:2] == ["next claude-fable-5-2", "answers claude-opus-5-5"]
      and spent == {"second": int(T0 + 86400)}, (early, said, over, asked, spent))
check("a chat at work is moved where it stands: /model typed into its empty box, its own confirm answered, and its window marked; one at a question or with his words in its box is left alone",
      typed[:3] == ["/model claude-opus-5-5", "Enter", "Enter"] and set(marks) == {("@1", "@model")}
      and marks[("@1", "@model")] == "claude-opus-5-5", (typed, marks))
check("a question that comes up between the look and the typing is not given the Enter", at4 == ["/model claude-opus-5-5"], at4)
# Moved where it stood, a chat is not started again for it: nothing in its environment holds the
# helpers it starts to the old model (ADR 0078). One whose window has no @pins was started by a
# launcher from before, which left them held: it is started again, once, when it is free.
marks[("@1", "@pins")] = "none"
c._tmux = lambda *a, **kw: type("R", (), {"returncode": 0, "stdout": marks.get((a[3], a[4][2:-1]), "") if a[0] == "display-message" else ""})()
c._live_activity = lambda wid: {"activity": "idle", "helpers": {"agents": 0, "shells": 0}}
keep_tail, keep_jobs, keep_wtok = c._open_tail, c._has_jobs, c._window_tok
c._open_tail, c._has_jobs, c._window_tok = (lambda conv: False), (lambda wid: False), (lambda wid: tok["now"])
c._TOUCHED.clear(); c._MOVING.clear(); restarted.clear()
looks = [c.login_step(S, {"wid": w, "conv": "chat-" + w[1], "active": False}) for w in ("@1", "@3", "@1", "@3")]
c._open_tail, c._has_jobs, c._window_tok = keep_tail, keep_jobs, keep_wtok
check("a chat moved where it stood is not started again for it; one started with a model held in its environment is, once it is free",
      looks == [False, False, False, True] and restarted == ["@3"], (looks, restarted))
c._tmux = tmux_of
# The week is not over: Fable still answers, and asked it would be taken back and left again within the
# hour. It is not asked until the week starts again; and the sign-in is passed over by every move to Fable.
asked.clear(); c._FB.update(recheck=0.0)
os.utime(c.OVERRIDE, (T0 - 4000, T0 - 4000))
c._answers = lambda model: asked.append("answers " + model) or True
answers.update({"next claude-fable-5-2": ""})
keep_all, alls = c._in_place_all, []
c._in_place_all = lambda model: alls.append(model)
kept = (c.recover_step(T0 + 2000), os.path.exists(c.OVERRIDE), list(asked))
c._FB.update(recheck=0.0); c._METER["held"] = None
with open(c.USAGE_FILE, "w") as f:
    json.dump({"tok": "", "windows": {}}, f)
back = c.recover_step(T0 + 90000)
c._in_place_all = keep_all
check("while that week lasts Fable is not asked for and the stand-in stays; when it starts again Fable is taken back, by every chat where it stands",
      kept == (None, True, ["next claude-fable-5-2"]) and back and "is back" in back[0] and not os.path.exists(c.OVERRIDE) and alls == [c.MODEL], (kept, back, alls))
# Fable is back, and one chat is still on the stand-in with a command of its own running: it is never
# free, so it is never started again. It is moved back where it stands, and its window says so.
marks.clear(); marks[("@1", "@model")] = "claude-opus-5-5"; typed.clear()
screens["@1"] = WORKING
SET = SET.replace("Set model to Opus", "Set model to Fable")
c._live_activity = lambda wid: {"activity": "idle", "helpers": {"agents": 0, "shells": 2}}
c._AHEAD.update(at=0.0, back=0.0, busy=False)
c.ahead_step(T0 + 90100)
for _ in range(100):
    if not c._AHEAD["busy"]:
        break
    time.sleep(0.1)
check("with Fable back, a chat left on the stand-in that is not free (a command of its own still running) is moved to Fable where it stands",
      typed[:3] == ["/model claude-fable-5-2", "Enter", "Enter"] and set(marks) == {("@1", "@model")}
      and marks[("@1", "@model")] == "claude-fable-5-2", (typed, marks))
# And so is a free one on the sign-in in force: a model is never a reason to start a chat again (ADR 0078).
# The rows the /model writes in its record do not make it the chat written to last: the list of chats
# and the tidy go by that time, so it is put back.
marks.clear(); marks[("@1", "@model")] = "claude-opus-5-5"; typed.clear()
screens["@1"] = WORKING
keep_wtok, keep_tail, keep_wins = c._window_tok, c._open_tail, c._windows
c._window_tok, c._open_tail = (lambda wid: tok["now"]), (lambda conv: False)
c._windows = lambda s: [{"wid": "@1", "conv": "c0ffee-1", "active": True}]
c._live_activity = lambda wid: {"activity": "idle", "helpers": {"agents": 0, "shells": 0}}
c._TOUCHED.clear()
rec1 = os.path.join(c._PROJ, "c0ffee-1.jsonl")
with open(rec1, "w") as f:
    f.write(json.dumps({"type": "assistant", "timestamp": "2026-12-19T00:00:00.000Z", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}}) + "\n")
os.utime(rec1, (T0, T0))
def tmux_writes(*a, **kw):
    r = tmux_of(*a, **kw)
    if a[0] == "send-keys" and screens["@1"] == SET and os.path.getsize(rec1) < 200:
        with open(rec1, "a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": "<local-command-stdout>Set model to Fable 5.2</local-command-stdout>"}}) + "\n")
    return r
c._tmux = tmux_writes
free = [c._free(s, w) for s in c._admin_sessions() for w in c._windows(s) if w["wid"] == "@1"]
c._AHEAD.update(at=0.0, back=0.0, busy=False)
c.ahead_step(T0 + 90200)
for _ in range(100):
    if not c._AHEAD["busy"]:
        break
    time.sleep(0.1)
c._window_tok, c._open_tail, c._windows, c._tmux = keep_wtok, keep_tail, keep_wins, tmux_of
written = (os.path.getsize(rec1) > 200, os.path.getmtime(rec1) == T0)
check("and so is a free one, where it stands: a model is never a reason to start a chat again; and its record keeps the time it was last written",
      free == [True] and typed[:3] == ["/model claude-fable-5-2", "Enter", "Enter"] and marks.get(("@1", "@model")) == "claude-fable-5-2"
      and written == (True, True), (free, typed, marks, written))
# A long chat redraws slowly: its box shows the typing only some reads later. It is still moved; and
# one whose box never shows it whole is given back an empty box, not left with "/model" unsent in it.
slow, sent = {"reads": 0, "box": ""}, []
def slow_pane(t, lines=0):
    slow["reads"] += 1
    if slow["box"] == "SET":
        return SET
    return put_in_box(IDLE, slow["box"] if (t == "@5" and slow["reads"] > 4) or t == "@6" else "")
def slow_tmux(*a, **kw):
    if a[0] == "send-keys":
        keys = [k for k in a[3:] if k not in ("-l", "--")]
        sent.extend(keys)
        if keys == ["Enter"]:
            slow["box"] = "SET"
        elif keys[0] != "BSpace":
            slow["box"] = keys[0] if a[1:3] == ("-t", "@5") else keys[0][:12]
    return R()
c._pane, c._tmux = slow_pane, slow_tmux
moved5 = c._in_place("@5", "claude-fable-5-2")
slow.update(reads=0, box=""); sent5, sent[:] = list(sent), []
moved6 = c._in_place("@6", "claude-fable-5-2")
check("a chat that redraws slowly is still moved where it stands; one whose box never shows the typing whole is left with an empty box",
      moved5 and sent5 == ["/model claude-fable-5-2", "Enter"] and not moved6 and sent == ["/model claude-fable-5-2"] + ["BSpace"] * 12, (moved5, sent5, moved6, sent))
c._pane, c._tmux = keep_pane, keep_tmux
real = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(real)
heard = os.path.join(os.environ["HOME"], "switch-heard")
real.LOGIN_SWITCH = ["sh", "-c", 'echo "$*" >> "$0"; echo found', heard]
real._spent = lambda now=None: {"second": 1, "first": 2}
real.MODEL = "own-model"
got_skip = real._switch("next", "own-model"), real._switch("next", "other-model")
said_skip = open(heard).read().splitlines()
check("a move to the console's own model names the spent sign-ins to the switch, and a move to the stand-in does not",
      got_skip == ("found", "found") and said_skip == ["--skip first,second next own-model", "next other-model"], (got_skip, said_skip))
real = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(real)
real.LOGIN_SWITCH = ["printf", "%s\\n", "noise", "second-one"]
got_name = real._switch("next", "own-model")
real.LOGIN_SWITCH = ["printf", "%s\\n", "rm -rf /"]
bad_name = real._switch("next", "own-model")
check("the switch's answer is a sign-in's name or nothing, and a model's name is only ever a model's name",
      got_name == "own-model" or got_name == "second-one" and bad_name == "" and real._switch("next", "x; rm") == "", (got_name, bad_name))
# ADR 0056: the sign-in in force written down as spent, then read far from the end of its week. A
# reading taken after the mark outranks it and the mark goes; a reading from before it does not.
with open(c.LOGIN_NOTE, "w") as f:
    json.dump({"name": "second", "place": 2, "of": 3, "at": 100, "why": "chosen"}, f)
c._SIGNINS["held"] = {"at": 0, "signins": []}
def mark_then_read(read_at, used=0.01, note_at=100, sheet=None):
    with open(c.LOGIN_NOTE, "w") as f:
        json.dump({"name": "second", "place": 2, "of": 3, "at": note_at, "why": "chosen"}, f)
    c._SIGNINS["held"] = {"signins": [{"name": "second", "windows": {"fable": sheet}}] if sheet else []}
    with open(c.SPENT_FILE, "w") as f:
        json.dump({"second": int(T0 + 5 * 86400), "third": int(T0 + 6 * 86400)}, f)
    os.utime(c.SPENT_FILE, (T0, T0))
    c._METER["held"] = {"tok": c._tok_hash(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")),
                        "windows": {"fable": {"used": used, "resets": int(T0 + 5 * 86400), "at": int(read_at)}}}
    return c._held_back(T0 + 1000), sorted(json.load(open(c.SPENT_FILE)))
KEPT = (True, ["second", "third"])
fresh, stale = mark_then_read(T0 + 600), mark_then_read(T0 - 600)
check("a reading of the sign-in in force taken after it was marked spent, far from the end, lifts the mark; an older reading does not",
      fresh == (False, ["third"]) and stale == KEPT, (fresh, stale))
gap, waver = mark_then_read(T0 + 600, note_at=T0 + 700), mark_then_read(T0 + 600, used=0.94)
check("the last sign-in's reading, held until the service starts again, lifts nothing; nor does one wavering just under the line",
      gap == KEPT and waver == KEPT, (gap, waver))
row = {"used": 0.97, "resets": int(T0 + 5 * 86400), "at": int(T0 + 100)}
older, newer = mark_then_read(T0 + 600, sheet=row), mark_then_read(T0 + 600, sheet=dict(row, at=int(T0 + 900)))
check("a sheet row read before that reading does not hold the sign-in back, and one read after it does",
      older[0] is False and newer[0] is True, (older, newer))
# Fable is only what runs when Opus is refused or at its wall (ADR 0081): the keeper has no step that puts
# it in force because Fable has more left, and takes Opus back once it answers.
c.MODEL, c.FALLBACK = "claude-opus-5-6", "claude-fable-5-2"
c.SPENT_FILE = os.path.join(c.LIVE_DIR, "model-spent-week.json")
c._SIGNINS["held"] = {"at": 0, "signins": []}
for p in (c.OVERRIDE, c.SPENT_FILE):
    if os.path.exists(p):
        os.remove(p)
moves = []
c._in_place_all = lambda m: moves.append(m)
c._answers = lambda m: True
c._METER["held"] = {"tok": c._tok_hash(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")), "windows": {
    "week": {"used": 0.7, "resets": int(T0 + 86400), "at": int(T0)},
    "fable": {"used": 0.1, "resets": int(T0 + 86400), "at": int(T0)}}}
stays = (c.ahead_step(T0 + 10), c.model_now())
with open(c.OVERRIDE, "w") as f:
    f.write("claude-fable-5-2\n")
os.utime(c.OVERRIDE, (T0, T0))
c._FB.update(recheck=0.0)
c.recover_step(T0 + 99999)
check("Fable with more left moves nothing off Opus, and a stand-in goes back to Opus once Opus answers",
      stays == (None, "claude-opus-5-6") and c.model_now() == "claude-opus-5-6" and moves == ["claude-opus-5-6"], (stays, moves))
# With the stand-in in force it is the week of every model that ends (ADR 0098; 2026-12-30: 91% used on
# Opus, two other sign-ins with room, and nothing looking). The sign-in is left before that, with no
# refusal: on Fable if another has any, else on Opus; one put in force by hand is left too.
keep_week = c.MODEL, c.FALLBACK, c.SPENT_FILE
c.MODEL, c.FALLBACK = "claude-fable-5-2", "claude-opus-5-6"
c.SPENT_FILE = os.path.join(c.LIVE_DIR, "model-spent.json")
keep_file, keep_read, sheets = c._file_signin, c.signins_read, []
c._file_signin = lambda: ("third", c.signin_mark())
c.signins_read = lambda now=None: sheets.append(now)
def week_end(used, override, has, why="fallback"):
    for p in (c.OVERRIDE, c.SPENT_FILE, os.path.join(c.LIVE_DIR, "model-spent-week.json")):
        if os.path.exists(p):
            os.remove(p)
    if override:
        with open(c.OVERRIDE, "w") as f:
            f.write(override + "\n")
    with open(c.LOGIN_NOTE, "w") as f:
        json.dump({"name": "third", "place": 3, "of": 3, "at": 100, "why": why}, f)
    c._METER["held"] = {"tok": c._tok_hash(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")), "windows": {
        "week": {"used": used, "resets": int(T0 + 86400), "at": int(T0)}}}
    asked.clear(); answers.clear(); answers.update(has)
    c._AHEAD.update(at=0.0, failed=0.0, week=0.0)
    c.ahead_step(T0 + 10)
    return list(asked), c.model_now(), sorted(c._spent_file(T0, os.path.join(c.LIVE_DIR, "model-spent-week.json")))
F, O = "next claude-fable-5-2", "next claude-opus-5-6"
week = [week_end(0.91, c.FALLBACK, {O: "first"}), week_end(0.96, c.FALLBACK, {O: "first"}),
        week_end(0.96, c.FALLBACK, {F: "first", O: "first"}), week_end(0.96, "", {O: "first"}, "chosen"), week_end(0.96, c.FALLBACK, {})]
again = (c._AHEAD.update(at=0.0), c.ahead_step(T0 + 100), list(asked))[2]
check("near the end of the week of every model another sign-in is put in force before a refusal, on Fable if one has any, else on Opus; with none it is asked again in ten minutes",
      week == [([], c.FALLBACK, []), ([F, O], c.FALLBACK, ["third"]), ([F], c.MODEL, ["third"]), ([F, O], c.FALLBACK, ["third"]), ([F, O], c.FALLBACK, ["third"])]
      and again == [F, O], (week, again))
# What a reader found (ADR 0098): the mark goes on the sign-in the file holds and not on the one the note
# names; a look while a move is on its way does nothing; a later reading with room lifts the mark.
WEEKF = os.path.join(c.LIVE_DIR, "model-spent-week.json")
c._file_signin = lambda: ("added", c.signin_mark())
by_file = week_end(0.96, c.FALLBACK, {O: "first"})
c._file_signin = lambda: ("first", "0" * 12)
on_its_way = week_end(0.96, c.FALLBACK, {O: "second"})
def sheet(used, at):
    with open(WEEKF, "w") as f:
        json.dump({"third": int(T0 + 86400)}, f)
    os.utime(WEEKF, (T0, T0))
    c._SIGNINS["held"] = {"at": int(at), "signins": [{"name": "third", "windows": {"week": {"used": used, "resets": int(T0 + 9 * 86400), "at": int(at)}}}]}
    return sorted(c._week_spent(T0 + 1000))
lifts = sheet(0.01, T0 - 50), sheet(0.93, T0 + 50), sheet(0.01, T0 + 50)
check("the spent week is written down for the sign-in the file holds, not while a move is on its way, and lifted by a later reading with room",
      by_file == ([F, O], c.FALLBACK, ["added"]) and on_its_way == ([], c.FALLBACK, []) and lifts == (["third"], ["third"], []), (by_file, on_its_way, lifts))
# One that stops working is left for one near its end when there is no other; and one just moved to is
# read with nobody here, or the studios could spend it to the end unseen.
sheet(0.97, T0 + 50)
keep_sw, keep_ws, tries = c._switch, c._week_spent, []
c._switch = lambda verb, model, last=False: (tries.append(last), "third" if last else "")[1]
c._week_spent = lambda now=None: {"third": 1}
def broken(last):
    tries.clear(); c._LG.update(asked=0.0)
    return c._other_login({"wid": "@1", "conv": "chat-1"}, {}, T0 + 5000, c.FALLBACK, last=last), list(tries)
c._window_tok, keep_wt = (lambda wid: c._tok_now()), c._window_tok
left = broken(False), broken(True)
c._switch, c._week_spent, c._window_tok = keep_sw, keep_ws, keep_wt
keep_seen, keep_keeper = dict(c._SEEN), dict(c._KEEPER)
c._SEEN.clear(); c._KEEPER.clear()
def idle(windows):
    c._METER["held"] = {"tok": c.signin_mark(), "windows": windows}
    return c._usage_wanted(T0 + 1000)
wk = lambda used: {"week": {"used": used, "resets": int(T0 + 86400), "at": int(T0)}}
unread = idle({}), idle(wk(0.85)), idle(wk(0.3))
c._SEEN.update(keep_seen); c._KEEPER.update(keep_keeper)
check("a sign-in that stops working is left for one near its end when there is no other; with nobody here a sign-in not read yet, or near its end, is still read",
      left == (("", [False]), ("new-login", [False, True])) and unread == (c.USAGE_IDLE, c.USAGE_IDLE, 0), (left, unread))
c._file_signin, c.signins_read = keep_file, keep_read
c._SIGNINS["held"] = {"at": 0, "signins": []}
for p in (c.OVERRIDE, os.path.join(c.LIVE_DIR, "model-spent-week.json")):
    if os.path.exists(p):
        os.remove(p)
c.MODEL, c.FALLBACK, c.SPENT_FILE = keep_week
# A long reading (a helper's record of a hundred megabytes, read from its start after a restart) is
# done with the records lock let go, so the page and every other record go on (2026-12-23: the lock
# was held five minutes and the watchdog killed the service). It reads the same as a short one.
with c._READ_LOCK:
    c._READERS.clear()
    small = len(c._reader(path)["out"])
    c._READERS.clear()
seen, feed, big = [], c._feed, c.BIG_READ
c._feed = lambda st, j: (seen.append(c._READ_LOCK.locked()), feed(st, j))[1]
c.BIG_READ = 1000
with c._READ_LOCK:
    long_read = len(c._reader(path)["out"])
c._feed, c.BIG_READ = feed, big
check("a long reading of a record lets the records lock go, and reads the same",
      seen and not any(seen) and long_read == small, (any(seen), long_read, small))
# A swap is seen without the service being restarted (ADR 0065), and no token comes into it.
keep_note, keep_tok = c.SIGNIN_NOTE, os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
c.SIGNIN_NOTE = os.path.join(c.LIVE_DIR, "signin")
seen_marks = []
for mark in ("aaaaaaaaaaaa", "bbbbbbbbbbbb"):
    with open(c.SIGNIN_NOTE, "w") as f:
        f.write(json.dumps({"kind": "plan", "mark": mark, "at": 1}) + " " * len(seen_marks))
    seen_marks.append(real_tok_now())
check("the service sees a new sign-in put in force without a restart, and holds no token for it",
      seen_marks == ["aaaaaaaaaaaa", "bbbbbbbbbbbb"] and os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") == keep_tok, seen_marks)
c.SIGNIN_NOTE = keep_note
# A switch returns once live/signin names the new sign-in, so the next look does not ask on the old
# one and move again; and the new sign-in's reading is not held off by the old one's failure.
import threading
fake_sw = os.path.join(tempfile.mkdtemp(), "sw.sh")
with open(fake_sw, "w") as f:
    f.write("#!/bin/sh\necho nov15\n")
os.chmod(fake_sw, 0o755)
keep_sw, keep_note = c.LOGIN_SWITCH, c.SIGNIN_NOTE
c.SIGNIN_NOTE = os.path.join(c.LIVE_DIR, "signin")
with open(c.SIGNIN_NOTE, "w") as f:
    f.write(json.dumps({"kind": "plan", "mark": "0123456789ab", "at": time.time()}))
def later():
    time.sleep(1.5)
    with open(c.SIGNIN_NOTE, "w") as f:
        f.write(json.dumps({"kind": "plan", "mark": "ba9876543210", "at": time.time()}) + "  ")
threading.Thread(target=later, daemon=True).start()
c.LOGIN_SWITCH, c._tok_now = [fake_sw], real_tok_now
c._METER.update(held={"tok": "0123456789ab", "windows": {}}, tried=time.time(), ok=False)
name = real_switch("next", "claude-other-model")
on_new = real_tok_now() == "ba9876543210"
c._usage_held()
check("a switch returns once the new sign-in is in force, and its reading is not held off by the old one's",
      name == "nov15" and on_new and c._METER["tried"] == 0.0 and c._METER["ok"] is True, (name, on_new, c._METER["tried"]))
c.LOGIN_SWITCH, c.SIGNIN_NOTE = keep_sw, keep_note
# A swap reaches a chat at work (ADR 0070): between steps at once, with its unsent words held for it;
# with a helper out it is given SWAP_WAIT, then moved anyway. One on the sign-in in force is left.
keep = (c._tok_now, c._window_tok, c._free, c._pane, c._read, c._box, c._in_box, c._has_jobs, c._reader,
        c._transcript, c._restart_chat, c.queue_add)
state = {"tok": "oldoldoldold", "helpers": {}, "restarts": 0, "held": []}
c._tok_now, c._window_tok = (lambda: "newnewnewnew"), (lambda wid: state["tok"])
c._free, c._pane, c._box, c._has_jobs = (lambda s, w: False), (lambda wid: "x"), (lambda p: ([], ["❯"], [])), (lambda wid: False)
c._read = lambda wid, pane: {"activity": "working", "helpers": state["helpers"]}
c._in_box = lambda pane: "clean the box"
c._transcript = lambda conv: "r"
c._reader = lambda path: {"tail": {"open": True, "stopped": False, "at": 5}}
def fake_restart(w, really=False):
    state["restarts"] += 1
    return True
c._restart_chat = fake_restart
c.queue_add = lambda s, text, conv=None: state["held"].append((text, conv))
W, k1, k2, k3 = {"wid": "@swap", "conv": "conv-swap"}, {}, {}, {}
moved = c.swap_step("u-t", W, k1, 1000.0)
state["helpers"] = {"agents": 2}
waits = c.swap_step("u-t", W, k2, 1000.0)
late = c.swap_step("u-t", W, k2, 1000.0 + c.SWAP_WAIT + 1)
state["tok"] = "newnewnewnew"
same = c.swap_step("u-t", W, k3, 1000.0)
check("a swap reaches a chat at work: at once between steps, after a wait with helpers out, and it carries on",
      (moved, waits, late, same) == (True, False, True, False) and state["restarts"] == 2 and k1.get("revive")
      and state["held"][0] == ("clean the box", "conv-swap"), (moved, waits, late, same, state["restarts"], k1))
(c._tok_now, c._window_tok, c._free, c._pane, c._read, c._box, c._in_box, c._has_jobs, c._reader,
 c._transcript, c._restart_chat, c.queue_add) = keep
sys.exit(1 if bad else 0)
