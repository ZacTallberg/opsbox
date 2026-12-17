"""Offline checks of the console's reading of the agent and of the send queue (run by check-console.sh)."""
import importlib.util
import os
import sys
import tempfile

os.environ["HOME"] = tempfile.mkdtemp()
os.makedirs(os.path.join(os.environ["HOME"], "claude-control", "live"))
spec = importlib.util.spec_from_file_location("console_api", sys.argv[1])
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
c.LIVE_DIR = os.path.join(os.environ["HOME"], "claude-control", "live")

PROMPT = "\n".join(["", "❯ earlier question", "", "● answer line"] + [f"line {i}" for i in range(8)])
RULE = "─" * 60
BOX = f"\n{RULE}\n❯ \n{RULE}\n  ⏵⏵ bypass permissions on (shift+tab to cycle)"
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-bash-approval.txt"), encoding="utf-8") as f:
    DIALOG = f.read()
# What the console must not take for state: the wording of prompts and of the status line, as output.
WORDS = ("\n● Bash(grep -n PERM console_api.py)\n  ⎿  Do you want to proceed| ❯ 1. Yes |Tab to amend|Allow this|Always allow"
         "\n     requires confirmation · esc to interrupt\n  * Thinking… (it said)\n")
cases = {
    "working": PROMPT + "\n✻ Pondering… (12s · esc to interrupt)\n",
    "working (2.1.322: spinner, tip, mode line)": PROMPT + "\n* Deliberating… (7m 17s · ↓ 35.3k tokens)\n  ⎿  Tip: Use /btw\n" + BOX + " · esc to interrupt\n",
    "idle (talks about rate limits and API Error)": PROMPT + "\n● The dispatcher holds messages when output mentions a rate limit or API Error.\n\n❯ \n",
    "idle (prompt and status wording in its output)": PROMPT + WORDS + "✻ Baked for 3s\n" + BOX + "\n",
    "idle (a dialog left on screen above a new prompt)": DIALOG + "\n\n ▐▛███▛█   Claude Code v2.1.322\n" + BOX + "\n",
    "working (prompt wording in its output)": PROMPT + WORDS + "✶ Deliberating… (12s · ↓ 2k tokens)\n" + BOX + " · esc to interrupt\n",
    "error": PROMPT + "\n  ⎿  API Error: 529 overloaded\n\n❯ \n",
    "error (usage limit)": PROMPT + "\nClaude usage limit reached. Your limit will reset at 5pm.\n\n❯ \n",
    "needs-you (approval dialog, 2.1.322)": DIALOG,
    "needs-you (a dialog that is not a yes/no)": PROMPT + "\n Is this a project you trust?\n ❯ No, exit\n   Yes, I trust this folder\n Enter to confirm · Esc to cancel\n",
}
want = {k: k.split(" (")[0] for k in cases}
bad = 0
for name, pane in cases.items():
    got = c._classify(pane)
    ok = got == want[name]
    bad += not ok
    print(("ok  " if ok else "FAIL"), f"classify {name}: {got}")

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-read-outside.txt"), encoding="utf-8") as f:
    READ_OUTSIDE = f.read()
got = (c._classify(PROMPT + "\n" + READ_OUTSIDE), c._dialog(PROMPT + "\n" + READ_OUTSIDE))
ok = got == ("needs-you", {"approve": True})
bad += not ok
print(("ok  " if ok else "FAIL"), f"auto mode's question about reading outside the work folder is a yes/no the page can answer: {got}")
ok = c._dialog(DIALOG) == {"approve": True} and c._permission_prompt(DIALOG)["command"] == "touch probe.txt" \
    and c._dialog(cases["needs-you (a dialog that is not a yes/no)"]) == {"approve": False} \
    and c._dialog(cases["idle (prompt and status wording in its output)"]) is None
bad += not ok
print(("ok  " if ok else "FAIL"), "only a yes/no dialog with the cursor on Yes can be allowed")

W = {"wid": "@1", "conv": "aaaa-1111", "active": True}
OTHER = {"wid": "@2", "conv": "bbbb-2222", "active": False}
c._windows = lambda s: [W, OTHER]
sent = []
c.send_text = lambda t, text: (sent.append((t, text)), {"ok": True})[1]
for state in ("idle", "error"):
    sent.clear()
    c._live_activity = lambda s, st=state: {"activity": st}
    c.queue_add("u-test", f"held while {state}")
    st = {"idle_streak": 0, "waiting_since": 0.0}
    for _ in range(3):
        c.dispatch_step("u-test", OTHER, {"idle_streak": 0, "waiting_since": 0.0})
        c.dispatch_step("u-test", W, st)
    ok = sent == [("@1", f"held while {state}")] and not c.queue_list("u-test")
    bad += not ok
    print(("ok  " if ok else "FAIL"), f"queue drains when the agent is {state}: sent={sent}")
c._live_activity = lambda s: {"activity": "working"}
sent.clear(); c.queue_add("u-test", "held while working")
st = {"idle_streak": 0, "waiting_since": 0.0}
for _ in range(3):
    c.dispatch_step("u-test", W, st)
ok = not sent and len(c.queue_list("u-test")) == 1
bad += not ok
print(("ok  " if ok else "FAIL"), "queue holds while the agent is working")
# The chat that was busy is now in the background; its held message still goes to it, and only to it.
W["active"], OTHER["active"] = False, True
c._live_activity = lambda t: {"activity": "idle"}
ok = c.queue_list("u-test") == [] and len(c.queue_list("u-test", W["conv"])) == 1
st, st2 = {"idle_streak": 0, "waiting_since": 0.0}, {"idle_streak": 0, "waiting_since": 0.0}
for _ in range(3):
    c.dispatch_step("u-test", OTHER, st2)
    c.dispatch_step("u-test", W, st)
ok = ok and sent == [("@1", "held while working")] and not c.queue_list("u-test", W["conv"])
bad += not ok
print(("ok  " if ok else "FAIL"), f"a held message goes to its own chat after another chat is opened: sent={sent}")
# What the chat view shows as the admin's words: only what the admin typed. The record also holds,
# as `user` rows, the summary Claude Code writes when it condenses a long chat, and its own notes.
import json
rows = [
    {"type": "user", "timestamp": "2026-12-16T02:03:50.000Z", "origin": {"kind": "human"}, "message": {"content": "fix the chats"}},
    {"type": "assistant", "timestamp": "2026-12-16T02:04:10.000Z", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
    {"type": "assistant", "timestamp": "2026-12-16T02:34:02.000Z", "message": {"content": [{"type": "text", "text": "Fixed and live."}]}},
    {"type": "user", "timestamp": "2026-12-16T03:28:55.000Z", "isCompactSummary": True, "isVisibleInTranscriptOnly": True,
     "message": {"content": "This session is being continued from a previous conversation that ran out of context."}},
    {"type": "user", "timestamp": "2026-12-16T03:28:56.000Z", "isMeta": True, "message": {"content": [{"type": "text", "text": "[Image: original 780x7440]"}]}},
    {"type": "user", "timestamp": "2026-12-17T02:02:56.000Z", "origin": {"kind": "human"}, "message": {"content": "still not sure it keeps working"}},
]
c._PROJ = os.environ["HOME"]
c._live_key = lambda s: "cccc-3333"
rows[2]["message"]["stop_reason"] = "end_turn"
rows[1]["message"]["stop_reason"] = "tool_use"
def record(rs):
    with open(os.path.join(c._PROJ, "cccc-3333.jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in rs) + "\n")
    return c.chat("u-test")
record(rows)
got = c.messages("u-test")
ok = [m.get("text") for m in got if m["role"] == "user"] == ["fix the chats", "still not sure it keeps working"] \
    and len(got) == 4 and got[1]["at"] == 1797386650 and all(m.get("at") for m in got)
bad += not ok
print(("ok  " if ok else "FAIL"), "the chat shows only what the admin typed, never the agent's own summary, and every message carries its time")
# How the record ends. Finished: the model ended its turn, and the summary written afterwards does
# not reopen it. Open: a request with no finished answer, whether just asked or cut off mid-step.
done = record(rows[:5])
asked = record(rows)
cutoff = record(rows[:2] + [{"type": "user", "timestamp": "2026-12-16T02:04:11.000Z", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}])
halted = record(rows[:2] + [{"type": "user", "timestamp": "2026-12-16T02:04:12.000Z", "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}])
ok = done["tail"]["open"] is False and done["messages"][-1].get("end") is True and done["id"] == "cccc-3333" \
    and asked["tail"]["open"] is True and asked["tail"]["stopped"] is False \
    and cutoff["tail"]["open"] is True and cutoff["tail"]["stopped"] is False and cutoff["tail"]["at"] == 1797386651 and cutoff["tail"]["age"] > 20 \
    and "end" not in cutoff["messages"][-1] and halted["tail"]["stopped"] is True and halted["tail"]["open"] is True
bad += not ok
print(("ok  " if ok else "FAIL"), "the record's ending reads as finished, still open, cut off or stopped by the admin")
# A record is read once and then only what was added; a page that has the current state is told so.
import threading
import time
path = os.path.join(c._PROJ, "cccc-3333.jsonl")
record(rows[:3])
with open(path, "a", encoding="utf-8") as f:
    f.write("\n".join(json.dumps(r) for r in rows[3:]) + "\n" + '{"type": "assistant", "half written')
grown = c.chat("u-test")
c._READERS.clear()
whole = c.chat("u-test")
again = c.chat("u-test", have=whole["stamp"])
ok = grown["messages"] == whole["messages"] and grown["tail"]["open"] is True and len(whole["messages"]) == 4 \
    and again.get("same") is True and "messages" not in again and again["tail"]["open"] is True
bad += not ok
print(("ok  " if ok else "FAIL"), "a record that grew is read from where reading stopped, and an unchanged one is not sent again")
# The page waits on the server: the wait ends when the record grows, not at the next timed poll.
c._current = lambda s, wins=None: None
c._sidecar = lambda s: "cccc-3333"
c._pane = lambda *a, **k: PROMPT + BOX
first = c.wait("u-test", "")["stamp"]
t0 = time.time(); held = c.wait("u-test", first, hold=0.8); waited = time.time() - t0
def add():
    time.sleep(0.5)
    with open(path, "a", encoding="utf-8") as f:
        f.write('"}\n')
threading.Thread(target=add).start()
t0 = time.time(); moved = c.wait("u-test", first, hold=8); took = time.time() - t0
ok = first.endswith("|idle") and held["stamp"] == first and 0.7 < waited < 2 and moved["stamp"] != first and took < 2.5
bad += not ok
print(("ok  " if ok else "FAIL"), f"a wait holds while nothing changes and answers when the record grows: held {waited:.1f}s, answered in {took:.1f}s")
# The chat list: a record's first and last parts say what it was about and whether it was left
# unfinished, and a chat is named once, by one request (stood in for here).
record(rows[:3])
done_d = c._digest(path, 1)
record(rows[:2])
cut_d = c._digest(path, 2)
asked_for = []
c._name_it = lambda d: (asked_for.append(d["first"]), "Chat fixes")[1]
c.TITLES = os.path.join(os.environ["HOME"], "titles.json")
record(rows[:3])
named, again = c.namer_step(), c.namer_step()
ok = done_d["open"] is False and done_d["first"] == "fix the chats" and done_d["answer"] == "Fixed and live." and cut_d["open"] is True \
    and named is True and again is False and asked_for == ["fix the chats"] and c._title("cccc-3333") == "Chat fixes"
bad += not ok
print(("ok  " if ok else "FAIL"), "a record's digest tells finished from unfinished, and a chat is named once")
# Notifications to the admin's own browser. The encryption is checked against the worked example
# published in the standard (RFC 8291, section 5), then end to end: what is sent to a subscription
# opens with that subscription's own key and nothing else.
w = c.webpush
got = w.b64(w.encrypt(b"When I grow up, I want to be a watermelon",
                      w.unb64("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"),
                      w.unb64("BTBZMqHH6r4Tts7J_aSIgg"), as_private=w.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"),
                      salt=w.unb64("DGv6ra1nlYgDCS1FRnbzlw")))
ok = got == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95b"
             "Qpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
bad += not ok
print(("ok  " if ok else "FAIL"), "push encryption reproduces the standard's worked example")
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
phone = ec.generate_private_key(ec.SECP256R1())
auth = os.urandom(16)
sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": w.b64(w._raw_public(phone)), "auth": w.b64(auth)}}
posted = []
c.webpush.send = (lambda real: lambda sub, payload, keys, contact, **kw: real(
    sub, payload, keys, contact, post=lambda url, body, headers: (posted.append((url, body, headers)), 410 if "gone" in url else 201)[1], **kw))(w.send)
r = c.push_subscribe("u-test", sub)
refused = [c.push_subscribe("u-test", dict(sub, endpoint=e)).get("ok") for e in ("https://127.0.0.1:7796/x", "http://fcm.googleapis.com/x", "https://example.com/push")]
url, body, headers = posted[0]
salt, key_len = body[:16], body[20]
sender = body[21:21 + key_len]
shared = phone.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
ikm = w._hkdf(auth, shared, b"WebPush: info\x00" + w._raw_public(phone) + sender, 32)
plain = AESGCM(w._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(w._hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12), body[21 + key_len:], None)
said = json.loads(plain[:-1])
ok = r == {"ok": True, "sent": "ok"} and refused == [False, False, False] and said["title"] == "Notifications are on" \
    and headers["Authorization"].startswith("vapid t=") and headers["Content-Encoding"] == "aes128gcm" and len(c._subs("u-test")) == 1 \
    and oct(os.stat(c.PUSH_KEYS).st_mode & 0o777) == "0o600"
bad += not ok
print(("ok  " if ok else "FAIL"), "a browser's subscription is kept, greeted with a message only it can open, and other addresses are refused")
c.push_subscribe("u-test", dict(sub, endpoint="https://fcm.googleapis.com/fcm/send/gone"))
posted.clear()
c.notify("u-test", "Done: Chat fixes", "Fixed and live.", "cccc-3333")
ok = len(posted) == 2 and [x["endpoint"] for x in c._subs("u-test")] == [sub["endpoint"]]
bad += not ok
print(("ok  " if ok else "FAIL"), "a notification goes to every subscribed browser, and one that has gone is forgotten")
# A cut off chat the admin dismisses stops being marked unfinished, until it is written in again.
c.DISMISSED = os.path.join(os.environ["HOME"], "dismissed.json")
c._owner = lambda sid: ""
record(rows[:2])
before = c.chat("u-test")["tail"].get("dismissed")
gone = c.dismiss("u-test", "cccc-3333")
after = c.chat("u-test")["tail"].get("dismissed")
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps(rows[1]) + "\n")
back = c.chat("u-test")["tail"]
ok = before is None and gone == {"ok": True} and after is True and back["open"] is True and back.get("dismissed") is None \
    and c.dismiss("u-test", "no-such-chat").get("ok") is False
bad += not ok
print(("ok  " if ok else "FAIL"), "a dismissed cut off chat is not marked unfinished, and is marked again once it is written in and cut off again")
# The operator console publishes no single site: preview, versions and undo are a site studio's, off unless switched on.
ok = c.FEATURES == set() and c.start_undo(1).get("ok") is False and "no versions" in c.start_undo(1)["error"]
bad += not ok
print(("ok  " if ok else "FAIL"), "with no site features switched on, nothing can be put back")
sys.exit(1 if bad else 0)
