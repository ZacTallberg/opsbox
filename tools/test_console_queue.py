"""Offline checks of the console's reading of the agent and of the send queue (run by check-console.sh)."""
import importlib.util
import os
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
c._restart_chat = lambda w: (again_started.append(w["wid"]), True)[1]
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

answered, logged = [], []
keep = (c.respond, c._keeper_log, c.ASK_WAIT)
c.respond = lambda target, decision: answered.append((target, decision)) or {"ok": True}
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
c.send_text = lambda t, text: typed.append(text) or {"ok": True}
c.queue_add = lambda s, text, conv=None: held.append(text) or {"ok": True, "id": "q", "queue": []}
c.queue_list = lambda s, conv=None: []
c._ASKING["@7"] = (c._ask_key(HELPER_ASKS), __import__("time").time() - 30)
yes = c.submit("u-test", "Okay.")
other = c.submit("u-test", "ok but use the other folder")
c._ASKING["@7"] = (c._ask_key(HELPER_ASKS), __import__("time").time())
fresh = c.submit("u-test", "ok")
ok = yes.get("state") == "answered" and answered == [("@7", "approve")] and other.get("state") == "queued" and other.get("held") == "question" \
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
# --- versions: the live one is marked, and Restore is counted from it ---
keepv = (c._publish_seq, c._site_health, c.FEATURES, c.UNDO_CMD)
c._publish_seq = lambda: [{"sha": "aaa", "summary": "first", "at": 1}, {"sha": "bbb", "summary": "second", "at": 2}, {"sha": "ccc", "summary": "third", "at": 3}]
c._site_health = lambda: ("ok", "build-ccc")
newest = [(v["sha"], v["current"], v["back"]) for v in c.versions()]
c._site_health = lambda: ("ok", "build-bbb")
undone = [(v["sha"], v["current"], v["back"]) for v in c.versions()]
c._site_health = lambda: ("unreachable", "")
blind = [(v["sha"], v["current"], v["back"]) for v in c.versions()]
c.FEATURES, c.UNDO_CMD = {"versions"}, ["true"]
zero = c.start_undo(0)
ok = newest == [("ccc", True, 0), ("bbb", False, 1), ("aaa", False, 2)] and undone == [("ccc", False, 0), ("bbb", True, 0), ("aaa", False, 1)] \
    and blind == newest and zero.get("ok") is False and not c._undo["running"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"the version that is live is marked, Restore counts back from it, and 'none back' is refused: {undone} {zero}")
c._publish_seq, c._site_health, c.FEATURES, c.UNDO_CMD = keepv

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
c.send_text = lambda t, text: typed2.append(text) or {"ok": True}
c._q_save("u-test", [{"id": "q1", "text": "held one", "at": 1, "conv": "conv-x", "sending": __import__("time").time()}])
st2 = {"idle_streak": 5, "waiting_since": 0.0}
c.dispatch_step("u-test", {"wid": "@5", "conv": "conv-x", "active": True}, st2)
ok = typed2 == [] and len(c._q_load("u-test")) == 1
bad += not ok
print(("ok  " if ok else "FAIL"), "a held message that 'Send now' is typing this moment is not typed by the queue as well")
c._q_save("u-test", [])
c._tmux, c._pane, c._live_activity = keeps

# --- a new sign-in to Claude reaches idle chats; "sign out every device" reaches notifications ---
keepl = (c._tok_now, c._window_tok, c._live_activity, c._open_tail, c._has_jobs, c._restart_chat)
moved = []
c._tok_now = lambda: "newnewnewnew"
c._window_tok = lambda wid: {"@1": "oldoldoldold", "@2": "newnewnewnew", "@3": "oldoldoldold", "@4": "", "@6": "oldoldoldold"}[wid]
c._live_activity = lambda wid: {"activity": "working" if wid == "@3" else "idle", "helpers": {"agents": 0, "shells": 1 if wid == "@6" else 0}}
c._open_tail = lambda conv: False
c._has_jobs = lambda wid: False
c._restart_chat = lambda w: moved.append(w["wid"]) or True
c._MOVING.clear()
wins = [{"wid": f"@{i}", "conv": f"conv-{i}", "active": False} for i in (1, 2, 3, 4, 6)]
first_look = [c.login_step("u-test", w) for w in wins]
second_look = [c.login_step("u-test", w) for w in wins]
ok = first_look == [False] * 5 and second_look == [True, False, False, False, False] and moved == ["@1"]
bad += not ok
print(("ok  " if ok else "FAIL"), f"only an idle chat on an old sign-in, with nothing of its own running, is started again, on the second look: {moved}")
c._tok_now, c._window_tok, c._live_activity, c._open_tail, c._has_jobs, c._restart_chat = keepl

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
sys.exit(1 if bad else 0)
