"""Offline checks of the console's reading of the agent and of the send queue (run by check-console.sh)."""
import importlib.util
import os
import subprocess
import sys
import tempfile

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
real_asks = {"name": c._name_it, "note": c._note_words}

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
    "idle (an answer whose own lines start with the words of an error)":
        PROMPT + "\n● This is what the log said:\n  API Error: 529 overloaded\n  You're out of usage credits.\n" + BOX + "\n",
    "error (out of usage credits, as 2.1.322 draws it)": PROMPT + "\n  ⎿  You're out of usage credits. /model to switch models.\n\n❯ \n",
    "error (usage limit)": PROMPT + "\nClaude usage limit reached. Your limit will reset at 5pm.\n\n❯ \n",
    "error (one model's limit, as 2.1.322 said it on 2026-12-18)": PROMPT + "\n  ⎿  You've reached your Fable limit. /model to switch models.\n\n❯ \n",
    "idle (an answer that quotes the limit message)": PROMPT + "\n● The log said:\n  You've reached your Fable limit. /model to switch models.\n" + BOX + "\n",
    "error (the model's own limit, the screen kept from the box on 2026-12-18)":
        open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-fable-limit.txt"), encoding="utf-8").read(),
    "idle (an answer that says someone reached their limit)": PROMPT + "\n● The note says: You've reached your Fable limit.\n  You've reached your Fable limit. /model to switch models.\n" + BOX + "\n",
    "needs-you (approval dialog, 2.1.322)": DIALOG,
    "needs-you (a dialog that is not a yes/no)": PROMPT + "\n Is this a project you trust?\n ❯ No, exit\n   Yes, I trust this folder\n Enter to confirm · Esc to cancel\n",
}
want = {k: k.split(" (")[0] for k in cases}
bad = 0
# Every way Claude Code has said a plan has nothing left is one the console moves to another sign-in on.
said_out = ["You're out of usage credits. /model to switch models.", "Claude usage limit reached. Your limit will reset at 5pm.",
            "You've reached your Fable limit. /model to switch models.", "You've reached your weekly limit.",
            "You've hit your Fable limit · resets Jan 4, 2027, 10pm (UTC)", "Youve reached your Opus 5.5 limit"]
said_other = ["API Error: 529 overloaded", "The page limits uploads to 25 MB.", "It reached your inbox.", "Please run /login"]
ok = all(c._USAGE.search(x) for x in said_out) and not any(c._USAGE.search(x) for x in said_other)
bad += not ok
print(("ok  " if ok else "FAIL"), "each of Claude Code's messages for a plan with nothing left is read as out of usage, and other errors are not")
for name, pane in cases.items():
    got = c._classify(pane)
    ok = got == want[name]
    bad += not ok
    print(("ok  " if ok else "FAIL"), f"classify {name}: {got}")

# Claude Code 2.1.358's own screens. Its key hints are in small letters, "Switch model?" during a turn has
# hints of its own over the input box, a usage limit is followed by a question about it, and a question
# that comes while text sits unsent in the box is drawn over the box and waits for the text.
def new(name):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.358-" + name + ".txt"), encoding="utf-8") as f:
        return f.read()
for name, act, dialog in (("bash-approval", "needs-you", {"approve": True}), ("rm-check-countdown", "needs-you", {"approve": True}),
                          ("ask-behind-a-draft", "needs-you", {"approve": True, "draft": True}), ("trust", "needs-you", {"approve": False}),
                          ("bypass-notice", "needs-you", {"approve": False}), ("limit-menu", "error", None), ("limit-after-menu", "error", None),
                          ("model-switch-confirm", "working", None), ("model-switch-set", "working", None), ("helpers-working", "working", None),
                          ("notes-between-steps", "working", None), ("read-outside", "idle", None), ("turn-ended-helpers-running", "idle", None),
                          ("idle-after-helpers", "idle", None)):
    p = new(name)
    got = (c._classify(p), c._dialog(p), c._limit_menu(p), c._bypass_notice(p))
    ok = got == (act, dialog, name == "limit-menu", name == "bypass-notice")
    bad += not ok
    print(("ok  " if ok else "FAIL"), f"2.1.358, {name}: {got}")
held = c._ask(new("ask-behind-a-draft"))
ok = (held["command"], held["what"], held["approve"]) == ("touch probe2.txt", "Create empty file probe2.txt", True) \
    and c._in_box(new("ask-behind-a-draft")) == "half a thought" and c._in_box(new("bash-approval")) == "" \
    and [t for t, _ in c._screen_notes(new("notes-between-steps"))] == ["I'll run a 3-second sleep first.", 'I\'ll echo "two" next.', "I'll sleep for 12 seconds now."] \
    and c._helpers(new("turn-ended-helpers-running"))["agents"] == 3 and c._helpers(new("idle-after-helpers"))["agents"] == 0
bad += not ok
print(("ok  " if ok else "FAIL"), "2.1.358: what is asked, the words in the box, the notes and the count of helpers are read", held)
# The keys: a held question is answered only once the text is put aside and the same question takes keys;
# the usage limit's question is put away with Esc and nothing is typed before it is gone.
keepk = c._tmux, c._pane, c.time.sleep
MOVED = new("ask-behind-a-draft").replace("   1. Yes\n", " ❯ 1. Yes\n").split("  Send or clear")[0] + " tab to amend · esc to cancel\n"
def drive(shots, call):
    keys, left = [], list(shots)
    c._tmux = lambda *a, **k: keys.append(a[-1]) or c._NoAnswer()
    c._pane = lambda s: left.pop(0) if len(left) > 1 else left[0]
    return call(), keys
c.time.sleep = lambda s: None
held, idle = new("ask-behind-a-draft"), new("idle-after-helpers")
got = [drive([held, held, idle, MOVED, idle], lambda: c.respond("x", "approve")), drive([held, MOVED, idle], lambda: c.respond("x", "deny")),
       drive([held, MOVED.replace("probe2", "other"), idle], lambda: c.respond("x", "approve")), drive([held, held], lambda: c.respond("x", "approve")),
       drive([new("limit-menu"), new("limit-after-menu")], lambda: c._past_limit_menu("x", new("limit-menu")) == new("limit-after-menu")),
       drive([idle], lambda: c._past_limit_menu("x", idle) == idle)]
c._tmux, c._pane, c.time.sleep = keepk
ok = got == [({"ok": True}, ["C-s", "Enter"]), ({"ok": True}, ["C-s", "Escape"]), ({"ok": False, "error": "changed"}, ["C-s"]),
             ({"ok": False, "error": "still-asking"}, ["C-s"]), (True, ["Escape"]), (True, [])]
bad += not ok
print(("ok  " if ok else "FAIL"), "2.1.358: a held question is answered after ctrl+s and only if it is the same one; the limit's question is put away", got)

# A console whose agent runs in auto mode is asked this the first time a file tool reaches outside the
# work folder. It is a yes/no the page can answer, not a question to send the operator to a terminal for.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-read-outside.txt"), encoding="utf-8") as f:
    READ_OUTSIDE = f.read()
got = (c._classify(PROMPT + "\n" + READ_OUTSIDE), c._dialog(PROMPT + "\n" + READ_OUTSIDE))
ok = got == ("needs-you", {"approve": True})
bad += not ok
print(("ok  " if ok else "FAIL"), f"auto mode's question about reading outside the work folder is a yes/no the page can answer: {got}")

# The list of helper agents Claude Code draws under its mode line (ADR 0017). HELPERS is this console's
# own screen on 2026-12-17, at work with seven helpers, when the page said it had stopped (captured with
# five still listed; the "↓ 2 more" row is put back as it stood a minute earlier).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-helpers-working.txt"), encoding="utf-8") as f:
    HELPERS = f.read()
got = c._classify(HELPERS)
ok = got == "working"
bad += not ok
print(("ok  " if ok else "FAIL"), f"a chat at work with helper agents listed under its mode line reads as working: {got}")

rested = "\n".join(l for l in HELPERS.replace(" · esc to interrupt", "").splitlines() if not l.startswith("✽"))
got = c._classify(rested)
ok = got == "idle" and "esc to interrupt" not in rested and "Roosting" not in rested
bad += not ok
print(("ok  " if ok else "FAIL"), f"the same screen with the turn over and helpers still listed reads as idle: {got}")

got = c._last_line(HELPERS)
ok = got not in ("main", "") and "general-purpose" not in got
bad += not ok
print(("ok  " if ok else "FAIL"), f"what the chat is doing is not read out of the helpers' list: {got!r}")

wrong = []
for n in range(1, 41):
    for row in ("  ◯ general-purpose  Reading a file {i}", "  some later panel, line {i}", "tasks {i}"):
        under = "\n".join(row.format(i=i) for i in range(n))
        if c._classify(PROMPT + "\n✶ Deliberating… (12s · ↓ 2k tokens)\n" + BOX + " · esc to interrupt\n\n  ● main\n" + under + "\n") != "working":
            wrong.append(("working", n, row))
        if c._classify(PROMPT + "\n✻ Baked for 3s\n" + BOX + "\n\n  ● main\n" + under + "\n  ◯ general-purpose  Fixing the esc to interrupt reader\n") != "idle":
            wrong.append(("idle", n, row))
ok = not wrong
bad += not ok
print(("ok  " if ok else "FAIL"), "1 to 40 lines of anything under the mode line change nothing, and a helper's own words are not state", wrong[:3])

stale = PROMPT + "\n* Working… (1s · ↓ 1 tokens)\n" + BOX + " · esc to interrupt\n● done\n✻ Baked for 3s\n" + BOX + "\n\n  ● main\n  ◯ general-purpose  Reading\n"
ok = c._classify(stale) == "idle"
bad += not ok
print(("ok  " if ok else "FAIL"), "a spinner line left higher up the screen by an earlier turn is not this turn's")

typed = f"\n{RULE}\n❯ a message still in the box\n{RULE}\n  ⏵⏵ bypass permissions on · esc to interrupt\n\n  ● main\n" + "".join(f"  ◯ general-purpose  row {i}\n" for i in range(7))
ok = c._in_box(PROMPT + typed) == "a message still in the box" and c._in_box(HELPERS) == ""
bad += not ok
print(("ok  " if ok else "FAIL"), "a message left in the input box is seen with the helpers' list under it")

# How many helpers a chat has at work, and commands left running: with its own turn over they are
# why it is not finished (ADR 0018). Four more of Claude Code 2.1.322's own screens, from a scratch
# chat that was asked to start six helpers: at work, at work as they report, its turn over with all
# six still running, and after the last one.
def screen(name):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-" + name + ".txt"), encoding="utf-8") as f:
        return f.read()
got = [(c._classify(p), c._helpers(p)) for p in (screen("working-six-helpers"), screen("working-helpers-reporting"),
                                                 screen("turn-ended-helpers-running"), screen("idle-after-helpers"), HELPERS, DIALOG)]
ok = got == [("working", {"agents": 6, "shells": 6}), ("working", {"agents": 4, "shells": 3}), ("idle", {"agents": 6, "shells": 6}),
             ("idle", {"agents": 0, "shells": 0}), ("working", {"agents": 7, "shells": 0}), ("needs-you", {"agents": 0, "shells": 0})]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the helpers at work and the commands left running are counted, the rows that say 'more' included: {got}")

listed = DIALOG.rstrip("\n") + "\n\n  ● main\n  ◯ general-purpose  Reading a file\n  ↓ 2 more\n"
ok = c._classify(listed) == "needs-you" and c._dialog(listed) == {"approve": True}
bad += not ok
print(("ok  " if ok else "FAIL"), "a dialog with the helpers' list drawn under it is still a dialog")

# Auto mode with no safety check behind it asks with "No" first (2026-12-31): Allow moves down to Yes, sees the cursor
# there under the same question, and only then presses Enter.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude-2.1.322-auto-mode-cannot-check.txt"), encoding="utf-8") as f:
    NO_FIRST = f.read()
keys, real = [], (c._pane, c._tmux)
def _press(*a):
    keys.append(a[-1])
def _screen(stuck):
    on_yes = NO_FIRST.replace(" ❯ No\n   Yes", "   No\n ❯ Yes")
    return lambda s: PROMPT + BOX if "Enter" in keys else on_yes if "Down" in keys and not stuck else NO_FIRST
asked = {"command": "sudo -n id -un", "what": "Run the stand-in's command"}
c._tmux, c._pane = _press, _screen(False)
ok = c._classify(NO_FIRST) == "needs-you" and c._dialog(NO_FIRST) == {"approve": True, "down": True}
ok = ok and c.respond("x", "approve", asked) == {"ok": True} and keys == ["Down", "Enter"]
keys.clear(); c._pane = _screen(True)
ok = ok and c.respond("x", "approve", asked)["ok"] is False and keys == ["Down"]
# Another question took its place while the cursor moved: a file's has no command, so all that was shown is compared.
nth = lambda n: "Write the file number %d" % n
FILE = NO_FIRST.replace("Run the stand-in's command", nth(1)).replace(" sudo -n id -un\n╌", "╌")
c._pane = lambda s: (FILE.replace(" ❯ No\n   Yes", "   No\n ❯ Yes").replace(nth(1), nth(2)) if "Down" in keys else FILE)
for seen in ({"command": "", "what": nth(1)}, c._ask(FILE), None):
    keys.clear()
    ok = ok and c._ask(FILE)["command"] == "" and c.respond("x", "approve", seen) == {"ok": False, "error": "changed"} and keys == ["Down"]
c._pane, c._tmux = real
bad += not ok
print(("ok  " if ok else "FAIL"), "Allow answers a question whose cursor starts on No, and presses nothing when the cursor did not move or another question came", "" if ok else keys)
ok = c._dialog(DIALOG) == {"approve": True} and c._permission_prompt(DIALOG)["command"] == "touch probe.txt" \
    and c._dialog(cases["needs-you (a dialog that is not a yes/no)"]) == {"approve": False} \
    and c._dialog(cases["idle (prompt and status wording in its output)"]) is None
bad += not ok
print(("ok  " if ok else "FAIL"), "only a yes/no dialog with the cursor on Yes can be allowed")

# The CLI's notice for running without prompts, and a chat that printed one from a scratch agent (2026-12-31, ADR 0102).
NOTICE = "\n".join([
    "  WARNING: Claude Code running in Bypass Permissions mode", "",
    "  In Bypass Permissions mode, Claude Code will not ask for your approval before running potentially dangerous commands.",
    "  By proceeding, you accept all responsibility for actions taken while running in Bypass Permissions mode.", "",
    "  https://code.claude.com/docs/en/security", "", "  ❯ No, exit", "    Yes, I accept", "", "  Enter to confirm · Esc to cancel", ""])
quoted = PROMPT + "\n● Bash(tmux capture-pane)\n  ⎿ " + NOTICE + "\n✻ Baked for 10m 26s\n"
got = [c._bypass_notice(p) for p in (NOTICE, NOTICE + "\n\n\n", quoted + BOX, quoted + DIALOG, None)]
ok = got == [True, True, False, False, False]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the notice is one when it is asked, and not when a chat has printed it: {got}")

W = {"wid": "@1", "conv": "aaaa-1111", "active": True}
OTHER = {"wid": "@2", "conv": "bbbb-2222", "active": False}
c._windows = lambda s: [W, OTHER]
sent = []
c.send_text = lambda t, text, claim=None: (sent.append((t, text)), {"ok": True})[1]
# A held message is typed only when its chat's input box is on screen: these chats have one.
real_pane, c._pane = c._pane, lambda t, lines=0: PROMPT + BOX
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
# And one whose agent has no input box up (it is starting, or was just restarted in its window) keeps
# its message, with no mark left on it, until the box is there.
c._pane = lambda t, lines=0: PROMPT + "\n[claude exited (code 1) — restarting; your conversation resumes]\n"
sent.clear(); c.queue_add("u-test", "held with no box", W["conv"])
st = {"idle_streak": 0, "waiting_since": 0.0}
for _ in range(4):
    c.dispatch_step("u-test", W, st)
none_yet = (list(sent), [i.get("sending") for i in c._q_load("u-test")])
c._pane = lambda t, lines=0: PROMPT + BOX
c.dispatch_step("u-test", W, st)
ok = none_yet == ([], [None]) and sent == [("@1", "held with no box")] and not c.queue_list("u-test", W["conv"])
bad += not ok
print(("ok  " if ok else "FAIL"), f"a held message waits, unmarked, for its chat's input box, and goes the moment it is there: {none_yet} {sent}")
c._pane = real_pane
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
chat_rows = rows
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
# Each step is said in a line of plain words and never by its code (ADR 0025): a command by the
# description it was run with, or by what it ran when it came with none; a change by its file. The
# line also says how the step went, and the whole of the step is read back from the record by id.
SECRET_CMD = "cd ~/work/openmic && python3 - <<'EOF'\nimport os\nprint(os.environ)\nEOF\ngrep -rn 'venue' . 2>&1 | head -5"
def use(sid, name, at="2026-12-18T10:00:00.000Z", **inp):
    return {"type": "assistant", "timestamp": at, "message": {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": sid, "name": name, "input": inp}]}}
def result(sid, content, tur=None, at="2026-12-18T10:00:07.000Z", err=False):
    row = {"type": "user", "timestamp": at, "message": {"content": [{"type": "tool_result", "tool_use_id": sid, "content": content, "is_error": err}]}}
    if tur is not None:
        row["toolUseResult"] = tur
    return row
PATCH = [{"oldStart": 41, "oldLines": 2, "newStart": 41, "newLines": 3, "lines": [" def venue_list(request):", "-    venues = Venue.objects.exclude(postcode='')", "+    venues = Venue.objects.all()", "+    venues = venues.order_by('name')"]}]
steps_rows = [
    {"type": "user", "timestamp": "2026-12-18T09:59:00.000Z", "message": {"content": "the venue list hides one venue"}},
    use("t1", "Bash", command=SECRET_CMD, description="Count the venues the page shows"),
    result("t1", "12\n", {"stdout": "12\n\x1b[32mgreen\x1b[0m", "stderr": "Shell cwd was reset to /home/x", "interrupted": False}),
    use("t2", "Bash", command=SECRET_CMD),
    result("t2", "Exit code 1\nboom", "Error: Exit code 1\nboom", err=True),
    use("t3", "Edit", file_path=os.path.join(os.environ["HOME"], "work/openmic/venues/views.py"), old_string="a", new_string="b"),
    result("t3", "The file has been updated.", {"filePath": os.path.join(os.environ["HOME"], "work/openmic/venues/views.py"), "structuredPatch": PATCH}),
    use("t4", "Write", file_path="/tmp/notes.md", content="one\ntwo\nthree"),
    result("t4", "File created.", {"type": "create", "filePath": "/tmp/notes.md", "content": "one\ntwo\nthree", "structuredPatch": []}),
    use("t5", "Read", file_path="/tmp/shot.png"),
    result("t5", [{"type": "image", "source": {}}], {"type": "image", "file": {"base64": "QUJD", "type": "image/png", "dimensions": {"originalWidth": 390, "originalHeight": 844}}}),
    use("t6", "Agent", description="check the other lists", prompt="Look at **every** list.", subagent_type="general-purpose"),
    result("t6", [{"type": "text", "text": "None has it.<system-reminder>not for the page</system-reminder>"}], {"status": "completed"}),
    use("t7", "Grep", pattern="postcode", path="/home/x/work/openmic"),
    result("t7", "views.py:42"),
    use("t8", "Bash", command="sudo -u studio git -C /srv/x status 2>&1 | tail -3; ls /srv | head"),
    result("t8", "", {"stdout": "", "stderr": "", "bashEditDiff": {"files": [{"filePath": "/srv/x/a.py", "hunks": PATCH}], "moreFiles": 2}}),
    use("t9", "Bash", command="ship openmic", description="Ship openmic and confirm the live stamp", at="2026-12-18T10:05:00.000Z"),
]
def steps_record(rs):
    with open(os.path.join(c._PROJ, "dddd-4444.jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in rs) + "\n")
keep_key, c._live_key = c._live_key, lambda s: "dddd-4444"
steps_record(steps_rows)
cards = {b["id"]: b for m in c.chat("u-test")["messages"] for b in m.get("blocks", []) if b.get("kind") == "tool"}
said = {k: v["label"] for k, v in cards.items()}
ok = said["t1"] == "Count the venues the page shows" and said["t2"] == "Ran a Python script" and said["t8"] == "Looked through files" \
    and said["t3"] == "Edited views.py" and said["t4"] == "Wrote notes.md" and said["t5"] == "Read shot.png" and said["t6"] == "Helper: check the other lists" \
    and said["t7"] == "Searched for “postcode” in openmic" and not any("<<" in x or "&&" in x or "os.environ" in x or "mono" in cards[k] for k, x in said.items()) \
    and [cards[k]["tool"] for k in ("t1", "t3", "t5", "t6", "t7")] == ["cmd", "edit", "read", "agent", "find"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"each step is said in a line of plain words, never by its code: {sorted(said.values())[:3]}")
ok = cards["t2"].get("err") is True and "err" not in cards["t1"] and (cards["t3"]["add"], cards["t3"]["del"]) == (2, 1) and (cards["t4"]["add"], cards["t4"]["del"]) == (3, 0) \
    and (cards["t8"]["add"], cards["t8"]["del"]) == (2, 1) and cards["t1"].get("done") is True and "done" not in cards["t9"] and c._live_step("dddd-4444") == "Ship openmic and confirm the live stamp"
bad += not ok
print(("ok  " if ok else "FAIL"), "a step's line says that it failed and how many lines it changed, and the step being worked on is named in the same words")
d = {k: c.step("u-test", "dddd-4444", k) for k in cards}
kinds = lambda x: [(p["t"], p.get("label") or p.get("file")) for p in x["parts"]]
ok = all(x["ok"] for x in d.values()) and kinds(d["t1"]) == [("code", "Command"), ("out", "Output")] and d["t1"]["parts"][0]["text"] == SECRET_CMD \
    and d["t1"]["parts"][1]["text"] == "12\ngreen" and d["t1"]["took"] == 7 and d["t1"]["state"] == "done" \
    and d["t2"]["state"] == "failed" and d["t2"]["parts"][1]["text"] == "Exit code 1\nboom" and d["t2"]["parts"][1]["bad"] is True \
    and d["t9"]["state"] == "open" and kinds(d["t9"]) == [("code", "Command")]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the whole of a command is read back from the record: as it was run, what it printed, how long it took, whether it failed: {kinds(d['t1'])}")
ch3, ch4, ch8 = d["t3"]["parts"][0], d["t4"]["parts"][0], d["t8"]["parts"][-1]
ok = ch3["t"] == "diff" and ch3["file"] == "~/work/openmic/venues/views.py" and (ch3["add"], ch3["del"]) == (2, 1) and ch3["hunks"][0]["a"] == 41 and ch3["hunks"][0]["lines"][1].startswith("-") \
    and ch4["new"] is True and ch4["hunks"][0]["lines"] == ["+one", "+two", "+three"] and ch8["t"] == "diff" and ch8["file"] == "/srv/x/a.py" \
    and ["", "2 more changed files not shown"] in d["t8"]["facts"]
bad += not ok
print(("ok  " if ok else "FAIL"), "a change is given line by line with where it starts, a new file as all new, and what a command changed with the command")
ok = d["t5"]["parts"] == [{"t": "img", "label": "What it saw", "src": "data:image/png;base64,QUJD"}] and ["", "A picture, 390 by 844"] in d["t5"]["facts"] \
    and kinds(d["t6"]) == [("md", "Asked"), ("md", "Came back")] and d["t6"]["parts"][1]["text"] == "None has it." and ["Helper", "general-purpose"] in d["t6"]["facts"] \
    and ["Looked for", "postcode"] in d["t7"]["facts"] and d["t7"]["parts"][0]["text"] == "views.py:42"
bad += not ok
print(("ok  " if ok else "FAIL"), "a picture the agent looked at, what a helper was asked and answered, and what a search found are given too, without Claude Code's own notes")
with open(os.path.join(c._PROJ, "dddd-4444.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps(result("t9", "live", {"stdout": "x" * (c._STEP_CUT + 50), "stderr": ""}, at="2026-12-18T10:08:00.000Z")) + "\n")
late = c.step("u-test", "dddd-4444", "t9")
keep_owner, c._owner = c._owner, lambda sid: "u-someone-else"
others = c.step("u-test", "dddd-4444", "t1")
c._owner = keep_owner
ok = late["state"] == "done" and late["took"] == 180 and len(late["parts"][1]["text"]) == c._STEP_CUT and late["parts"][1]["cut"] == 50 and c._live_step("dddd-4444") == "" \
    and others == {"ok": False, "error": "no such conversation"} and c.step("u-test", "dddd-4444", "nope")["ok"] is False and c.step("u-test", "../../etc/passwd", "t1")["ok"] is False
bad += not ok
print(("ok  " if ok else "FAIL"), "a result that arrives later is found, something long is cut and says by how much, and another admin's chat or a made-up step gives nothing")
# What the independent review of ADR 0025 found. A command with no description is worded in a
# moment whatever it holds (the wording runs while the record is being read, for every chat), and
# what it says is true of the command: a write is not "looked", an option's value is not a program.
import time
t0 = time.time()
hostile = [c._say_command(x) for x in ("1" * 100000, "QUJD" * 25000 + "=", "cat <<a" + "\n" * 100000, "<<a " * 25000, '"\\' * 50000, "> " * 50000)]
spent = time.time() - t0
words = {x: c._say_command(x) for x in ("cat > /etc/x.conf <<'EOF'\nserver {}\nEOF", "find /var/log -name '*.gz' -delete", "tmux -L studio capture-pane -p", "git -C ops log",
                                        "timeout 5m ./deploy.sh", "/usr/bin/env python3 s.py", "curl -s https://x \\\n -H 'A: b'", "x=$(hostname)", "grep -rn foo . 2>&1 | head -5")}
ok = spent < 2 and list(words.values()) == ["Wrote a file", "Ran find", "Ran tmux capture-pane", "Looked through files", "Ran deploy.sh", "Ran a Python script", "Ran curl", "Ran hostname", "Looked through files"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a command with no description is worded in a moment and truly: {spent:.2f}s for six hostile commands; {list(words.values())[:3]}")
odd_rows = [
    {"type": "user", "timestamp": "2026-12-18T11:00:00.000Z", "message": {"content": "change the file"}},
    use("o1", "Edit", file_path="/tmp/a.py", old_string="one\ntwo", new_string="three"),
    result("o1", "String to replace not found in file.", "Error: String to replace not found in file.", err=True),
    use("o2", "Edit", file_path="/tmp/a.py", old_string="x", new_string="y"),
    result("o2", "ok", {"filePath": "/tmp/a.py", "structuredPatch": [{"oldStart": "<img src=x onerror=alert(1)>", "newStart": 7, "lines": [" ctx", "+new"]},
                                                                      {"oldStart": 1, "newStart": 1, "lines": ["+x"] * c._DIFF_CUT}, {"oldStart": 9000, "newStart": 9000, "lines": ["-y"] * 700}]}),
    use("o3", "Bash", command="true"),
    result("o3", "", {"stdout": "", "stderr": "", "bashEditDiff": {"files": [{"filePath": "/tmp/new.py", "created": True, "hunks": [{"oldStart": 0, "newStart": 1, "lines": ["+a"]}]}], "moreFiles": "many"}}),
    use("o4", "Write", file_path="/tmp/b.md", content="one\ntwo\n"),
    result("o4", "File created.", {"type": "create", "filePath": "/tmp/b.md", "content": "one\ntwo\n", "structuredPatch": []}),
    use("o5", "Bash", command="true"), result("o5", "", {"structuredPatch": 5, "bashEditDiff": {"files": 7}}),
    {"type": "assistant", "timestamp": "2026-12-18T11:00:09.000Z", "message": {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "o6", "name": None, "input": "not a dict"}]}},
    use("o7", "WebFetch", url="http://[::1/x", prompt="what is it"),
    {"type": "user", "timestamp": "2026-12-18T11:00:10.000Z", "message": {"content": [{"type": "tool_result", "tool_use_id": ["o7"], "content": "x"}, {"type": "tool_result", "tool_use_id": "o7", "content": "y"}]}},
    use("o8", "Agent", description="a long look", prompt="look"), use("o9", "Bash", command="true", description="A quick command"), result("o9", "done"),
]
steps_record(odd_rows)
odd = {b["id"]: b for m in c.chat("u-test")["messages"] for b in m.get("blocks", []) if b.get("kind") == "tool"}
od = {k: c.step("u-test", "dddd-4444", k) for k in odd}
big = od["o2"]["parts"][0]
ok = len(odd) == 9 and all(x["ok"] for x in od.values()) and all(odd[k].get("done") for k in odd if k not in ("o6", "o8")) and odd["o6"]["label"] == "A step" \
    and [p["t"] for p in od["o1"]["parts"]] == ["out"] and "add" not in odd["o1"] and od["o1"]["state"] == "failed" \
    and big["hunks"][0]["a"] is None and big["hunks"][0]["b"] == 7 and sum(len(h["lines"]) for h in big["hunks"]) == c._DIFF_CUT and big["cut"] == 702 \
    and od["o3"]["parts"][-1]["new"] is True and od["o3"]["facts"] == [] and (odd["o4"]["add"], od["o4"]["parts"][0]["hunks"][0]["lines"]) == (2, ["+one", "+two"]) \
    and odd["o7"]["label"] == "Read [::1" and c._live_step("dddd-4444") == "Helper: a long look"
bad += not ok
print(("ok  " if ok else "FAIL"), f"a refused edit is given no change, a long change says how much is left off, and a record's odd shapes lose no step: {sorted(odd)}; cut {big['cut']}")
# A helper's own steps open from the helper's step, and a turn gives every change it made (ADR 0027).
# The helper's record is beside the chat's (<chat>/subagents/agent-<id>.jsonl) with a note that names
# the step that started it; a helper sent off on its own answers "started", and its real answer is
# the last thing its own record says.
sub = os.path.join(c._PROJ, "dddd-4444", "subagents")
os.makedirs(sub, exist_ok=True)
def side(row):
    return dict(row, isSidechain=True)
helper_rows = [
    side({"type": "user", "timestamp": "2026-12-18T12:00:01.000Z", "message": {"content": "Look at every list."}}),
    side(use("h1", "Grep", pattern="exclude", path="/srv/app", at="2026-12-18T12:00:02.000Z")), side(result("h1", "gigs.py:7", at="2026-12-18T12:00:03.000Z")),
    side(use("h2", "Edit", file_path="/srv/app/gigs.py", old_string="a", new_string="b", at="2026-12-18T12:00:04.000Z")),
    side(result("h2", "ok", {"filePath": "/srv/app/gigs.py", "structuredPatch": [{"oldStart": 7, "newStart": 7, "lines": ["-    gigs = a", "+    gigs = b"]}]}, at="2026-12-18T12:00:05.000Z")),
    side({"type": "assistant", "timestamp": "2026-12-18T12:00:09.000Z", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "One more list had it. **Fixed.**"}]}}),
]
with open(os.path.join(sub, "agent-ab12cd34.jsonl"), "w", encoding="utf-8") as f:
    f.write("\n".join(json.dumps(r) for r in helper_rows) + "\n")
def note(**more):
    # Claude Code replaces a helper's note; it does not write into it.
    time.sleep(0.03)  # a folder's time moves in steps of a few milliseconds
    with open(os.path.join(sub, "note.tmp"), "w", encoding="utf-8") as f:
        json.dump(dict({"agentType": "general-purpose", "toolUseId": "g2", "description": "check the other lists"}, **more), f)
    os.replace(os.path.join(sub, "note.tmp"), os.path.join(sub, "agent-ab12cd34.meta.json"))
note(finished=True)
app = os.path.join(os.environ["HOME"], "app")
os.makedirs(os.path.join(app, "venues"), exist_ok=True)
os.makedirs(os.path.join(app, "other", "venues"), exist_ok=True)
for made in ("venues/views.py", "other/venues/views.py"):
    with open(os.path.join(app, made), "w") as f:
        f.write("x\n")
turn_rows = [
    {"type": "user", "timestamp": "2026-12-18T11:59:00.000Z", "message": {"content": "an earlier request"}},
    use("e1", "Write", file_path="/srv/app/old.py", content="x\n", at="2026-12-18T11:59:01.000Z"),
    result("e1", "File created.", {"type": "create", "filePath": "/srv/app/old.py", "content": "x\n", "structuredPatch": []}, at="2026-12-18T11:59:02.000Z"),
    {"type": "assistant", "timestamp": "2026-12-18T11:59:03.000Z", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Done."}]}},
    {"type": "user", "timestamp": "2026-12-18T12:00:00.000Z", "message": {"content": "the venue list hides one venue"}},
    use("g1", "Edit", file_path=app + "/venues/views.py", old_string="a", new_string="b", at="2026-12-18T12:00:00.000Z"),
    result("g1", "ok", {"filePath": app + "/venues/views.py", "structuredPatch": PATCH}, at="2026-12-18T12:00:00.000Z"),
    use("g0", "Edit", file_path=app + "/other/venues/views.py", old_string="a", new_string="b", at="2026-12-18T12:00:00.000Z"),
    result("g0", "ok", {"filePath": app + "/other/venues/views.py", "structuredPatch": PATCH}, at="2026-12-18T12:00:00.000Z"),
    use("g2", "Agent", description="check the other lists", prompt="Look at every list.", subagent_type="general-purpose", run_in_background=True, at="2026-12-18T12:00:01.000Z"),
    result("g2", "Async agent launched successfully. agentId: ab12cd34", {"isAsync": True, "agentId": "ab12cd34", "status": "async_launched"}, at="2026-12-18T12:00:01.000Z"),
    use("g3", "Bash", command="python3 fix.py", description="Rewrite the tests by script", at="2026-12-18T12:00:10.000Z"),
    dict(result("g3", "ok", {"stdout": "ok", "stderr": "", "staleReadFileStateHint": "[This command modified 7 files you've previously read: venues/views.py, venues/tests.py and 5 more. Call Read before editing.]"},
                at="2026-12-18T12:01:22.000Z"), cwd=app),
    use("g4", "Bash", command="sleep 600", description="Watch the deploy", run_in_background=True, at="2026-12-18T12:01:23.000Z"),
    result("g4", "started", {"stdout": "", "stderr": "", "backgroundTaskId": "bg1"}, at="2026-12-18T12:01:23.000Z"),
    {"type": "assistant", "timestamp": "2026-12-18T12:02:00.000Z", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Fixed and live."}]}},
]
c._live_key = lambda s: "dddd-4444"
steps_record(turn_rows)
tc = {b["id"]: b for m in c.chat("u-test")["messages"] for b in m.get("blocks", []) if b.get("kind") == "tool"}
ok = tc["g3"].get("took") == 72 and tc["g3"].get("files") == 7 and "took" not in tc["g1"] and tc["g4"].get("bg") is True and "bg" not in tc["g3"]
bad += not ok
print(("ok  " if ok else "FAIL"), "a step's line carries how long a slow step took, that a command was left running, and how many files a command changed with no record of the lines")
hd = c.step("u-test", "dddd-4444", "g2")
hp = next((x for x in hd["parts"] if x["t"] == "steps"), {})
came = next((x["text"] for x in hd["parts"] if x.get("label") == "Came back"), "")
hs = c.step("u-test", "dddd-4444", "h2", "ab12cd34")
ok = hp.get("agent") == "ab12cd34" and [(r["id"], r["label"], r.get("add")) for r in hp["rows"]] == [("h1", "Searched for “exclude” in app", None), ("h2", "Edited gigs.py", 1)] \
    and hp["going"] is False and came == "One more list had it. **Fixed.**" and "launched" not in json.dumps(hd["parts"]) \
    and hs["ok"] and hs["label"] == "Edited gigs.py" and hs["agent"] == "ab12cd34" and hs["parts"][0]["hunks"][0]["lines"] == ["-    gigs = a", "+    gigs = b"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a helper's step lists the helper's own steps and gives its real answer, and each of its steps opens by the helper's id: {[r['label'] for r in hp.get('rows', [])]}")
keep_owner, c._owner = c._owner, lambda sid: "u-someone-else"
others = (c.step("u-test", "dddd-4444", "h2", "ab12cd34"), c.turn("u-test", "dddd-4444", "g1"))
c._owner = keep_owner
ok = c.step("u-test", "dddd-4444", "h2", "../../../etc/passwd")["ok"] is False and c.step("u-test", "dddd-4444", "h2", "nosuchone")["ok"] is False \
    and c.step("u-test", "dddd-4444", "g1", "ab12cd34")["ok"] is False and all(x == {"ok": False, "error": "no such conversation"} for x in others) \
    and c._helper_path("dddd-4444", "ab12cd34").endswith("subagents/agent-ab12cd34.jsonl") and c._helper_path("../x", "ab12cd34") == "" and c._helper_of("dddd-4444", "g1") == ""
bad += not ok
print(("ok  " if ok else "FAIL"), "a helper's record is reached only by a helper of that chat, by an admin who may read the chat: a made-up id, a path, or another admin's chat gives nothing")
# A record the nightly tidy packed opens as it did before (ADR 0101).
_rec = c._helper_path("dddd-4444", "ab12cd34")
_was, _at_was = open(_rec, "rb").read(), os.stat(_rec).st_mtime_ns
subprocess.run(["zstd", "-q", "--rm", "--", _rec], check=True)
ok = not os.path.exists(_rec) and c._helper_path("dddd-4444", "ab12cd34") == _rec and open(_rec, "rb").read() == _was \
    and abs(os.stat(_rec).st_mtime_ns - _at_was) < 10**6 and not os.path.exists(_rec + ".zst")
bad += not ok
print(("ok  " if ok else "FAIL"), "a helper's record the tidy packed is put back when its line is opened, with its own time")
# Every helper of the chats an admin may read, whichever chat is open (ADR 0052): at work while its note
# says so and its chat has an agent, stopped when the chat's agent is gone, done when the note says.
keep_hp = (c._windows, c._live_elsewhere)
c._live_elsewhere = lambda s: set()
c._windows = lambda s: [{"conv": "dddd-4444", "wid": "w9"}]
note(finished=False)
hp_on = c.helpers("u-test")
c._windows = lambda s: []
hp_gone = c.helpers("u-test")
note(finished=True)
hp_done = c.helpers("u-test")
c._owner = lambda sid: "u-someone-else"
hp_hidden = c.helpers("u-test")
c._owner = keep_owner
c._windows, c._live_elsewhere = keep_hp
def hp_rows(r):
    return [(h["step"], h["label"], h["state"], h.get("steps"), h.get("doing")) for h in r["helpers"] if h["conv"] == "dddd-4444"]
ok = hp_rows(hp_on) == [("g2", "check the other lists", "working", 2, "Edited gigs.py")] and hp_on["working"] == 1 \
    and [x[2] for x in hp_rows(hp_gone)] == ["stopped"] and [x[2] for x in hp_rows(hp_done)] == ["done"] and hp_done["working"] == 0 \
    and hp_hidden == {"ok": True, "working": 0, "helpers": []}
bad += not ok
print(("ok  " if ok else "FAIL"), f"the Helpers list names each helper with its chat and step: at work, stopped with its chat, or done; another admin's are not listed: {hp_rows(hp_on)} {hp_rows(hp_gone)} {hp_rows(hp_done)} {hp_hidden['helpers'][:1]}")
tn = c.turn("u-test", "dddd-4444", "g3")
names = [(f["file"], f["add"], f["del"], f["blind"], [(x["id"], x["agent"]) for x in f["parts"]], f["by"]) for f in tn["files"]]
ok = tn["ok"] and tn["steps"] == 7 and (tn["add"], tn["del"], tn["took"], tn["unnamed"]) == (5, 3, 120, 5) and tn["asked"] == "the venue list hides one venue" and names == [
    ("/srv/app/gigs.py", 1, 1, False, [("h2", "ab12cd34")], []),
    ("~/app/other/venues/views.py", 2, 1, False, [("g0", "")], []),
    ("~/app/venues/views.py", 2, 1, False, [("g1", "")], ["Rewrite the tests by script"]),
    ("venues/tests.py", 0, 0, True, [], ["Rewrite the tests by script"])] and c.turn("u-test", "dddd-4444", "nope")["ok"] is False \
    and [f["file"] for f in c.turn("u-test", "dddd-4444", "e1")["files"]] == ["/srv/app/old.py"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a turn gives every file it changed, its helper's among them; a file a script changed is the edited one only when it is that file, and how many it did not name is said: {[n[0] for n in names]}")
big_rows = turn_rows[:4] + [turn_rows[4]] + [x for n in range(6) for x in (
    use("b%d" % n, "Edit", file_path="/srv/app/big%d.py" % n, old_string="a", new_string="b", at="2026-12-18T12:00:00.000Z"),
    result("b%d" % n, "ok", {"filePath": "/srv/app/big%d.py" % n, "structuredPatch": [{"oldStart": 1, "newStart": 1, "lines": [" same"] * 2400 + ["+new"] * 800}]}, at="2026-12-18T12:00:00.000Z"))]
steps_record(big_rows)
bt = c.turn("u-test", "dddd-4444", "b0")
sent_lines = sum(len(h["lines"]) for f in bt["files"] for x in f["parts"] for h in x["hunks"])
ok = sent_lines == c._TURN_CUT and sum(x["cut"] for f in bt["files"] for x in f["parts"]) == 6 * 3200 - c._TURN_CUT and bt["add"] == 4800
bad += not ok
print(("ok  " if ok else "FAIL"), f"a turn's changes are sent up to their limit, lines that did not change counted too, and it says how many are left off: {sent_lines} lines sent")
steps_record(turn_rows)
c.chat("u-test")
# 2026-12-31: a message from another chat's agent, taken in mid-turn, was drawn as the operator's own (77 of them).
heard = {"out": [], "asked": True, "steps": {}, "off": 0, "tail": {"open": False, "stopped": False, "at": 0}}
for words, whose in (("please leave that file to me", {"origin": {"kind": "peer"}, "isMeta": True}), ("make it blue", {"origin": {"kind": "human"}})):
    c._feed(heard, {"type": "attachment", "timestamp": "2026-12-31T05:06:54Z", "attachment": dict(whose, type="queued_command", commandMode="prompt", prompt=words)})
ok = [m["text"] for m in heard["out"]] == ["make it blue"]
bad += not ok
print(("ok  " if ok else "FAIL"), "a message taken in mid-turn is shown as the operator's only when it is his, not one from another chat's agent", "" if ok else heard["out"])
# A message sent to a helper while it works is a row of its record with no steps in it.
sent_to = side({"type": "attachment", "timestamp": "2026-12-18T12:00:03.500Z", "attachment": {"type": "queued_command", "prompt": "also look at the gigs"}})
with open(os.path.join(sub, "agent-ab12cd34.jsonl"), "w", encoding="utf-8") as f:
    f.write("\n".join(json.dumps(r) for r in helper_rows[:3] + [sent_to] + helper_rows[3:4]) + "\n")
note()
going = c.step("u-test", "dddd-4444", "g2")
gp = next((x for x in going["parts"] if x["t"] == "steps"), {})
gs = c.step("u-test", "dddd-4444", "h2", "ab12cd34")
ok = gp.get("going") is True and going["going"] is True and len(gp["rows"]) == 2 and "done" not in gp["rows"][1] and ["", "Still at work: 2 steps so far"] in going["facts"] \
    and not any(x.get("label") == "Came back" for x in going["parts"]) and gs["state"] == "open" and gs["going"] is True and c.turn("u-test", "dddd-4444", "g1")["ok"]
bad += not ok
print(("ok  " if ok else "FAIL"), "a helper still at work says so, with the steps it has taken so far and no answer made up for it; a message sent to it mid-work breaks nothing")
note(finished=True)
died = c.step("u-test", "dddd-4444", "g2")
dp = next((x for x in died["parts"] if x["t"] == "steps"), {})
died_step = c.step("u-test", "dddd-4444", "h2", "ab12cd34")["going"]
os.replace(os.path.join(sub, "agent-ab12cd34.jsonl"), os.path.join(sub, "agent-ab12cd34.kept"))
note()
unborn = c.step("u-test", "dddd-4444", "g2")
os.replace(os.path.join(sub, "agent-ab12cd34.kept"), os.path.join(sub, "agent-ab12cd34.jsonl"))
ok = dp.get("going") is False and died["going"] is False and ["", "It stopped before it finished"] in died["facts"] and not any("Still at work" in f[1] for f in died["facts"]) \
    and died_step is False and unborn["going"] is True and ["", "Still at work"] in unborn["facts"]
bad += not ok
print(("ok  " if ok else "FAIL"), "a helper that ended mid-step is said to have stopped, not to be still at work; one that has not taken its first step yet is")
steps_record(turn_rows[:-1])
between = (c._live_step("dddd-4444"), c._live_step("dddd-4444", last=True))
steps_record(turn_rows)
ended = c._live_step("dddd-4444", last=True)
ok = between == ("", "Watch the deploy") and ended == ""
bad += not ok
print(("ok  " if ok else "FAIL"), f"the chat list says a chat between steps by the step it has just finished, and one whose answer has ended by its answer: {between}")
steps_record(odd_rows)
c._live_key = keep_key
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
named = c.namer_step()
while c.namer_step():
    pass
again = asked_for.count("fix the chats") > 1
ok = done_d["open"] is False and done_d["first"] == "fix the chats" and done_d["answer"] == "Fixed and live." and cut_d["open"] is True \
    and named is True and again is False and c._title("cccc-3333") == "Chat fixes"
bad += not ok
print(("ok  " if ok else "FAIL"), "a record's digest tells finished from unfinished, and a chat is named once")
# While the console's own model is spent, a name and a notification's words come from the one the
# chats are on; a name that could not be had is asked for again later, not given up (ADR 0103).
import subprocess as _sp
keep_ask, asked_models = c._claude_p, []
c._claude_p = lambda model, words, system="", timeout=90, **k: (asked_models.append(model),
    _sp.CompletedProcess([], 0, "Boat repairs\n", "") if model == "claude-opus-5-6" else _sp.CompletedProcess([], 1, "You've reached your Fable limit", ""))[1]
keep_fb, c.FALLBACK = c.FALLBACK, "claude-opus-5-6"
spent_name = real_asks["name"]({"first": "mend the boat", "ask": "", "answer": "Done."})
with open(c.TITLES, "w") as f:
    json.dump({"cccc-3333": {"tried": int(time.time()) - 5 * 3600, "failed": 3}}, f)
c._TITLES.clear()
record(rows[:2])  # its first turn has answered nothing yet: a chat is named from its first message (ADR 0104)
retried = c.namer_step()
c._TITLES.clear()
c._claude_p, c.FALLBACK = keep_ask, keep_fb
ok = spent_name == "Boat repairs" and asked_models[-1] == "claude-opus-5-6" and retried is True and c._title("cccc-3333") == "Chat fixes"
bad += not ok
print(("ok  " if ok else "FAIL"), f"a chat is named while the first model is spent, and one that failed three times is tried again while its first turn still runs: {spent_name} {asked_models} {retried}")
code = "here it is: 9f8e7d6c5b4a39281706f5e4d3c2b1a0ffee, use it in /srv/git/some-long-repository-name-2026/x"
record([dict(rows[0], message={"content": code})] + rows[1:3])
under = c._title_and_preview(os.path.join(c._PROJ, "cccc-3333.jsonl"))[1]
ok = "9f8e" not in under and "(a code)" in under and "/srv/git/some" in under
bad += not ok
print(("ok  " if ok else "FAIL"), f"a long code pasted into a chat is not read out in the list of chats: {under}")
# A file attached to a message travels as a last line of its own (ADR 0036). The agent reads the
# path there; a chat's name, the line under it and the words it is named from say the file's name.
with_file = "make this the hero\n\n[attached: /var/lib/x/media/uploads/20261218-101500-IMG_2041.jpg]"
both = "[attached: /u/20261218-101500-a.png]\n[attached: /u/20261218-101500-b.pdf]"
# Claude Code keeps the last message with its lines run together: that copy is what the line under a chat's name is read from.
flat = {"type": "last-prompt", "lastPrompt": "make this the hero  [attached: /var/lib/x/media/uploads/20261218-101500-IMG_2041.jpg]"}
record([dict(rows[0], message={"content": with_file})] + rows[1:3] + [flat])
long = c._said("word " * 40 + "\n\n[attached: /u/20261218-101500-IMG_2041.jpg]", 80)
title, under = c._title_and_preview(os.path.join(c._PROJ, "cccc-3333.jsonl"))
ok = len(long) <= 80 and long.endswith("… · IMG_2041.jpg") and c._said(flat["lastPrompt"]) == "make this the hero · IMG_2041.jpg"
# That copy is also cut at 200 characters: inside a marker, between two, or inside the word itself.
three = "which of these is best?  " + "  ".join("[attached: /var/lib/dokku/data/storage/ops/media/uploads/20261218-10150%d-IMG_204%d.jpg]" % (n, n) for n in range(3))
cuts = [c._said(three[:n] + "…", 80) for n in (200, 215, 222, 120, 30)]
import time as _t
t0 = _t.time()
for hard in (" " * 64000, "\n" * 64000, "[attached: /a/b.png]\n" * 4000, "[attached: " * 6000, "x[attached: a]" * 5000):
    c._said(hard, 80)
ok = ok and cuts == ["which of these is best? · 2 files", "which of these is best? · 3 files", "which of these is best? · 3 files",
                     "which of these is best? · 2 files", "which of these is best? · a file"] and _t.time() - t0 < 1 \
    and [c._said(x) for x in ("[attached: ]", "[attached: /a/b/]", "see the list [x]", "wait…", "constructor")] == ["[attached: ]", "[attached: /a/b/]", "see the list [x]", "wait…", "constructor"]
bad += not ok
print(("ok  " if ok else "FAIL"), "a long message gives way to the file's name, and a message with its lines run together is read the same", long)
ok = c._said(with_file) == "make this the hero · IMG_2041.jpg" and c._said(both) == "2 files" and c._said("fix the chats") == "fix the chats" \
    and c._said("words [attached: /u/x.png] more") == "words [attached: /u/x.png] more" \
    and title == under == "make this the hero · IMG_2041.jpg" and c.messages("u-test")[0]["text"] == with_file
bad += not ok
print(("ok  " if ok else "FAIL"), "an attached file is named in a chat's title and preview, and its path still reaches the chat whole", (title, under))
record(rows[:3])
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
ok = r == {"ok": True, "sent": "ok"} and refused == [False, False, False] and said["title"] == "Notifications are on" and said["kind"] == "info" and said["at"] > 0 \
    and headers["Authorization"].startswith("vapid t=") and headers["Content-Encoding"] == "aes128gcm" and len(c._subs("u-test")) == 1 \
    and oct(os.stat(c.PUSH_KEYS).st_mode & 0o777) == "0o600"
bad += not ok
print(("ok  " if ok else "FAIL"), "a browser's subscription is kept, greeted with a message only it can open, and other addresses are refused")
c.push_subscribe("u-test", dict(sub, endpoint="https://fcm.googleapis.com/fcm/send/gone"))
posted.clear()
c.NOTIFIED = os.path.join(os.environ["HOME"], "notified.log")
c.notify("u-test", "Done: Chat fixes", "Fixed and live.", "cccc-3333", tags="white_check_mark", relay=False)
with open(c.NOTIFIED, encoding="utf-8") as f:
    kept_note = [json.loads(x) for x in f]
ok = len(posted) == 2 and [x["endpoint"] for x in c._subs("u-test")] == [sub["endpoint"]] and len(kept_note) == 1 \
    and (kept_note[0]["title"], kept_note[0]["body"], kept_note[0]["kind"], kept_note[0]["chat"], kept_note[0]["browsers"]) == ("Done: Chat fixes", "Fixed and live.", "done", "cccc-3333", 1) \
    and oct(os.stat(c.NOTIFIED).st_mode & 0o777) == "0o600"
bad += not ok
print(("ok  " if ok else "FAIL"), "a notification goes to every subscribed browser, one that has gone is forgotten, and what was said is kept for reading back")
# What a notification is shown with (ADR 0030): the kind of news it is, told from the tag the same
# word goes to ntfy under, and when; and the start of an answer as a phone can show it.
kinds = []
keep_send, c._push_send = c._push_send, lambda sub, payload, urgency="normal": kinds.append((payload["title"], payload["kind"], payload["at"] > 0)) or "ok"
for title, tags in (("Done: A", "white_check_mark"), ("Needs you: A", "raising_hand"), ("Stuck: A", "warning"), ("Out of usage", "warning"), ("Picked up again: A", ""), ("From the box", "floppy_disk,warning")):
    c.notify("u-test", title, "x", "cccc-3333", tags=tags, relay=False)
c._push_send = keep_send
blurbs = [c._blurb("**Fixed and live.**"), c._blurb("Steps read as `plain words` now, in console_api.py. " + "More follows that is cut. " * 12),
          c._blurb("Here:\n```py\nprint(1)\n```\n## Done\n- see [the page](https://x.test/z) " + "and on " * 40), c._blurb("x" * 400), c._blurb("")]
ok = [k[1] for k in kinds] == ["done", "ask", "warn", "warn", "info", "warn"] and all(k[2] for k in kinds) \
    and blurbs[0] == "Fixed and live." and blurbs[1].startswith("Steps read as plain words now, in console_api.py. More follows that is cut.") and blurbs[1].endswith("cut.") and len(blurbs[1]) <= 170 \
    and blurbs[2].startswith("Here: Done see the page and on") and blurbs[2].endswith("…") and "print" not in blurbs[2] and "https" not in blurbs[2] and len(blurbs[3]) == 170 and blurbs[4] == ""
bad += not ok
print(("ok  " if ok else "FAIL"), f"a notification says what kind of news it is and when, and an answer's start is shown without marks or code, cut at a sentence: {[k[1] for k in kinds]}; {blurbs[2][:40]!r}")
# A finished chat's notification is written for the lock screen (ADR 0030, amendment): what is now
# true, and first of all what the answer needs from the reader when it needs something. The model
# is asked off the notifier's loop; when it cannot be had, the start of the answer goes as before.
parsed = [c._note_parse("Outcome: Filter taps are instant again and it is live.\nNeeds: none"),
          c._note_parse("outcome:  Console is on the new account. \nNEEDS: Confirm the account is the one you meant.\nNeeds: ignored"),
          c._note_parse("Here you go!\nOutcome: `Done`\nNeeds: Nothing."), c._note_parse("It is fixed."), c._note_parse("Outcome: " + "x" * 300 + "\nNeeds: none"), c._note_parse("")]
facts_out = [{"role": "user", "text": "fix the list", "at": 1000}, {"role": "assistant", "blocks": [{"kind": "tool", "label": "a"}], "at": 1010},
             {"role": "user", "text": "and the map", "midturn": True, "at": 1020}, {"role": "assistant", "blocks": [{"kind": "tool", "label": "b"}, {"kind": "text", "text": "note"}], "at": 1100},
             {"role": "assistant", "blocks": [{"kind": "text", "text": "Fixed and **live**."}], "at": 1000 + 754, "end": True}]
sent_notes = []
keep_n = (c.notify, c._note_words, c._watching, c._chat_name)
c.notify = lambda s, title, message, conv="", urgency="normal", priority="default", tags="", relay=True, quiet=False: sent_notes.append((title, message, tags) + ((quiet,) if quiet else ()))
c._chat_name, c._watching = (lambda conv: "Open mic list"), (lambda s, conv=None: False)
for answer in (("Filter taps are instant again.", "Run the Cloudflare purge from your laptop."), ("Filter taps are instant again.", ""), None):
    c._note_words = lambda asked, said, answer=answer: answer
    c._say_done("u-test", "cccc-3333", "fix the list", "Fixed and **live**. More words.", "13 min · 2 steps", "It finished and is waiting for you.", "default", "white_check_mark")
c._note_words = lambda asked, said: ("The fix is built; its checks are running.", "")
c._say_done("u-test", "cccc-3333", "fix the list", "x", "13 min · 2 steps", "x", "default", "white_check_mark", {"agents": 1, "shells": 2})
c._note_words = lambda asked, said: ("The fix is built.", "Say which of the two names you want.")
c._say_done("u-test", "cccc-3333", "fix the list", "x", "", "x", "default", "white_check_mark", {"agents": 0, "shells": 1})
c._watching = lambda s, conv=None: True
c._say_done("u-test", "cccc-3333", "fix the list", "Fixed.", "", "x", "default", "white_check_mark")
c.notify, c._note_words, c._watching, c._chat_name = keep_n
ok = parsed == [("Filter taps are instant again and it is live.", ""), ("Console is on the new account.", "Confirm the account is the one you meant."), ("Done", ""), None, None, None] \
    and c._turn_facts(facts_out) == ("fix the list", "Fixed and **live**.", "13 min · 2 steps") and c._turn_facts(facts_out[:4]) == ("", "", "") \
    and [c._spell(x) for x in (45, 754, 7260)] == ["45s", "13 min", "2h 1m"] and sent_notes == [
        ("Asks you: Open mic list", "Run the Cloudflare purge from your laptop.\nFilter taps are instant again.\n13 min · 2 steps", "raising_hand"),
        ("Done: Open mic list", "Filter taps are instant again.\n13 min · 2 steps", "white_check_mark"),
        ("Done: Open mic list", "Fixed and live. More words.\n13 min · 2 steps", "white_check_mark"),
        ("Still going: Open mic list", "The fix is built; its checks are running.\n1 helper and 2 commands still running · 13 min · 2 steps", "", True),
        ("Asks you: Open mic list", "Say which of the two names you want.\nThe fix is built.", "raising_hand")]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a finished chat's notification says what is now true, leads with what it needs from you when it needs something, falls back to the answer's start, and says quietly that a chat with work still running is not done: {[n[0] for n in sent_notes]}")
# A cut off chat the admin dismisses stops being marked unfinished, until it is written in again.
c.DISMISSED = os.path.join(os.environ["HOME"], "dismissed.json")
c._owner = lambda sid: ""
record(rows[:2])
before = c.chat("u-test")["tail"].get("dismissed")
gone = c.dismiss("u-test", "cccc-3333")
after = c.chat("u-test")["tail"].get("dismissed")
# Rows that are not messages (Claude Code's own bookkeeping when a chat is opened) do not undo it.
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps({"type": "last-prompt", "lastPrompt": "x"}) + "\n" + json.dumps({"type": "permission-mode", "mode": "bypass"}) + "\n")
kept_ = c.chat("u-test")["tail"].get("dismissed")
ok = before is None and gone == {"ok": True} and after is True and kept_ is True and c.dismiss("u-test", "/dev/zero").get("ok") is False \
    and c.dismiss("u-test", "no-such-chat").get("ok") is False
bad += not ok
print(("ok  " if ok else "FAIL"), "a dismissal holds when the record only gains rows that are not messages, and a name that is not a chat is refused before anything is read")
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps(dict(rows[1], timestamp="2026-12-16T02:09:00.000Z")) + "\n")
back = c.chat("u-test")["tail"]
ok = back["open"] is True and back.get("dismissed") is None
bad += not ok
print(("ok  " if ok else "FAIL"), "a dismissed cut off chat is not marked unfinished, and is marked again once it is written in and cut off again")
# The operator console publishes no single site: preview, versions and undo are a site studio's, off unless switched on.
ok = c.FEATURES == set() and c.start_undo(1).get("ok") is False and "no versions" in c.start_undo(1)["error"]
bad += not ok
print(("ok  " if ok else "FAIL"), "with no site features switched on, nothing can be put back")
# A message typed into its chat just before the service was stopped is still on the list when the
# service comes back. It is in the chat's record, so it is taken off the list, not sent a second time.
with open(c._qfile("u-test"), "w") as f:
    f.write("[]")
c._live_activity = lambda t: {"activity": "idle"}
c._windows = lambda s: [X]
X = {"wid": "@9", "conv": "cccc-3333", "active": True}
# The turn the message started took thirty steps before the service looked: it is still found.
steps = [{"type": "assistant", "timestamp": "2026-12-17T03:00:%02d.000Z" % (10 + n), "message": {"stop_reason": "tool_use", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "step %d" % n}}]}} for n in range(30)]
record(rows[:3] + [{"type": "user", "timestamp": "2026-12-17T03:00:05.000Z", "message": {"content": "ship it"}}] + steps)
typed_at = 1797476400  # 2026-12-17T03:00:00Z
sent.clear()
for mark, text in ((typed_at, "ship it"), (typed_at, "ship the other one"), (None, "ship it")):
    qid = c.queue_add("u-test", text, "cccc-3333")["id"]
    if mark:
        items = c._q_load("u-test"); items[-1]["sending"] = mark; c._q_save("u-test", items)
st = {"idle_streak": 0, "waiting_since": 0.0}
for _ in range(12):
    st["waiting_since"] = 0.0
    c.dispatch_step("u-test", X, st)
ok = sent == [("@9", "ship the other one"), ("@9", "ship it")] and not c._q_load("u-test")
bad += not ok
print(("ok  " if ok else "FAIL"), f"a held message already in the chat's record is not sent a second time; one that is not there, and a later one with the same words, are sent: {sent}")
ok = c._q_mark("u-test", "not-on-the-list") is False
bad += not ok
print(("ok  " if ok else "FAIL"), "a held message that was removed a moment ago is not typed")
# The second opinion on "idle" (ADR 0018). A screen nobody has taught the console to read (the next
# Claude Code will draw one) still belongs to a chat at work when its window has been written to for
# a while and the chat's record has a request with no finished answer: it reads as working, and once
# that has lasted the screen is kept. One write is not work (tmux counts a window as written to when
# it is merely put on screen), nor are the few seconds Claude Code draws for when it starts.
STRANGE = PROMPT + "\n  a status line drawn some new way\n" + BOX.replace("bypass permissions on (shift+tab to cycle)", "a mode line drawn some new way") + "\n"
facts = {"span": 30.0, "quiet": 1.0}
c._writing = lambda target: (facts["span"], facts["quiet"], "cccc-3333")
c._agent_quiet = lambda wid: facts["quiet"]
def reads(rs, span=30.0, quiet=1.0):
    facts.update(span=span, quiet=quiet)
    record(rs)
    return c._read("@9", STRANGE)
cut = rows[:2] + [{"type": "user", "timestamp": "2026-12-16T02:04:11.000Z", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}]
stopped = rows[:2] + [{"type": "user", "timestamp": "2026-12-16T02:04:12.000Z", "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}]
failed = rows[:2] + [{"type": "assistant", "isApiErrorMessage": True, "timestamp": "2026-12-16T02:04:13.000Z",
                      "message": {"model": "<synthetic>", "stop_reason": "stop_sequence", "content": [{"type": "text", "text": "API Error: 529"}]}}]
again = failed + [{"type": "user", "timestamp": "2026-12-16T02:05:00.000Z", "message": {"content": "try that again"}}]
# A /model the console typed to move a refused chat where it stands writes three rows of the user's in
# its record. They are no turn of the chat's: the record still ends in the refusal, at its time, so the
# keeper does not take the chat for one that failed a moment ago, and a dismissed one stays dismissed.
model_rows = [
    {"type": "user", "isMeta": True, "timestamp": "2026-12-16T02:06:00.000Z", "message": {"content": "<local-command-caveat>Caveat: The messages below were generated by the user while running local commands.</local-command-caveat>"}},
    {"type": "user", "timestamp": "2026-12-16T02:06:00.000Z", "message": {"content": "<command-name>/model</command-name>\n            <command-message>model</command-message>\n            <command-args>claude-opus-5-5</command-args>"}},
    {"type": "user", "timestamp": "2026-12-16T02:06:01.000Z", "message": {"content": "<local-command-stdout>Set model to Opus 5.5</local-command-stdout>"}}]
ends = []
for rs in (failed, failed + model_rows):
    record(rs)
    with c._READ_LOCK:
        ends.append(dict(c._reader(os.path.join(c._PROJ, "cccc-3333.jsonl"))["tail"]))
ok = ends[1]["at"] == ends[0]["at"] and ends[1]["open"] and ends[1]["failed"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a model moved where the chat stands is no turn of the chat's: its record still ends in the refusal, at the refusal's time: {ends}")
misread = os.path.join(c.LIVE_DIR, "misread")
short = reads(cut, span=10.0)
none_yet = not os.path.isdir(misread)
got = [c._classify(STRANGE), short["activity"], short.get("by"), reads(cut)["activity"], reads(cut, span=0.0)["activity"], reads(cut, span=5.0)["activity"],
       reads(rows[:3])["activity"], reads(stopped)["activity"], reads(failed)["activity"], reads(again)["activity"]]
kept_screens = os.listdir(misread) if os.path.isdir(misread) else []
ok = got == ["idle", "working", "writes", "working", "idle", "idle", "idle", "idle", "idle", "working"] and none_yet \
    and len(kept_screens) == 1 and kept_screens[0].endswith("-cccc-333.txt")
bad += not ok
print(("ok  " if ok else "FAIL"), f"a screen that cannot be read is a chat at work while its window is written to under an unanswered request, and is kept once that has lasted: {got} {kept_screens}")
# A turn that ended to wait for a helper (seen on the box, 2026-12-18): the input box is open, the
# helper's line counts up under it, and the record's request is unanswered. That is a chat at work,
# read rightly, and its screen is not one to keep.
c._MISREAD.clear()
for name in kept_screens:
    os.remove(os.path.join(misread, name))
facts.update(span=30.0, quiet=1.0)
record(cut)
waiting = c._read("@9", screen("waiting-on-a-helper"))
kept_after = os.listdir(misread)
ok = waiting["activity"] == "working" and waiting.get("by") == "writes" and waiting["helpers"]["agents"] == 1 and kept_after == []
bad += not ok
print(("ok  " if ok else "FAIL"), f"a chat whose turn ended to wait for a helper is at work, and its screen is not kept as one that could not be read: {waiting} {kept_after}")
# What tmux says of a window: one write (being put on screen is one) is not work; writes seen look
# after look are; and what this service did to the window itself is not counted at all.
real_writing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(real_writing)
clock = {"now": 1000.0, "at": 0}
real_writing.time = type("T", (), {"time": staticmethod(lambda: clock["now"])})
real_writing._tmux = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": "@5\t%d\tcccc-3333\n" % clock["at"]})()
def look(now, at):
    clock.update(now=float(now), at=at)
    return real_writing._writing("@5")[0]
one = [look(1001, 1000), look(1003, 1000), look(1006, 1000)]
steady = [look(1100 + n, 1100 + n) for n in range(0, 12, 2)]
sparse = [look(1200, 1200), look(1210, 1210), look(1222, 1222)]
gone = look(1300, 1222)
real_writing._touch("@5", 30)
ours = [look(1300 + n, 1300 + n) for n in range(0, 20, 4)]
ok = one == [0, 0, 0] and steady == [0, 2, 4, 6, 8, 10] and sparse == [0, 10, 22] and gone == 0 and ours == [0] * 5
bad += not ok
print(("ok  " if ok else "FAIL"), f"one write is not work, steady writing is, and a window this service has just opened is not counted: {one} {steady} {sparse} {ours}")
# The keeper tells a chat to continue only when its screen has been still. With everything else
# saying "cut off" (the screen reads idle, the record ends mid-step, minutes have passed), a screen
# written to a moment ago is a chat doing something. And a chat seen working only by the second
# opinion is not thereby the keeper's to restart: an old unfinished chat stays the admin's.
record(cut)
c._live_activity = lambda t: {"activity": "idle"}
sent.clear()
k = {"saw": True}
facts.update(span=0.0, quiet=5.0)
moving = [c.keeper_step("u-test", X, k) for _ in range(8)]
facts["quiet"] = 120.0
still = [c.keeper_step("u-test", X, k) for _ in range(5)]
ok = moving == [""] * 8 and still == ["", "", "", "continued", ""] and sent == [("@9", c.KEEP_TEXT)]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a cut off chat is told to continue once, and only after its screen has been still: {moving} {still}")
sent.clear()
k = {}
c._live_activity = lambda t: {"activity": "working", "by": "writes"}
c.keeper_step("u-test", X, k)
c._live_activity = lambda t: {"activity": "idle"}
later = [c.keeper_step("u-test", X, k) for _ in range(8)]
k2 = {}
c._live_activity = lambda t: {"activity": "working"}
c.keeper_step("u-test", X, k2)
ok = not k.get("saw") and later == [""] * 8 and not sent and k2.get("saw") is True
bad += not ok
print(("ok  " if ok else "FAIL"), f"only a chat seen at work on its own screen's word is the keeper's to restart: {k.get('saw')} {later} {k2.get('saw')}")
# "Working" needs a second witness too (ADR 0023). A chat at work writes its screen every second.
# One whose screen reads working and has not moved has a frozen agent while its request is
# unanswered (said, then started again by the keeper, three times at most in one turn), and has
# simply finished when its record says so (the reading is wrong: it is idle).
BUSY = screen("working-six-helpers")
unmoved = {"s": 0.0}
c._still = lambda target: (unmoved["s"], "cccc-3333", 1000)
def frozen(rs, s, pane=None):
    unmoved["s"] = s
    record(rs)
    r = c._read("@9", pane or BUSY)
    return r["activity"], r.get("still"), r.get("by"), r.get("unread")
NO_BOX = "\n".join(l for l in BUSY.splitlines() if not l.startswith("────"))
got = [frozen(cut, 5), frozen(cut, 60), frozen(rows[:3], 60), frozen(stopped, 60), frozen(rows[:3], 5), frozen(cut, 60, NO_BOX)[1:]]
ok = got == [("working", None, None, None), ("working", 60, None, None), ("idle", None, "still", None), ("idle", None, "still", None),
             ("working", None, None, None), (60, None, True)] and c._classify(NO_BOX) == "working"
bad += not ok
print(("ok  " if ok else "FAIL"), f"a screen that reads working and has not moved is a frozen agent under an unanswered request, and a finished chat otherwise: {got}")
# What tmux says of a window, again: putting a frozen chat on screen stamps its window, and that
# stamp is this service's own. Looking at a frozen chat does not make it look alive.
spec = importlib.util.spec_from_file_location("console_api_still", sys.argv[1])
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)
rs.time = type("T", (), {"time": staticmethod(lambda: clock["now"]), "monotonic": staticmethod(lambda: clock["now"])})
rs._tmux = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": "@5\t%d\tcccc-3333\n" % clock["at"]})()
def stamp(now, at):
    clock.update(now=now, at=at)
    return int(rs._still("@5")[0])
seen = [stamp(5000, 4900), stamp(5004, 4900)]
clock["now"] = 5005
rs._touch("@5")
seen += [stamp(5005.5, 5005), stamp(5010, 5005), stamp(5012, 5011)]
clock["now"] = 5020
rs._touch("@5", 30)
seen += [stamp(5021, 5020)]
ok = seen == [100, 104, 105, 110, 1, 1]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a window this service put on screen is as still as it was; a write after that, and a new agent in it, count: {seen}")
record(cut)
again_started, marks = [], {}
c._restart_chat = lambda w, really=False: (again_started.append(w["wid"]), True)[1]
real_tmux = c._tmux
def fake_tmux(*a, **kw):
    if a[0] == "set-option":
        marks.pop("@stuck", None) if "-u" in a else marks.update({"@stuck": a[-1]})
        return type("R", (), {"returncode": 0, "stdout": ""})()
    if a[0] == "display-message" and a[-1] == "#{@stuck}":
        return type("R", (), {"returncode": 0, "stdout": marks.get("@stuck", "") + "\n"})()
    return real_tmux(*a, **kw)
c._tmux = fake_tmux
k, T0 = {}, time.time()
def at(still, ahead, stamp=1000, **more):
    c._live_activity = lambda t: dict({"activity": "working", "still": still, "stamp": stamp}, **more)
    return c.keeper_step("u-test", X, k, now=T0 + ahead)
c.STUCK_WATCHED = 0.3
unwatched = [at(60, 0), at(200, 1)]
time.sleep(0.35)
moved_stamp = at(200, 2, stamp=1001)
time.sleep(0.35)
did = unwatched + [moved_stamp, at(200, 3, stamp=1001), at(260, 60, stamp=1001)]
c.STUCK_WATCHED = 0
did += [at(200, 700), at(200, 1400)]
c._KEEPER["cccc-3333"] = k
wait_then = c._restart_in("cccc-3333", {"still": 200})
c._KEEPER.pop("cccc-3333", None)
k2_before = dict(k)
k.clear()  # the service is restarted: what it knew of the chat is gone, what is written on the window is not
did += [at(200, 1500), at(200, 2100), at(200, 2800)]
ok = did == ["", "", "", "restarted", "", "restarted", "restarted", "stuck", "", ""] and again_started == ["@9"] * 3 and k2_before.get("revive") is True \
    and k2_before.get("state") == "will" and marks.get("@stuck", "").startswith("3 ") and wait_then == -1
k3 = {}
k, keep = k3, k
unread = [at(200, 5000, unread=True), at(200, 5001, unread=True)]
k = keep
c._live_activity = lambda t: {"activity": "idle"}
record(rows[:3])
c.keeper_step("u-test", X, k)
ok = ok and unread == ["stuck", ""] and again_started == ["@9"] * 3 and k.get("stuck") == 0 and k.get("state") == "" and "@stuck" not in marks
c._tmux = real_tmux
bad += not ok
print(("ok  " if ok else "FAIL"), f"the keeper starts a frozen agent again only after watching it not move, not twice in ten minutes, three times at most whatever is restarted, and never a screen with no input box: {did} {unread} {again_started} {marks}")
# A frozen agent whose own turn had ended, waiting on its helpers: the restart cuts them off, and its
# record reads finished, so nothing else would say so. It is told which, once (ADR 0078). Names kept
# from a restart are not told to a chat whose record has gone on since.
record(rows[:3])
marks.clear()
kf, told = c._KEEPER.setdefault("cccc-3333", {}), []
kf.clear()
def restart_cuts(w, really=False):
    c._KEEPER.setdefault(w["conv"], {}).update(cut_off=["Fix the list"], cut_at=time.time())
    return True
keep_restart, keep_send = c._restart_chat, c.send_text
c._restart_chat, c.send_text, c._tmux = restart_cuts, (lambda t, text, claim=None: told.append(text) or {"ok": True}), fake_tmux
c.STUCK_WATCHED = 0
c._live_activity = lambda t: {"activity": "working", "still": 400, "stamp": 7000}
froze = c.keeper_step("u-test", X, kf, now=time.time() + 4000)
c._live_activity = lambda t: {"activity": "idle"}
after = [c.keeper_step("u-test", X, kf) for _ in range(4)]
c._restart_chat, c.send_text, c._tmux = keep_restart, keep_send, real_tmux
c._KEEPER.pop("cccc-3333", None)
gone_on = (c._cut_off({"cut_off": ["a"], "cut_at": 100.0}, {"at": 99}), c._cut_off({"cut_off": ["a"], "cut_at": 100.0}, {"at": 101}))
ok = froze == "restarted" and after.count("told-lost") == 1 and len(told) == 1 and "after it froze" in told[0] and "Fix the list" in told[0] and gone_on == ("a", "")
bad += not ok
print(("ok  " if ok else "FAIL"), f"a frozen agent that was waiting on its helpers is told, once, which ones its restart cut off; a chat that went on since is not: {froze} {after} {told} {gone_on}")
# Stop and Send now on a frozen chat. A frozen agent reads no keys: Stop starts it afresh and the
# keeper leaves it stopped; a message is held for the agent started in its place, not typed into
# the one about to be closed. And any Stop is the admin's decision, whatever the record then says.
record(cut)
c._current = lambda s, wins=None: X
c._live_activity = lambda t: {"activity": "working", "still": 70, "stamp": 1000}
again_started.clear(); sent.clear()
left = []
c.dismiss = lambda s, conv: left.append(conv) or {"ok": True}
r1 = c.submit("u-test", "read this now", now=True)
qid = (r1.get("queue") or [{}])[0].get("id", "") if isinstance(r1.get("queue"), list) else r1.get("id", "")
r2 = c.queue_send_now("u-test", r1.get("id") or qid)
r3 = c.interrupt("u-test")
ok = r1.get("state") == "queued" and r2.get("ok") is False and r2.get("error") == "not responding" and not sent \
    and r3.get("restarted") is True and again_started == ["@9"] and left == ["cccc-3333"] and not c._KEEPER.get("cccc-3333", {}).get("revive")
c.queue_remove("u-test", r1.get("id") or qid)
c._live_activity = lambda t: {"activity": "working"}
keys = []
c._tmux = lambda *a, **kw: keys.append(a) or type("R", (), {"returncode": 0, "stdout": ""})()
left.clear()
r4 = c.interrupt("u-test")
time.sleep(2.4)
c._tmux = real_tmux
ok = ok and r4 == {"ok": True} and any("C-c" in a for a in keys) and left == ["cccc-3333"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"Send now into a frozen chat is held, Stop starts it afresh and leaves it stopped, and any Stop is marked as the admin's: {r1.get('state')} {r2.get('error')} {r3} {left}")
# What only one console does lives in a module of its own; the service calls it and is never broken by it.
site = os.path.join(os.environ["HOME"], "site_console.py")
with open(site, "w") as f:
    f.write("seen = []\n"
            "def status_extra(api, s, w, pane, out):\n    out['plain'] = 'Editing the home page'; out['kit'] = api.APP\n"
            "def sent(api, target, text):\n    seen.append((target, text))\n"
            "def tick(api, s, w):\n    raise RuntimeError('a fault in the site module')\n")
c.SITE_MODULE = site
c._SITE.update(mod=None, tried=False)
out = {}
c._site("status_extra", "u-test", None, "", out)
c._site("sent", "@1", "hello")
import contextlib, io
with contextlib.redirect_stderr(io.StringIO()) as err:
    faulted = c._site("tick", "u-test", X)
ok = out == {"plain": "Editing the home page", "kit": c.APP} and c._SITE["mod"].seen == [("@1", "hello")] and faulted is None \
    and "a fault in the site module" in err.getvalue() and c._site("no_such_hook") is None
bad += not ok
print(("ok  " if ok else "FAIL"), "a console's own module adds to the status, hears of sent messages, and a fault in it stays in it")
ok = c._health_word({"status": "ok"}) == "ok" and c._health_word({"ok": True, "build": "b"}) == "ok" and c._health_word({"build": "b"}) == "unknown"
bad += not ok
print(("ok  " if ok else "FAIL"), "a site that says it is well either way reads as well")
# --- a question nobody answers (ADR 0021) ---
def fixture(name):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", name), encoding="utf-8") as f:
        return f.read()


HELPER_ASKS, OWN_ASKS = fixture("claude-2.1.322-helper-rm-check.txt"), fixture("claude-2.1.322-rm-check-countdown.txt")
h, o, plain = c._ask(HELPER_ASKS), c._ask(OWN_ASKS), c._ask(DIALOG)
ok = c._classify(HELPER_ASKS) == "needs-you" and h["approve"] and h["who"] == "general-purpose" and h["limit"] is None \
    and "could not be checked" in h["why"] and h["command"].startswith("cd /tmp/") and "rm -f $H/live" in h["command"] \
    and o["who"] == "" and 100 < o["limit"] <= 120 and "could not be checked" in o["why"] and "automatically block" not in o["why"] \
    and plain["command"] == "touch probe.txt" and plain["what"] == "Create empty probe.txt file" and plain["limit"] is None \
    and c._ask(cases["idle (prompt and status wording in its output)"]) is None
bad += not ok
print(("ok  " if ok else "FAIL"), "a question is read from its dialog: who asks, what would run, why, and Claude Code's own time limit")

st = {"saw_working": False, "notified": False, "idle_streak": 0}
notes = []
for act in ("idle", "idle", "needs-you", "needs-you", "idle", "working", "needs-you", "needs-you"):
    st, note = c.notifier_step(st, act)
    notes.append(note[0] if note else None)
ok = notes == [None, None, "Needs you", None, None, None, "Needs you", None]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a question is announced when it appears, once, even in a chat whose own turn ended long ago: {notes}")

answered, logged, shown = [], [], []
keep = (c.respond, c._keeper_log, c.ASK_WAIT)
c.respond = lambda target, decision, seen=None: answered.append((target, decision)) or shown.append(seen) or {"ok": True}
c._keeper_log = lambda s, conv, what: logged.append(what)
W = {"wid": "@7", "conv": "conv-7"}
c.ASK_WAIT = 180
c._ASKING.clear()
early = c.ask_step("u-test", W, "needs-you", HELPER_ASKS, now=1000)
still = c.ask_step("u-test", W, "needs-you", HELPER_ASKS, now=1179)
late = c.ask_step("u-test", W, "needs-you", HELPER_ASKS, now=1181)
own = [c.ask_step("u-test", {"wid": "@8", "conv": "c8"}, "needs-you", OWN_ASKS, now=t) for t in (1000, 5000)]
notyes = [c.ask_step("u-test", {"wid": "@9", "conv": "c9"}, "needs-you", cases["needs-you (a dialog that is not a yes/no)"], now=t) for t in (1000, 5000)]
c.ask_step("u-test", {"wid": "@6", "conv": "c6"}, "needs-you", HELPER_ASKS, now=1000)
c.ask_step("u-test", {"wid": "@6", "conv": "c6"}, "working", "", now=1100)
again = c.ask_step("u-test", {"wid": "@6", "conv": "c6"}, "needs-you", HELPER_ASKS, now=1200)
ok = early is None and still is None and late and late["who"] == "general-purpose" and answered == [("@7", "deny")] \
    and own == [None, None] and notyes == [None, None] and again is None and "unanswered for 181s" in logged[0]
bad += not ok
print(("ok  " if ok else "FAIL"), "a helper's question past its time is answered no, never yes; Claude Code's own countdown and other dialogs are left alone")
c.ASK_WAIT = 0
c._ASKING.clear()
del answered[:]
never = [c.ask_step("u-test", W, "needs-you", HELPER_ASKS, now=t) for t in (1000, 90000)]
ok = never == [None, None] and not answered
bad += not ok
print(("ok  " if ok else "FAIL"), "a console with no time limit set waits for its person")

c.ASK_WAIT = 180
words = c._ask_words(h)
ok = "general-purpose helper" in words and "could not be checked" in words and "no in 3 min" in words \
    and "no in 2 min" in c._ask_words(o) and "terminal view" in c._ask_words({"approve": False, "who": "", "what": "", "why": "", "limit": None})
bad += not ok
print(("ok  " if ok else "FAIL"), f"the notification says who asks, why, and when the answer becomes no: {words}")

keep2 = (c._current, c._live_activity, c._pane, c.send_text, c.queue_add)
typed, held = [], []
c._current = lambda s, wins=None: {"wid": "@7", "conv": "conv-7"}
c._live_activity = lambda t: {"activity": "needs-you"}
c._pane = lambda t, lines=0: HELPER_ASKS
c.send_text = lambda t, text, claim=None: typed.append(text) or {"ok": True}
c.queue_add = lambda s, text, conv=None: held.append(text) or {"ok": True, "id": "q", "queue": []}
c.queue_list = lambda s, conv=None: []
c._ASKING["@7"] = (c._ask_key(HELPER_ASKS), __import__("time").time() - 30)
yes = c.submit("u-test", "Okay.")
other = c.submit("u-test", "ok but use the other folder")
c._ASKING["@7"] = (c._ask_key(HELPER_ASKS), __import__("time").time())
fresh = c.submit("u-test", "ok")
ok = yes.get("state") == "answered" and answered == [("@7", "approve")] and shown[-1] == c._ask(HELPER_ASKS) and other.get("state") == "queued" and other.get("held") == "question" \
    and fresh.get("state") == "queued" and held == ["ok but use the other folder", "ok"] and not typed
bad += not ok
print(("ok  " if ok else "FAIL"), "a plain yes typed under a question that has been on the page answers it; anything else is held and says why")
c.respond, c._keeper_log, c.ASK_WAIT = keep
c._current, c._live_activity, c._pane, c.send_text, c.queue_add = keep2

sent = []
keep3 = (c._ntfy_cfg, c.NTFY_MIN)
import urllib.request
real_open = urllib.request.urlopen
urllib.request.urlopen = lambda req, timeout=0: sent.append((req.full_url, req.get_header("Title")))
c._ntfy_cfg = lambda: {"NTFY_URL": "https://ntfy.example/topic-1"}
c.NTFY_MIN = "high"
c._notify_owner("Done: a chat", "m", "default")
c._notify_owner("Needs you: a chat", "m", "high")
c._ntfy_cfg = lambda: {"NTFY_URL": "https://ntfy.example/", "NTFY_TOPIC": "t2"}
c.NTFY_MIN = ""
c._notify_owner("Done: a chat", "m", "default")
c._ntfy_cfg = lambda: {}
c._notify_owner("Needs you: a chat", "m", "high")
urllib.request.urlopen = real_open
c._ntfy_cfg, c.NTFY_MIN = keep3
ok = sent == [("https://ntfy.example/topic-1", "Needs you: a chat"), ("https://ntfy.example/t2", "Done: a chat")]
bad += not ok
print(("ok  " if ok else "FAIL"), f"ntfy takes an address with or without its topic, and a console can keep it for what needs its owner: {sent}")
# A notification that did not go out (the push service answered 500, the ntfy channel was away) used
# to be swallowed: nothing was kept of it and nothing was tried again. How each send went is in the
# line kept of it, and it is sent once more.
keep35 = (c._ntfy_cfg, c._push_send, c.NOTIFY_RETRY, c.NOTIFIED)
tried = {"ntfy": 0, "push": 0}
def _down_once(req, timeout=0):
    tried["ntfy"] += 1
    if tried["ntfy"] == 1:
        raise OSError("Connection refused to https://ntfy.example/topic-1")
def _fail_once(sub, payload, urgency="normal"):
    tried["push"] += 1
    return "failed" if tried["push"] == 1 else "ok"
urllib.request.urlopen, c._push_send, c.NOTIFY_RETRY = _down_once, _fail_once, 0
c._ntfy_cfg = lambda: {"NTFY_URL": "https://ntfy.example/topic-1"}
c.NOTIFIED = os.path.join(os.environ["HOME"], "notified-again.log")
c.notify("u-test", "Needs you: a chat", "It wants your OK.", "cccc-3333", "high", "high", "raising_hand")
for _ in range(60):
    if os.path.exists(c.NOTIFIED) and len(open(c.NOTIFIED, encoding="utf-8").readlines()) > 1:
        break
    time.sleep(0.05)
lines35 = [json.loads(x) for x in open(c.NOTIFIED, encoding="utf-8")]
urllib.request.urlopen = real_open
c._ntfy_cfg, c._push_send, c.NOTIFY_RETRY, c.NOTIFIED = keep35
ok = len(lines35) == 2 and (lines35[0]["browsers"], lines35[0]["push_failed"], lines35[0]["ntfy"]) == (0, 1, "failed: Connection refused to (the channel)") \
    and (lines35[1].get("again"), lines35[1]["browsers"], lines35[1]["push_failed"], lines35[1]["ntfy"]) == (True, 1, 0, "ok") and tried == {"ntfy": 2, "push": 2}
bad += not ok
print(("ok  " if ok else "FAIL"), f"a notification that failed to send is kept with why, and sent once more: {[(x.get('ntfy'), x.get('browsers'), x.get('push_failed')) for x in lines35]} {tried}")
# --- versions: the live one is marked, and Restore is counted from it ---
keepv = (c._publish_seq, c._site_health, c.FEATURES, c.UNDO_CMD)
c._publish_seq = lambda: [{"sha": "aaa", "summary": "first", "at": 1}, {"sha": "bbb", "summary": "second", "at": 2}, {"sha": "ccc", "summary": "third", "at": 3}]
c._site_health = lambda: ("ok", "build-ccc")
newest = [(v["sha"], v["current"], v["back"]) for v in c.versions()]
c._site_health = lambda: ("ok", "build-bbb")
undone = [(v["sha"], v["current"], v["back"]) for v in c.versions()]
c.UNDO_FORWARD = True
forward = [(v["sha"], v["current"], v["back"]) for v in c.versions()]
c.UNDO_FORWARD = False
c._site_health = lambda: ("unreachable", "")
blind = [(v["sha"], v["current"], v["back"]) for v in c.versions()]
c.FEATURES, c.UNDO_CMD = {"versions"}, ["true"]
zero = c.start_undo(0)
ok = newest == [("ccc", True, 0), ("bbb", False, 1), ("aaa", False, 2)] and undone == [("ccc", False, 0), ("bbb", True, 0), ("aaa", False, 1)] \
    and forward == [("ccc", False, -1), ("bbb", True, 0), ("aaa", False, 1)] and c.start_undo(-1).get("ok") is False and blind == newest and zero.get("ok") is False and not c._undo["running"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the version that is live is marked, Restore counts back from it, and 'none back' is refused: {undone} {zero}")
# Who pressed Restore is written down with whether it took: the operator's texts are read from it (ADR 0060).
c._site_health = lambda: ("ok", "build-ccc")
for cmd in ("true", "false"):
    c.UNDO_CMD = [cmd]
    c._undo["error"] = ""
    c.start_undo(1, "u-ann")
    for _ in range(100):
        if not c._undo["running"]:
            break
        time.sleep(0.05)
    time.sleep(0.1)
with open(os.path.join(c.LIVE_DIR, "undone.jsonl"), encoding="utf-8") as f:
    asked = [(o["who"], o["sha"], o["summary"], o["ok"]) for o in map(json.loads, f)]
ok = asked == [("u-ann", "bbb", "second", True), ("u-ann", "bbb", "second", False)] and c.undo_status()["error"] == "it was not put back"
bad += not ok
print(("ok  " if ok else "FAIL"), f"who pressed Restore is written down, and whether it took: {asked}")
c._publish_seq, c._site_health, c.FEATURES, c.UNDO_CMD = keepv
# A site with no /health/ (404) is asked at /healthz, so the version that is live is marked there too.
import io, urllib.error  # noqa: E401
def _only_healthz(req, timeout=0):  # noqa: E302
    if req.full_url.endswith("/health/"):
        raise urllib.error.HTTPError(req.full_url, 404, "not found", {}, None)
    return io.BytesIO(b"ok build-c27f6f0\n")
urllib.request.urlopen, keepu = _only_healthz, urllib.request.urlopen
said = c._site_health()
urllib.request.urlopen = keepu
ok = said == ("ok", "build-c27f6f0")
bad += not ok
print(("ok  " if ok else "FAIL"), f"a site that says its build at /healthz only is still read: {said}")

# --- a message is not typed into a chat that is still starting, nor twice ---
keeps = (c._tmux, c._pane, c._live_activity)
keys = []
class R:  # noqa: E701
    def __init__(self, out="", rc=0): self.stdout, self.returncode = out, rc
spec2 = importlib.util.spec_from_file_location("console_api_fresh", sys.argv[1])
c2 = importlib.util.module_from_spec(spec2)  # send_text itself: the tests above stand in for it
spec2.loader.exec_module(c2)
c2._tmux = lambda *a, **k: keys.append(a) or R("@5\n")
c2._live_activity = lambda t: {"activity": "idle"}
c2._pane = lambda t, lines=0: "\n\n"
c2._site = lambda *a: None
real_sleep, c2.time.sleep = c2.time.sleep, lambda x: None
c2._touch("@5", 30)
blank = c2.send_text("@5", "hello")
c2._pane = lambda t, lines=0: PROMPT + BOX
there = c2.send_text("@5", "hello")
c2.time.sleep = real_sleep
ok = blank == {"ok": False, "error": "starting"} and there.get("ok") and [k for k in keys if k[0] == "send-keys"][0][-1] == "hello"
bad += not ok
print(("ok  " if ok else "FAIL"), f"a chat this service has just started gets a message only once its input box is on screen: {blank}")
c._TOUCHED.clear()
typed2 = []
c.send_text = lambda t, text, claim=None: typed2.append(text) or {"ok": True}
c._q_save("u-test", [{"id": "q1", "text": "held one", "at": 1, "conv": "conv-x", "sending": __import__("time").time()}])
st2 = {"idle_streak": 5, "waiting_since": 0.0}
c.dispatch_step("u-test", {"wid": "@5", "conv": "conv-x", "active": True}, st2)
ok = typed2 == [] and len(c._q_load("u-test")) == 1
bad += not ok
print(("ok  " if ok else "FAIL"), "a held message that 'Send now' is typing this moment is not typed by the queue as well")
c._q_save("u-test", [])
c._tmux, c._pane, c._live_activity = keeps

# --- a removal tells the truth about the message, and is kept to (ADR 0074) ---
# send_text itself (c2), with tmux stood in for. On 2026-12-23 a × on a message its chat was taking
# said "Removed" and the message was answered all the same.
c2.LIVE_DIR = c.LIVE_DIR
keepr = (c2._bypass_notice, c2._tmux)
said, keys[:] = {}, []
c2.time.sleep = lambda x: None
c2._bypass_notice = lambda pane: bool(said.setdefault("checks", c2.queue_remove("u-test", "r1"))) and False  # the × lands while the send is checked
c2._q_save("u-test", [{"id": "r1", "text": "take this back", "at": 1, "conv": "conv-r"}])
c2.dispatch_step("u-test", {"wid": "@5", "conv": "conv-r", "active": True}, {"idle_streak": 5, "waiting_since": 0.0})
early = [k for k in keys if "take this back" in k]
c2._bypass_notice = keepr[0]


def tmux_then_x(*a, **k):  # the × lands while the keys go in
    keys.append(a)
    if a[0] == "send-keys" and "-l" in a:
        said.setdefault("typing", c2.queue_remove("u-test", "r2"))
    return R("@5\n")


c2._tmux = tmux_then_x
c2._q_save("u-test", [{"id": "r2", "text": "too late now", "at": 1, "conv": "conv-r"}])
c2.dispatch_step("u-test", {"wid": "@5", "conv": "conv-r", "active": True}, {"idle_streak": 5, "waiting_since": 0.0})
after = c2.queue_remove("u-test", "r2")
c2._bypass_notice, c2._tmux = keepr
c2.time.sleep = real_sleep
ok = said["checks"].get("ok") is True and not early and said["typing"].get("ok") is False and said["typing"].get("error") == "sending" \
    and any("too late now" in k for k in keys) and after.get("ok") is False and after.get("error") == "sent" and c2._q_load("u-test") == []
bad += not ok
print(("ok  " if ok else "FAIL"), f"a removal while a held message's send is checked keeps it out of the chat; one while its keys go in is refused; one after says it was sent: {said}, {after}")

# --- a chat he stopped holds what was queued before the stop and takes what he writes after (ADR 0074) ---
keeps3 = (c.send_text, c._live_activity, c._pane, c._window_for)
typed3 = []
c.send_text = lambda t, text, claim=None: typed3.append(text) or {"ok": True}
c._live_activity = lambda t: {"activity": "idle"}
c._pane = lambda t, lines=0: PROMPT + BOX
stopped_w = {"wid": "@6", "conv": "conv-s", "active": True, "stopped": 200}
c._window_for = lambda s, conv: stopped_w
c._q_save("u-test", [{"id": "s1", "text": "queued before the stop", "at": 100, "conv": "conv-s"}])
st3 = {"idle_streak": 0, "waiting_since": 0.0}
for _ in range(4):
    c.dispatch_step("u-test", stopped_w, st3)
held = list(typed3)
direct = c.submit("u-test", "written after the stop", conv="conv-s")
c._q_save("u-test", c._q_load("u-test") + [{"id": "s2", "text": "queued after the stop", "at": 300, "conv": "conv-s"}])
st3 = {"idle_streak": 0, "waiting_since": 0.0}
for _ in range(3):
    c.dispatch_step("u-test", stopped_w, st3)
c.send_text = lambda t, text, claim=None: {"ok": False, "error": "starting"}
c._window_for = lambda s, conv: {"wid": "@7", "conv": "conv-t", "active": False}
starting = c.submit("u-test", "first words to a new chat", conv="conv-t")
ok = held == [] and direct.get("state") == "sent" and typed3 == ["written after the stop", "queued after the stop"] \
    and [i["id"] for i in c._q_load("u-test") if i["conv"] == "conv-s"] == ["s1"] and starting.get("state") == "queued" and starting.get("held") == "starting"
bad += not ok
print(("ok  " if ok else "FAIL"), "a stopped chat holds what was queued before the stop and takes what is written after; a message held while its chat starts says so: "
      f"{typed3}, {direct.get('state')}, {starting.get('held')}")
c._q_save("u-test", [])
c.send_text, c._live_activity, c._pane, c._window_for = keeps3

# --- a new sign-in to Claude reaches idle chats; "sign out every device" reaches notifications ---
keepl = (c._tok_now, c._window_tok, c._live_activity, c._open_tail, c._has_jobs, c._restart_chat, c._pinned)
moved = []
c._pinned = lambda wid: False
c._tok_now = lambda: "newnewnewnew"
c._window_tok = lambda wid: {"@1": "oldoldoldold", "@2": "newnewnewnew", "@3": "oldoldoldold", "@4": "", "@6": "oldoldoldold"}[wid]
c._live_activity = lambda wid: {"activity": "working" if wid == "@3" else "idle", "helpers": {"agents": 0, "shells": 1 if wid == "@6" else 0}}
c._open_tail = lambda conv: False
c._has_jobs = lambda wid: False
c._restart_chat = lambda w, really=False: moved.append(w["wid"]) or True
c._MOVING.clear()
wins = [{"wid": f"@{i}", "conv": f"conv-{i}", "active": False} for i in (1, 2, 3, 4, 6)]
first_look = [c.login_step("u-test", w) for w in wins]
second_look = [c.login_step("u-test", w) for w in wins]
ok = first_look == [False] * 5 and second_look == [True, False, False, False, False] and moved == ["@1"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"only an idle chat on an old sign-in, with nothing of its own running, is started again, on the second look: {moved}")
c._tok_now, c._window_tok, c._live_activity, c._open_tail, c._has_jobs, c._restart_chat, c._pinned = keepl

mark = os.path.join(c.LIVE_DIR, "known-gen")
keepm = (c.SIGNOUT_MARK, c._admin_sessions)
c._admin_sessions = lambda: ["u-test"]
c._subs_save("u-test", [{"endpoint": "https://a", "keys": {}, "added": 100}, {"endpoint": "https://b", "keys": {}, "added": 9999999999}])
c.SIGNOUT_MARK = mark
none_yet = c.signout_step()
with open(mark, "w") as f:
    f.write("1")
dropped = c.signout_step()
ok = none_yet == 0 and dropped == 1 and [x["endpoint"] for x in c._subs("u-test")] == ["https://b"] and c.signout_step() == 0
bad += not ok
print(("ok  " if ok else "FAIL"), "signing out everywhere drops the notifications subscribed to before it, and only those")
c.SIGNOUT_MARK, c._admin_sessions = keepm

# --- how much of the week is left (ADR 0033) ---
# EVENT is what `claude -p --output-format stream-json` printed on the operator's box on 2026-12-18:
# 36% of the week used, 73% of Fable's.
EVENT = fixture("claude-2.1.322-rate-limit-event.jsonl")
WEEK_ENDS = 1797890400
got = c._usage_parse(EVENT)
ok = got == {"week": {"used": 0.36, "resets": WEEK_ENDS}, "fable": {"used": 0.73, "resets": WEEK_ENDS}}
bad += not ok
print(("ok  " if ok else "FAIL"), f"the week and Fable's week are read from the rate-limit event of a real answer: {got}")
REFUSED = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": WEEK_ENDS, "rateLimitType": "seven_day_overage_included",
                                                                        "unifiedWindows": {"seven_day": {"utilization": 0.81, "resetsAt": WEEK_ENDS}}}})
NOT_ONE = "\n".join(['{"type":"result","result":"a \\"rate_limit_event\\" is what it is called"}', '"rate_limit_event"', '{"type":"rate_limit_event","rate_limit_info":7}',
                     '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"seven_day":{"utilization":"0.5"},"five_hour":{"utilization":true}}}}', "not json"])
got = (c._usage_parse(REFUSED), c._usage_parse(NOT_ONE), c._usage_parse(""), c._usage_parse(None))
ok = got == ({"week": {"used": 0.81, "resets": WEEK_ENDS}, "fable": {"used": 1.0, "resets": WEEK_ENDS}}, {}, {}, {})
bad += not ok
print(("ok  " if ok else "FAIL"), f"a window the answer was refused for is used up, and lines that only look like the event give nothing: {got}")

keepu = (c._one_word, c.USAGE_FILE, c.FEATURES, c.model_now, dict(c._METER), os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), c.MODEL, c.FALLBACK)
# The pair the live service runs with, whatever shell this is started from: Opus, with Fable to stand in.
c.MODEL, c.FALLBACK = "claude-opus-5-6", "claude-fable-5-2"
c.USAGE_FILE = os.path.join(c.LIVE_DIR, "usage-test.json")
asked = []


class Said:
    def __init__(self, text):
        self.stdout, self.returncode = text, 0


says = {"now": EVENT}
c._one_word = lambda model, *more: asked.append((model, more)) or (Said(says["now"]) if says["now"] is not None else None)
c.model_now = lambda: "claude-fable-5-2"
os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "first-sign-in"
c._METER.update(tried=0.0, held=None, ok=True)
T = WEEK_ENDS - 3 * 86400
nobody = c.usage_step(0, T)
first = c.usage_step(c.USAGE_EVERY, T)
sent = c.usage_now(T)
again = [c.usage_step(c.USAGE_EVERY, T + 60), c.usage_step(c.USAGE_EVERY, T + c.USAGE_EVERY - 1)]
ok = not nobody and first and not any(again) and len(asked) == 1 and asked[0] == ("claude-fable-5-2", ("--output-format", "stream-json", "--verbose")) \
    and sent == {"every": c.USAGE_LIVE, "windows": [{"key": "week", "left": 64, "resets": WEEK_ENDS, "at": T}, {"key": "fable", "left": 27, "resets": WEEK_ENDS, "at": T}]}
bad += not ok
print(("ok  " if ok else "FAIL"), f"a reading is taken only when somebody would see it, and not again inside ten minutes: {sent} after {len(asked)} request(s)")

# Chats on the other model: the reading is still asked of Fable (an answer from the other speaks of the
# week alone). Should one speak of the week alone all the same, Fable's last figure stays.
says["now"] = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": {"seven_day": {"utilization": 0.4, "resetsAt": WEEK_ENDS}}}})
c.model_now = lambda: "claude-opus-5-5"
T2 = T + c.USAGE_EVERY + 5
took = c.usage_step(c.USAGE_EVERY, T2)
sent = c.usage_now(T2)["windows"]
ok = took and asked[-1][0] == c.FALLBACK and [(w["key"], w["left"], w["at"]) for w in sent] == [("week", 60, T2), ("fable", 27, T)]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a window the answer does not speak of keeps its last figure and the time it was read: {sent}")

# A request that fails changes nothing, and is not made again for ten minutes.
says["now"] = None
T3 = T2 + c.USAGE_EVERY + 5
n = len(asked)
failed = [c.usage_step(c.USAGE_EVERY, T3), c.usage_step(c.USAGE_EVERY, T3 + 30)]
ok = failed == [False, False] and len(asked) == n + 1 and [w["left"] for w in c.usage_now(T3)["windows"]] == [60, 27]
bad += not ok
print(("ok  " if ok else "FAIL"), "a reading that fails leaves what was held, and is not asked for again at once")

# The operator swaps sign-ins while a reading is being made (2026-12-23: the rings showed nov15's spent
# Fable under dec17-evening): an answer from before the swap is not kept under the new sign-in's mark.
said_before = c._one_word
c._one_word = lambda model, *more: os.environ.update(CLAUDE_CODE_OAUTH_TOKEN="second-sign-in") or Said(EVENT)
c._METER.update(tried=0.0)
T3b = T3 + c.USAGE_EVERY + 5
mid_swap = c.usage_step(c.USAGE_EVERY, T3b)
with open(c.USAGE_FILE, encoding="utf-8") as f:
    kept = json.load(f)
c._one_word = said_before
os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "first-sign-in"
c._METER.update(held=None)
ok = not mid_swap and kept["tok"] == c._tok_hash("first-sign-in") and kept["windows"]["week"]["used"] == 0.4
bad += not ok
print(("ok  " if ok else "FAIL"), f"a reading made across a swap of sign-ins is dropped, not labelled with the new one: {mid_swap} {kept['windows']}")

# A restart of the service reads the file and asks nothing; another sign-in's figures are not this one's.
c._METER.update(tried=0.0, held=None)
n = len(asked)
after_restart = (c.usage_step(c.USAGE_EVERY, T2 + 30), [w["left"] for w in c.usage_now(T2 + 30)["windows"]])
os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "second-sign-in"
c._METER.update(tried=0.0, held=None)
other = c.usage_now(T2 + 30)["windows"]
with open(c.USAGE_FILE, encoding="utf-8") as f:
    on_disk = f.read()
ok = after_restart == (False, [60, 27]) and len(asked) == n and other == [] and "first-sign-in" not in on_disk and "sign-in" not in on_disk
bad += not ok
print(("ok  " if ok else "FAIL"), f"the reading outlives a restart without a request, holds no token, and is not shown for another sign-in: {after_restart} {other}")

# The week has started again since the reading: its figures are of the week before.
os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "first-sign-in"
c._METER.update(tried=0.0, held=None)
says["now"] = EVENT.replace(str(WEEK_ENDS), str(WEEK_ENDS + 7 * 86400)).replace("0.36", "0.02").replace("0.73", "0.05")
n = len(asked)
stale = c.usage_now(WEEK_ENDS + 5)["windows"]
took = c.usage_step(c.USAGE_EVERY, WEEK_ENDS + 5)
ok = stale == [] and took and len(asked) == n + 1 and [w["left"] for w in c.usage_now(WEEK_ENDS + 6)["windows"]] == [98, 95]
bad += not ok
print(("ok  " if ok else "FAIL"), "figures of a week that has ended are not shown, and a new reading is taken")

# A reading that failed just before the service was restarted is not asked for again by the new one.
says["now"] = None
T4 = WEEK_ENDS + 5 + c.USAGE_EVERY + 5
n = len(asked)
tried_once = c.usage_step(c.USAGE_EVERY, T4)
c._METER.update(tried=0.0, held=None)
after = (c.usage_step(c.USAGE_EVERY, T4 + 20), len(asked) - n)
later = (c.usage_step(c.USAGE_EVERY, T4 + c.USAGE_EVERY + 1), len(asked) - n)
ok = not tried_once and after == (False, 1) and later == (False, 2)
bad += not ok
print(("ok  " if ok else "FAIL"), f"a reading that failed is not asked for again by a service restarted a moment later, and is after ten minutes: {later}")

# A page in view: a reading a minute, not one every ten (Zac, 2026-12-18: "the usage meter doesn't
# update in realtime"), never two inside the minute, and after one that failed none for ten minutes.
says["now"] = EVENT.replace(str(WEEK_ENDS), str(WEEK_ENDS + 7 * 86400))
T5 = T4 + 3 * c.USAGE_EVERY
n = len(asked)
live = [c.usage_step(c.USAGE_LIVE, T5), c.usage_step(c.USAGE_LIVE, T5 + 5), c.usage_step(c.USAGE_LIVE, T5 + c.USAGE_LIVE - 1),
        c.usage_step(c.USAGE_LIVE, T5 + c.USAGE_LIVE + 1), c.usage_step(c.USAGE_EVERY, T5 + 2 * c.USAGE_LIVE + 5)]
took = len(asked) - n
says["now"] = None
T6 = T5 + 3 * c.USAGE_LIVE
failing = [c.usage_step(c.USAGE_LIVE, T6), c.usage_step(c.USAGE_LIVE, T6 + c.USAGE_LIVE + 1), c.usage_step(c.USAGE_LIVE, T6 + c.USAGE_EVERY - 1)]
c._METER.update(tried=0.0, held=None, ok=True)
failing.append(c.usage_step(c.USAGE_LIVE, T6 + c.USAGE_EVERY - 1))
after_failed = len(asked) - n - took
ok = live == [True, False, False, True, False] and took == 2 and failing == [False] * 4 and after_failed == 1
bad += not ok
print(("ok  " if ok else "FAIL"), f"with a page in view a reading is taken every minute and never two inside it, and one that failed is not tried again for ten: {live} {took} {after_failed}")

# A file that was damaged is an empty reading. It used to be able to fault every status the page asks for.
tok = c._tok_hash("first-sign-in")
for what, text in (("not JSON", "{"), ("a list", "[1]"), ("windows a list", json.dumps({"tok": tok, "windows": [1]})),
                   ("a window that is a number", json.dumps({"tok": tok, "windows": {"week": 3}})),
                   ("words for numbers", json.dumps({"tok": tok, "windows": {"week": {"used": "0.5", "resets": "soon", "at": None}}})),
                   ("NaN and infinity", '{"tok": "%s", "tried": NaN, "windows": {"week": {"used": NaN, "resets": Infinity}, "fable": {"used": 0.5, "resets": Infinity, "at": NaN}}}' % tok),
                   ("a figure past what it can be", json.dumps({"tok": tok, "windows": {"week": {"used": 7, "resets": -5, "at": True}, "other": {"used": 0.1}}}))):
    with open(c.USAGE_FILE, "w", encoding="utf-8") as f:
        f.write(text)
    c._METER.update(tried=0.0, held=None)
    try:
        got = c.usage_now(T4)["windows"]
        json.dumps(got, allow_nan=False)
        fine = all(type(w["left"]) is int and 0 <= w["left"] <= 100 and type(w["resets"]) is int and type(w["at"]) is int and w["key"] in ("week", "fable") for w in got)
    except Exception as e:  # noqa: BLE001
        got, fine = repr(e), False
    bad += not fine
    print(("ok  " if fine else "FAIL"), f"a usage file that holds {what} is read without a fault: {got}")
got = c._usage_parse('{"type":"rate_limit_event","rate_limit_info":{"resetsAt":Infinity,"status":"rejected","rateLimitType":"seven_day","unifiedWindows":{"seven_day_overage_included":{"utilization":NaN},"five_hour":{"utilization":3,"resetsAt":Infinity}}}}')
ok = got == {"week": {"used": 1.0, "resets": 0}, "session": {"used": 1.0, "resets": 0}}
bad += not ok
print(("ok  " if ok else "FAIL"), f"an answer with numbers that are not numbers is read without a fault: {got}")

c._SEEN.clear()
keepk = dict(c._KEEPER)
c._KEEPER.clear()
# What starts a reading is a chat's step, not a clock (Zac, 2026-12-18: "can't the usage counts ride
# the messages that are already coming in? why is it on a timer"). The reading held is of time 900.
with open(c.USAGE_FILE, "w", encoding="utf-8") as f:
    json.dump({"tok": tok, "windows": {"week": {"used": 0.3, "resets": 0, "at": 900}}}, f)
c._METER.update(tried=0.0, held=None, ok=True)
quiet = c._usage_wanted(1000.0)
c._SEEN["u-test"] = 950.0
seen = c._usage_wanted(1000.0), c._usage_wanted(1100.0)
seen = (seen[0] == c.USAGE_EVERY, bool(seen[1]))
c._KEEPER["conv-0"] = {"worked": 880.0}
before_reading = c._usage_wanted(1000.0)
c._KEEPER["conv-0"] = {"worked": 960.0}
since_reading = c._usage_wanted(1000.0)
c._KEEPER.clear()
c._SEEN.clear()
# A chat the keeper gave up on days ago (still marked as seen at work) is nobody looking.
c._KEEPER["conv-1"] = {"saw": True, "state": "gave-up", "worked": 100.0}
given_up = c._usage_wanted(1000.0)
keepla = c._live_activity
c._live_activity = lambda wid: {"activity": "working", "doing": "", "helpers": {"agents": 0, "shells": 0}}
c.keeper_step("u-test", {"wid": "@1", "conv": "conv-1", "active": True}, c._KEEPER["conv-1"], now=990.0)
c._live_activity = keepla
working = c._usage_wanted(1000.0) == c.USAGE_LIVE, bool(c._usage_wanted(1100.0))
# A chat whose own turn is over while its helper works is spending usage too.
c._KEEPER.clear()
c._KEEPER["conv-2"] = {}
c._live_activity = lambda wid: {"activity": "needs-you", "doing": "", "helpers": {"agents": 1, "shells": 0}}
c.keeper_step("u-test", {"wid": "@2", "conv": "conv-2", "active": True}, c._KEEPER["conv-2"], now=995.0)
c._live_activity = keepla
c._SEEN["u-test"] = 995.0
helper = c._usage_wanted(1000.0)
c._SEEN.clear()
c._KEEPER.clear()
c._KEEPER.update(keepk)
ok = not quiet and seen == (True, False) and before_reading == c.USAGE_EVERY and since_reading == c.USAGE_LIVE and c.USAGE_LIVE <= 30 \
    and not given_up and working == (True, False) and helper == c.USAGE_LIVE
bad += not ok
print(("ok  " if ok else "FAIL"), f"a reading follows a chat's (or its helper's) work within half a minute, page or no page; with a page and no work ten minutes apart; none for a chat given up on: {seen} {before_reading} {since_reading} {helper}")

keeps = (c._site_health, c._windows, c._pane, c._read, c._sidecar, c._subs)
c._site_health, c._windows, c._sidecar, c._subs = (lambda: ("ok", "b1")), (lambda s: []), (lambda s: ""), (lambda s: [])
c._pane = lambda *a, **k: ""
c._read = lambda *a, **k: dict(c._closed())
c.FEATURES = set()
without = "usage" in c.status("u-test")
c.FEATURES = {"usage"}
with open(c.USAGE_FILE, "w", encoding="utf-8") as f:
    json.dump({"tok": tok, "windows": {k: {"used": u, "resets": int(time.time()) + 86400, "at": int(time.time())} for k, u in (("week", 0.36), ("fable", 0.73))}}, f)
c._METER.update(tried=0.0, held=None)
with_it = c.status("u-test").get("usage")
ok = not without and bool(with_it) and [(w["key"], w["left"]) for w in with_it["windows"]] == [("week", 64), ("fable", 27)]
bad += not ok
print(("ok  " if ok else "FAIL"), f"only a console that has the meter is sent the figures: {with_it}")
# A service that holds no sign-in itself (ADR 0071) knows the one in force from live/signin, its kind
# and mark: the reading held is that sign-in's, and the page is told which kind the chats are on.
note = os.path.join(c.LIVE_DIR, "signin")
with open(note, "w", encoding="utf-8") as f:
    f.write('{"kind": "key", "mark": "%s", "at": 1}\n' % tok)
os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "held-by-nobody-now"
c._METER.update(tried=0.0, held=None)
st = c.status("u-test")
noted = (c._tok_now(), st.get("signin_kind"), [w["key"] for w in (st.get("usage") or {}).get("windows", [])])
os.remove(note)
c._METER.update(tried=0.0, held=None)
st = c.status("u-test")
unnoted = (c._tok_now(), st.get("signin_kind"), (st.get("usage") or {}).get("windows"), "held-by-nobody" in json.dumps(st))
os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "first-sign-in"
c._METER.update(tried=0.0, held=None)
ok = noted == (tok, "key", ["week", "fable"]) and unnoted == (c._tok_hash("held-by-nobody-now"), "plan", [], False)
bad += not ok
print(("ok  " if ok else "FAIL"), f"live/signin names the sign-in in force, its reading and its kind, and without it the service's own stands: {noted} {unnoted}")
c._site_health, c._windows, c._pane, c._read, c._sidecar, c._subs = keeps
c._one_word, c.USAGE_FILE, c.FEATURES, c.model_now = keepu[:4]
c._METER.clear()
c._METER.update(keepu[4])
if keepu[5] is None:
    os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
else:
    os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = keepu[5]
c.MODEL, c.FALLBACK = keepu[6:]

# A service that holds no sign-in itself (ADR 0071) asks through the switch: the words on standard
# input (sudo writes a command line whole to the system log), the instructions in a file, a reading
# as Claude Code's own lines. One that holds a sign-in asks as it always has.
keepr = (c.LOGIN_SWITCH, c.subprocess.run, os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("CLAUDE_BIN"))
ran = []


class Ran:
    def __init__(self, out):
        self.stdout, self.stderr, self.returncode = out, "", 0


def asked_of(cmd, **kw):
    told = ""
    if "--system" in cmd:
        with open(cmd[cmd.index("--system") + 1], encoding="utf-8") as f:
            told = f.read()
    ran.append((list(cmd), kw.get("input"), told))
    return Ran("Header fix" if told else "READY")


c.LOGIN_SWITCH, c.subprocess.run = ["sudo", "-n", "/srv/ctl/login-switch.sh", "--agent", "someone"], asked_of
os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ["CLAUDE_BIN"] = "/nowhere/stand-in-claude"
try:
    named = real_asks["name"]({"first": "fix the header on the private page", "ask": "", "answer": ""})
    real_asks["note"]("fix the header on the private page", "It is fixed.")
    answered = c._answers("claude-fable-5-2")
    c._one_word("claude-fable-5-2", "--output-format", "stream-json", "--verbose")
    switched = [(cmd[len(c.LOGIN_SWITCH):], given, told) for cmd, given, told in ran]
    ran.clear()
    os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "held-here"
    c._one_word("claude-fable-5-2")
    held_still_switched = ran[0][0][len(c.LOGIN_SWITCH):][:2] if ran else []
    ran.clear()
    c.LOGIN_SWITCH = []
    c._one_word("claude-fable-5-2")
    direct = ran[0][0] if ran else []
finally:
    c.LOGIN_SWITCH, c.subprocess.run = keepr[:2]
    for k, v in zip(("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_BIN"), keepr[2:]):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
shapes = [s[0][:2] + [a for a in s[0][2:] if a.startswith("--")] for s in switched]
mine = os.environ.get("CC_MODEL") or "claude-fable-5-2"
ok = named == "Header fix" and answered and shapes == [["ask", mine, "--system"]] * 2 + [["ask", "claude-fable-5-2"], ["ask", "claude-fable-5-2", "--stream"]] \
    and [s[2] for s in switched] == [c._TITLE_ASK, c._NOTE_ASK, "", ""] and all("private page" in s[1] and "private page" not in " ".join(s[0]) for s in switched[:2]) \
    and switched[2][1] == "Reply with the single word READY." and held_still_switched == ["ask", "claude-fable-5-2"] and direct[:2] == ["/nowhere/stand-in-claude", "-p"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the service asks through the switch, the words on standard input and the instructions in a file, even holding a sign-in of its own (it is stale after a swap, ADR 0073); with no switch it asks itself: {shapes} {held_still_switched} {direct[:2]}")

# --- every kept sign-in's week (ADR 0033, amendment) ---
# SIGNINS is what `login-switch.sh usage` printed on the operator's box on 2026-12-18, an hour after
# the sign-in in force ran out of Fable and nothing moved: two refused for lack of Fable, in two
# different sets of words, and one that answered. Names and ids are made neutral.
SIGNINS = fixture("claude-2.1.322-signins-usage.txt")
got = c._signins_parse(SIGNINS)
ok = [(e["name"], e["in_force"], e["answer"], e["windows"].get("fable"), e["windows"].get("week")) for e in got] == [
    ("first", False, "out", {"used": 1.0, "resets": 1797890400}, {"used": 0.5, "resets": 1797890400}),
    ("second", True, "ok", {"used": 0.64, "resets": 1797703200}, {"used": 0.33, "resets": 1797703200}),
    ("third", False, "out", {"used": 1.0, "resets": 1797717600}, {"used": 0.69, "resets": 1797717600})]
bad += not ok
print(("ok  " if ok else "FAIL"), f"each sign-in's week is read from a real reading of three, two of them refused for lack of Fable: {got}")
UNSEEN = "\n".join(["== a in-force", '{"api_error_status":429,"is_error":true,"result":"Words about a limit that nobody has seen before.","type":"result"}',
                    "== b standby", '{"api_error_status":401,"is_error":true,"result":"Something about a key.","type":"result"}',
                    "== c standby", "not json", '{"type":"result","is_error":true,"result":"it stopped"}', "== d standby",
                    "== Bad;name standby", '{"type":"result","is_error":false,"result":"READY"}', "stray line"])
got = [(e["name"], e["answer"]) for e in c._signins_parse(UNSEEN)]
ok = got == [("a", "out"), ("b", "broken"), ("c", "none"), ("d", "none")] and c._signins_parse("") == [] and c._signins_parse(None) == []
bad += not ok
print(("ok  " if ok else "FAIL"), f"a refusal is told by its code, whatever its words; a name that is not a name is not taken: {got}")

keepg = (c.SIGNINS_FILE, c.LOGIN_SWITCH, c.FEATURES, c.subprocess.run, c.login_now, c.USAGE_FILE, dict(c._METER), c._keeper_log)
c.SIGNINS_FILE = os.path.join(c.LIVE_DIR, "usage-signins-test.json")
c.USAGE_FILE = os.path.join(c.LIVE_DIR, "usage-test-2.json")
c._METER.update(tried=0.0, held=None)
c._SIGNINS.update(asked=0.0, busy=False, held=None)
ran, logged = [], []
printed = {"out": SIGNINS, "rc": 0}


class _Ran:
    def __init__(self, rc, out):
        self.returncode, self.stdout, self.stderr = rc, out, ""


def _switch_run(cmd, **kw):
    ran.append(list(cmd))
    return _Ran(printed["rc"], printed["out"])


c.subprocess.run = _switch_run
c.login_now = lambda: {"name": "second", "place": 2, "of": 3, "why": "chosen"}
c._keeper_log = lambda s, conv, what: logged.append(what)
T = 1797650000.0
c.FEATURES, c.LOGIN_SWITCH = {"usage"}, []
none = (c.signins_read(T), c.signin_use("u-test", "first"))
c.FEATURES, c.LOGIN_SWITCH = set(), ["switch"]
off = (c.signins_read(T), c.signin_use("u-test", "first"))
ok = none == (False, {"ok": False, "error": "no-switch"}) and off == none and not ran
bad += not ok
print(("ok  " if ok else "FAIL"), "a console without the meter, or with one sign-in and no switch, reads and moves nothing")
c.FEATURES = {"usage"}
empty = c.signins_now(T)
took = c._signins_take(T)
sent = c.signins_now(T)
ok = empty["signins"] == [] and empty["can_use"] and took and ran == [["switch", "--wait", "30", "usage", c.MODEL]] and sent["at"] == int(T) and not sent["reading"] and sent["signins"] == [
    {"name": "first", "in_force": False, "answer": "out", "at": int(T), "windows": [{"key": "week", "left": 50, "resets": 1797890400}, {"key": "fable", "left": 0, "resets": 1797890400}]},
    {"name": "second", "in_force": True, "answer": "ok", "at": int(T), "windows": [{"key": "week", "left": 67, "resets": 1797703200}, {"key": "fable", "left": 36, "resets": 1797703200}]},
    {"name": "third", "in_force": False, "answer": "out", "at": int(T), "windows": [{"key": "week", "left": 31, "resets": 1797717600}, {"key": "fable", "left": 0, "resets": 1797717600}]}]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the sheet is sent every sign-in in order with what is left of each: {sent}")
fresh = c.signins_read(T + c.SIGNINS_EVERY - 1)
c._SIGNINS["busy"] = True
busy = (c.signins_read(T + 10 * c.SIGNINS_EVERY), c.signins_now(T)["reading"])
c._SIGNINS["busy"] = False
ok = not fresh and busy == (False, True) and len(ran) == 1
bad += not ok
print(("ok  " if ok else "FAIL"), "a sheet left open does not ask again while a reading is fresh, or while one is being taken")
c._SIGNINS.update(asked=0.0, held=None)
after_restart = (c.signins_read(T + 30), [e["name"] for e in c.signins_now(T + 30)["signins"]])
ok = after_restart == (False, ["first", "second", "third"]) and len(ran) == 1
bad += not ok
print(("ok  " if ok else "FAIL"), "a restart of the service keeps the readings and asks for none")
# The rings' own reading of the sign-in in force is newer: its figures are the ones shown for it.
with open(c.USAGE_FILE, "w", encoding="utf-8") as f:
    json.dump({"tok": c._tok_hash(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")), "windows": {"fable": {"used": 0.9, "resets": 1797703200, "at": int(T) + 300}}}, f)
c._METER.update(tried=0.0, held=None)
rows = {e["name"]: e for e in c.signins_now(T + 400)["signins"]}
ok = [w["left"] for w in rows["second"]["windows"]] == [67, 10] and rows["second"]["at"] == int(T) + 300 and [w["left"] for w in rows["first"]["windows"]] == [50, 0]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the sign-in in force shows the newer of its two readings: {rows['second']}")
# The operator moved to another on the page: the list follows what is in force now, not the reading.
c.login_now = lambda: {"name": "third", "place": 3, "of": 3, "why": "chosen", "at": int(T) + 350}
moved = [(e["name"], e["in_force"]) for e in c.signins_now(T + 400)["signins"]]
# A sign-in put into the file by hand leaves the note naming the one before: the reading, which
# looked at the file itself and is the newer of the two, is then the one believed.
c.login_now = lambda: {"name": "third", "place": 3, "of": 3, "why": "chosen", "at": int(T) - 900}
by_hand = [(e["name"], e["in_force"]) for e in c.signins_now(T + 400)["signins"]]
c.login_now = lambda: {"name": "second", "place": 2, "of": 3, "why": "chosen"}
ok = moved == [("first", False), ("second", False), ("third", True)] and by_hand == [("first", False), ("second", True), ("third", False)]
bad += not ok
print(("ok  " if ok else "FAIL"), f"which sign-in is in use is the newer word of the two, the switch's note of a move or the reading: {moved} {by_hand}")
# One sign-in gives nothing this time (no answer at all), one is no longer kept, one week has ended.
printed["out"] = "== first standby\n== second in-force\n" + SIGNINS.split("== second in-force\n")[1].split("== third")[0]
T5 = 1797703200 + 60.0
c._signins_take(T5)
rows = {e["name"]: e for e in c.signins_now(T5)["signins"]}
ok = sorted(rows) == ["first", "second"] and rows["first"]["answer"] == "none" and rows["first"]["at"] == int(T) and [w["left"] for w in rows["first"]["windows"]] == [50, 0] \
    and rows["second"]["at"] == int(T5) and [w["left"] for w in rows["second"]["windows"]] == []
bad += not ok
print(("ok  " if ok else "FAIL"), f"a sign-in that gave nothing keeps its last figures, one no longer kept goes, and a week that has ended is not shown: {rows}")
printed.update(out="", rc=1)
held = c.signins_now(T5)["signins"]
failed = (c._signins_take(T5 + 500), c.signins_now(T5)["signins"] == held, c._SIGNINS["busy"])
# One that goes wrong in a way nobody foresaw must not leave "a reading is being taken" standing:
# no other would ever be taken, and the sheet would say "reading" until the service was restarted.
keepp, c._signins_parse = c._signins_parse, lambda text: 1 / 0
printed.update(out="== first standby\n", rc=0)
c._SIGNINS["busy"] = True
broke = (c._signins_take(T5 + 600), c._SIGNINS["busy"], c.signins_now(T5)["signins"] == held)
c._signins_parse = keepp
printed.update(out="", rc=1)
ok = failed == (False, True, False) and broke == (False, False, True)
bad += not ok
print(("ok  " if ok else "FAIL"), f"a reading that fails, in any way, changes nothing that was held and does not stand in the way of the next: {failed} {broke}")
# Putting one in force from the page: only a kept sign-in's name ever reaches the switch.
n = len(ran)
printed.update(out="first\n", rc=0)
refused = [c.signin_use("u-test", x) for x in ("", "third", "first; rm -rf /", "--note", None, ["first"])]
used = c.signin_use("u-test", "first")
printed.update(rc=1)
failing = c.signin_use("u-test", "first")


# The switch is held (this service is moving sign-ins itself): it is told to give up on its turn
# before the service stops listening, so a move reported as not made is not made minutes later.
printed.update(rc=75)
waiting = c.signin_use("u-test", "first")
ok = all(r == {"ok": False, "error": "no-such-sign-in"} for r in refused) and used == {"ok": True, "name": "first"} and ran[n:] == [["switch", "--wait", "20", "use", "first"]] * 3 \
    and failing == {"ok": False, "error": "failed"} and waiting == {"ok": False, "error": "busy"} and logged == ["sign-in first put in force from the page"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a kept sign-in is put in force from the page, and nothing that is not one reaches the switch: {refused[:3]} {used} {failing} {waiting}")
for what, text in (("nothing", ""), ("a list", "[1, 2]"), ("the wrong shapes", '{"at": "x", "signins": [7, {"name": 5}, {"name": "ok-name", "windows": {"fable": {"used": NaN, "resets": Infinity}, "week": "full"}, "at": NaN, "answer": 4}, {"name": "Bad name"}]}'),
                   ("half a file", '{"at": 17976, "signins": [{"na')):
    with open(c.SIGNINS_FILE, "w", encoding="utf-8") as f:
        f.write(text)
    c._SIGNINS["held"] = None
    try:
        got = c.signins_now(T)["signins"]
        fine = got == ([{"name": "ok-name", "in_force": False, "answer": "none", "at": 0, "windows": []}] if what == "the wrong shapes" else [])
    except Exception as exc:  # noqa: BLE001
        got, fine = repr(exc), False
    bad += not fine
    print(("ok  " if fine else "FAIL"), f"a sign-ins file that holds {what} is read without a fault: {got}")
# The week running down is said once (2026-12-18: the first word of it was every chat standing
# still), from the reading held and never by a request of its own; not again after a restart of the
# service, and again for the next week or another sign-in.
def reading(tok, **used):
    with open(c.USAGE_FILE, "w", encoding="utf-8") as f:
        json.dump({"tok": tok, "windows": {k: {"used": v, "resets": resets["at"], "at": int(T)} for k, v in used.items()}}, f)
    c._METER.update(tried=0.0, held=None)
keepu = (c.USAGE_TOLD, c._tok_hash, c._one_word)
c.USAGE_TOLD = os.path.join(c.LIVE_DIR, "usage-told-test.json")
me, resets, heard, asked_claude = {"tok": "aaaa"}, {"at": int(T) + 86400}, [], []
c._tok_hash = lambda value: me["tok"]
c._one_word = lambda *a, **k: asked_claude.append(a)
tell = lambda title, words: heard.append((title, words)) or True
reading("aaaa", week=0.5, fable=0.79)
below = c.usage_warn_step(tell, T)
reading("aaaa", week=0.5, fable=0.92)
nobody = c.usage_warn_step(lambda title, words: False, T)   # no admin has a session: it is still owed
first, second = c.usage_warn_step(tell, T + 5), c.usage_warn_step(tell, T + 10)
c._METER.update(tried=0.0, held=None)                         # the service restarted
after = c.usage_warn_step(tell, T + 600)
reading("aaaa", week=0.85, fable=0.95)
week = c.usage_warn_step(tell, T + 900)
resets["at"] += 7 * 86400
reading("aaaa", week=0.1, fable=0.81)
next_week = c.usage_warn_step(tell, T + 7 * 86400)
me["tok"] = "bbbb"
reading("bbbb", week=0.9, fable=0.9)
other = c.usage_warn_step(tell, T + 7 * 86400 + 5)
ok = (below, nobody, first, second, after, week, next_week, other) == ([], [], ["fable"], [], [], ["week"], ["fable"], ["week", "fable"]) and not asked_claude \
    and [h[0] for h in heard] == ["Fable is 92% used", "The week is 85% used", "Fable is 81% used", "The week is 90% used"] and "(second)" in heard[0][1] and "starts again" in heard[0][1]
bad += not ok
print(("ok  " if ok else "FAIL"), f"a week that passes 80% used is said once for that week and sign-in, with no request made for it: {[h[0] for h in heard]} {heard[0][1]!r}")
c.USAGE_TOLD, c._tok_hash, c._one_word = keepu
c.SIGNINS_FILE, c.LOGIN_SWITCH, c.FEATURES, c.subprocess.run, c.login_now, c.USAGE_FILE = keepg[:6]
c._METER.clear()
c._METER.update(keepg[6])
c._keeper_log = keepg[7]
c._SIGNINS.update(asked=0.0, busy=False, held=None)
# --- a fault in a loop is written down and costs one chat one look (ADR 0039) ---------------------
# The loops swallowed every fault without a word, and a fault on one chat ended the look for every
# chat after it. One whole look of the keeper, with the second of three chats faulting.
class _Stop(BaseException):
    pass


class _Clock:
    def __init__(self, looks):
        self.looks = looks

    def __getattr__(self, name):
        return getattr(time, name)

    def sleep(self, secs):
        self.looks -= 1
        if self.looks < 0:
            raise _Stop()


loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
loop.LIVE_DIR = os.path.join(os.environ["HOME"], "loop-live")
os.makedirs(loop.LIVE_DIR)
stepped = []
def _faulty(s, w, k):
    stepped.append(w["conv"])
    if w["conv"] == "chat-b":
        raise ZeroDivisionError("the fault of one chat")
    k["saw"] = True
    return ""
loop.time = _Clock(4)
loop._admin_sessions = lambda: ["u-test"]
loop._windows = lambda s: [{"wid": "@%d" % i, "conv": "chat-" + x, "active": i == 0} for i, x in enumerate("abc")]
loop.signout_step, loop.login_step, loop.reconcile = (lambda: 0), (lambda s, w: False), (lambda born: {})
loop.recover_login, loop.recover_step, loop.login_news = (lambda: False), (lambda: None), (lambda: None)
loop.keeper_step, loop._live_activity = _faulty, (lambda t: {})
try:
    with contextlib.redirect_stderr(io.StringIO()) as journal:
        loop.keeper_loop()
except _Stop:
    pass
try:
    with open(os.path.join(loop.LIVE_DIR, "keeper.log"), encoding="utf-8") as f:
        faults = [x for x in f if "fault in the keeper" in x]
except OSError:
    faults = []
ok = stepped == ["chat-a", "chat-b", "chat-c"] * 4 and len(faults) == 1 and " u-test chat-b " in faults[0] and "ZeroDivisionError: the fault of one chat" in faults[0] \
    and "_faulty:" in faults[0] and journal.getvalue().count("Traceback") == 1 and not os.path.exists(loop._open_note("u-test")) and "keeper" in loop._BEAT
bad += not ok
print(("ok  " if ok else "FAIL"), f"a fault on one chat is written down once, the chats after it are still looked at, and the list a restart reads is left alone: {stepped[:6]} {faults}")
# The service's own watch (ADR 0039): systemd is given the word only while the port answers as alive,
# and it does not while a loop has stopped looking; and the unit that runs it asks for the word.
import socket
door = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
door.bind(os.path.join(os.environ["HOME"], "notify.sock"))
door.settimeout(1)
loop.NOTIFY_SOCKET = os.path.join(os.environ["HOME"], "notify.sock")
asks = lambda: (loop.alive()["ok"], "late")
well = (loop.alive(), loop.watchdog_step(asks), door.recv(64))
loop._BEAT["dispatcher"] = time.monotonic() - loop.ALIVE_LIMITS["dispatcher"] - 5
hung = (loop.alive(), loop.watchdog_step(asks))
try:
    word = door.recv(64)
except OSError:
    word = b""
door.close()
unit = open(os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "bringup.sh"), encoding="utf-8").read() if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "bringup.sh")) else ""
unit = unit.split("ops-claude-api.service <<UNIT")[1].split("\nUNIT")[0] if "ops-claude-api.service <<UNIT" in unit else None
ok = well == ({"ok": True, "late": [], "held": []}, True, b"WATCHDOG=1") and hung == ({"ok": False, "late": ["dispatcher"], "held": []}, False) and word == b"" \
    and (unit is None or ("WatchdogSec=" in unit and "Restart=on-failure" in unit))
bad += not ok
print(("ok  " if ok else "FAIL"), f"systemd is told the service is alive only while its port says so, and its unit asks to be told: {well} {hung} {word}")
# The service answers only under its own names where they are set (a page that reaches loopback under
# a name of its own is refused), and under any name where they are not (a console that has not set them).
keeph = set(c._HOSTS)
c._HOSTS.clear()
any_name = c._host_ok({"Host": "evil.example:7796"})
c._HOSTS.update({"ops.check.test"})
got = [c._host_ok({"Host": h}) for h in ("ops.check.test", "OPS.check.test:443", "127.0.0.1:7796", "localhost", "evil.example:7796", "ops.check.test.evil.example", "")]
ok = any_name and got == [True, True, True, True, False, False, False]
print(("ok  " if ok else "FAIL"), "with its names set the service answers under them and as this machine, and under no other name:", got)
bad = bad or not ok
c._HOSTS.clear(); c._HOSTS.update(keeph)
# --- a stop stops all of it (ADR 0055) ---------------------------------------------------------
# Helpers the admin stopped are still listed for about half a minute. This is Claude Code 2.1.322's
# own screen 1.5 seconds after its key for stopping them was pressed twice (a scratch chat,
# 2026-12-18): both helpers stopped, both still listed, one command of the chat's own still running.
import time
LISTED = screen("helpers-stopped-still-listed")
conv = "11111111-2222-4333-8444-555555555555"
kept_proj, c._PROJ = c._PROJ, tempfile.mkdtemp()
notes_dir = os.path.join(c._PROJ, conv, "subagents")
os.makedirs(notes_dir)


def helper_note(name, age, **more):
    path = os.path.join(notes_dir, "agent-%s.meta.json" % name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict({"agentType": "general-purpose", "toolUseId": "toolu_" + name}, **more), f)
    os.utime(path, (time.time() - age, time.time() - age))


def helpers_read(pane):
    c._HELPER_NOTES.clear()
    return c._read("@1", pane)["helpers"]


c._conv_of = lambda t: conv
c._writing = lambda t: (0.0, 1e9, conv)
as_drawn = (c._classify(LISTED), c._helpers(LISTED))
helper_note("one", 5, finished=True, stoppedByUser=True)
helper_note("two", 5, finished=True, stoppedByUser=True)
stopped = helpers_read(LISTED)
helper_note("three", 0)
one_more = helpers_read(LISTED.rstrip("\n") + "\n  ◯ general-purpose  A helper started since\n")
helper_note("one", 300, finished=True, stoppedByUser=True)
helper_note("two", 300, finished=True, stoppedByUser=True)
long_ago = helpers_read(LISTED)
os.remove(os.path.join(notes_dir, "agent-three.meta.json"))
helper_note("one", 5, finished=True)
helper_note("two", 5, finished=True)
not_stopped = helpers_read(LISTED)
ok = as_drawn == ("idle", {"agents": 2, "shells": 1}) and stopped == {"agents": 0, "shells": 1} and one_more == {"agents": 1, "shells": 1} \
    and long_ago["agents"] == 1 and not_stopped["agents"] == 0
bad += not ok
print(("ok  " if ok else "FAIL"), "helpers the admin has stopped are not counted as at work though Claude Code still lists them; one started since is, "
      f"and helpers whose notes say finished are not (ADR 0059): {(as_drawn, stopped, one_more, long_ago, not_stopped)}")
c._PROJ = kept_proj

# What Claude Code tells the agent about its helpers is not something the admin typed, though it is
# written as a `user` row in plain words. It starts a turn nobody asked for: the record says so
# (`woke`) until that turn ends, is stopped, or a person writes.
told = {"type": "user", "timestamp": "2026-12-18T18:43:54.000Z", "origin": {"kind": "task-notification"},
        "message": {"content": '2 background agents were stopped by the user: "Sleep helper 1", "Sleep helper 2".'}}
after = {"type": "assistant", "timestamp": "2026-12-18T18:43:55.000Z", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Both were stopped."}]}}
halt = {"type": "user", "timestamp": "2026-12-18T18:43:56.000Z", "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
again = {"type": "user", "timestamp": "2026-12-18T18:50:00.000Z", "origin": {"kind": "human"}, "message": {"content": "carry on then"}}
woke = record(chat_rows[:3] + [told])
answered = record(chat_rows[:3] + [told, after])
halted = record(chat_rows[:3] + [told, halt])
spoke = record(chat_rows[:3] + [told, again])
ok = [m.get("text") for m in woke["messages"] if m["role"] == "user"] == ["fix the chats"] and woke["tail"]["woke"] == 1797619434 \
    and woke["tail"]["open"] is False and answered["tail"]["woke"] == 0 and halted["tail"]["woke"] == 0 and halted["tail"]["stopped"] is True \
    and spoke["tail"]["woke"] == 0 and spoke["tail"]["typed"] == 1797619800 and spoke["messages"][-1]["text"] == "carry on then"
bad += not ok
print(("ok  " if ok else "FAIL"), "word from a helper is not shown as the admin's message, and the turn it starts is known as one nobody asked for until it ends or a person writes: "
      f"{(woke['tail'], answered['tail'], halted['tail'], spoke['tail'])}")

# At the window limit, a chat that finished seconds ago is kept until its Done is said (ADR 0075):
# with eight others busy it was the only one that could go, and its notification went with it.
rec_dir = tempfile.mkdtemp()
def rec_aged(conv, age):
    p = os.path.join(rec_dir, conv + ".jsonl")
    open(p, "w").close()
    os.utime(p, (time.time() - age,) * 2)
    return p
ages = {"just-done": 4, "long-done": 3600}
c.MAX_LIVE = 8
c._windows = lambda s: [{"conv": "busy-%d" % i, "wid": "@b%d" % i, "active": i == 0} for i in range(8)] \
    + [{"conv": "just-done", "wid": "@j", "active": False}, {"conv": "long-done", "wid": "@l", "active": False}]
c._live_activity = lambda wid: {"activity": "idle" if wid in ("@j", "@l") else "working"}
c._transcript = lambda conv: rec_aged(conv, ages.get(conv, 0))
c._has_jobs = lambda wid: False
c._q_load = lambda s: []
closed = []
c._tmux = lambda *a, **k: closed.append(a[-1]) or type("R", (), {"returncode": 0, "stdout": ""})()
c._tidy("u-test")
c._tmux = real_tmux
ok = closed == ["@l"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"at the window limit the chat finished longest ago is closed, and one finished seconds ago waits for its Done: {closed}")

# A search through the chats finds what was said, not what a tool printed, and never another
# admin's chat (ADR 0104).
find_dir = tempfile.mkdtemp()
def record_of(sid, *rows):
    with open(os.path.join(find_dir, sid + ".jsonl"), "w") as fh:
        for row in rows:
            fh.write(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n")
c._PROJ = find_dir
c._live_elsewhere = lambda s: {"open-elsewhere"}
c._owner = lambda sid: "u-other" if sid == "theirs" else ""
c._title = lambda sid: sid
said_row = lambda kind, content: {"type": kind, "message": {"role": kind, "content": content}, "timestamp": "2026-12-30T10:00:00Z"}
record_of("asked", said_row("user", "Move the Puck \"quota\" to Tuesday"), said_row("assistant", [{"type": "text", "text": "Done."}]))
record_of("answered", said_row("user", "hello"), said_row("assistant", [{"type": "text", "text": "- **Fixed:**\n- the puck \"quota\" is on `Tuesday`."}]))
record_of("printed", said_row("user", [{"type": "tool_result", "tool_use_id": "t", "content": "puck \"quota\""}]))
for sid in ("theirs", "open-elsewhere"):
    record_of(sid, said_row("user", "puck \"quota\""))
found = {f["id"]: (f["yours"], f["line"]) for f in c.find_chats("u-test", "puck  \"QUOTA\"")["found"]}
ok = set(found) == {"asked", "answered"} and found["asked"][0] and not found["answered"][0] and "Puck" in found["asked"][1] and found["answered"][1] == "Fixed: the puck \"quota\" is on Tuesday." \
    and c.find_chats("u-test", "nobody said this")["found"] == []
bad += not ok
print(("ok  " if ok else "FAIL"), f"a search finds the chats where words were said, by the admin or in an answer, and no other: {found}")
sys.exit(1 if bad else 0)
