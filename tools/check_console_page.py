"""The console page in a real browser at phone size, against a stand-in control plane.

Run by tools/check_console_page.sh inside a Playwright container. /page holds console.html as the
app renders it for the operator and the app's static files. Fails on any uncaught script error and
on the behaviours of ADR 0006: other chats shown as running, opening one, the approval card, the
line that says what a chat did while the page was away, and one terminal connection at a time.
ADR 0013: a long press on a chat (with a mouse, and with a finger on a touch screen) offers to
delete it, a tap still opens it, and Undo brings it back.
"""
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

from urllib.parse import urlparse, parse_qs

A, B, C = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002", "cccccccc-0000-4000-8000-00000000000c"
# `live` is the chat the service has on its own screen (what another device last opened). The page
# names the chat it shows in every request (`conv`), and the stand-in answers for that one, as the
# service does (ADR 0026).
state = {"live": A, "perm": None, "posts": [], "gets": [], "down": False, "signed_out": False, "rev": 1, "hold_resume": False,
         "waits": [], "same": 0, "full": 0, "more": 0, "deleted": set(), "gen": 1, "fail": {}, "queues": {}, "refused": set(), "fail_before": 0}
NAMES = {A: "Open mic list", B: "Shareable console", C: "Homelab failover"}


def stamp(conv=None):
    return "%s:%d" % (conv or state["live"], state["rev"])
TAIL = {A: {"open": False, "stopped": False, "at": 0, "age": 900}, B: {"open": True, "stopped": False, "at": 0, "age": 900},
        C: {"open": False, "stopped": False, "at": 0, "age": 90000}}
LEFT = int(time.time()) - 1200  # when this phone last had chat A on screen
MSGS = {A: [{"role": "user", "text": "fix the open mic list", "at": LEFT - 600},
            {"role": "assistant", "blocks": [{"kind": "tool", "label": "Read views.py"}], "at": LEFT - 500},
            {"role": "assistant", "blocks": [{"kind": "tool", "label": "Edited views.py"}], "at": LEFT + 60},
            {"role": "assistant", "blocks": [{"kind": "tool", "mono": True, "label": "bash deploy.sh"}], "at": LEFT + 120},
            {"role": "assistant", "blocks": [{"kind": "text", "text": "**Checked**\nFixed and live."}], "at": LEFT + 300, "end": True}],
        B: [{"role": "user", "text": "build the shareable repository", "at": LEFT - 900},
            {"role": "assistant", "blocks": [{"kind": "text", "text": "Extracting the console now. It goes to /srv/git/" + "a-very-long-folder-name/" * 12 + "README.md\n\n```\n" + "x" * 300 + "\n```"}], "at": LEFT - 880},
            {"role": "assistant", "blocks": [{"kind": "tool", "label": "Wrote README.md"}], "at": LEFT - 870}]}
TAIL[A]["at"], TAIL[B]["at"] = LEFT + 300, LEFT - 870
# A chat as the service sends it since ADR 0025: each step said in a line, with the id the page
# asks for the whole of it by. Chats A and B above are as an older service sends them (the first
# words of the command, no id): the page must still show those, as rows that open nothing.
D = "dddddddd-0000-4000-8000-00000000000d"
NAMES[D] = "Steps in plain words"
TAIL[D] = {"open": False, "stopped": False, "at": LEFT + 900, "age": 300}


def tool(sid, kind, label, **more):
    return {"role": "assistant", "blocks": [dict({"kind": "tool", "id": sid, "tool": kind, "label": label, "done": True}, **more)], "at": LEFT + 700}


MSGS[D] = [{"role": "user", "text": "the venue list hides one venue", "at": LEFT + 600},
           tool("s1", "cmd", "Count the venues the page shows against the ones in the database"),
           tool("s2", "edit", "Edited views.py", add=3, **{"del": 1}),
           tool("s3", "cmd", "Run the venue tests", err=True, took=72),
           {"role": "assistant", "blocks": [{"kind": "text", "text": "The filter dropped venues with no postcode."}], "at": LEFT + 800},
           tool("s4", "read", "Read venues.png"), tool("r1", "read", "Read views.py"), tool("s5", "find", "Searched for “postcode” in openmic"),
           tool("s6", "agent", "Helper: check the other lists"), tool("s7", "cmd", "Ship openmic and confirm the live stamp", bg=True),
           {"role": "assistant", "blocks": [{"kind": "text", "text": "Fixed and live."}], "at": LEFT + 900, "end": True}]
PIXEL = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
TURN = {"ok": True, "asked": "the venue list hides one venue", "steps": 10, "at": LEFT + 900, "took": 300, "add": 4, "del": 2, "unnamed": 2, "files": [
    {"file": "~/work/openmic/gigs/gigs.py", "new": False, "add": 1, "del": 1, "blind": False, "by": [],
     "parts": [{"id": "h2", "agent": "a1b2c3d4", "label": "Edited gigs.py", "cut": 0,
                "hunks": [{"a": 7, "b": 7, "lines": ["-    gigs = Gig.objects.exclude(town='')", "+    gigs = Gig.objects.exclude(town=None)"]}]}]},
    {"file": "~/work/openmic/venues/views.py", "new": False, "add": 3, "del": 1, "blind": False, "by": ["Run the venue tests"],
     "parts": [{"id": "s2", "agent": "", "label": "Edited views.py", "cut": 0,
                "hunks": [{"a": 41, "b": 41, "lines": [" def venue_list(request):", "-    venues = Venue.objects.exclude(postcode='')", "+    venues = Venue.objects.all()"]}]}]},
    {"file": "venues/tests.py", "new": False, "add": 0, "del": 0, "blind": True, "by": ["Run the venue tests"], "parts": []}]}
STEPS = {
    "s1": {"tool": "cmd", "state": "done", "at": LEFT + 700, "took": 3, "facts": [],
           "parts": [{"t": "code", "label": "Command", "lang": "sh", "text": "cd ~/work/openmic && python manage.py shell -c 'from venues.models import Venue; print(Venue.objects.count())' && curl -s https://openmic.example.com/ | grep -c venue-card", "cut": 0},
                     {"t": "out", "label": "Output", "text": "\n".join("venue %d  a-very-long-unbroken-token-%s" % (i, "x" * 90) for i in range(60)), "cut": 1200}]},
    "s2": {"tool": "edit", "state": "done", "at": LEFT + 720, "took": 0, "facts": [],
           "parts": [{"t": "diff", "file": "~/work/openmic/venues/views.py", "new": False, "add": 3, "del": 1, "cut": 0,
                      "hunks": [{"a": 41, "b": 41, "lines": [" def venue_list(request):", "-    venues = Venue.objects.exclude(postcode='')",
                                                             "+    # A venue with no postcode is still a venue: it was being hidden.",
                                                             "+    venues = Venue.objects.all()", "+    venues = venues.order_by('name')", "     return render(request, 'venues/list.html', {'venues': venues})"]}]}]},
    "s3": {"tool": "cmd", "state": "failed", "at": LEFT + 740, "took": 12, "facts": [["", "Stopped before it finished"]],
           "parts": [{"t": "code", "label": "Command", "text": "python manage.py test venues", "cut": 0},
                     {"t": "out", "label": "Output", "text": "FAILED (failures=1)", "cut": 0, "bad": True}]},
    "s4": {"tool": "read", "state": "done", "at": LEFT + 810, "took": 1, "facts": [["File", "~/work/openmic/out/venues.png"], ["", "A picture, 390 by 844"]],
           "parts": [{"t": "img", "label": "What it saw", "src": PIXEL}]},
    "s6": {"tool": "agent", "state": "done", "at": LEFT + 830, "took": 95, "facts": [["Helper", "general-purpose"]],
           "parts": [{"t": "md", "label": "Asked", "text": "Check **every other list** for the same filter.", "cut": 0},
                     {"t": "steps", "label": "What it did", "agent": "a1b2c3d4", "more": 0, "going": False,
                      "rows": [{"kind": "tool", "id": "h1", "tool": "find", "label": "Searched for “exclude” in openmic", "done": True},
                               {"kind": "tool", "id": "h2", "tool": "edit", "label": "Edited gigs.py", "done": True, "add": 1, "del": 1}]},
                     {"t": "md", "label": "Came back", "text": "None of them has it.\n\n```\ngrep -rn exclude\n```", "cut": 0}]},
    "a1b2c3d4/h2": {"tool": "edit", "state": "done", "at": LEFT + 850, "took": 0, "facts": [],
                    "parts": [{"t": "diff", "file": "~/work/openmic/gigs/gigs.py", "new": False, "add": 1, "del": 1, "cut": 0,
                               "hunks": [{"a": 7, "b": 7, "lines": ["-    gigs = Gig.objects.exclude(town='')  # hidden", "+    gigs = Gig.objects.exclude(town=None)  # hidden"]}]}]},
    "r1": {"tool": "read", "state": "done", "at": LEFT + 815, "took": 0, "facts": [["File", "~/work/openmic/venues/views.py"], ["Lines", "40 to 42 of 90"]],
           "parts": [{"t": "code", "label": "What it read", "file": "~/work/openmic/venues/views.py", "from": 40, "cut": 0,
                      "text": "# the list\ndef venue_list(request):\n    return render(request, 'venues/list.html')"}]},
    "s7": {"tool": "cmd", "state": "open", "at": LEFT + 890, "took": None, "facts": [], "parts": [{"t": "code", "label": "Command", "text": "ship openmic", "cut": 0}]},
}
# A long chat: forty turns, of which the service sends the newest and keeps the rest to be asked for.
MSGS[C] = []
for n in range(40):
    MSGS[C] += [{"role": "user", "text": "failover question %d" % n, "at": LEFT - 90000 + n * 100},
                {"role": "assistant", "blocks": [{"kind": "tool", "label": "Read notes-%d.md" % n}], "at": LEFT - 90000 + n * 100 + 10},
                {"role": "assistant", "blocks": [{"kind": "text", "text": "Failover answer %d." % n}], "at": LEFT - 90000 + n * 100 + 20, "end": True}]
TAIL[C]["at"] = MSGS[C][-1]["at"]
WINDOW = 12  # messages the stand-in sends of a chat when asked for it whole
# What the agent said between its steps: not in the record, sent beside the messages (ADR 0026, amendment).
SAID = {C: [{"at": MSGS[C][-3]["at"] + 5, "text": "Reading the notes first, then **answering**.", "k": "readingthenotesfirst"}]}


def chat(conv, q):
    """Answer /messages the way the service does: numbered, in parts."""
    msgs, st = MSGS.setdefault(conv, []), stamp(conv)
    tail = TAIL.setdefault(conv, {"open": False, "stopped": False, "at": 0, "age": 0})
    head = {"id": conv, "stamp": st, "tail": tail, "total": len(msgs), "gen": "g%d" % state["gen"], "notes": SAID.get(conv, [])}
    before = q.get("before", [""])[0]
    if before:
        end = int(before)
        lo = max(0, end - WINDOW)
        while lo > 0 and not (msgs[lo]["role"] == "user" and not msgs[lo].get("midturn")):
            lo -= 1
        return dict(head, messages=msgs[lo:end], first=lo, before=end)
    if q.get("have", [""])[0] == st:
        state["same"] += 1
        return dict(head, same=True)
    g, _, n = q.get("after", [""])[0].partition(":")
    if g == head["gen"] and n.isdigit() and int(n) <= len(msgs):
        state["more"] += 1
        return dict(head, messages=msgs[int(n):], first=int(n), more=True)
    state["full"] += 1
    lo = max(0, len(msgs) - WINDOW) if conv == C else 0
    while lo > 0 and not (msgs[lo]["role"] == "user" and not msgs[lo].get("midturn")):
        lo -= 1
    return dict(head, messages=msgs[lo:], first=lo)


def status(conv=None):
    conv = conv or state["live"]
    other = B if conv != B else A
    s = {"site": "ok", "build": state.get("build", ""), "admin": "zac", "live_id": conv, "screen": state["live"], "title": NAMES.get(conv, ""), "keeper": state.get("keeper") or {"state": "", "tries": 0, "in": 0}, "push": False, "activity": "needs-you" if state["perm"] else "working" if state.get("work") else "idle",
         "doing": "", "phrase": "", "elapsed": None, "step": "", "session_up": True, "notice": "", "quiet": 0, "queue": [],
         "background": {"working": 1 if other == B else 0, "needs_you": 0, "running": 1}, "features": state.get("features", [])}
    if state["perm"]:
        s["permission"] = dict(state["perm"])
        if state["perm"].get("until"):
            s["permission"]["wait"] = max(0, int(state["perm"]["until"] - time.time()))
    s.update(state.get("work") or {})
    if state.get("job"):
        s["job"] = state["job"]
    if state.get("helpers"):
        s["helpers"] = state["helpers"]
    if state.get("usage"):
        s["usage"] = state["usage"]
    if state.get("login"):
        s["login"] = state["login"]
    if state.get("stopped"):
        s["stopped"] = True
    if state.get("asking"):
        s["asking"] = state["asking"]
        s["background"]["needs_you"] = len(state["asking"])
    return s


def convs():
    out = [x for x in all_convs() if x["id"] not in state["deleted"]]
    return {"conversations": out[::-1] if state.get("reorder") else out}


def all_convs():
    return [
        {"id": A, "title": "Open mic list", "preview": "fix the open mic list", "activity": "idle", "live": state["live"] == A, "running": True, "updated": 1797386000},
        {"id": B, "title": "Shareable console", "preview": "Write · README.md", "activity": "working", "live": state["live"] == B, "running": True, "updated": 1797386100, "queued": 2},
        {"id": C, "title": "Homelab failover", "preview": "set up failover", "activity": "idle", "live": state["live"] == C, "running": False, "unfinished": True, "updated": 1797000000}]


def png(w, h, seed=7):
    """A real picture of the size asked for (noise, so it is as big on disk as it looks)."""
    import random, struct, zlib
    rnd = random.Random(seed)
    raw = b"".join(b"\x00" + bytes(rnd.getrandbits(8) for _ in range(w * 3)) for _ in range(h))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b"")


# A chat with files in it (ADR 0036): one sent before attachments had a line of their own, when the
# page wrote the file into the words, and one of a kind this browser cannot draw.
UPLOADS = "/var/lib/dokku/data/storage/ops/media/uploads"
PNG_SMALL, PNG_BIG = png(64, 48), png(300, 200)
F = "ffffffff-0000-4000-8000-00000000000f"
NAMES[F] = "Beach pictures"
TAIL[F] = {"open": False, "stopped": False, "at": LEFT + 900, "age": 300}
MSGS[F] = [{"role": "user", "text": "I added 20261216-090000-old-photo.png (in " + UPLOADS + "). crop this one square", "at": LEFT + 700},
           {"role": "assistant", "blocks": [{"kind": "text", "text": "Cropped."}], "at": LEFT + 720, "end": True},
           {"role": "user", "text": "[attached: " + UPLOADS + "/20261217-080000-IMG_0042.heic]", "at": LEFT + 800},
           {"role": "assistant", "blocks": [{"kind": "text", "text": "Got it."}], "at": LEFT + 900, "end": True}]


def handle(route):
    req = route.request
    path = req.url.split("//", 1)[1].split("/", 1)[1].split("?")[0]
    if path == "" and "signin" in state:
        # The sign-in page as the app sends it, under the policy the app sends with it.
        return route.fulfill(status=200, headers={"Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": open("/page/home.csp").read()},
                             path="/page/home.html")
    if path == "studio/login" and req.method == "POST":
        body = json.loads(req.post_data or "{}")
        state["signin"].append(body)
        out = ({"ok": False, "need": "password", "error": "Type your password too."} if not body.get("password")
               else {"ok": True, "next": "/studio/console/"} if body.get("code") else {"ok": False, "need": "code"})
        return route.fulfill(status=200 if out["ok"] else 401, content_type="application/json", body=json.dumps(out))
    if path == "studio/console/":
        # The policy the app sends with the page, in its report-only form: what it would refuse is
        # reported (and gathered below) while this check's own probes, which the policy would also
        # refuse, still run.
        csp = open("/page/console.csp").read() if os.path.isfile("/page/console.csp") else ""
        headers = {"Content-Type": "text/html; charset=utf-8"}
        if csp:
            headers["Content-Security-Policy-Report-Only"] = csp
        return route.fulfill(status=200, headers=headers, path="/page/console.html")
    if path.startswith("static/"):
        state.setdefault("static", []).append(path)
        f = os.path.join("/page/static", path[len("static/"):])
        if not os.path.isfile(f):
            state.setdefault("missing", []).append(path)
        return route.fulfill(status=200, path=f) if os.path.isfile(f) else route.fulfill(status=404, body="")
    if path.startswith("console-api/"):
        if state["down"]:
            return route.abort()
        if state["signed_out"]:
            return route.fulfill(status=403, content_type="text/html", body="<h1>403</h1>")
        p = path[len("console-api"):]
        q = parse_qs(urlparse(req.url).query)
        body = json.loads(req.post_data or "{}") if req.method == "POST" else None
        if body is not None:
            state["posts"].append((p, body))
        else:
            state["gets"].append((p, q))
        if state["fail"].get(p):
            state["fail"][p] -= 1
            return route.fulfill(status=502, content_type="text/html", body="<h1>502 Bad Gateway</h1>")
        conv = q.get("conv", [""])[0] or (body or {}).get("conv") or state["live"]
        if conv in state["refused"]:
            conv = state["live"]  # a name the service does not take (another admin's chat): it answers for its own screen
        if p == "/messages" and q.get("before") and state["fail_before"]:
            state["fail_before"] -= 1
            return route.fulfill(status=502, content_type="text/html", body="<h1>502 Bad Gateway</h1>")
        out = {}
        if p == "/status":
            out = status(conv)
            out["queue"] = list(state["queues"].get(conv, []))
            if conv in state["deleted"]:
                out["gone"] = True
        elif p == "/usage/signins":
            out = state.get("signins") or {}
        elif p == "/usage/now":
            out = {"usage": state.get("usage_now", state.get("usage"))}
        elif p == "/usage/use":
            if state.get("use_fails"):
                out = {"ok": False, "error": state["use_fails"]}
            else:
                for e in state["signins"]["signins"]:
                    e["in_force"] = e["name"] == body.get("name")
                state["login"] = dict(state.get("login") or {}, name=body.get("name"))
                out = {"ok": True, "name": body.get("name")}
        elif p == "/conversations":
            if state.get("hold_convs"):
                state.setdefault("held_convs", []).append(route)  # answered later by the check: the list is slow to come
                return
            out = convs()
        elif p == "/find":
            out = state.get("found") or {"ok": True, "found": []}
        elif p == "/messages":
            out = chat(conv, q)
        elif p == "/step":
            sid = q.get("id", [""])[0]
            state.setdefault("steps", []).append((q.get("conv", [""])[0], sid))
            block = next((b for m in MSGS.get(conv, []) for b in m.get("blocks", []) if b.get("id") == sid), None)
            if not block and q.get("conv", [""])[0] == C and sid == "s6":
                block = {"label": "Helper: check the other lists"}  # a helper of another chat, opened from the Helpers sheet
            if q.get("agent", [""])[0]:
                sid, block = q["agent"][0] + "/" + sid, {"label": "Edited gigs.py"}
            out = dict(STEPS[sid], ok=True, id=sid, label=block["label"]) if block and sid in STEPS else {"ok": False, "error": "no such step"}
        elif p == "/now":
            out = state.get("now") or {"error": "not found"}
        elif p == "/helpers":
            out = state.get("helpers") or {"ok": True, "working": 0, "helpers": []}
        elif p == "/turn":
            state.setdefault("turns", []).append(q.get("id", [""])[0])
            out = TURN
        elif p == "/wait":
            state["waits"].append(q.get("since", [""])[0])
            out = {"stamp": stamp(conv) + "|idle"}
        elif p == "/submit" and state.get("hold_submit"):
            state["held_submit"] = route  # answered later by the check, to look at the page while it is on its way
            return
        elif p == "/submit" and state.get("submit_answer"):
            out = state["submit_answer"]
        elif p == "/submit" and state.get("midwork"):
            state["midwork"].append(body)
            out = {"ok": True, "state": "sent", "queue": []}
        elif p == "/submit" and state.get("refuse"):
            out = {"ok": False, "error": state["refuse"]}
        elif p == "/submit" and state["perm"]:
            if body["text"].strip().lower() == "ok":
                state["perm"] = None; out = {"ok": True, "state": "answered", "queue": []}
            else:
                out = {"ok": True, "state": "queued", "held": "question", "id": "q9", "queue": []}
        elif p == "/submit" and state.get("merge") is not None:
            state["merge"].append(body["text"])  # typed in, and written to the record later as one prompt
            out = {"ok": True, "state": "sent", "conv": conv, "queue": []}
        elif p == "/submit":
            MSGS.setdefault(conv, []).append({"role": "user", "text": body["text"], "at": int(time.time())})
            TAIL.setdefault(conv, {"open": True, "stopped": False, "at": 0, "age": 0}).update(age=0)
            state["rev"] += 1
            out = {"ok": True, "state": "sent", "conv": conv, "queue": []}
        elif p == "/resume":
            if not state["hold_resume"]:
                state["live"] = body["id"]
            out = {"ok": True, "id": body["id"]}
        elif p == "/new":
            state["live"] = body.get("id") or "cccccccc-0000-4000-8000-000000000003"
            out = {"ok": True, "id": state["live"]}
        elif p == "/warm":
            out = {"ok": True}
        elif p == "/interrupt":
            # As the service answers: the helpers it stops with the turn are counted (ADR 0055).
            out = {"ok": True}
            if (state.get("helpers") or {}).get("agents"):
                out["helpers"] = state["helpers"]["agents"]
            if state.get("stop_stops"):
                state["work"] = None; state["helpers"] = None; state["stopped"] = True; state["rev"] += 1
            if state.get("hold_stop"):
                state["held_stop"] = route  # answered later by the check: the page must not wait for it
                return
        elif p == "/respond" and state.get("respond_changed"):
            state["perm"] = state.pop("respond_changed"); out = {"ok": False, "error": "changed"}
        elif p == "/respond":
            state["perm"] = None; out = {"ok": True}
        elif p == "/queue":
            out = {"queue": []}
        elif p == "/queue/remove":
            for k, items in state["queues"].items():
                state["queues"][k] = [i for i in items if i["id"] != body["id"]]
            # rm_late: as the service answers a removal of a message its chat has already taken.
            out = {"ok": False, "error": state.pop("rm_late"), "queue": list(state["queues"].get(conv, []))} if state.get("rm_late") \
                else {"ok": True, "queue": list(state["queues"].get(conv, []))}
        elif p == "/delete":
            was_live = body["id"] == state["live"]
            state["deleted"].add(body["id"])
            if was_live:
                state["live"] = A if body["id"] == B else B
            out = {"ok": True, "id": body["id"], "was_live": was_live, "live_id": state["live"]}
        elif p == "/restore":
            state["deleted"].discard(body["id"])
            out = {"ok": True, "id": body["id"]}
        elif p == "/versions":
            out = {"versions": state.get("versions") or [{"sha": "abc1234", "summary": "Hours on the home page", "at": 1797386000, "current": True, "back": 0}]}
        elif p == "/undo":
            out = {"ok": True, "target": "x"}
        elif p == "/deploys":
            out = {"deploys": [{"at": 1797386250, "summary": "A commit, already in the versions"}] + (state.get("changes") or [])}
        elif p == "/undo-status":
            out = {"running": False, "target": "", "done": False}
        elif p == "/dismiss":
            TAIL[body["id"]]["dismissed"] = True
            out = {"ok": True}
        elif p == "/reply":
            out = {"text": "", "id": ""}
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(out))
    if path == "studio/console/upload" and req.method == "POST":
        # What the app answers an upload with: the name it kept the file under and where the agent finds it.
        raw = req.post_data_buffer or b""
        sent = raw.split(b'filename="', 2)[1].split(b'"', 1)[0].decode()
        name = "20261218-1015%02d-%s" % (len(state.setdefault("uploads", [])), "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in sent))
        state["uploads"].append({"name": name, "thumb": b'name="thumbs"; filename="0.jpg"' in raw})
        if state.get("up_fail"):
            state["up_fail"] -= 1
            return route.fulfill(status=502, content_type="text/html", body="<h1>502 Bad Gateway</h1>")
        answer = dict(status=200, content_type="application/json", body=json.dumps({"ok": True, "names": [name], "host_dir": UPLOADS}))
        if state.get("up_hold"):
            state["held"] = (route, answer)
            return None
        return route.fulfill(**answer)
    if path.startswith("studio/console/upload/"):
        name = path.rsplit("/", 1)[1]
        state.setdefault("files", []).append(name + ("?" + urlparse(req.url).query if urlparse(req.url).query else ""))
        if name.endswith(".md"):
            return route.fulfill(status=200, content_type="text/plain; charset=utf-8", body="# Notes\nthe beach at noon")
        if name.endswith(".heic"):
            return route.fulfill(status=200, content_type="image/heic", body="not a picture this browser draws")
        if name.endswith(".png"):
            return route.fulfill(status=200, content_type="image/png", body=PNG_SMALL if "thumb=1" in req.url else PNG_BIG)
        return route.fulfill(status=200, content_type="application/octet-stream", body=b"%PDF-1.4")
    return route.fulfill(status=404, body="")


bad = 0


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else "-> " + str(detail)[:300])


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # What the page catches and writes down itself ("console: ...") is a fault all the same.
    NOT_FAULTS = ("Failed to fetch", "signed out", "aborted", "server 5", "NetworkError")
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and m.text.startswith("console:") and not any(q in m.text for q in NOT_FAULTS) else None)
    page.route("**/*", handle)
    page.add_init_script("""
      try { localStorage.setItem('con.seen.%s', '%d'); } catch (e) {}
      window.__socks = [];
      window.WebSocket = function (url) { var s = this; s.url = url; s.readyState = 0; window.__socks.push(s);
        setTimeout(function () { if (s.readyState === 0) { s.readyState = 1; if (s.onopen) s.onopen({}); } }, 20); };
      window.WebSocket.prototype.send = function () {};
      window.WebSocket.prototype.close = function () { var s = this; if (s.readyState >= 2) return; s.readyState = 3;
        setTimeout(function () { if (s.onclose) s.onclose({}); }, 0); };
    """ % (A, LEFT))
    # The sign-in form first, for a console whose front page is one: under its own content policy its
    # script must still run, ask for the code when the server wants one, and go on to the console.
    # A broken form locks the operator out.
    signin = os.path.exists("/page/home.html")
    state["signin"] = []
    blocked = []
    if not signin:
        del state["signin"]
        page.goto("http://console.test/studio/console/")
    # What the console page's own policy would refuse (it is sent report-only here, see route()).
    # This check's probes run as evaluated strings, which the policy also refuses: not the page's.
    would = []
    page.on("console", lambda m: (would if "Report Only" in m.text or "report-only" in m.text else blocked).append(m.text) if "Content Security Policy" in m.text else None)
    if signin:
        page.goto("http://console.test/")
        page.fill('input[name="username"]', "zac")
        hidden_first = page.is_hidden('input[name="code"]') and page.is_hidden('input[name="password"]')
        # The first screen is the console's own: its colours, its display type, its name, and it fits a phone.
        look = page.evaluate("""(function(){var h=document.querySelector('h1'), b=document.getElementById('b');
          return [getComputedStyle(document.body).backgroundColor, getComputedStyle(h).fontStyle, parseFloat(getComputedStyle(h).fontSize),
                  getComputedStyle(b).backgroundColor, document.documentElement.scrollWidth, h.textContent, document.title];})()""")
        page.screenshot(path="/out/console-signin-390.png")
        check("the sign-in page is the console's own: its paper, its rose, its display type, its name, no wider than the phone",
              look[0] == "rgb(250, 244, 238)" and look[1] == "italic" and look[2] >= 40 and look[3] == "rgb(176, 86, 86)" and look[4] <= 390 and look[5] == look[6] and len(look[5]) > 1, look)
        page.click("#b")
        page.wait_for_selector('input[name="password"]', state="visible", timeout=8000)
        # A name corrected after the password step appeared starts again from the name (it may be
        # someone who has yet to choose a password: an empty required field would stop them).
        page.fill('input[name="username"]', "zac ")
        restarted = page.is_hidden('input[name="password"]') and page.inner_text("#b") == "Continue"
        page.fill('input[name="username"]', "zac")
        page.click("#b")
        page.wait_for_selector('input[name="password"]', state="visible", timeout=8000)
        page.fill('input[name="password"]', "a password")
        # "Show" lets someone see what they typed, keeps the field (and a phone's keyboard) where it was,
        # "Hide" covers it again, and a password left showing is covered as it is sent.
        page.focus('input[name="password"]')
        page.click('#pl .show')
        seen = [page.get_attribute('input[name="password"]', "type"), page.inner_text("#pl .show"),
                page.evaluate("document.activeElement.name")]
        page.click('#pl .show')
        covered = [page.get_attribute('input[name="password"]', "type"), page.inner_text("#pl .show")]
        page.click('#pl .show')
        page.click("#b")
        page.wait_for_selector('input[name="code"]', state="visible", timeout=8000)
        check("a password can be shown and hidden again, without leaving the field, and is covered when it is sent",
              seen == ["text", "Hide", "password"] and covered == ["password", "Show"]
              and page.get_attribute('input[name="password"]', "type") == "password" and page.inner_text("#pl .show") == "Show",
              (seen, covered, page.get_attribute('input[name="password"]', "type")))
        page.fill('input[name="code"]', "123456")
        page.click("#b")
        page.wait_for_url("**/studio/console/", timeout=10000)
        check("the sign-in form works under its own content policy: the name, then the password, then the code when asked, then the console",
              hidden_first and restarted and len(state["signin"]) == 4 and not state["signin"][0].get("password")
              and not state["signin"][1].get("password") and state["signin"][2].get("password") == "a password"
              and not state["signin"][2].get("code") and state["signin"][3].get("code") == "123456" and not blocked,
              (state["signin"], blocked, restarted))
        del state["signin"]
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    page.wait_for_function("document.getElementById('bgbadge').textContent === '1'", timeout=8000)
    check("status shows, and the chats button counts the other chat working",
          "1 more working" in page.get_attribute("#menu", "aria-label") and page.is_visible("#bgbadge"), page.get_attribute("#menu", "aria-label"))
    # Anthropic's terms ask that whoever reads Claude's answers is told they can be wrong (ADR 0070).
    ai = page.evaluate("""(() => { var a = document.getElementById('ailine'), m = document.getElementById('msg');
      if (!a || !m) return null; var r = a.getBoundingClientRect(), cs = getComputedStyle(a);
      return {text: a.textContent.trim(), top: r.top, bottom: r.bottom, msg: m.getBoundingClientRect().bottom,
              shown: cs.display !== 'none' && cs.visibility === 'visible' && parseFloat(cs.opacity) > 0.5 && r.height > 0}; })()""")
    check("the line that Claude can be wrong sits under the message box, in sight on a phone",
          bool(ai) and ai["shown"] and "Claude" in ai["text"] and ai["top"] >= ai["msg"] and ai["bottom"] <= 844, ai)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0", timeout=10000)
    page.screenshot(path="/out/console-header-390.png", clip={"x": 0, "y": 0, "width": 390, "height": 120})
    check("the header and the tab name the chat on screen", page.inner_text("#brandname") == "Open mic list" and page.title() == "Open mic list", (page.inner_text("#brandname"), page.title()))
    # How much of the week is left (ADR 0033). A console whose service does not send it shows no meter.
    # One that does shows two rings in the header, each as long as what is left and coloured by it,
    # and a tap opens the figures in words.
    def rings():
        return page.evaluate("""['uaWeek', 'uaFable', 'ubWeek', 'ubFable'].map(function (id) { var e = document.getElementById(id), cs = getComputedStyle(e);
          return [parseFloat(e.dataset.left), e.getAttribute('class').replace('ua', '').trim(), cs.visibility, cs.stroke, parseFloat(e.style.strokeDasharray), parseFloat(e.style.strokeDashoffset) || 0]; })""")
    no_meter = page.is_hidden("#usagebtn")
    now = int(time.time())
    state["usage"] = {"every": 600, "windows": [{"key": "week", "left": 64, "resets": now + 3 * 86400, "at": now - 240}, {"key": "fable", "left": 27, "resets": now + 3 * 86400, "at": now - 240}]}
    page.wait_for_function("!document.getElementById('usagebtn').hidden", timeout=8000)
    small = rings()[:2]
    said = page.get_attribute("#usagebtn", "aria-label")
    box = page.eval_on_selector("#usagebtn", "e => { var r = e.getBoundingClientRect(); return [r.width, r.height, r.right]; }")
    page.screenshot(path="/out/console-usage-header-390.png", clip={"x": 0, "y": 0, "width": 390, "height": 120})
    page.click("#usagebtn")
    page.wait_for_selector("#usageSheet.open", timeout=4000)
    page.wait_for_timeout(350)
    words = page.inner_text("#usageSheet").replace("\n", " ")
    big = rings()[2:]
    page.screenshot(path="/out/console-usage-390.png")
    fits = page.evaluate("[document.documentElement.scrollWidth, document.querySelector('#usageSheet .sheet-in').getBoundingClientRect().bottom, innerHeight]")
    check("a console that is sent the usage left shows it as two rings, the week outside and Fable inside, each as long as what is left; one that is not shows none",
          no_meter and [r[:3] for r in small] == [[64, "g", "visible"], [27, "y", "visible"]] and small[0][3] != small[1][3] and [r[4] for r in small] == [64, 27]
          and "64% of the week" in said and "27% of Fable" in said and box[0] >= 36 and box[1] >= 36 and box[2] <= 390, (no_meter, small, said, box))
    keys = page.evaluate("""['week', 'fable'].map(function (k) { var e = document.querySelector('#usageRows [data-key=' + k + '] .u-key'), cs = getComputedStyle(e);
      return [e.getBoundingClientRect().width, cs.backgroundColor === 'rgba(0, 0, 0, 0)']; })""")
    check("a tap on the meter opens the figures in words: what is left of each, set large; which ring it is (a ring for the outer, a dot for the inner); when it resets and when it was read",
          [r[:2] for r in big] == [[64, "g"], [27, "y"]] and all(0 < r[0] - r[4] < 6 and abs(r[5] + (r[0] - r[4]) / 2) < .01 for r in big) and "64%" in words and "27%" in words and "THIS WEEK" in words.upper() and "FABLE" in words.upper()
          and words.count("Resets ") == 1 and "read 4m ago" in words.lower() and fits[0] <= 390 and fits[1] <= fits[2]
          and keys[0][0] > keys[1][0] and keys[0][1] and not keys[1][1] and page.is_hidden("#usageAll"), (big, words, fits, keys))
    state["usage"]["windows"] = [{"key": "week", "left": 12, "resets": now + 3 * 86400, "at": now - 7200}, {"key": "fable", "left": 0, "resets": now + 3 * 86400, "at": now - 7200}]
    page.wait_for_function("document.getElementById('usageRows').innerText.indexOf('12') >= 0", timeout=8000)
    low, words = rings(), page.inner_text("#usageSheet").replace("\n", " ").upper()
    # Escape closes the sheet and reaches nothing behind it: framed in another app's page, the
    # listener behind it closes the whole console.
    page.evaluate("window.__escBehind = 0; document.addEventListener('keydown', function (e) { if (e.key === 'Escape') window.__escBehind++; })")
    page.keyboard.press("Escape")
    closed = not page.evaluate("document.getElementById('usageSheet').classList.contains('open')") and page.evaluate("window.__escBehind") == 0
    check("a week nearly gone is red and says so, a ring with nothing left is empty, and figures two hours old are shown dimmed",
          [r[:3] for r in low] == [[12, "r", "visible"], [0, "r", "hidden"], [12, "r", "visible"], [0, "r", "hidden"]] and "NEARLY OUT" in words and "USED UP" in words
          and "usagebtn stale" in page.get_attribute("#usagebtn", "class") and closed, (low, words, closed))
    # With more than one sign-in kept, the sheet lists them all under the rings (ADR 0033, amendment): what is
    # left of each one's Fable and week, which is in use, and a button that puts another in force.
    alone = page.is_hidden("#usageAll")
    state["usage"]["windows"] = [{"key": "week", "left": 67, "resets": now + 80000, "at": now - 60}, {"key": "fable", "left": 36, "resets": now + 80000, "at": now - 60}]
    state["login"] = {"name": "second", "place": 2, "of": 3, "why": "chosen"}
    state["signins"] = {"every": 120, "reading": False, "at": now - 60, "can_use": True, "signins": [
        {"name": "first", "in_force": False, "answer": "out", "at": now - 60, "windows": [{"key": "week", "left": 50, "resets": now + 3 * 86400}, {"key": "fable", "left": 0, "resets": now + 3 * 86400}]},
        {"name": "second", "in_force": True, "answer": "ok", "at": now - 60, "windows": [{"key": "week", "left": 67, "resets": now + 80000}, {"key": "fable", "left": 36, "resets": now + 80000}]},
        {"name": "a-sign-in-with-a-very-long-name", "in_force": False, "answer": "ok", "at": now - 60, "windows": [{"key": "week", "left": 31, "resets": now + 90000}, {"key": "fable", "left": 100, "resets": now + 90000}]}]}
    page.wait_for_function("document.getElementById('usagebtn').getAttribute('aria-label').indexOf('36% of Fable') >= 0", timeout=8000)
    asked = len([1 for p, b in state["posts"] if p == "/usage/signins"])
    page.click("#usagebtn")
    page.wait_for_function("document.querySelectorAll('#usageSignins .u-si').length === 2", timeout=6000)
    page.wait_for_timeout(350)
    listed = """Array.prototype.map.call(document.querySelectorAll('#usageSignins .u-si'), function (r) {
      var c = r.querySelectorAll('svg .ut');
      return [r.dataset.name, r.querySelector('.u-sin > span').innerText.replace(/\\s+/g, ' '), r.querySelector('.u-sin small').innerText, !!r.querySelector('[data-use]'),
              c[0].getAttribute('class').replace('ut', '').trim() + c[1].getAttribute('class').replace('ut', '').trim(), r.querySelectorAll('svg .ua').length]; })"""
    rows = page.evaluate(listed)
    say = (page.inner_text("#usageAllSay"), page.inner_text("#usageEye"))
    page.screenshot(path="/out/console-usage-signins-390.png")
    fits = page.evaluate("""(function () { var s = document.querySelector('#usageSheet .sheet-in').getBoundingClientRect(), wide = 0;
      document.querySelectorAll('#usageSignins *').forEach(function (e) { wide = Math.max(wide, e.getBoundingClientRect().right); });
      var b = document.querySelector('#usageSignins [data-use]').getBoundingClientRect();
      return [document.documentElement.scrollWidth, s.top, s.bottom, innerHeight, wide, b.height]; })()""")
    check("the sheet names the sign-in in use over the large rings and lists the others under them, each with its own rings, what is left of its week and Fable, and when one with no Fable has it again",
          alone and [r[0] for r in rows] == ["first", "a-sign-in-with-a-very-long-name"] and "second" in say[1].lower() and "in use" in say[1].lower()
          and [r[1] for r in rows] == ["Week 50% · Fable 0%", "Week 31% · Fable 100%"] and rows[0][2].startswith("No Fable until ") and rows[1][2].startswith("Resets ")
          and [r[3] for r in rows] == [True, True] and [r[4] for r in rows] == ["yr", "yg"] and [r[5] for r in rows] == [1, 2]
          and say[0] == "read 1m ago" and len([1 for p, b in state["posts"] if p == "/usage/signins"]) == asked + 1, (alone, rows, say))
    check("the list of sign-ins fits a phone: nothing wider than the screen, the sheet inside it, a button a thumb can press",
          fits[0] <= 390 and fits[1] >= 0 and fits[2] <= fits[3] and fits[4] <= 390 and fits[5] >= 30, fits)
    # One tap arms the button and says what it will do (a tap anywhere else takes it back); the second
    # puts that sign-in in force, and it becomes the one drawn large.
    use = "#usageSignins .u-si[data-name=first] [data-use]"
    page.click(use)
    armed = (page.inner_text(use), page.inner_text("#usageSignins .u-si[data-name=first] .u-sin small"), [b for p, b in state["posts"] if p == "/usage/use"])
    page.click("#usageTitle")
    taken_back = (page.inner_text(use), [b for p, b in state["posts"] if p == "/usage/use"], page.evaluate("document.getElementById('usageSheet').classList.contains('open')"))
    page.click(use)
    page.click(use)
    page.wait_for_function("document.getElementById('usageEye').innerText.toLowerCase().indexOf('first') >= 0", timeout=8000)
    page.wait_for_function("document.querySelectorAll('#usageSignins .u-si').length === 2 && !document.querySelector('#usageSignins .u-si[data-name=first]')", timeout=8000)
    after = (page.evaluate(listed), page.inner_text("#usageNote"))
    check("a sign-in is put in force from the sheet with two taps, by the service and with no agent: the first says what will happen and can be taken back, the second does it",
          armed[0] == "Switch now" and armed[1].startswith("Every chat moves here. No Fable until ") and "fall back" in armed[1] and armed[2] == []
          and taken_back == ("Switch", [], True) and [b for p, b in state["posts"] if p == "/usage/use"] == [{"name": "first"}]
          and [r[0] for r in after[0]] == ["second", "a-sign-in-with-a-very-long-name"] and all(r[3] for r in after[0]) and "Now on first" in after[1], (armed, taken_back, after))
    state["use_fails"] = "busy"
    use = "#usageSignins .u-si[data-name=second] [data-use]"
    page.click(use)
    page.click(use)
    page.wait_for_function("document.getElementById('usageNote').innerText.indexOf('Try again') >= 0", timeout=8000)
    refused = page.evaluate("[document.getElementById('usageEye').innerText.toLowerCase().indexOf('first') >= 0, document.querySelector('#usageSignins .u-si[data-name=second] [data-use]').disabled, document.querySelector('#usageSignins .u-si[data-name=second] [data-use]').innerText]")
    check("a move the service refuses is said in words, the sign-in in use stays the one it was, and the button can be pressed again", refused == [True, False, "Switch"], refused)
    state["use_fails"] = None
    page.keyboard.press("Escape")
    # Nothing could be read of the sign-in in force (it was revoked, or the reading has not come):
    # with others kept the meter stays, empty, because the list behind it is the way to another.
    state["usage"]["windows"] = []
    page.wait_for_function("document.getElementById('usagebtn').getAttribute('aria-label').indexOf('not read yet') >= 0", timeout=8000)
    kept_open = (page.is_visible("#usagebtn"), page.get_attribute("#usagebtn", "aria-label"))
    page.click("#usagebtn")
    page.wait_for_function("document.querySelectorAll('#usageSignins .u-si').length === 2", timeout=6000)
    foot = page.inner_text("#usageFoot")
    page.keyboard.press("Escape")
    state["login"] = {"name": "first", "place": 1, "of": 1, "why": "listed"}
    page.wait_for_function("document.getElementById('usagebtn').hidden", timeout=8000)
    check("with nothing read of the sign-in in force the meter stays when other sign-ins are kept, and still opens the list of them; with one sign-in it goes",
          kept_open == (True, "Usage left: not read yet") and "not read yet" in foot.lower() and "NaN" not in foot and "Infinity" not in foot, (kept_open, foot))
    state["login"] = None
    state["signins"] = None
    state["usage"] = None
    page.wait_for_function("document.getElementById('usagebtn').hidden", timeout=8000)
    # Figures that are not figures (another service's, a damaged one) show no meter and stop nothing:
    # a fault here used to cut short everything the page does with a status after it.
    faults = len(errors)
    for odd in ({"windows": "64"}, {"windows": [None, "x", {"key": "week"}, {"key": "fable", "left": "27"}, {"key": "session", "left": 80, "resets": 0, "at": 0}]}):
        state["usage"], polls = odd, len(state["gets"])
        page.wait_for_function("document.getElementById('usagebtn').hidden", timeout=8000)
        for _ in range(40):
            if sum(1 for p, q in state["gets"][polls:] if p == "/status") >= 2:
                break
            page.wait_for_timeout(250)
    check("figures that are not figures show no meter and fault nothing",
          page.is_hidden("#usagebtn") and len(errors) == faults and page.inner_text("#statetext") != "", (errors[faults:], page.is_hidden("#usagebtn")))
    state["usage"] = None
    label = page.evaluate("""(function(){var d=document.querySelector('.report .doc'), p=d.querySelectorAll('p');
      return [p.length, p[0].innerHTML, p[1] ? p[1].textContent : '', getComputedStyle(d.querySelector('strong')).fontWeight];})()""")
    check("a bold line stands as a label above the text, not run into it", label[0] == 2 and label[1] == "<strong>Checked</strong>" and label[2] == "Fixed and live." and int(label[3]) >= 600, label)
    # What the agent prints is words, never page (ADR 0029): markup in it, its own or passed on from a
    # web page, cannot restyle the console, add a form, or put a control where a finger will land.
    probe = page.evaluate("""(function(){
      var evil = 'MARKUP-PROBE <style>#msg{display:none}#permyes{position:fixed;inset:0;opacity:0}</style>'
        + '<form action="https://evil.example"><input type="password" name="p"><button id="bnAccept" class="conv" data-id="x" style="position:fixed;inset:0">tap</button></form>'
        + '<img src="https://evil.example/x.png" style="position:fixed"><a href="https://ok.example" id="toast" style="position:fixed;inset:0">link</a>';
      var d = document.createElement('div'); d.innerHTML = window.__md(evil); document.getElementById('chat').appendChild(d);
      var out = [d.querySelectorAll('style,form,input,button,[style],[id],[data-id],[name]').length,
                 getComputedStyle(document.getElementById('msg')).display, d.innerText.indexOf('<style>') >= 0 && d.innerText.indexOf('<form') >= 0,
                 document.getElementById('toast') && d.contains(document.getElementById('toast')), d.querySelectorAll('a[href^="https://ok.example"]').length];
      d.remove(); return out; })()""")
    check("markup in what the agent prints is shown as words: no style, form, control or name of the page's own gets through",
          probe[0] == 0 and probe[1] != "none" and probe[2] and not probe[3], probe)
    # A file left for him downloads from the chat (ADR 0019, amendment): its link says "Download", saves
    # in place and opens no tab. The same address with ?open=1, and any other link, still opens beside.
    links = page.evaluate("""(function(){
      var o = location.origin, d = document.createElement('div');
      d.innerHTML = window.__md(o + '/studio/console/files/big%20report.md and ' + o + '/studio/console/files/page.html?open=1 and [the list](' + o + '/studio/console/files/) and https://ok.example/studio/console/files/x.md');
      return Array.prototype.map.call(d.querySelectorAll('a'), function (a) { return [a.textContent, a.getAttribute('download'), a.target]; }); })()""")
    check("a link to a file left for him says Download and saves in place; a page to open, the list and another site's link open beside",
          len(links) == 4 and links[0] == ["Download big report.md", "big report.md", ""] and all(l[1] is None and l[2] == "_blank" for l in links[1:]), links)
    # A new step shows without waiting for the timed poll, and an unchanged chat is not sent again.
    page.wait_for_timeout(3200)
    check("an unchanged chat is not downloaded again", state["same"] >= 1 and state["full"] <= 2, (state["same"], state["full"]))
    # (A step put in before the last answer is not how a record grows: the stand-in says its
    # numbering starts over, as the service does when a record is not the one it read before.)
    MSGS[A].insert(4, {"role": "assistant", "blocks": [{"kind": "tool", "label": "Read urls.py"}], "at": LEFT + 200})
    state["rev"] += 1; state["gen"] += 1
    page.wait_for_function("document.getElementById('chat').innerText.toLowerCase().indexOf('3 steps') >= 0", timeout=6000)
    page.wait_for_timeout(1300)
    check("the page waits on the server for changes and takes up each new state", state["waits"][-1] == stamp() + "|idle" and len(state["waits"]) < 40, state["waits"][-3:])
    page.wait_for_selector(".awayline", timeout=8000)
    line = page.inner_text(".awayline").lower()
    order = page.evaluate("""(function(){var y=function(q){var e=document.querySelector(q);return e?e.getBoundingClientRect().top:-1;};
      var acts=document.querySelectorAll('.acts');
      return [acts.length, acts[0].getBoundingClientRect().top, y('.awayline'), acts[1].getBoundingClientRect().top, y('.report')];})()""")
    check("coming back shows what was done while away, at the point the page was left",
          "since you left at" in line and "3 steps" in line and "finished" in line
          and order[0] == 2 and order[1] < order[2] < order[3] < order[4], (line, order))
    fin = page.inner_text(".report .fin")
    fin = " ".join(fin.split())
    check("a finished answer says how long it took, when it finished and how many steps it was",
          fin.lower().startswith("15min finished ") and fin.lower().endswith(" steps") and page.query_selector(".cutcard") is None, fin)
    page.screenshot(path="/out/console-away-390.png")
    st = page.evaluate("(function(){var e=document.querySelector('.brand .st');return [e.scrollWidth, e.clientWidth];})()")
    check("the status line is not cut off", st[0] <= st[1], st)
    faces = page.evaluate("""document.fonts.ready.then(function () { return Promise.all([document.fonts.load('16px Inter'),
      document.fonts.load('italic 20px playfair')]); }).then(function () { return [document.fonts.check('16px Inter'),
      document.fonts.check('italic 20px playfair'), Array.from(document.fonts).filter(function (f) { return f.status === 'loaded'; })
      .map(function (f) { return f.family.replace(/"/g, '') + ' ' + f.style; })]; })""")
    check("the page draws in its own typefaces, served by the console (Inter, and Playfair for display; ADR 0041)",
          faces[0] and faces[1] and "Inter normal" in faces[2] and "playfair italic" in faces[2], faces)
    wide = page.evaluate("document.documentElement.scrollWidth")
    check("nothing is wider than the phone screen", wide <= 390, wide)

    def posted(path):
        return [b for p, b in state["posts"] if p == path]

    # The terminal view is off: nothing of it is downloaded and no connection streams the screen.
    check("with the terminal view off, the terminal is neither downloaded nor connected",
          page.evaluate("window.__socks.length") == 0 and not [f for f in state.get("static", []) if "xterm.js" in f or "addon-fit" in f], state.get("static"))
    # Each page stays on the chat it chose (ADR 0026). Another device opens the other chat: the
    # service's screen turns to it, and this page neither follows nor sends its words there.
    page.evaluate("document.querySelector('#chat section.entry').__mark = 1")
    state["live"] = B
    full, more = state["full"], state["more"]
    page.wait_for_timeout(4500)
    stayed = [page.inner_text("#brandname"), "Fixed and live" in page.inner_text("#chat"), "Extracting" in page.inner_text("#chat")]
    asked = [q.get("conv", [""])[0] for p, q in state["gets"][-6:] if p in ("/status", "/messages", "/wait")]
    page.fill("#msg", "for the open mic chat")
    page.click("#send")
    page.wait_for_function("document.querySelectorAll('#chat .ask-t').length === 2 && !document.querySelector('.entry.pending')", timeout=8000)
    check("another device opening another chat does not move this page, and what is sent here goes to the chat it was written in",
          stayed == ["Open mic list", True, False] and set(asked) == {A} and posted("/submit")[-1].get("conv") == A
          and MSGS[A][-1]["text"] == "for the open mic chat" and MSGS[B][-1].get("text") != "for the open mic chat", (stayed, asked, posted("/submit")[-1]))
    check("a new message is fetched by itself, not with the whole chat again", state["more"] > more and state["full"] == full, (state["full"] - full, state["more"] - more))
    check("a turn that has not changed is left as it was on the page (its text stays selected, its place kept)",
          page.evaluate("document.querySelector('#chat section.entry').__mark") == 1)
    state["live"] = A
    # A message sent while the one before it is starting is taken into that one's prompt: the record
    # has one ask holding both, a line apart. The second stayed pending under its answer (ADR 0074).
    state["merge"] = []
    page.fill("#msg", "the first of two")
    page.click("#send")
    page.wait_for_timeout(300)
    page.fill("#msg", "the second of two")
    page.click("#send")
    page.wait_for_timeout(300)
    MSGS[A].append({"role": "user", "text": "\n".join(state["merge"]), "at": int(time.time())})
    state["merge"] = None
    state["rev"] += 1
    try:
        page.wait_for_function("!document.querySelector('.entry.pending')", timeout=6000)
        left = 0
    except Exception:  # noqa: BLE001
        left = page.evaluate("document.querySelectorAll('.entry.pending').length")
    check("two messages taken into one prompt are not left pending at the foot of the chat",
          left == 0 and MSGS[A][-1]["text"] == "the first of two\nthe second of two", (left, MSGS[A][-1]["text"]))
    # A message the server could not take stays owed, says so on the phone, and goes again by itself.
    state["fail"]["/submit"] = 1
    n = len(posted("/submit"))
    page.fill("#msg", "goes when the server is back")
    page.click("#send")
    # Read in one moment: on a slow machine the second try can land between separate reads.
    said = page.wait_for_function("""(function(){var e=document.querySelector('.entry.pending .sentnote.owed');
      if (!e) return null; var r=e.getBoundingClientRect(), s=getComputedStyle(e);
      return [e.innerText, r.width > 0 && r.height > 0 && s.visibility !== 'hidden', document.getElementById('msg').value];})()""",
      timeout=8000).json_value()
    page.wait_for_function("!document.querySelector('.entry.pending')", timeout=12000)
    again = posted("/submit")[n:]
    check("a message the server could not take says it is not sent yet, at phone width, and goes again by itself, once",
          said[0].startswith("Not sent yet") and said[1] and said[2] == "" and len(again) == 2 and again[0]["cid"] == again[1]["cid"]
          and [m.get("text") for m in MSGS[A]].count("goes when the server is back") == 1, (said, again))
    # A message the server refuses comes back to the box above what has been typed since: before,
    # it was thrown away if the box was no longer empty.
    # Its tries fail until the second thought is typed, so the refusal cannot come before it does.
    state["fail"]["/submit"] = 99
    state["refuse"] = "queue full"
    page.fill("#msg", "first thought")
    page.click("#send")
    page.wait_for_selector(".entry.pending", timeout=8000)
    page.fill("#msg", "second thought")
    state["fail"]["/submit"] = 0
    page.wait_for_function("document.getElementById('toast').textContent.indexOf('queue is full') >= 0", timeout=12000)
    box = page.input_value("#msg")
    state["refuse"] = None
    check("a refused message is put back in the box above what was typed since, and kept as the draft",
          box == "first thought\n\nsecond thought" and page.query_selector(".entry.pending") is None
          and page.evaluate("localStorage.getItem('con.typing.%s')" % A) == box, (box, page.inner_text("#toast")))
    # On a phone Enter sends, so a new line has its own key: it adds a line where the cursor is and sends nothing.
    n = len(posted("/submit"))
    page.fill("#msg", "line one")
    page.click("#nl")
    page.keyboard.type("line two")
    two = page.input_value("#msg")
    check("the new-line key puts a new line in the box and sends nothing", two == "line one\nline two" and len(posted("/submit")) == n and page.is_visible("#nl")
          and page.evaluate("localStorage.getItem('con.typing.%s')" % A) == two and page.is_hidden("#pushask"), (two, len(posted("/submit")) - n))
    page.fill("#msg", "")
    # A held message taken off the queue can be put back; put back after another chat has been
    # opened, it goes to the chat it was held for, not the one now on the page.
    state["queues"][A] = [{"id": "q1", "text": "held for the open mic chat", "at": int(time.time())}]
    page.wait_for_selector("#queue [data-rm]", timeout=8000)
    page.click("#queue [data-rm]")
    page.wait_for_function("document.getElementById('toast').textContent.indexOf('Removed') >= 0 && !document.querySelector('#queue [data-rm]')", timeout=6000)
    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % B)
    page.click('.conv[data-id="%s"]' % B)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Extracting the console') >= 0", timeout=8000)
    n = len(posted("/submit"))
    page.click("#toast button")
    page.wait_for_timeout(1200)
    undo = posted("/submit")[n:]
    check("Undo of a removed held message sends it to the chat it was held for, though another chat is now on the page",
          len(undo) == 1 and undo[0].get("conv") == A and undo[0].get("text") == "held for the open mic chat" and "held for the open mic chat" not in page.inner_text("#chat"), undo)
    del MSGS[A][-1]
    state["rev"] += 1; state["gen"] += 1
    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % A)
    page.click('.conv[data-id="%s"]' % A)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0 && document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=8000)
    # What the page says of a send or a removal is what the server did (ADR 0074). On the live page
    # on 2026-12-23 a × on a message the chat had just taken said "Removed", with an Undo that would
    # send it twice; a double tap on the lower of two queued messages took off both; every send
    # flashed "not reached the server yet"; a plain send into work said it would be read at the next
    # step; a queue held by Stop said "sending shortly"; a chat starting was said to have work.
    state["queues"][A] = [{"id": "q2", "text": "taken a moment ago", "at": int(time.time())}]
    state["rm_late"] = "sent"
    quiet = "(function(){var t=document.getElementById('toast');t.classList.remove('show');t.textContent='';})()"
    page.wait_for_selector("#queue [data-rm]", timeout=8000)
    page.evaluate(quiet)
    page.click("#queue [data-rm]")
    page.wait_for_function("document.getElementById('toast').classList.contains('show') && /Removed|Too late|off the queue/.test(document.getElementById('toast').textContent) && !document.querySelector('#queue [data-rm]')", timeout=6000)
    late = [page.inner_text("#toast"), page.query_selector("#toast button") is not None]
    page.wait_for_timeout(700)
    state["queues"][A] = [{"id": "q3", "text": "the first of two", "at": int(time.time())}, {"id": "q4", "text": "the second of two", "at": int(time.time())}]
    state["rev"] += 1
    page.wait_for_function("document.querySelectorAll('#queue [data-rm]').length === 2", timeout=8000)
    n = len(posted("/queue/remove"))
    x = page.query_selector_all("#queue [data-rm]")[1].bounding_box()
    page.mouse.click(x["x"] + x["width"] / 2, x["y"] + x["height"] / 2)
    page.wait_for_timeout(150)
    page.mouse.click(x["x"] + x["width"] / 2, x["y"] + x["height"] / 2)
    page.wait_for_timeout(700)
    taps = [b.get("id") for b in posted("/queue/remove")[n:]]
    check("a removal the server refuses, the chat having taken the message, is not called removed and offers no Undo (ADR 0074)",
          "gone to the chat" in late[0] and not late[1], late)
    check("a double tap on the lower of two queued messages takes off that one only", taps == ["q4"], taps)
    state["queues"][A] = []
    state["work"] = {"phrase": "Roosting…", "elapsed": 5}
    state["rev"] += 1
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('working') >= 0 && document.getElementById('queue').hidden", timeout=8000)
    state["hold_submit"] = True
    page.fill("#msg", "for after this turn")
    page.click("#send")
    page.wait_for_timeout(700)
    flight = page.evaluate("[!document.getElementById('owed').hidden, (document.querySelector('.entry.pending .sentnote') || {}).textContent || '']")
    state["hold_submit"] = False
    state["queues"][A] = [{"id": "q5", "text": "for after this turn", "at": int(time.time())}]
    state.pop("held_submit").fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "state": "queued", "conv": A, "queue": state["queues"][A]}))
    page.wait_for_function("document.querySelector('#queue [data-rm]') && !document.querySelector('.entry.pending')", timeout=8000)
    check("a message on its way is not said to be owed, nor to be read at the next step when the chat is at work", flight == [False, ""], flight)
    state["work"] = None
    state["stopped"] = True
    state["rev"] += 1
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('working') < 0 && !/sends when/.test(document.querySelector('#queue .qhead').textContent)", timeout=8000)
    page.wait_for_timeout(300)
    held = page.inner_text("#queue .qhead")
    state["stopped"] = False
    state["queues"][A] = []
    state["submit_answer"] = {"ok": True, "state": "queued", "held": "starting", "conv": A, "queue": [{"id": "q6", "text": "first words", "at": int(time.time())}]}
    page.fill("#msg", "first words")
    page.evaluate(quiet)
    page.click("#send")
    page.wait_for_function("document.getElementById('toast').classList.contains('show') && /goes in|Queued/.test(document.getElementById('toast').textContent)", timeout=6000)
    starting = page.inner_text("#toast")
    state.pop("submit_answer")
    state["rev"] += 1
    page.wait_for_function("document.getElementById('queue').hidden", timeout=8000)
    check("a queue held by Stop says so, and a message held while its chat starts is not said to wait for work",
          "you stopped" in held and "as soon as the chat is ready" in starting, (held, starting))
    page.click("#menu")
    page.wait_for_selector(".conv")
    rows = page.eval_on_selector_all(".conv", "els => els.map(e => [e.dataset.id, e.className, e.innerText, e.dataset.running || ''])")
    drawn = [r[0] for r in rows]
    heads = page.eval_on_selector_all("#convlist .dgroup", "els => els.map(e => e.textContent)")
    check("the chats at work come first, under their own heading, and the rest by day", drawn == [B, A, C] and heads[0] == "Working" and len(heads) >= 2, (drawn, heads))
    rows.sort(key=lambda r: [A, B, C].index(r[0]))
    check("the chat list shows the chats by name, the other one working, a cut off one as unfinished",
          len(rows) == 3 and "live" in rows[0][1] and "working" in rows[1][2] and rows[1][3] == "1"
          and "Homelab failover" in rows[2][2] and "unfinished" in rows[2][2], rows)
    check("a chat with messages waiting for it says how many, in the list", "2 queued" in rows[1][2] and "queued" not in rows[0][2], rows[1][2])
    # On a sign-in other than the first choice (ADR 0031), the menu says so; on the first, it says nothing.
    quiet_first = page.is_hidden("#loginnote")
    state["work"] = {"login": {"name": "second", "place": 2, "of": 3, "why": "fallback"}}
    page.wait_for_function("!document.getElementById('loginnote').hidden", timeout=8000)
    lw = page.inner_text("#loginnote")
    state["work"] = {"login": {"name": "second", "place": 2, "of": 3, "why": "chosen"}}
    page.wait_for_function("document.getElementById('loginnote').textContent.indexOf('by hand') > 0", timeout=8000)
    lh = page.inner_text("#loginnote")
    state["work"] = None
    page.wait_for_function("document.getElementById('loginnote').hidden", timeout=8000)
    check("the menu says when the chats are on a sign-in other than the first (one put there by hand is not said to go back), and stops saying it when they are back",
          quiet_first and "sign-in 2 of 3 (second)" in lw and "goes back by itself" in lw and "sign-in 2 of 3 (second)" in lh and "goes back" not in lh
          and page.evaluate("document.documentElement.scrollWidth") <= 390, (lw, lh))
    foot = page.eval_on_selector_all(".dfoot .drow", "els => els.map(e => e.id)")
    rows = [x for x in os.environ.get("CONSOLE_MENU_ROWS", "").split(",") if x]
    check("the menu has this console's own rows (%s), and preview and versions are out of sight until the service has them" % (", ".join(rows) or "none"),
          all(x in foot for x in rows) and page.is_hidden("#previewtoggle")
          and page.is_hidden("#tabvers"), foot)
    # The same page serves a console that publishes one site: when the service says it has preview and
    # versions, their controls appear; when it does not, they are out of sight (ADR 0016).
    state["features"] = ["preview", "versions"]
    page.wait_for_function("!document.getElementById('tabs').hidden", timeout=8000)
    page.click("#tabvers")
    page.wait_for_function("document.getElementById('versionlist').innerText.indexOf('Hours on the home page') >= 0", timeout=8000)
    shown = page.is_visible("#previewtoggle") and page.is_visible("#tabvers") and page.is_visible("#versionlist")
    # After an undo the live version is not the newest row. Restore is offered only on rows before the
    # live one, and asks for that many publishes back from it, never for "0" (which once rolled the
    # newest change away).
    state["versions"] = [{"sha": "ccc", "summary": "Newest change", "at": 1797386300, "current": False, "back": 0},
                         {"sha": "bbb", "summary": "Hours on the home page", "at": 1797386200, "current": True, "back": 0},
                         {"sha": "aaa", "summary": "First version", "at": 1797386100, "current": False, "back": 1}]
    state["changes"] = [{"at": 1797386280, "summary": "Published the poem 'Salt'", "kind": "magazine"}]
    page.click("#tabvers")
    page.wait_for_function("document.getElementById('versionlist').innerText.indexOf('First version') >= 0", timeout=8000)
    page.wait_for_function("document.getElementById('changelist').innerText.indexOf('Salt') >= 0", timeout=8000)
    check("a site's changes that are not publishes are listed under the versions, and commits are not repeated there",
          "Changes to the magazine" in page.inner_text("#changelist") and "A commit" not in page.inner_text("#changelist") and not page.query_selector("#changelist button"), page.inner_text("#changelist"))
    state["changes"] = None
    vers = page.eval_on_selector_all("#versionlist .ver", "els => els.map(e => [e.innerText.replace(/\\s+/g, ' ').trim(), (e.querySelector('button.restore') || {dataset: {}}).dataset.n || ''])")
    page.once("dialog", lambda d: d.accept())
    page.click("#versionlist button.restore")
    page.wait_for_timeout(600)
    check("only a version before the live one can be restored, and Restore asks for it by its distance from the live one",
          [v[1] for v in vers] == ["", "", "1"] and "Undone" in vers[0][0] and "Live" in vers[1][0] and ("/undo", {"n": 1}) in state["posts"], (vers, state["posts"][-1:]))
    state["versions"] = None
    state["features"] = []
    page.wait_for_function("document.getElementById('tabs').hidden", timeout=8000)
    check("preview and versions show only when the service has them, and go when it does not",
          shown and page.is_hidden("#previewtoggle") and page.is_hidden("#versionlist") and page.is_visible("#convlist"))
    page.wait_for_timeout(450)  # the drawer has finished sliding in, so the picture shows the list
    page.screenshot(path="/out/console-chats-390.png")
    # A console whose service says more about the work (plain words, a step count, a command left
    # running) has it shown; one whose service does not is unchanged.
    page.click("#dclose")
    state["work"] = {"plain": "Editing the home page", "steps": 3, "note": "Changing the opening hours", "elapsed": 12}
    page.wait_for_function("(document.getElementById('chatactx') || {}).textContent === 'Editing the home page'", timeout=8000)
    said = [page.inner_text("#chatactx"), page.inner_text("#chatactcnt"), page.inner_text("#chatactnote")]
    # What it is saying now is laid out and shown whole. On 2026-12-28 a note's paragraphs and list ran
    # together into one block cut to two lines, with nothing to tap (ADR 0090).
    state["work"] = {"plain": "Editing the home page", "steps": 3, "elapsed": 14, "note": "Two causes, **both** found:\n\n- " + "the first of them, told at length, " * 5 + "\n- the second\n\nThe last words of the note."}
    page.wait_for_function("document.querySelectorAll('#chatactnote li').length === 2", timeout=8000)
    whole = page.evaluate("(function(){var n=document.getElementById('chatactnote');return [n.scrollHeight-n.clientHeight, n.getBoundingClientRect().height>100, n.scrollWidth-n.clientWidth, n.innerText.indexOf('**')<0 && /last words of the note\\.\\s*$/.test(n.innerText)];})()")
    check("what the agent is saying now is laid out and shown whole on the working line", whole[0] <= 1 and whole[1] and whole[2] <= 1 and whole[3], whole)
    page.screenshot(path="/out/console-note-390.png")
    state["work"] = None
    state["job"] = {"running": 1, "since": int(time.time()) - 90}
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('still running') >= 0", timeout=8000)
    job = page.is_visible("#chatact") and "still running in the background" in page.inner_text("#chatactx")
    state["job"] = None
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=8000)
    check("plain words, a step count and a command left running show when the service reports them",
          [said[0], said[1].lower(), said[2]] == ["Editing the home page", "step 3", "Changing the opening hours"] and job and not page.is_visible("#chatact"), (said, job))
    # Words read off the agent's screen, then in the record before its next step is on screen: shown
    # once. On 2026-12-28 each turn's opening words stood twice, in the chat and under the working line.
    had, was = len(MSGS[A]), dict(TAIL[A])
    now, opening = int(time.time()), "Looking at the page first, then the service."
    MSGS[A] += [{"role": "user", "text": "why is it doubled", "at": now - 20}]
    TAIL[A].update(open=True, at=now - 10, age=10)
    SAID[A] = [{"at": now - 10, "text": opening, "k": "lookingatthepagefirstthentheservice"}]
    state["work"] = {"phrase": "Roosting…", "elapsed": 9}
    state["rev"] += 1
    count = "document.getElementById('stage').innerText.split('%s').length - 1" % opening
    page.wait_for_function(count + " === 1", timeout=8000)
    MSGS[A] += [{"role": "assistant", "blocks": [{"kind": "text", "text": opening}], "at": now - 11}]
    SAID[A] = []
    state["work"] = {"phrase": "Roosting…", "elapsed": 12, "note": opening}
    state["rev"] += 1
    page.wait_for_function("document.getElementById('stage').innerText.indexOf('why is it doubled') >= 0", timeout=8000)
    page.wait_for_timeout(4000)
    times = page.evaluate(count)
    check("what the agent says as a turn begins is shown once, when the record and its screen both have it", times == 1, times)
    del MSGS[A][had:], SAID[A]
    TAIL[A].clear(); TAIL[A].update(was)
    state["work"] = None
    state["rev"] += 1
    # A chat with helper agents, and a message sent into its work (ADR 0018). On 2026-12-17 such a
    # chat looked stopped: nothing said it was working, the messages sent to it sat in the page with
    # no word of what became of them, and a card called it cut off.
    had, was = len(MSGS[A]), dict(TAIL[A])
    now = int(time.time())
    MSGS[A] += [{"role": "user", "text": "now audit every app", "at": now - 300},
                {"role": "assistant", "blocks": [{"kind": "tool", "label": "Agent"}], "at": now - 290},
                {"role": "user", "text": "and include the droplet", "midturn": True, "at": now - 60},
                {"role": "assistant", "blocks": [{"kind": "tool", "label": "Read notes.md"}], "at": now - 50}]
    TAIL[A].update(open=True, at=now - 50, age=50)
    state["work"] = {"phrase": "Roosting…", "elapsed": 420}
    state["helpers"] = {"agents": 6, "shells": 0}
    state["rev"] += 1
    page.wait_for_function("(document.getElementById('chatactcnt') || {}).textContent.indexOf('6 helpers') >= 0", timeout=8000)
    page.wait_for_selector(".mid .got", timeout=8000)
    got = page.inner_text(".mid .got")
    page.wait_for_timeout(300)
    page.screenshot(path="/out/console-helpers-390.png")
    check("a message sent into a chat's work says it was read and that the chat is still working, and the working line counts its helpers",
          got.startswith("Read while it was working") and got.endswith("still working") and page.is_visible("#chatact"), got)
    rail = page.evaluate("""(function(){var rows=Array.prototype.map.call(document.querySelectorAll('#chat .trail .step'),function(e){return Math.round(e.getBoundingClientRect().height);});
      var mid=document.querySelector('#chat .trail .mid').getBoundingClientRect(), above=document.querySelector('#chat .trail .mid').previousElementSibling.getBoundingClientRect();
      var card=document.getElementById('chatact'), clock=document.getElementById('chatacttm');
      return {rows:rows, apart:Math.round(mid.top-above.bottom), clock:parseFloat(getComputedStyle(clock).fontSize), text:parseFloat(getComputedStyle(document.getElementById('chatactx')).fontSize),
              said:getComputedStyle(document.getElementById('chatactstep')).display, now:(document.querySelector('#chat .trail .step.now .tl')||{}).textContent||''};})()""")
    check("every step keeps its own line on the rail whatever its kind, a message sent mid-turn sits clear of the step above it, and the clock is the largest thing on the working card",
          rail["rows"] and min(rail["rows"]) >= 28 and rail["apart"] >= 0 and rail["clock"] > rail["text"] * 1.4, rail)
    # Send now, while it works: the message waits in Claude Code until the next step, then is read.
    state["midwork"] = [None]
    page.fill("#msg", "one more thing")
    page.wait_for_selector("#sendnow:not([hidden])", timeout=8000)
    page.click("#sendnow")
    page.wait_for_selector(".entry.pending .sentnote", timeout=8000)
    note = page.inner_text(".entry.pending .sentnote")
    MSGS[A].append({"role": "user", "text": "one more thing", "midturn": True, "at": now})
    state["rev"] += 1
    page.wait_for_function("document.querySelectorAll('.mid .got').length === 2 && !document.querySelector('.entry.pending')", timeout=8000)
    check("a message sent now into a chat's work says at once that it was sent and the chat keeps working, then that it was read",
          note.startswith("Sent") and "keeps working" in note and state["midwork"][-1].get("now") is True and page.is_visible("#chatact"), (note, state["midwork"]))
    # A double tap on Send: sending empties the box, which makes the same button Stop. The second
    # tap must not stop the chat the message just went to. A tap on Stop itself stops this chat.
    page.fill("#msg", "a double tap")
    page.dblclick("#send")
    page.wait_for_timeout(900)
    after_double = [len([b for b in state["midwork"] if b and b.get("text") == "a double tap"]), len(posted("/interrupt"))]
    MSGS[A].append({"role": "user", "text": "a double tap", "midturn": True, "at": now})
    state["rev"] += 1
    page.wait_for_function("!document.querySelector('.entry.pending')", timeout=8000)
    # Stop is said the moment it is tapped (ADR 0055). The server's answer is held back here, and
    # the page already says so; on 2026-12-18 nothing on it moved until the answer came, and then
    # it went on saying the helpers were working.
    stop_view = """(function(){var b=document.getElementById('send');return [b.getAttribute('aria-label'), b.classList.contains('stop'), b.classList.contains('going'), b.disabled,
      document.getElementById('statetext').textContent, (document.getElementById('chatactx')||{}).textContent||''];})()"""
    state["hold_stop"] = True
    page.click("#send")
    said = page.evaluate(stop_view)
    page.wait_for_timeout(1500)  # statuses that still say "working" come back meanwhile: it goes on saying stopping
    waiting = page.evaluate(stop_view)
    page.screenshot(path="/out/console-stopping-390.png")
    state["hold_stop"] = False
    state["midwork"] = None
    state["work"] = None
    state["helpers"] = None
    state["stopped"] = True
    state["rev"] += 1
    state.pop("held_stop").fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "helpers": 6}))
    page.wait_for_function("document.getElementById('toast').textContent.indexOf('Stopped, with its 6 helpers') >= 0", timeout=8000)
    after = page.evaluate(stop_view)
    check("a double tap on Send sends once and stops nothing; Stop stops the chat on this page",
          after_double == [1, 0] and posted("/interrupt") == [{"conv": A}], (after_double, posted("/interrupt")))
    check("Stop is said the moment it is tapped, before the server answers, and until the chat is seen stopped; then the page says it stopped, with its helpers (ADR 0055)",
          said == ["Stopping", True, True, False, "stopping…", "Stopping…"] and waiting == said
          and after[:4] == ["Send", False, False, True] and "ready" in after[4], (said, waiting, after))
    # Its own turn over and helpers still out: they are what there is to stop, so Stop is offered.
    state["stopped"] = False
    state["helpers"] = {"agents": 6, "shells": 0}
    state["rev"] += 1
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('helpers working') >= 0", timeout=8000)
    line = page.inner_text("#chatactx")
    offered = page.evaluate(stop_view)
    page.wait_for_timeout(9000)
    check("with its own turn over and helpers still at it, the chat says they are still working and is not called cut off",
          line.startswith("6 helpers are still working") and page.is_visible("#chatact") and page.query_selector(".cutcard") is None
          and "dot working" in page.get_attribute("#dot", "class"), (line, page.inner_text("#chat")[-200:]))
    stops = len(posted("/interrupt"))
    state["stop_stops"] = True
    page.evaluate("document.getElementById('toast').textContent = ''")
    page.click("#send")
    page.wait_for_function("document.getElementById('toast').textContent.indexOf('Stopped, with its 6 helpers') >= 0"
                           " && document.getElementById('statetext').textContent.indexOf('stopping') < 0", timeout=8000)
    state["stop_stops"] = False
    check("Stop is offered while only its helpers are at work, and stops them (ADR 0055)",
          offered[:4] == ["Stop", True, False, False] and len(posted("/interrupt")) == stops + 1 and "ready" in page.inner_text("#statetext"),
          (offered, posted("/interrupt")[stops:], page.inner_text("#statetext")))
    del MSGS[A][had:]
    TAIL[A].clear(); TAIL[A].update(was)
    state["helpers"] = {"agents": 0, "shells": 2}
    state["rev"] += 1; state["gen"] += 1
    page.wait_for_function("(document.getElementById('chatactx') || {}).textContent.indexOf('2 commands it started are still running') >= 0", timeout=8000)
    left = [page.inner_text("#chatactx"), page.inner_text("#statetext")]
    check("a stopped chat with commands still running says it was stopped and that nothing more happens until he writes (ADR 0055)",
          left[0].startswith("You stopped this. 2 commands it started are still running") and "until you write" in left[0] and left[1] == "stopped", left)
    state["stopped"] = False
    state["rev"] += 1
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('still running') >= 0", timeout=8000)
    state["helpers"] = None
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=8000)
    check("commands it left running are named too, and the line goes when nothing is left", not page.is_visible("#chatact") and page.query_selector(".cutcard") is None)
    # An agent that has frozen (ADR 0023): its screen says working and has not moved. The page says
    # so, with when it is started again, in place of a working line that would be a lie.
    state["work"] = {"phrase": "Roosting…", "elapsed": 420, "stuck": 70, "restart_in": 110}
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('not responding') >= 0", timeout=8000)
    page.wait_for_timeout(1200)
    said = (page.inner_text("#chatactx"), page.inner_text("#chatactslow"))
    page.screenshot(path="/out/console-stuck-390.png")
    wide = page.evaluate("document.documentElement.scrollWidth")
    whole = page.evaluate("(function(){var e=document.getElementById('chatactslow');return e.scrollWidth<=e.clientWidth+1})()")
    state["work"] = None
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=8000)
    check("a chat whose agent has frozen says it is not responding and when it is started again, in full at phone width",
          said[0] == "Not responding" and "Nothing has moved for 1m 1" in said[1] and "It is started again in 1m " in said[1] and wide <= 390 and whole and not page.is_visible("#chatact"), (said, wide, whole))
    # Another chat has stopped to ask (ADR 0018): on 2026-12-17 one waited two hours for an answer
    # behind a small number on the Chats button. The page names it whichever chat is on screen.
    quiet = page.is_hidden("#asking")
    state["asking"] = [{"id": B, "title": "Shareable console"}]
    page.wait_for_selector("#asking:not([hidden])", timeout=8000)
    said = page.inner_text("#asking")
    page.screenshot(path="/out/console-asking-390.png")
    wide = page.evaluate("document.documentElement.scrollWidth")
    state["asking"] = None
    page.wait_for_selector("#asking", state="hidden", timeout=8000)
    check("a chat that has stopped to ask is named on the page while another chat is on screen, and the line goes when it is answered",
          quiet and said.startswith("Shareable console is waiting for your OK") and wide <= 390, (quiet, said, wide))
    page.fill("#msg", "a draft for the open mic chat")
    page.click("#menu")
    page.wait_for_selector(".conv")
    page.click('.conv[data-id="%s"]' % B)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Extracting the console') >= 0", timeout=12000)
    check("opening the other chat asks the service for it and shows its messages",
          ("/resume", {"id": B}) in state["posts"] and "Fixed and live" not in page.inner_text("#chat"), state["posts"])
    check("each chat keeps its own unsent words: the other chat's box is empty", page.input_value("#msg") == "", page.input_value("#msg"))
    pan = page.evaluate("(function(){var w=document.getElementById('chatwrap');return [w.scrollWidth, w.clientWidth];})()")
    check("a long path or a long line of code in a working turn does not make the chat pan sideways", pan[0] <= pan[1] + 1, pan)
    check("a chat this phone has not left shows no away line", page.query_selector(".awayline") is None)
    page.wait_for_selector(".cutcard", timeout=15000)
    cut = page.inner_text(".cutcard")
    check("a chat that was cut off says so and offers to continue", "Stopped before finishing" in cut and "Continue" in cut and page.query_selector(".fin") is None, cut)
    state["keeper"] = {"state": "will", "tries": 1, "in": 30}
    page.wait_for_function("document.querySelector('.cutcard') && document.querySelector('.cutcard').innerText.indexOf('restarting by itself') >= 0", timeout=12000)
    check("when the console is about to restart a cut off chat itself, the card says so", page.inner_text("#cutgo") == "Now", page.inner_text(".cutcard"))
    state["keeper"] = {"state": "gave-up", "tries": 4, "in": 0}
    page.wait_for_function("document.querySelector('.cutcard') && document.querySelector('.cutcard').innerText.indexOf('needs you') >= 0", timeout=12000)
    check("when it has given up, the card says how often it tried", "Cut off 4 times" in page.inner_text(".cutcard") and page.inner_text("#cutgo") == "Continue", page.inner_text(".cutcard"))
    state["keeper"] = None
    page.wait_for_function("document.querySelector('.cutcard') && document.querySelector('.cutcard').innerText.indexOf('Stopped before finishing') >= 0", timeout=12000)
    page.screenshot(path="/out/console-cut-390.png")
    wide = page.evaluate("document.documentElement.scrollWidth")
    check("the cut-off card fits the phone screen", wide <= 390, wide)
    page.click("#cutno")
    page.wait_for_function("!document.querySelector('.cutcard')", timeout=8000)
    page.wait_for_timeout(3000)
    check("Dismiss tells the service and the card stays away", ("/dismiss", {"id": B}) in state["posts"] and page.query_selector(".cutcard") is None, state["posts"][-2:])
    TAIL[B].pop("dismissed")
    state["rev"] += 1
    page.wait_for_selector(".cutcard", timeout=15000)
    page.click("#cutgo")
    page.wait_for_function("!document.querySelector('.cutcard')", timeout=8000)
    check("Continue sends the request to carry on, to this chat", any(p == "/submit" and b.get("text", "").startswith("Continue from where") and b.get("conv") == B for p, b in state["posts"]), state["posts"][-2:])
    HELPER = {"command": "H=$(mktemp -d)\nrm -f $H/live/login-override", "approve": True, "who": "general-purpose", "what": "Run the probe script",
              "why": "This shell -c script runs rm and could not be checked", "reason": "This shell -c script runs rm and could not be checked", "limit": None, "wait": 95}
    state["perm"] = dict(HELPER, until=time.time() + 95)
    page.wait_for_selector("#permyes", timeout=12000)
    page.screenshot(path="/out/console-allow-390.png")
    card = page.inner_text(".permcard")
    check("the question says who asks, what would run, why, and when the answer becomes no",
          "A helper agent needs your OK" in card and "could not be checked" in card and "rm -f $H/live" in card and "becomes no in 1:" in card, card)
    page.wait_for_timeout(3200)
    check("the time left counts down between looks", page.inner_text("#permwait") != [l for l in card.splitlines() if "becomes no" in l][0], page.inner_text("#permwait"))
    page.fill("#msg", "use the other folder")
    page.click("#send")
    page.wait_for_function("document.getElementById('toast').innerText.indexOf('Held until') >= 0", timeout=8000)
    check("a message typed under a question is held, and the page says what it waits for", page.query_selector("#permyes") is not None, page.inner_text("#toast"))
    page.click("#permyes")
    page.wait_for_function("!document.getElementById('permyes')", timeout=8000)
    check("Allow sends the answer for this chat and this question, and the card goes",
          posted("/respond")[-1] == {"decision": "approve", "conv": B, "who": HELPER["who"], "command": HELPER["command"], "what": HELPER["what"]}
          and "Allowed. Its helper carries on" in page.inner_text("#toast"), state["posts"][-2:])
    # Another question straight after: it shows at once (it used to be held off the page for eight
    # seconds), and an answer that arrives after the question has changed answers nothing.
    Q2 = dict(HELPER, command="rm -f /tmp/work-1234/x", what="Remove a scratch file")
    Q3 = dict(HELPER, command="rm -rf /var/lib/app-data/storage/demo", what="Remove a folder")
    state["perm"] = dict(Q2)
    page.wait_for_function("(document.querySelector('.permcard') || {innerText: ''}).innerText.indexOf('work-1234') >= 0", timeout=5000)
    state["respond_changed"] = dict(Q3)
    page.click("#permyes")
    page.wait_for_function("(document.querySelector('.permcard') || {innerText: ''}).innerText.indexOf('storage/demo') >= 0", timeout=6000)
    check("an Allow that arrives after the question changed answers nothing, says so, and the new question is shown",
          posted("/respond")[-1].get("command") == Q2["command"] and "Nothing was answered" in page.inner_text("#toast") and state["perm"] and state["perm"]["command"] == Q3["command"],
          (posted("/respond")[-1], page.inner_text("#toast")))
    page.click("#permno")
    page.wait_for_function("!document.getElementById('permno')", timeout=8000)
    page.wait_for_timeout(9000)
    state["perm"] = {"command": "touch probe.txt", "approve": True, "who": "", "what": "", "why": "", "reason": "needs your ok", "limit": None, "wait": None}
    page.wait_for_selector("#permyes", timeout=12000)
    check("a question with no time limit shows none", "becomes no" not in page.inner_text(".permcard") and "The agent needs your OK" in page.inner_text(".permcard"), page.inner_text(".permcard"))
    page.fill("#msg", "ok")
    page.click("#send")
    page.wait_for_function("!document.getElementById('permyes')", timeout=8000)
    check("a plain ok typed under the question answers it", "Allowed" in page.inner_text("#toast") and state["posts"][-1][0] == "/submit" and state["posts"][-1][1].get("text") == "ok", state["posts"][-2:])
    page.wait_for_timeout(9000)
    state["perm"] = {"command": "", "approve": False, "reason": "is asking a question: answer it in the terminal view"}
    page.wait_for_selector("#permno", timeout=12000)
    check("a dialog that is not a yes/no offers no Allow", page.query_selector("#permyes") is None and "Cancel it" in page.inner_text(".permcard"), page.inner_text(".permcard"))
    state["perm"] = None
    page.wait_for_function("!document.getElementById('permno')", timeout=12000)
    # Choosing a chat this phone has shown before paints it at once, before the server has answered.
    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % A)
    state["down"] = True
    page.click('.conv[data-id="%s"]' % A)
    page.wait_for_timeout(250)
    now = [page.inner_text("#chat"), page.inner_text("#brandname"), page.inner_text("#statetext"), page.input_value("#msg")]
    page.wait_for_timeout(3200)
    held = page.inner_text("#chat")
    check("a chat chosen from the list shows at once from the view kept on the phone, with the words left unsent in it",
          "Fixed and live" in now[0] and "Extracting the console" not in now[0] and now[1] == "Open mic list" and now[2] == "opening…"
          and now[3] == "a draft for the open mic chat" and "Fixed and live" in held and "Extracting the console" not in held, now[1:])
    state["down"] = False
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    page.fill("#msg", "")
    # A chat this phone has never shown, with the service not turning to it: it opens from its
    # record all the same. It is long: the newest turns come first and the rest when asked for.
    state["hold_resume"] = True
    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % C)
    page.click('.conv[data-id="%s"]' % C)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Failover answer 39') >= 0", timeout=6000)
    asks = page.eval_on_selector_all("#chat .ask-t", "els => els.map(e => e.textContent)")
    said = page.evaluate("""(function(){var s=document.querySelector('[data-k^="t117|"]'); if(!s) return null;
      var n=s.querySelector('.trail .note'), st=s.querySelector('.trail .step, .trail .acts'), r=s.querySelector('.report .doc');
      return [n ? n.textContent : '', n && st ? !!(n.compareDocumentPosition(st) & 4) : false, r ? r.textContent : '', !!(n && n.querySelector('strong'))];})()""")
    check("what the agent said between its steps is on the page where it was said: before the step that followed, and never in place of the answer",
          said and said[0].startswith("Reading the notes first") and said[1] and said[2].startswith("Failover answer 39") and said[3], said)
    check("a chat opens from its record without waiting for the service to turn to it, from the start of a turn",
          state["live"] != C and asks[0] == "failover question 36" and page.is_visible("#earlier") and page.inner_text("#brandname") == "Homelab failover", (state["live"], asks[:2]))
    page.evaluate("document.getElementById('chatwrap').scrollTop = 0")
    top = page.evaluate("document.querySelector('[data-k^=\"t108|\"] .ask-t').getBoundingClientRect().top")
    page.evaluate("document.getElementById('earlier').click()")
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('failover question 32') >= 0", timeout=6000)
    asks = page.eval_on_selector_all("#chat .ask-t", "els => els.map(e => e.textContent)")
    top2 = page.evaluate("document.querySelector('[data-k^=\"t108|\"] .ask-t').getBoundingClientRect().top")
    check("Show earlier brings the turns before, above what was there, without moving what is being read",
          asks[0] == "failover question 32" and asks[4] == "failover question 36" and abs(top - top2) < 3 and page.inner_text("#earlier") == "Show earlier messages", (asks[:5], top, top2))
    page.evaluate("document.getElementById('chatwrap').scrollTop = 0")
    page.wait_for_timeout(450)  # the drawer has finished sliding away
    page.screenshot(path="/out/console-earlier-390.png")
    # A load of earlier messages that fails says so and can be asked for again.
    state["fail_before"] = 1
    page.evaluate("document.getElementById('earlier').click()")
    page.wait_for_function("document.getElementById('toast').textContent.indexOf('Could not load earlier') >= 0", timeout=6000)
    label = page.inner_text("#earlier")
    page.evaluate("document.getElementById('earlier').click()")
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('failover question 28') >= 0", timeout=6000)
    check("a load of earlier messages that fails says so, and the button asks again", label == "Show earlier messages" and page.inner_text("#earlier") == "Show earlier messages", label)
    # The earlier turns he asked for stay when the chat goes on, and when the page comes back to
    # it from the view kept on the phone: they used to be thrown away by the next change.
    page.wait_for_function("(localStorage.getItem('con.chat.%s') || '').indexOf('failover question 28') > 0" % C, timeout=8000)
    page.reload()
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Failover answer 39') >= 0 && document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=10000)
    page.evaluate("document.getElementById('earlier').click()")
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('failover question 24') >= 0", timeout=6000)
    MSGS[C].append({"role": "user", "text": "one more failover question", "at": int(time.time())})
    state["rev"] += 1
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('one more failover question') >= 0", timeout=8000)
    page.wait_for_timeout(600)
    asks = page.eval_on_selector_all("#chat .ask-t", "els => els.map(e => e.textContent)")
    check("earlier turns that were asked for stay on the page when the chat goes on, also after the page was reopened",
          asks[0] == "failover question 24" and len(asks) == 17 and asks[-1] == "one more failover question", (asks[0], len(asks)))
    del MSGS[C][-1]
    state["rev"] += 1; state["gen"] += 1
    state["hold_resume"] = False
    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % A)
    page.click('.conv[data-id="%s"]' % A)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0 && document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=12000)
    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % B)
    page.click('.conv[data-id="%s"]' % B)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Extracting the console') >= 0 && document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=12000)
    # Coming back with the server out of reach: the last view at once, a plain state, then recovery.
    page.wait_for_function("(localStorage.getItem('con.chat.%s') || '').indexOf('Extracting') > 0 && JSON.parse(localStorage.getItem('con.chats'))[0] === '%s'" % (B, B), timeout=8000)
    state["down"] = True
    page.reload()
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Extracting the console') >= 0", timeout=3000)
    first = page.inner_text("#statetext")
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('reconnecting') >= 0", timeout=15000)
    page.screenshot(path="/out/console-reconnecting-390.png", clip={"x": 0, "y": 0, "width": 390, "height": 300})
    check("reopening the page shows the last view at once and says it is reconnecting",
          first in ("catching up…", "reconnecting…") and "Extracting the console" in page.inner_text("#chat")
          and page.query_selector(".fin") is None, first)
    state["down"] = False
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    check("it recovers by itself when the server answers", "unreachable" not in page.get_attribute("#dot", "class"), page.get_attribute("#dot", "class"))
    state["signed_out"] = True
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('signed out') >= 0", timeout=15000)
    check("an ended sign-in says so, and forgets the kept views",
          page.evaluate("[localStorage.getItem('con.chats'), localStorage.getItem('con.chat.%s'), localStorage.getItem('con.chat.%s')]" % (A, B)) == [None, None, None], page.inner_text("#statetext"))
    state["signed_out"] = False
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    # A long press on a chat offers to delete it; a tap still opens it (ADR 0013).
    def middle(conv):
        return page.eval_on_selector('.conv[data-id="%s"]' % conv, "e => { var r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }")

    def hold(conv, ms=900):
        x, y = middle(conv)
        page.mouse.move(x, y)
        page.mouse.down()
        page.wait_for_timeout(ms)

    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % C)
    page.wait_for_timeout(450)
    resumes = len(posted("/resume"))
    hold(C)
    seen = [page.is_visible("#chatSheet"), page.inner_text("#chatSheetName"), page.inner_text("#chatSheetNote")]
    page.mouse.up()
    page.wait_for_timeout(600)
    check("a long press on a chat offers to delete it, by name, and does not open it",
          seen[0] and seen[1] == "Homelab failover" and "30 days" in seen[2] and "stops it" not in seen[2] and page.is_visible("#chatDelete")
          and len(posted("/resume")) == resumes and not posted("/delete") and "open" in page.get_attribute("#drawer", "class"), seen)
    page.screenshot(path="/out/console-delete-390.png")
    fits = page.evaluate("(function(){var r=document.querySelector('#chatSheet .sheet-in').getBoundingClientRect(), b=document.getElementById('chatDelete').getBoundingClientRect();return [r.left, r.right, r.bottom, b.height];})()")
    check("the sheet fits the phone screen and its buttons are finger sized", fits[0] >= 0 and fits[1] <= 390 and fits[2] <= 844 and fits[3] >= 44, fits)
    page.click("#chatCancel")
    check("Cancel closes it and deletes nothing", not page.is_visible("#chatSheet") and not posted("/delete") and page.query_selector('.conv[data-id="%s"]' % C) is not None)
    x, y = middle(C)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 60, steps=4)
    page.wait_for_timeout(800)
    moved = page.is_visible("#chatSheet")
    page.mouse.move(380, 830)
    page.mouse.up()
    hold(C, 250)
    page.mouse.move(380, 830)
    page.mouse.up()
    page.wait_for_timeout(500)
    check("a press that moves (scrolling the list) or a short one offers nothing", not moved and not page.is_visible("#chatSheet"))
    hold(C)
    page.mouse.up()
    page.click("#chatDelete")
    early = posted("/delete")
    page.wait_for_timeout(600)
    page.click("#chatDelete")
    page.wait_for_function("!document.querySelector('.conv[data-id=\"%s\"]')" % C, timeout=8000)
    check("Delete tells the service once the pressing finger has lifted, and the chat leaves the list",
          not early and posted("/delete") == [{"id": C}] and not page.is_visible("#chatSheet") and "Chat deleted" in page.inner_text("#toast")
          and page.inner_text("#toast button") == "Undo", (early, posted("/delete"), page.inner_text("#toast")))
    page.wait_for_timeout(350)
    page.screenshot(path="/out/console-deleted-390.png")
    page.click("#toast button")
    page.wait_for_selector('.conv[data-id="%s"]' % C, timeout=8000)
    check("Undo asks the service to put it back and it is in the list again", posted("/restore") == [{"id": C}] and "Back in Chats" in page.inner_text("#toast"), page.inner_text("#toast"))
    live = state["live"]
    page.evaluate("""(function (id) { localStorage.setItem('con.chat.' + id, JSON.stringify({ id: id, messages: [{ role: 'user', text: 'kept' }] }));
      localStorage.setItem('con.chats', JSON.stringify([id])); })('%s')""" % live)
    page.click('.conv[data-id="%s"]' % live, button="right")
    page.wait_for_selector("#chatSheet.open", timeout=4000)
    page.wait_for_timeout(600)
    note = page.inner_text("#chatSheetNote")
    page.click("#chatDelete")
    other = A if live == B else B
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('%s') >= 0" % ("Fixed and live" if other == A else "Extracting the console"), timeout=10000)
    check("a right click offers the same, a working chat is said to be stopped, and deleting the chat on screen shows another",
          ("stops it" in note) == (live == B) and {"id": live} in posted("/delete") and page.inner_text("#brandname") == NAMES[other]
          and page.evaluate("[localStorage.getItem('con.chat.%s'), JSON.parse(localStorage.getItem('con.chats')).indexOf('%s')]" % (live, live)) == [None, -1] and page.query_selector('.conv[data-id="%s"]' % live) is None,
          (note, posted("/delete"), page.inner_text("#brandname")))
    page.click("#dclose")
    page.wait_for_timeout(400)
    # A new chat is on the page at once, under an id the page gives it, and takes a first message
    # before the service has answered: here the service's answer to "new chat" is lost altogether.
    state["fail"]["/new"] = 1
    page.fill("#msg", "words typed before choosing a new chat")
    page.click("#newbtn")
    page.wait_for_selector(".chatempty", timeout=3000)
    carried = page.input_value("#msg")
    page.click("#send")
    page.wait_for_function("document.querySelectorAll('#chat .ask-t').length === 1 && !document.querySelector('.entry.pending')", timeout=8000)
    new_id = (posted("/new") or [{}])[-1].get("id", "")
    check("a new chat is on the page at once with the words already typed, and its first message goes to it without waiting for the service",
          len(new_id) == 36 and carried == "words typed before choosing a new chat" and posted("/submit")[-1].get("conv") == new_id
          and [m.get("text") for m in MSGS.get(new_id, [])] == [carried], (new_id, posted("/submit")[-1]))
    # Words typed in a new chat that is left before anything is sent go along to the chat that is
    # opened: the service closes a new chat nobody wrote in, and its draft would be in no list.
    page.click("#newbtn")
    page.wait_for_selector(".chatempty", timeout=3000)
    # A console given to someone new (opsbox) has a tour: it lights each part in turn, leaves its
    # example in the box and sends nothing itself. The operator's console has none.
    if page.query_selector("#tourgo"):
        sent = len(posted("/submit"))
        page.click("#tourgo")
        for _ in range(6):
            if not page.query_selector("#tournext"):
                break
            page.click("#tournext")
            page.wait_for_timeout(150)
        check("the tour lights each part, puts its example in the box, sends nothing, and leaves no veil over the page",
              page.query_selector(".tourspot") is None and len(page.input_value("#msg")) > 20 and len(posted("/submit")) == sent,
              (page.input_value("#msg"), len(posted("/submit")) - sent))
    else:
        # A site studio names its own greeting (SITE.hello); without one the page says the operator's.
        own = re.search(r"\bhello:\s*\[\s*'([^']+)'", page.content())
        check("a console with no tour shows its own greeting and no steps", page.query_selector(".intro") is None
              and (own.group(1) if own else "What do you need?") in page.inner_text(".chatempty"),
              page.inner_text(".chatempty")[:120])
    page.fill("#msg", "half a thought in a new chat")
    page.click("#menu")
    page.wait_for_selector('.conv[data-id="%s"]' % A)
    page.click('.conv[data-id="%s"]' % A)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0", timeout=8000)
    check("words typed in a new chat that is left unsent go along to the chat opened next", page.input_value("#msg") == "half a thought in a new chat", page.input_value("#msg"))
    page.fill("#msg", "")
    # The terminal view, turned on: now it is downloaded and connected, once, and a dropped
    # connection is replaced by exactly one. Turned off, the connection is let go.
    state["live"] = B
    page.wait_for_timeout(300)
    page.click("#menu")
    page.wait_for_timeout(400)
    page.click("#morerow")
    page.wait_for_selector("#raw")
    page.click("#raw")
    page.wait_for_function("window.__socks.length === 1 && window.__socks[0].readyState === 1", timeout=8000)
    page.evaluate("window.__socks[window.__socks.length - 1].close(); document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('online'));")
    page.wait_for_timeout(2500)
    socks = page.evaluate("window.__socks.map(function (s) { return s.readyState; })")
    page.click("#raw")
    page.wait_for_timeout(2500)
    off = page.evaluate("window.__socks.map(function (s) { return s.readyState; })")
    check("the terminal is downloaded and connected when its view is turned on, a dropped connection is replaced by exactly one, and turning it off lets go",
          len([r for r in socks if r <= 1]) == 1 and len(socks) == 2 and not [r for r in off if r <= 1] and len(off) == 2
          and [f for f in state.get("static", []) if "xterm.js" in f], (socks, off))
    check("turning the terminal on asks the service to put this page's chat on its screen, so the terminal shows the chat the page names",
          posted("/resume")[-1] == {"id": A} and state["live"] == A, (posted("/resume")[-1], state["live"]))
    page.click("#dclose")
    # A chat's name the service does not take (another admin's, left in this browser): the page
    # turns to the chat the service answered for, and is not left blank and aimed elsewhere.
    state["refused"].add("eeeeeeee-0000-4000-8000-00000000000e")
    page.evaluate("localStorage.setItem('con.view', 'eeeeeeee-0000-4000-8000-00000000000e')")
    page.reload()
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0 && document.getElementById('brandname').textContent === 'Open mic list'", timeout=10000)
    check("a chat's name the service does not take turns the page to the chat it answered for",
          page.evaluate("localStorage.getItem('con.view')") == A and page.query_selector(".opening") is None, page.evaluate("localStorage.getItem('con.view')"))
    check("no script errors", not errors, errors)
    own = [w for w in would if "unsafe-eval" not in w and "eval" not in w.lower().split("because")[0]]
    has_policy = os.path.isfile("/page/console.csp") and bool(open("/page/console.csp").read().strip())
    check("nothing the page does is refused by the policy the app sends with it (%s), and every file it asks this site for is there"
          % ("%d refusals seen, all of this check's own probes" % len(would) if has_policy else "this app sends none"),
          not own and not state.get("missing") and (bool(would) or not has_policy), (own[:3], state.get("missing")))
    # The same with a finger: a touch screen sends a long press its own way (a context menu event on
    # Android, a held pointer on an iPhone), and a tap must still open the chat.
    state.update(live=A, deleted=set(), posts=[])
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True, is_mobile=True)
    phone = ctx.new_page()
    terr = []
    phone.on("pageerror", lambda e: terr.append(str(e)))
    phone.on("console", lambda m: terr.append(m.text) if m.type == "error" and m.text.startswith("console:") and not any(q in m.text for q in NOT_FAULTS) else None)
    phone.route("**/*", handle)
    phone.add_init_script("window.WebSocket = function () { this.readyState = 0; }; window.WebSocket.prototype.send = function () {}; window.WebSocket.prototype.close = function () {};")
    phone.goto("http://console.test/studio/console/")
    phone.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    phone.tap("#menu")
    phone.wait_for_selector('.conv[data-id="%s"]' % C)
    phone.wait_for_timeout(450)
    x, y = phone.eval_on_selector('.conv[data-id="%s"]' % C, "e => { var r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }")
    cdp = ctx.new_cdp_session(phone)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    phone.wait_for_timeout(1200)
    up = phone.is_visible("#chatSheet")
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    phone.wait_for_timeout(700)
    check("a finger held on a chat opens the sheet, and lifting it neither closes the sheet nor opens the chat",
          up and phone.is_visible("#chatSheet") and phone.inner_text("#chatSheetName") == "Homelab failover" and not posted("/resume") and not posted("/delete"), (up, state["posts"]))
    phone.tap("#chatDelete")
    phone.wait_for_function("!document.querySelector('.conv[data-id=\"%s\"]')" % C, timeout=8000)
    check("Delete by finger deletes it", posted("/delete") == [{"id": C}], state["posts"])
    phone.tap("#toast button")
    phone.wait_for_selector('.conv[data-id="%s"]' % C, timeout=8000)
    phone.tap('.conv[data-id="%s"]' % B)
    phone.wait_for_function("document.getElementById('chat').innerText.indexOf('Extracting the console') >= 0", timeout=12000)
    check("Undo by finger restores it, and a tap on a chat still opens it", posted("/restore") == [{"id": C}] and {"id": B} in posted("/resume"), state["posts"])
    check("no script errors on the touch screen", not terr, terr)
    # Each step is said in a line of plain words, and a tap opens the whole of it (ADR 0025).
    old = phone.evaluate("""(function(){var r=document.querySelectorAll('#chat .step');
      return [r.length, document.querySelectorAll('#chat button.step').length, r.length ? r[0].tagName : ''];})()""")
    check("a chat from a service that sends no step ids still shows its steps, as rows that open nothing", old[0] >= 1 and old[1] == 0 and old[2] == "DIV", old)
    # (The page stays on the chat it chose, so this one is opened by its own address, the way a
    # notification opens a chat.)
    state.update(live=D, posts=[], steps=[])
    state["rev"] += 1
    phone.goto("about:blank")
    phone.goto("http://console.test/studio/console/#chat=%s" % D)
    phone.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0", timeout=15000)
    rows = phone.evaluate("""(function(){var q=function(s){return Array.prototype.map.call(document.querySelectorAll(s),function(e){return e.innerText.replace(/\\s+/g,' ').trim();});};
      var mono=Array.prototype.some.call(document.querySelectorAll('#chat .step .tl'),function(e){return /mono/i.test(getComputedStyle(e).fontFamily);});
      return {flat:q('#chat .acts.flat .step'), folded:q('#chat details.acts > summary .al'), count:q('#chat details.acts > summary .an'), strip:document.querySelectorAll('#chat details.acts > summary .sc rect').length,
              marks:Array.prototype.map.call(document.querySelectorAll('#chat .acts.flat .step .ti'),function(e){return e.getAttribute('data-m');}), pictures:document.querySelectorAll('#chat .step svg').length, inside:q('#chat details.acts .step').length,
              open:!!document.querySelector('#chat details.acts[open]'), mono:mono, wide:document.documentElement.scrollWidth-window.innerWidth};})()""")
    check("a few steps are shown as lines of plain words, with how each went",
          len(rows["flat"]) == 3 and rows["flat"][0].startswith("Count the venues the page shows") and "+3" in rows["flat"][1] and "\u22121" in rows["flat"][1]
          and "failed" in rows["flat"][2].lower() and not rows["mono"] and rows["wide"] <= 0, rows)
    check("a longer run of steps folds under one line that counts them",
          rows["folded"] == ["Ran 1 command, read 2 files, made 1 search, used 1 helper"] and rows["inside"] == 5 and not rows["open"], rows)
    shape = phone.evaluate("""(function(){var d=document.querySelector('#chat details.acts'); d.open=true; var st=d.querySelector('.steps');
      var r={scrolls:st.scrollHeight-st.clientHeight, head:Array.prototype.map.call(document.querySelectorAll('#chat .ask-t'),function(e){return e.classList.contains('head');}),
             when:(document.querySelector('#chat .ask-w')||{}).textContent||'', done:!!document.querySelector('#chat .trail.done'), label:d.querySelector('summary').getAttribute('aria-label')};
      d.open=false; return r;})()""")
    check("a short request is the turn's headline with its time above it, a finished turn's rail is marked as ended, a short run opened has nothing to scroll, and the folded line reads as a sentence",
          shape["head"] == [True] and shape["when"] and shape["done"] and shape["scrolls"] <= 0 and shape["label"].startswith("5 steps. Ran 1 command"), shape)
    check("the folded run says how many steps it is and draws one stroke for each; a step's mark says its kind or that it failed, with no pictogram",
          rows["count"] == ["5"] and rows["strip"] == 5 and rows["marks"] == ["cmd", "edit", "err"] and rows["pictures"] == 0, rows)
    extra = phone.evaluate("""(function(){var t=function(s){var e=document.querySelector(s);return e?e.textContent.replace(/\\s+/g,' ').trim():'';};
      return [t('#chat .step[data-step="s3"] .tm'), t('#chat .step[data-step="s7"] .tm'), t('#chat .docfoot .chg')];})()""")
    check("a step's line says how long a slow one took and that one was left running, and the answer offers what the turn changed",
          "1m 12s" in extra[0] and "in background" in extra[1] and extra[2].startswith("What changed") and "+3" in extra[2] and "\u22121" in extra[2], extra)
    phone.tap('#chat .step[data-step="s1"]')
    phone.wait_for_selector("#stepSheet.open .ss-pre.code", timeout=6000)
    phone.wait_for_timeout(450)
    one = phone.evaluate("""(function(){var b=document.getElementById('ssBody'), box=document.getElementById('ssIn').getBoundingClientRect();
      return {title:document.getElementById('ssTitle').innerText, kind:document.getElementById('ssKind').innerText, labels:Array.prototype.map.call(b.querySelectorAll('.ss-lab > span'),function(e){return e.innerText;}),
        code:b.querySelector('.ss-pre.code').innerText, out:b.querySelector('.ss-pre.out').innerText.split('\\n').length, more:(b.querySelector('.ss-more')||{}).innerText||'',
        cut:(b.querySelector('.ss-cut')||{}).innerText||'', wide:b.scrollWidth-b.clientWidth, left:box.left, right:window.innerWidth-box.right, bottom:window.innerHeight-box.bottom, top:box.top,
        pos:document.getElementById('ssPos').innerText, prev:document.getElementById('ssPrev').disabled};})()""")
    check("a tap on a step opens the whole of it: the command as it was run and what it printed",
          state["steps"][0] == (D, "s1") and one["title"].startswith("Count the venues") and "COMMAND" in one["kind"].upper() and "TOOK 3S" in one["kind"].upper()
          and [x.upper() for x in one["labels"]] == ["COMMAND", "OUTPUT"] and "grep -c venue-card" in one["code"], (state["steps"], one))
    check("the sheet fits the phone: nothing runs off its side, long output is folded with a way to see it all",
          one["wide"] <= 0 and one["left"] == 0 and one["right"] == 0 and abs(one["bottom"]) < 1 and one["top"] >= 20 and one["out"] == 28
          and one["more"] == "Show all 60 lines" and "1,200" in one["cut"] and one["pos"] == "Step 1 of 8" and one["prev"], one)
    shade = phone.evaluate("""(function(){var c=document.querySelector('#ssBody .ss-pre.code'), k=c.querySelector('.k'), s=c.querySelector('.s'), o=c.querySelector('.o');
      return [k&&k.textContent, s&&s.textContent.slice(0,12), o&&o.textContent.trim(), k&&getComputedStyle(k).color!==getComputedStyle(c).color, c.textContent.indexOf('grep -c venue-card')>=0];})()""")
    check("a command is tinted as code (its words, what is in quotes, its options) and loses none of its text", shade[0] == "cd" and shade[1].startswith("'from venues") and shade[2] in ("&&", "-c") and shade[3] and shade[4], shade)
    phone.screenshot(path="/out/console-step-command-390.png")
    phone.tap("#ssBody .ss-more")
    phone.wait_for_function("document.querySelector('#ssBody .ss-pre.out').innerText.split('\\n').length === 60", timeout=4000)
    phone.tap("#ssNext")
    phone.wait_for_selector("#stepSheet.open .ss-diff .dl.add", timeout=6000)
    two = phone.evaluate("""(function(){var b=document.getElementById('ssBody'), t=function(s){return Array.prototype.map.call(b.querySelectorAll(s),function(e){return e.innerText;});};
      return {title:document.getElementById('ssTitle').innerText, file:b.querySelector('.ss-file b').innerText, dir:b.querySelector('.ss-file .dir').innerText, cnt:b.querySelector('.ss-file .cnt').innerText.replace(/\\s+/g,' '),
        add:t('.dl.add .tx'), del:t('.dl.del .tx'), nums:t('.dl .ln'), wide:b.scrollWidth-b.clientWidth,
        colours:[getComputedStyle(b.querySelector('.dl.add')).backgroundColor, getComputedStyle(b.querySelector('.dl.del')).backgroundColor]};})()""")
    check("a change is shown line by line: the file, what was taken out and what was put in, with line numbers",
          two["title"] == "Edited views.py" and two["file"] == "views.py" and two["dir"] == "~/work/openmic/venues/" and two["cnt"] == "+3 \u22121 Copy"
          and len(two["add"]) == 3 and two["del"] == ["    venues = Venue.objects.exclude(postcode='')"] and two["nums"] == ["41", "42", "42", "43", "44", "45"]
          and two["wide"] <= 0 and two["colours"][0] != two["colours"][1], two)
    phone.screenshot(path="/out/console-step-change-390.png")
    phone.tap("#ssNext")
    phone.wait_for_selector("#ssKind .st.bad", timeout=6000)
    failed = (phone.inner_text("#ssKind .st.bad"), phone.inner_text("#ssBody .chips"), phone.eval_on_selector("#ssBody .ss-pre.out", "e => e.classList.contains('bad')"))
    check("a step that failed says so, with what it printed", failed[0].upper() == "FAILED" and "Stopped before it finished" in failed[1] and failed[2], failed)
    phone.tap("#ssNext")
    phone.wait_for_selector("#ssBody img.ss-img", timeout=6000)
    seen = phone.evaluate("(function(){var i=document.querySelector('#ssBody img.ss-img');return [i.complete&&i.naturalWidth, document.querySelector('#ssBody .ss-facts').innerText];})()")
    check("a picture the agent looked at is shown", seen[0] == 1 and "venues.png" in seen[1], seen)
    phone.tap("#ssNext")
    phone.wait_for_selector("#ssBody .ss-diff.plain .dl", timeout=6000)
    read = phone.evaluate("""(function(){var b=document.getElementById('ssBody'), t=function(s){return Array.prototype.map.call(b.querySelectorAll(s),function(e){return e.textContent;});};
      return [t('.ss-diff.plain .ln'), t('.ss-diff.plain .tx')[1], t('.ss-diff.plain .c'), t('.ss-diff.plain .k'), b.scrollWidth-b.clientWidth];})()""")
    check("a file that was read is shown with its own line numbers, tinted by the kind of file it is",
          read[0] == ["40", "41", "42"] and read[1] == "def venue_list(request):" and read[2] == ["# the list"] and read[3][:2] == ["def", "return"] and read[4] <= 0, read)
    phone.tap("#ssNext")
    phone.wait_for_function("document.getElementById('ssBody').innerText.indexOf('too far back') >= 0", timeout=6000)
    check("a step the service no longer holds says so and keeps its summary", phone.inner_text("#ssTitle").startswith("Searched for"), phone.inner_text("#ssBody"))
    whole_helper = STEPS["s6"]
    STEPS["s6"] = dict(whole_helper, going=True, facts=[["Helper", "general-purpose"], ["", "Still at work: 1 step so far"]],
                       parts=[whole_helper["parts"][0], dict(whole_helper["parts"][1], going=True, rows=whole_helper["parts"][1]["rows"][:1])])
    phone.tap("#ssNext")
    phone.wait_for_selector("#ssBody .steps.boxed .step", timeout=6000)
    early = (phone.evaluate("document.querySelectorAll('#ssBody .steps.boxed .step').length"), phone.inner_text("#ssKind"), phone.inner_text("#ssBody .chips"))
    STEPS["s6"] = whole_helper
    phone.wait_for_function("document.querySelectorAll('#ssBody .steps.boxed .step').length === 2 && !!document.querySelector('#ssBody .ss-md strong')", timeout=9000)
    check("a helper still at work is said to be, and its step fills in as it goes on though the chat itself is idle",
          early[0] == 1 and "RUNNING" in early[1].upper() and "Still at work" in early[2] and "RUNNING" not in phone.inner_text("#ssKind").upper(), early)
    helper = phone.evaluate("(function(){var b=document.getElementById('ssBody');return [b.querySelectorAll('.ss-md').length, !!b.querySelector('.ss-md pre code'), b.scrollWidth-b.clientWidth];})()")
    check("what a helper was asked and what came back are shown as written", helper[0] == 2 and helper[1] and helper[2] <= 0, helper)
    # A helper's own steps are listed in its step, and each opens among them with a way back.
    inside = phone.evaluate("(function(){var r=document.querySelectorAll('#ssBody .steps.boxed .step');return [r.length, r[1].textContent.replace(/\\s+/g,' ').trim(), document.getElementById('ssUp').hidden];})()")
    phone.tap('#ssBody .step[data-step="h2"]')
    phone.wait_for_selector("#ssBody .ss-diff .dl.add .hi", timeout=6000)
    sub = phone.evaluate("""(function(){var b=document.getElementById('ssBody'), t=function(s){return Array.prototype.map.call(b.querySelectorAll(s),function(e){return e.textContent;});};
      return {title:document.getElementById('ssTitle').innerText, pos:document.getElementById('ssPos').innerText, up:document.getElementById('ssUp').hidden?'':document.getElementById('ssUpText').innerText,
        hi:[t('.dl.del .hi').join(''), t('.dl.add .hi').join('')], del:t('.dl.del .tx')[0], asked:state_of()};
      function state_of(){return 0;}})()""")
    check("a helper's own steps are listed in its step, and one opens among them: the words that changed in a line are marked, and a line leads back",
          inside[0] == 2 and "Edited gigs.py" in inside[1] and "+1" in inside[1] and inside[2] and sub["title"] == "Edited gigs.py" and sub["pos"] == "Helper’s step 2 of 2"
          and sub["up"] == "Helper: check the other lists" and sub["hi"] == ["''", "None"] and sub["del"] == "    gigs = Gig.objects.exclude(town='')  # hidden"
          and ("dddddddd-0000-4000-8000-00000000000d", "h2") in state["steps"], (inside, sub, state["steps"][-2:]))
    phone.tap("#ssUp")
    phone.wait_for_selector("#ssBody .steps.boxed", timeout=6000)
    check("the line at the top leads back to the helper's step", phone.inner_text("#ssTitle") == "Helper: check the other lists" and phone.is_hidden("#ssUp") and phone.inner_text("#ssPos") == "Step 7 of 8", phone.inner_text("#ssPos"))
    idle_step = STEPS["s7"]
    STEPS["s7"] = dict(idle_step, going=True, parts=idle_step["parts"] + [{"t": "out", "label": "Output so far", "tail": True, "cut": 0,
                       "note": "The command is still running. This is what it has put out up to now.", "text": "\n".join("built part %d" % i for i in range(1, 61))}])
    phone.tap("#ssNext")
    phone.wait_for_selector("#ssBody .ss-note", timeout=6000)
    grows = phone.evaluate("""(function(){var b=document.getElementById('ssBody'), rows=b.querySelector('.ss-pre.out').innerText.split('\\n');
      return [b.querySelector('.ss-note').innerText, rows.length, rows[rows.length-1], b.querySelector('.ss-more').innerText, document.getElementById('ssKind').innerText.toUpperCase()];})()""")
    check("a command still running says what the lines under it are, and shows the newest of them when there are many",
          grows[0].startswith("The command is still running") and grows[1] == 28 and grows[2] == "built part 60" and "32 lines before" in grows[3] and "RUNNING" in grows[4], grows)
    STEPS["s7"] = idle_step
    phone.wait_for_function("document.getElementById('ssBody').innerText.indexOf('No result was recorded') >= 0", timeout=9000)
    check("the last step has no step after it", phone.is_disabled("#ssNext") and phone.inner_text("#ssPos") == "Step 8 of 8", phone.inner_text("#ssPos"))
    # The open sheet follows the chat: the step gets its result and another step follows it.
    STEPS["s7"] = dict(STEPS["s7"], state="done", took=40, parts=STEPS["s7"]["parts"] + [{"t": "out", "label": "Output", "text": "live: build-abc1234", "cut": 0}])
    MSGS[D].insert(-1, tool("s8", "cmd", "Check the live page"))
    state["rev"] += 1; state["gen"] += 1  # put in before the last answer, which is not how a record grows: the numbering starts over
    phone.wait_for_function("document.getElementById('ssBody').innerText.indexOf('build-abc1234') >= 0 && !document.getElementById('ssNext').disabled", timeout=9000)
    check("an open sheet takes up the step's result when it arrives, and the step that follows", phone.inner_text("#ssPos") == "Step 8 of 9" and "TOOK 40S" in phone.inner_text("#ssKind").upper(), phone.inner_text("#ssPos"))
    # A step that is on the page with no result yet takes its result when it comes, as a record
    # grows: the step itself changes, and nothing new follows it. (Fetching only what was added
    # after the last entry held would never bring it.)
    MSGS[D].append(dict(tool("s9", "cmd", "Run the venue tests again"), at=LEFT + 950))
    MSGS[D][-1]["blocks"][0]["done"] = False
    state["rev"] += 1
    phone.wait_for_function("document.getElementById('chat').textContent.indexOf('Run the venue tests again') >= 0", timeout=9000)
    full = state["full"]
    MSGS[D][-1]["blocks"][0].update(done=True, err=True)
    state["rev"] += 1
    phone.wait_for_function("(function(){var r=document.querySelectorAll('#chat .step');return r.length && /failed/.test(r[r.length-1].textContent);})()", timeout=9000)
    check("a step already on the page shows its result when it comes, without the whole chat being sent again", state["full"] == full, state["full"] - full)
    del MSGS[D][-1]
    state["rev"] += 1; state["gen"] += 1
    phone.wait_for_function("document.getElementById('chat').textContent.indexOf('Run the venue tests again') < 0", timeout=9000)
    # The step being worked on is said once (ADR 0032): on the rail when its row is in sight there, on
    # the card when it is not. A helper's step too, and never by a row folded out of sight.
    own = "working: function" in open("/page/console.html", encoding="utf-8").read()  # a console that words its working line itself
    def working_on(label, blocks):
        for i, (sid, kind, lab, done) in enumerate(blocks):
            MSGS[D].append(dict(tool(sid, kind, lab), at=LEFT + 960 + i))
            MSGS[D][-1]["blocks"][0]["done"] = done
        state["work"] = {"phrase": "Testing…", "elapsed": 30, "quiet": 2, "step": label}
        state["rev"] += 1
        phone.wait_for_function("document.querySelector('#chat .trail .step.now') && document.getElementById('chatact').classList.contains('show')", timeout=9000)
        phone.wait_for_timeout(1400)
        got = phone.evaluate("""(function(){var e=document.getElementById('chatactstep'), r=document.querySelector('#chat .trail .step.now'), box=r.getBoundingClientRect();
          return {card:getComputedStyle(e).display !== 'none' && !!e.textContent, folded:!!r.closest('details:not([open])'), row:r.innerText.replace(/\\s+/g,' ').trim(), seen:box.height > 0};})()""")
        del MSGS[D][-len(blocks):]
        state["work"] = None
        state["rev"] += 1; state["gen"] += 1
        phone.wait_for_function("!document.querySelector('#chat .trail .step.now') && !document.getElementById('chatact').classList.contains('show')", timeout=9000)
        return got
    plain = working_on("Run the venue tests again", [("w1", "cmd", "Run the venue tests again", False)])
    helper = working_on("Helper: count the rest", [("w2", "agent", "Helper: count the rest", False)])
    away = working_on("Run the slow check", [("w3", "cmd", "Run the slow check", False)] + [("w%d" % n, "cmd", "A quick look %d" % n, True) for n in (4, 5, 6, 7)])
    check("the step being worked on is said once: on the rail when its row is in sight, a helper's too; on the card when the row is folded away",
          plain["seen"] and not plain["folded"] and plain["row"].startswith("Run the venue tests again") and helper["row"].upper().startswith("HELPER COUNT THE REST")
          and away["folded"] and (own or (not plain["card"] and not helper["card"] and away["card"])), (plain, helper, away))
    state["perm"] = {"reason": "run this command", "command": "rm -rf build", "what": "Bash"}
    phone.wait_for_selector("#permslot .permcard", timeout=9000)
    phone.wait_for_function("!document.getElementById('stepSheet').classList.contains('open')", timeout=4000)
    check("a question that arrives is not left under an open sheet", phone.is_visible("#permslot .permcard"), "")
    phone.tap('#chat .step[data-step="s2"]')
    phone.wait_for_selector("#stepSheet.open .ss-diff", timeout=6000)
    phone.wait_for_timeout(4200)
    check("a step opened while the question waits stays open", phone.evaluate("document.getElementById('stepSheet').classList.contains('open')"), "")
    state["perm"] = None
    phone.wait_for_function("!document.querySelector('#permslot .permcard')", timeout=9000)
    for _ in range(6):
        phone.tap("#ssNext")
    phone.wait_for_function("document.getElementById('ssPos').innerText === 'Step 8 of 9'", timeout=6000)
    # A stroke across the sheet goes to the step beside it, as Before and After do.
    box = phone.eval_on_selector("#ssBody", "e => { var r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }")
    cdp2 = ctx.new_cdp_session(phone)
    cdp2.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": box[0] - 110, "y": box[1]}]})
    cdp2.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": box[0] + 110, "y": box[1] + 6}]})
    cdp2.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    phone.wait_for_function("document.getElementById('ssPos').innerText === 'Step 7 of 9'", timeout=6000)
    check("a stroke across the sheet goes to the step before", phone.inner_text("#ssTitle") == "Helper: check the other lists", phone.inner_text("#ssTitle"))
    # What the whole turn changed, from under its answer: every file, each change under the step that made it.
    phone.tap("#ssClose")
    # Helpers (ADR 0052): the header says when any chat has one at work, from whichever chat is open;
    # its sheet lists them, and one of another chat opens its own steps from that chat.
    idle_word = phone.inner_text("#helpbtn").strip()
    state["helpers"] = {"ok": True, "working": 1, "helpers": [
        {"conv": C, "chat": "Homelab failover", "step": "s6", "label": "check the other lists", "state": "working",
         "started": int(time.time()) - 75, "updated": int(time.time()), "steps": 2, "doing": "Edited gigs.py"},
        {"conv": A, "chat": "Open mic list", "step": "s1", "label": "count the venues", "state": "done",
         "started": int(time.time()) - 600, "updated": int(time.time()) - 400}]}
    phone.wait_for_function("document.getElementById('helpbtn').classList.contains('on')", timeout=14000)
    busy_word = phone.inner_text("#helpbtn").strip()
    phone.tap("#helpbtn")
    phone.wait_for_selector("#helpSheet.open .hp-row.working", timeout=6000)
    rows = phone.evaluate("Array.prototype.map.call(document.querySelectorAll('#helpSheet .hp-row'), function(r){return r.innerText.replace(/\\s+/g,' ');})")
    before = len(state["steps"])
    phone.tap("#helpSheet .hp-row.working")
    phone.wait_for_function("document.querySelectorAll('#stepSheet.open #ssBody .steps.boxed .step').length === 2", timeout=6000)
    asked = (C, "s6") if (C, "s6") in state["steps"][before:] else state["steps"][before:]
    phone.keyboard.press("Escape")
    phone.wait_for_function("!document.getElementById('stepSheet').classList.contains('open')", timeout=4000)
    under = phone.evaluate("document.getElementById('helpSheet').classList.contains('open')")
    phone.keyboard.press("Escape")
    phone.wait_for_function("!document.getElementById('helpSheet').classList.contains('open')", timeout=4000)
    state["helpers"] = None
    check("the header says when helpers are at work in any chat, and its sheet opens one of another chat's, its steps read from that chat, and closes back to the list",
          idle_word == "Helpers" and busy_word == "1 helper" and len(rows) == 2 and "Step 2: Edited gigs.py" in rows[0] and "Homelab failover" in rows[0]
          and "Finished" in rows[1] and asked == (C, "s6") and under, (idle_word, busy_word, rows, asked, under))
    phone.tap("#chat .docfoot .chg")
    phone.wait_for_selector("#stepSheet.open .ss-by", timeout=6000)
    whole = phone.evaluate("""(function(){var b=document.getElementById('ssBody'), t=function(s){return Array.prototype.map.call(b.querySelectorAll(s),function(e){return e.textContent.replace(/\\s+/g,' ').trim();});};
      return {title:document.getElementById('ssTitle').innerText, kind:document.getElementById('ssKind').innerText, pos:document.getElementById('ssPos').innerText, sum:t('.ss-sum')[0], files:t('.ss-file b'),
        by:t('.ss-by'), blind:t('.ss-blind'), wide:b.scrollWidth-b.clientWidth, nav:[document.getElementById('ssPrev').disabled, document.getElementById('ssNext').disabled]};})()""")
    check("the answer's What changed opens every file the turn changed, each change under the step that made it, a helper's among them",
          state["turns"][-1] == "s1" and whole["title"] == "3 files changed" and "WHAT CHANGED" in whole["kind"].upper() and whole["pos"] == "10 steps in this turn"
          and whole["sum"].startswith("+4\u22122") and whole["files"] == ["gigs.py", "views.py", "tests.py"] and whole["by"] == ["Edited gigs.py · by a helper", "Edited views.py"]
          and "no line-by-line record" in whole["blind"][-2] and whole["blind"][-1] == "2 more files changed by commands are not named in the record."
          and whole["wide"] <= 0 and whole["nav"] == [True, True], whole)
    phone.screenshot(path="/out/console-turn-changes-390.png")
    phone.tap('#ssBody .ss-by[data-jump="s2"]')
    phone.wait_for_function("document.getElementById('ssTitle').innerText === 'Edited views.py'", timeout=6000)
    back = (phone.inner_text("#ssUpText"), phone.inner_text("#ssPos"))
    phone.tap("#ssUp")
    phone.wait_for_selector("#stepSheet.open .ss-by", timeout=6000)
    check("a change there opens its step, and the line at the top leads back to the whole turn", back == ("What this turn changed", "Step 2 of 9") and phone.inner_text("#ssTitle") == "3 files changed", back)
    phone.tap("#ssClose")
    phone.tap('#chat .step[data-step="s2"]')
    phone.wait_for_selector("#stepSheet.open .ss-diff", timeout=6000)
    for _ in range(6):
        phone.tap("#ssNext")
    phone.wait_for_function("document.getElementById('ssPos').innerText === 'Step 8 of 9'", timeout=6000)
    # The working line names the step in the same plain words, whole, and says under it how long it has been on it.
    phone.tap("#ssClose")
    state["work"] = {"phrase": "Shipping…", "elapsed": 420, "quiet": 300, "step": "Ship openmic and confirm that the live page serves the new build stamp"}
    # A console that words its working line itself (SITE.working in its own page) is held to the part
    # that is every console's: whatever it shows of the step is whole and not in the terminal's type.
    own = "working: function" in open("/page/console.html", encoding="utf-8").read()
    phone.wait_for_function("document.getElementById('chatact').classList.contains('show')" if own
                            else "document.getElementById('chatactslow').textContent.indexOf('On this step for') >= 0", timeout=9000)
    phone.wait_for_timeout(600)
    line = phone.evaluate("(function(){var e=document.getElementById('chatactstep');return [e.innerText, e.scrollHeight<=e.clientHeight+1, e.scrollWidth<=e.clientWidth+1, document.getElementById('chatactslow').innerText, /mono/i.test(getComputedStyle(e).fontFamily)];})()")
    check("the working line names the step in plain words, whole on a phone, and says how long it has been on it",
          (own or (line[0] == "Ship openmic and confirm that the live page serves the new build stamp" and "On this step for 5m" in line[3]))
          and line[0] in ("", "Ship openmic and confirm that the live page serves the new build stamp") and line[1] and line[2] and not line[4], line)
    # What is happening on it, as it happens (ADR 0091): the program, its last lines, and the command left
    # running beside it, in place of words that said only that a long step is long.
    if not own:
        state["now"] = {"ok": True, "more": 0, "between": None, "commands": [
            {"id": "s1", "label": "Ship openmic", "now": True, "secs": 300, "run": "check_page.py", "out": ["ok   the sign-in holds", "ok   the page opens", "==> building the page a phone shows, " + "with a long tail " * 9], "age": 2, "wrote": 0},
            {"id": "s2", "label": "Copy the pictures", "now": False, "secs": 95, "run": "rsync", "out": [], "age": None, "wrote": 0}]}
        phone.evaluate("now.off = false") if phone.evaluate("typeof now") == "object" else phone.reload()
        phone.wait_for_function("document.querySelectorAll('#chatactlive .lv').length === 2", timeout=12000)
        phone.wait_for_timeout(1200)
        seen = phone.evaluate("[document.getElementById('chatactx').innerText, document.getElementById('chatactlive').innerText, document.getElementById('chatactslow').innerText, document.documentElement.scrollWidth <= innerWidth]")
        phone.screenshot(path="/out/console-now-390.png")
        check("a long step shows the program it is running and the last lines it printed, with the command left running beside it, and no filler",
              seen[0] == "Running check_page.py" and "the page opens" in seen[1] and "building the page" in seen[1] and "Copy the pictures" in seen[1] and "no output yet" in seen[1] and seen[2] == "" and seen[3], seen)
        # The working line comes back, tall, while the end of the chat is on screen: the end stays on screen.
        busy, state["work"] = state["work"], None
        phone.wait_for_function("!document.getElementById('chatact').classList.contains('show')", timeout=9000)
        phone.evaluate("(function(){var w=document.getElementById('chatwrap');w.scrollTop=w.scrollHeight;})()")
        phone.wait_for_timeout(200)
        phone.evaluate("document.querySelector('.composer').style.paddingTop = '110px'")
        state["work"] = dict(busy, note="The build is through. Next is the look at the page a phone shows, then the copy to the other sites, and last the word that it is live.")
        phone.wait_for_function("document.querySelectorAll('#chatact.show #chatactlive .lv').length === 2", timeout=12000)
        phone.wait_for_timeout(1200)
        below = phone.evaluate("(function(){var w=document.getElementById('chatwrap');return [Math.round(w.scrollHeight-w.scrollTop-w.clientHeight), document.getElementById('chatact').offsetHeight];})()")
        check("a view at the end of the chat stays there when the working line appears as the message box grows", below[0] <= 2 and below[1] > 90, below)
        phone.evaluate("document.querySelector('.composer').style.paddingTop = ''")
        state["work"] = busy
        state["now"] = {"ok": True, "commands": [], "more": 0, "between": {"is": "writing", "secs": 80}}
        phone.wait_for_function("document.getElementById('chatactx').textContent.indexOf('Writing the next step, 1m') === 0", timeout=8000)
        state["now"] = None
    state["work"] = None
    phone.wait_for_function("!document.getElementById('chatact').classList.contains('show')", timeout=9000)
    phone.tap('#chat .step[data-step="s1"]')
    phone.wait_for_selector("#stepSheet.open .ss-pre", timeout=6000)
    here = phone.url
    phone.go_back()
    phone.wait_for_function("!document.getElementById('stepSheet').classList.contains('open')", timeout=4000)
    check("the phone's Back closes the sheet and stays in the console", phone.url == here and phone.is_visible("#chat .step[data-step='s1']"), phone.url)
    phone.tap('#chat .step[data-step="s2"]')
    phone.wait_for_selector("#stepSheet.open .ss-diff", timeout=6000)
    phone.tap("#ssClose")
    phone.wait_for_function("!document.getElementById('stepSheet').classList.contains('open')", timeout=4000)
    phone.wait_for_timeout(300)
    phone.go_back()
    phone.wait_for_timeout(500)
    check("closing the sheet leaves nothing behind for Back to trip on", "/studio/console/" not in phone.url or not phone.evaluate("document.getElementById('stepSheet').classList.contains('open')"), phone.url)
    check("no script errors in the step sheet", not terr, terr)
    # A new build is when the page asks for a newer service worker (ADR 0030, amendment): a phone keeps
    # this page for days, and the worker is what shows a notification.
    state.update(live=A, build="b1")
    fresh = browser.new_context(viewport={"width": 390, "height": 844})
    wk = fresh.new_page()
    werr = []
    wk.on("pageerror", lambda e: werr.append(str(e)))
    wk.route("**/*", handle)
    wk.add_init_script("""window.WebSocket = function () { this.readyState = 0; }; window.WebSocket.prototype.send = function () {}; window.WebSocket.prototype.close = function () {};
      window.__sw = { reg: 0, upd: 0 };
      Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: { addEventListener: function () {}, ready: new Promise(function () {}),
        register: function () { window.__sw.reg++; return Promise.resolve({ update: function () { window.__sw.upd++; return Promise.resolve(); } }); } } });""")
    wk.goto("http://console.test/studio/console/")
    wk.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    wk.wait_for_timeout(4200)
    first = wk.evaluate("[window.__sw.reg, window.__sw.upd]")
    state["build"] = "b2"
    wk.wait_for_function("window.__sw.upd === 1", timeout=12000)
    wk.wait_for_timeout(8000)
    check("a page that sees a new build asks for a newer service worker, once", first == [1, 0] and wk.evaluate("window.__sw.upd") == 1 and not werr, (first, wk.evaluate("window.__sw"), werr))
    state["build"] = ""
    fresh.close()
    # A file is attached to a message, not written into it (ADR 0036). It waits in the box as a small
    # picture, is drawn in the message once sent, and opens whole when tapped. The agent is sent its path.
    state.update(live=F, refuse=None, perm=None, midwork=None, work=None, job=None, helpers=None, asking=None, down=False, signed_out=False)
    state["fail"].clear()
    actx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True, is_mobile=True)
    at = actx.new_page()
    aerr = []
    at.on("pageerror", lambda e: aerr.append(str(e)))
    at.on("console", lambda m: aerr.append(m.text) if m.type == "error" and m.text.startswith("console:") and not any(q in m.text for q in NOT_FAULTS) else None)
    at.route("**/*", handle)
    at.add_init_script("window.WebSocket = function () { this.readyState = 0; }; window.WebSocket.prototype.send = function () {}; window.WebSocket.prototype.close = function () {};")
    at.goto("http://console.test/studio/console/")
    at.wait_for_function("document.getElementById('chat').innerText.indexOf('Got it.') >= 0", timeout=15000)
    at.wait_for_function("document.querySelectorAll('#chat .af.noimg').length === 1", timeout=8000)
    old = at.evaluate("""(function(){var e=document.querySelectorAll('#chat .entry'), a=e[0].querySelector('.af'), b=e[1].querySelector('.af');
      return [e[0].querySelector('.ask-t').innerText, e[0].querySelectorAll('.af.pic img').length, a.querySelector('img').naturalWidth, a.getAttribute('aria-label'),
              !!e[1].querySelector('.ask-t'), b.innerText.replace(/\\s+/g, ' ').trim(), b.getBoundingClientRect().height, document.getElementById('chat').innerText.indexOf('/var/lib') >= 0];})()""")
    check("a message with a file shows the words and the picture, never the path: one sent the old way too, and a picture this browser cannot draw is its kind and name",
          old[0] == "crop this one square" and old[1] == 1 and old[2] == 64 and old[3] == "Open old-photo.png" and old[4] is False
          and old[5] == "HEIC IMG_0042.heic" and 44 <= old[6] <= 70 and old[7] is False, old)
    posts, ups = len(posted("/submit")), len(state.get("uploads", []))
    at.set_input_files("#file", [{"name": "Beach day.png", "mimeType": "image/png", "buffer": PNG_BIG}, {"name": "notes.md", "mimeType": "text/markdown", "buffer": b"# Notes"}])
    at.wait_for_function("document.querySelectorAll('#atts .att').length === 2 && !document.querySelector('#atts .att.up')", timeout=10000)
    box = at.evaluate("""(function(){var a=document.querySelectorAll('#atts .att'), im=a[0].querySelector('img');
      return [document.getElementById('msg').value, a[0].className, im ? im.naturalWidth : 0, a[1].className, a[1].innerText.replace(/\\s+/g, ' ').trim(),
              document.getElementById('send').disabled, a[0].querySelector('.att-rm').getBoundingClientRect().width, localStorage.getItem('con.att.%s')];})()""" % F)
    sent_up = state["uploads"][ups:]
    check("a chosen file goes up at once and waits in the box as a small picture: nothing is typed into the message, and it can be sent as it is",
          box[0] == "" and box[1] == "att pic" and box[2] > 0 and box[3] == "att file" and box[4] == "MD notes.md" and box[5] is False and box[6] >= 28
          and [u["name"] for u in sent_up] == ["20261218-101500-Beach_day.png", "20261218-101501-notes.md"] and [u["thumb"] for u in sent_up] == [True, False]
          and "Beach_day.png" in (box[7] or ""), (box, sent_up))
    at.screenshot(path="/out/console-attach-box-390.png")
    at.fill("#msg", "use these on the front page")
    at.click("#send")
    at.wait_for_function("document.querySelectorAll('#chat .entry').length === 3 && !document.querySelector('.entry.pending')", timeout=8000)
    went = posted("/submit")[-1]["text"]
    shown = at.evaluate("""(function(){var e=document.querySelectorAll('#chat .entry')[2], f=e.querySelectorAll('.af');
      return [e.querySelector('.ask-t').innerText, f.length, f[0].className, f[1].innerText.replace(/\\s+/g, ' ').trim(), document.getElementById('chat').innerText.indexOf('[attached') >= 0,
              document.getElementById('atts').hidden, document.getElementById('msg').value, localStorage.getItem('con.att.%s'), document.documentElement.scrollWidth,
              f[0].getBoundingClientRect().width, document.getElementById('send').disabled];})()""" % F)
    check("the agent is sent each file's path on a line of its own, and the chat shows the words and the files",
          went == "use these on the front page\n\n[attached: %s/20261218-101500-Beach_day.png]\n[attached: %s/20261218-101501-notes.md]" % (UPLOADS, UPLOADS)
          and shown[0] == "use these on the front page" and shown[1] == 2 and shown[2] == "af pic" and shown[3] == "MD notes.md" and shown[4] is False
          and shown[5] is True and shown[6] == "" and shown[7] is None and shown[8] <= 390 and shown[9] >= 96 and shown[10] is True, (went, shown))
    at.evaluate("document.getElementById('chatwrap').scrollTop = 1e6")
    at.wait_for_timeout(400)
    at.screenshot(path="/out/console-attach-390.png")
    here = at.url
    at.tap("#chat .entry:nth-of-type(3) .af.pic")
    at.wait_for_function("document.getElementById('viewer').classList.contains('open') && (document.querySelector('#vwStage img') || {}).naturalWidth > 0", timeout=6000)
    at.wait_for_timeout(300)
    one = at.evaluate("""(function(){var i=document.querySelector('#vwStage img'), r=document.getElementById('viewer').getBoundingClientRect();
      return [document.getElementById('vwName').innerText, document.getElementById('vwKind').innerText, i.getAttribute('src'), r.width, r.height,
              document.getElementById('vwPrev').disabled, document.getElementById('vwNext').disabled, document.getElementById('vwSave').getAttribute('href'), document.getElementById('vwOpen').hidden];})()""")
    at.screenshot(path="/out/console-attach-open-390.png")
    at.tap("#vwStage img")
    zoomed = at.evaluate("[document.getElementById('vwStage').classList.contains('zoom'), document.querySelector('#vwStage img').getBoundingClientRect().width]")
    at.tap("#vwStage img")
    at.tap("#vwNext")
    at.wait_for_selector("#vwStage pre", timeout=6000)
    two = at.evaluate("[document.getElementById('vwName').innerText, document.getElementById('vwKind').innerText, document.querySelector('#vwStage pre').innerText, document.getElementById('vwNext').disabled]")
    at.go_back()
    at.wait_for_function("!document.getElementById('viewer').classList.contains('open')", timeout=4000)
    check("a tap on a file in the chat opens it whole over the page: the picture, close on a second tap, the next file a step away, and the phone's Back closes it",
          one[0] == "Beach_day.png" and one[1].lower() == "picture · 1 of 2" and one[2] == "/studio/console/upload/20261218-101500-Beach_day.png" and one[3] == 390 and one[4] == 844
          and one[5] is True and one[6] is False and one[7].endswith("Beach_day.png?download=1") and one[8] is True
          and zoomed[0] is True and zoomed[1] > 600 and two[0] == "notes.md" and two[1].lower() == "text · 2 of 2" and "the beach at noon" in two[2] and two[3] is True
          and at.url == here and at.is_visible("#msg"), (one, zoomed, two, at.url))
    # A file that did not go up stays in the box and says so; the message waits for it; a tap sends it again.
    state["up_fail"] = 1
    posts = len(posted("/submit"))
    at.set_input_files("#file", [{"name": "plan.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4"}])
    at.wait_for_selector("#atts .att.bad", timeout=8000)
    at.fill("#msg", "and this plan")
    at.tap("#send")
    at.wait_for_timeout(500)
    held = [len(posted("/submit")) - posts, at.input_value("#msg"), at.inner_text("#atts .att").replace("\n", " ")]
    at.tap("#atts .att-o")
    at.wait_for_function("document.querySelector('#atts .att') && !document.querySelector('#atts .att.bad') && !document.querySelector('#atts .att.up')", timeout=8000)
    # A message the service does not take comes back as it was written: the words in the box, the file beside them.
    state["refuse"] = "queue full"
    at.tap("#send")
    at.wait_for_function("document.getElementById('msg').value === 'and this plan' && document.querySelectorAll('#atts .att').length === 1", timeout=8000)
    back = [posted("/submit")[-1]["text"], at.inner_text("#atts .att").replace("\n", " "), at.evaluate("document.querySelectorAll('#chat .entry').length")]
    state["refuse"] = None
    at.tap("#atts .att-rm")
    at.wait_for_function("document.getElementById('atts').hidden", timeout=4000)
    check("a file that did not go up says so and is sent again by a tap, the message waits for it, and one the service refuses comes back whole",
          held[0] == 0 and held[1] == "and this plan" and "PDF" in held[2] and "try again" in held[2].lower()
          and back[0].endswith("[attached: %s/%s]" % (UPLOADS, state["uploads"][-1]["name"])) and back[0].startswith("and this plan\n\n") and "plan.pdf" in back[1] and back[2] == 3, (held, back))
    # Send pressed while the file is still going up: the message leaves by itself when the file is there.
    at.fill("#msg", "")
    state["up_hold"] = True
    posts = len(posted("/submit"))
    at.set_input_files("#file", [{"name": "late.png", "mimeType": "image/png", "buffer": PNG_SMALL}])
    at.wait_for_selector("#atts .att.up", timeout=6000)
    at.wait_for_function("document.querySelector('#atts .att.up img')", timeout=6000)
    at.tap("#send")
    at.wait_for_timeout(600)
    waiting = len(posted("/submit")) - posts
    state["up_hold"] = False
    route, answer = state.pop("held")
    route.fulfill(**answer)
    at.wait_for_function("document.querySelectorAll('#chat .entry').length === 4 && !document.querySelector('.entry.pending')", timeout=8000)
    last = at.evaluate("(function(){var e=document.querySelectorAll('#chat .entry')[3];return [!!e.querySelector('.ask-t'), e.querySelectorAll('.af.pic').length, document.getElementById('atts').hidden];})()")
    check("a message sent while its file is still going up leaves when the file is there, and a file can be sent with no words",
          waiting == 0 and posted("/submit")[-1]["text"] == "[attached: %s/%s]" % (UPLOADS, state["uploads"][-1]["name"]) and last == [False, 1, True], (waiting, posted("/submit")[-1], last))
    at.wait_for_timeout(600)
    drawn = at.evaluate("""(function(){var b=document.querySelectorAll('#chat .entry')[1].querySelector('.af'), r=b.getBoundingClientRect(), im=b.querySelector('img');
      return [b.innerText.replace(/\\s+/g, ' ').trim(), r.height, !im || getComputedStyle(im).display === 'none'];})()""")
    check("the picture that could not be drawn is still its kind and name after the chat has been drawn again, never an empty box",
          drawn[0] == "HEIC IMG_0042.heic" and drawn[1] <= 70 and drawn[2] is True, drawn)
    # Two files sent one after the other the old way are two pictures, and a message that is a word
    # every object has ("constructor") is a message like any other: read from the record, and sent.
    now = int(time.time())
    MSGS[F] += [{"role": "user", "text": "I added 20261216-090000-a.png (in %s). I added 20261216-090001-b.png (in %s). which is better" % (UPLOADS, UPLOADS), "at": now},
                {"role": "assistant", "blocks": [{"kind": "text", "text": "The first."}], "at": now + 1, "end": True},
                {"role": "user", "text": "constructor", "at": now + 2},
                {"role": "assistant", "blocks": [{"kind": "text", "text": "Built."}], "at": now + 3, "end": True}]
    state["rev"] += 1
    at.wait_for_function("document.getElementById('chat').innerText.indexOf('Built.') >= 0", timeout=12000)
    at.fill("#msg", "toString")
    at.tap("#send")
    at.wait_for_function("document.querySelectorAll('#chat .entry').length === 7 && !document.querySelector('.entry.pending')", timeout=8000)
    words = at.evaluate("""(function(){var e=document.querySelectorAll('#chat .entry');
      return [e[4].querySelector('.ask-t').innerText, e[4].querySelectorAll('.af.pic').length, e[5].querySelector('.ask-t').innerText, e[6].querySelector('.ask-t').innerText];})()""")
    check("two files sent one after the other the old way are two pictures, and a message that is a word every object has is drawn and sent like any other",
          words == ["which is better", 2, "constructor", "toString"] and posted("/submit")[-1]["text"] == "toString" and not aerr, (words, aerr))
    # Send was pressed while a file was going up. Taking the file off is a change of mind: nothing is sent.
    state["up_hold"] = True
    posts = len(posted("/submit"))
    at.set_input_files("#file", [{"name": "second thoughts.png", "mimeType": "image/png", "buffer": PNG_SMALL}])
    at.wait_for_function("document.querySelector('#atts .att.up img')", timeout=6000)
    at.fill("#msg", "not this one after all")
    at.tap("#send")
    at.tap("#atts .att-rm")
    try:
        state.pop("held")[0].abort()
    except Exception:
        pass
    at.wait_for_timeout(800)
    unsent = [len(posted("/submit")) - posts, at.input_value("#msg"), at.evaluate("document.getElementById('atts').hidden")]
    # Leaving for another chat is not: the message was promised, and goes to the chat it was written in.
    at.fill("#msg", "this one for the beach chat")
    at.set_input_files("#file", [{"name": "shore.png", "mimeType": "image/png", "buffer": PNG_SMALL}])
    at.wait_for_function("document.querySelector('#atts .att.up img')", timeout=6000)
    at.tap("#send")
    at.tap("#menu")
    at.wait_for_selector('.conv[data-id="%s"]' % A)
    at.tap('.conv[data-id="%s"]' % A)
    at.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0", timeout=8000)
    state["up_hold"] = False
    route, answer = state.pop("held")
    route.fulfill(**answer)
    at.wait_for_function("true", timeout=1000)
    at.wait_for_timeout(1200)
    there = posted("/submit")[-1]
    check("a file taken off while the message waited for it sends nothing, and a message that waited goes to the chat it was written in when another is on screen",
          unsent == [0, "not this one after all", True] and len(posted("/submit")) == posts + 1 and there.get("conv") == F
          and there["text"] == "this one for the beach chat\n\n[attached: %s/%s]" % (UPLOADS, state["uploads"][-1]["name"])
          and at.input_value("#msg") == "" and at.evaluate("[localStorage.getItem('con.typing.%s'), localStorage.getItem('con.att.%s')]" % (F, F)) == [None, None],
          (unsent, there, at.input_value("#msg")))
    check("no script errors with files attached", not aerr, aerr)
    # Opening the page asks for a reading at once (for use made elsewhere; use made on this box is in
    # the one held already), shows the held figures meanwhile, and moves to the new ones as they come.
    now = int(time.time())
    state["usage"] = {"every": 30, "windows": [{"key": "week", "left": 70, "resets": now + 86400, "at": now - 540}, {"key": "fable", "left": 40, "resets": now + 86400, "at": now - 540}]}
    state["usage_now"] = {"every": 30, "windows": [{"key": "week", "left": 69, "resets": now + 86400, "at": now}, {"key": "fable", "left": 38, "resets": now + 86400, "at": now}]}
    state["features"], state["down"], state["signed_out"] = ["usage"], False, False
    # Only this page's own asks are counted: another page still open takes its minute's reading too.
    op = browser.new_page(viewport={"width": 390, "height": 844})
    mine = []
    op.on("request", lambda q: mine.append(q.url) if q.method == "POST" and __import__("urllib.parse").parse.urlsplit(q.url).path.rstrip("/").endswith("/usage/now") else None)
    op.route("**/*", handle)
    t0 = time.time()
    op.goto("http://console.test/studio/console/")
    op.wait_for_function("(document.getElementById('usagebtn').getAttribute('aria-label') || '').indexOf('38% of Fable') >= 0", timeout=10000)
    took = time.time() - t0
    check("a page that opens asks for a reading at once and draws it within seconds, never a blank meter",
          len(mine) == 1 and took < 6, (took, mine))
    op.close()
    # Speaking (ADR 0058): a pause ends a phrase, and on a phone the listening itself, which starts
    # again. Words already heard stay; sending ends the recording.
    vp = actx.new_page()
    vp.route("**/*", handle)
    VOICE_STAND_IN = """window.WebSocket = function () { this.readyState = 0; }; window.WebSocket.prototype.send = function () {}; window.WebSocket.prototype.close = function () {};
      window.SpeechRecognition = function () { window.__sr = this; this.on = false; this.starts = 0; };
      window.SpeechRecognition.prototype.start = function () { this.on = true; this.starts++; };
      window.SpeechRecognition.prototype.stop = window.SpeechRecognition.prototype.abort = function () { this.on = false; var me = this; setTimeout(function () { me.onend && me.onend(); }, 0); };
      window.__say = function (index, parts) { var r = parts.map(function (p) { var x = [{ transcript: p[0], confidence: p[2] }]; x.isFinal = p[1]; return x; }); window.__sr.onresult({ resultIndex: index, results: r }); };"""
    vp.add_init_script(VOICE_STAND_IN)
    vp.goto("http://console.test/studio/console/")
    vp.wait_for_function("document.querySelectorAll('#chat .entry').length > 0", timeout=15000)
    vp.fill("#msg", "typed first")
    vp.click("#mic")
    vp.evaluate("__say(0, [['move the rates', false]])")
    vp.evaluate("__say(0, [['move the rates', true]])")
    vp.evaluate("__say(1, [['move the rates', true], ['to their own', false]])")
    one = vp.input_value("#msg")
    vp.evaluate("(function(){ __sr.on = false; __sr.onend(); })()")
    vp.evaluate("__say(0, [['page', false]])")
    two = [vp.input_value("#msg"), vp.evaluate("__sr.starts")]
    posts = len(posted("/submit"))
    vp.click("#send")
    vp.wait_for_function("document.getElementById('msg').value === ''", timeout=8000)
    vp.evaluate("__say(0, [['page and more', true]])")
    vp.wait_for_timeout(200)
    after = [vp.input_value("#msg"), vp.evaluate("__sr.on"), vp.evaluate("document.getElementById('mic').classList.contains('rec')"), vp.evaluate("__sr.starts")]
    sent = [b for b in posted("/submit")][posts:]
    check("speaking keeps what was heard before a pause, and sending ends the recording",
          one == "typed first move the rates to their own" and two == ["typed first move the rates to their own page", 2]
          and after == ["", False, False, 2] and len(sent) == 1 and sent[0]["text"] == "typed first move the rates to their own page", (one, two, after, sent))
    vp.close()
    # Android Chrome calls a growing phrase finished (confidence 0) and repeats all it has heard.
    dctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True,
                               user_agent="Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36")
    dp = dctx.new_page()
    dp.route("**/*", handle)
    dp.add_init_script(VOICE_STAND_IN)
    dp.goto("http://console.test/studio/console/")
    dp.wait_for_function("document.querySelectorAll('#chat .entry').length > 0", timeout=15000)
    dp.fill("#msg", "")
    dp.click("#mic")
    dp.evaluate("__say(0, [['fix', true, 0]])")
    dp.evaluate("__say(0, [['fix the', true, 0]])")
    dp.evaluate("__say(0, [['fix the voice', true, 0.9]])")
    dp.evaluate("__say(1, [['fix the voice', true, 0.9], ['fix the voice on', true, 0]])")
    dp.evaluate("__say(1, [['fix the voice', true, 0.9], ['fix the voice on my phone', true, 0.9]])")
    dp.evaluate("(function(){ __sr.on = false; __sr.onend(); })()")
    dp.evaluate("__say(0, [['today', true, 0]])")
    dp.evaluate("__say(0, [['today', true, 0.9]])")
    said = dp.input_value("#msg")
    check("on an Android phone, phrases that repeat what was heard are written once", said == "fix the voice on my phone today", said)
    # Undo brings a deleted chat back as it was left (ADR 0075): its unsent words and files, and on
    # screen when it was on screen. A tap on the chat just left opens it while the list is still coming.
    state.update(live=A, deleted=set(), hold_resume=False, hold_convs=False)
    uctx = browser.new_context(viewport={"width": 390, "height": 844})
    up = uctx.new_page()
    uerr = []
    up.on("pageerror", lambda e: uerr.append(str(e)))
    up.route("**/*", handle)
    up.add_init_script("window.WebSocket = function () { this.readyState = 0; }; window.WebSocket.prototype.send = function () {}; window.WebSocket.prototype.close = function () {};")
    up.goto("http://console.test/studio/console/")
    up.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    up.evaluate("([c, f]) => { localStorage.setItem('con.typing.' + c, 'a note for later'); localStorage.setItem('con.att.' + c, f); }",
                [C, json.dumps([{"name": "20261223-plan.txt", "dir": "/uploads"}])])

    def delete_by_sheet(conv):
        up.click('.conv[data-id="%s"]' % conv, button="right")
        up.wait_for_selector("#chatSheet.open", timeout=4000)
        up.wait_for_timeout(600)
        up.click("#chatDelete")

    def brand_is(conv):
        up.wait_for_function("(n) => document.getElementById('brandname').textContent === n", arg=NAMES[conv], timeout=8000)

    def kept():
        return [up.input_value("#msg"), up.locator("#atts .att").count(), up.evaluate("localStorage.getItem('con.view')")]
    up.click("#menu")
    up.wait_for_selector('.conv[data-id="%s"]' % C)
    delete_by_sheet(C)
    up.wait_for_function("(c) => !document.querySelector('.conv[data-id=\"' + c + '\"]')", arg=C, timeout=8000)
    up.click("#toast button")
    up.wait_for_selector('.conv[data-id="%s"]' % C, timeout=8000)
    up.click('.conv[data-id="%s"]' % C)
    brand_is(C)
    up.wait_for_timeout(300)
    check("a chat deleted from the list and brought back by Undo opens with its unsent words and files", kept() == ["a note for later", 1, C], kept())
    up.fill("#msg", "half a thought")
    up.click("#menu")
    up.wait_for_selector('.conv.live[data-id="%s"]' % C, timeout=8000)
    delete_by_sheet(C)
    brand_is(B)
    up.click("#toast button")
    brand_is(C)
    up.wait_for_timeout(400)
    check("Undo of the chat on screen puts it back on screen with its unsent words and files", kept() == ["half a thought", 1, C], kept())
    up.click("#menu")
    up.wait_for_selector('.conv.live[data-id="%s"]' % C, timeout=8000)
    up.click('.conv[data-id="%s"]' % A)
    brand_is(A)
    state["hold_convs"] = True
    up.click("#menu")
    up.wait_for_timeout(300)
    up.click('.conv[data-id="%s"]' % C)
    up.wait_for_timeout(1500)
    back = [up.inner_text("#brandname"), up.evaluate("localStorage.getItem('con.view')"), posted("/resume")[-1]]
    check("a tap on the chat just left opens it while the list is still on its way", back == [NAMES[C], C, {"id": C}], back)
    state["hold_convs"] = False
    for r in state.pop("held_convs", []):
        r.fulfill(status=200, content_type="application/json", body=json.dumps(convs()))
    # The rows hold still while the menu is open (ADR 0077): the list comes back in another order and
    # every row stays where it was drawn.
    up.wait_for_timeout(400)
    rows = "() => Array.from(document.querySelectorAll('#convlist .conv')).map(e => e.dataset.id)"
    state["hold_convs"] = True
    state["reorder"] = True
    up.click("#menu")
    up.wait_for_timeout(300)
    drawn = up.evaluate(rows)
    state["hold_convs"] = False
    for r in state.pop("held_convs", []):
        r.fulfill(status=200, content_type="application/json", body=json.dumps(convs()))
    up.wait_for_timeout(500)
    check("the rows of an open menu stay where they were drawn when the list comes back in another order",
          sorted(drawn) == [A, B, C] and up.evaluate(rows) == drawn, (drawn, up.evaluate(rows)))
    state["reorder"] = False
    # Finding a chat (ADR 0104): by name at once, then by what was said inside, each chat once; a
    # search that failed says so.
    state["found"] = {"ok": True, "found": [{"id": A, "title": NAMES[A], "yours": True, "at": LEFT, "line": "the list & the open mic"},
                                            {"id": C, "title": NAMES[C], "yours": False, "at": LEFT, "line": "it moved <b>Open</b> mic night"}]}
    up.fill("#find", "open mic")
    up.wait_for_function("document.querySelectorAll('#convlist .conv.hit').length === 1", timeout=5000)
    got = up.evaluate("() => [Array.from(document.querySelectorAll('#convlist .conv')).map(e => e.dataset.id), document.querySelector('.conv.hit .p').innerText, document.querySelectorAll('.conv.hit b, .conv.hit mark').length]")
    state["found"] = {"ok": False, "error": "busy"}
    up.fill("#find", "sold out")
    up.wait_for_function("document.getElementById('convlist').innerText.indexOf('Could not look inside') >= 0", timeout=5000)
    up.fill("#find", "")
    check("a search lists chats by name, then chats where it was said, each once, with the line as written; a failed one says so and the list comes back when it is cleared",
          got == [[A, C], "it moved <b>Open</b> mic night", 0] and up.evaluate(rows) == drawn, (got, up.evaluate(rows)))
    # On a wide screen the chats stay beside the conversation when one is opened, and the menu button
    # puts them away and brings them back.
    up.set_viewport_size({"width": 1280, "height": 860})
    beside = "() => { var r = document.getElementById('drawer').getBoundingClientRect(), c = document.getElementById('chatwrap').getBoundingClientRect(); return r.right > 100 && getComputedStyle(document.getElementById('drawer')).visibility === 'visible' && c.left >= r.right - 1; }"
    up.wait_for_function(beside, timeout=5000)
    up.click('.conv[data-id="%s"]' % A)
    brand_is(A)
    kept_there = up.evaluate(beside)
    up.click("#menu")
    up.wait_for_timeout(400)
    away = up.evaluate(beside)
    up.click("#menu")
    up.wait_for_timeout(200)
    check("on a wide screen the chats stay beside the conversation, and the menu button hides and shows them",
          kept_there and not away and up.evaluate(beside) and up.evaluate("document.documentElement.scrollWidth") <= 1280, (kept_there, away))
    # Notifications a browser blocks (ADR 0103): what went unheard is said, with where to allow them,
    # "not now" puts it away, and the box is told which it is.
    state["work"] = {"unheard": {"n": 163, "since": "2026-12-26"}}
    nctx = browser.new_context(viewport={"width": 390, "height": 844})
    np = nctx.new_page()
    np.route("**/*", handle)
    np.add_init_script("""Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: { addEventListener: function () {}, register: function () { return new Promise(function () {}); },
        ready: Promise.resolve({ pushManager: { getSubscription: function () { return Promise.resolve(null); } } }) } });
      window.PushManager = window.PushManager || function () {}; window.Notification = { permission: 'denied' };
      window.WebSocket = function () { this.readyState = 0; }; window.WebSocket.prototype.send = window.WebSocket.prototype.close = function () {};""")
    np.goto("http://console.test/studio/console/")
    np.wait_for_function("!document.getElementById('pushask').hidden", timeout=15000)
    offer = [np.inner_text("#pushsay")]
    np.click("#pushyes")
    offer.append(np.inner_text("#pushsay"))
    np.wait_for_timeout(300)
    told = posted("/push/state")
    np.click("#pushno")
    gone = np.is_hidden("#pushask")
    np.evaluate("localStorage.setItem('con.pushask', String(Date.now() - 8 * 86400000))")
    np.reload()
    np.wait_for_function("!document.getElementById('pushask').hidden", timeout=15000)
    check("blocked notifications say how many reached nobody and where to allow them, the box is told, and not now lasts a week",
          "163 notifications reached nobody since 26 December" in offer[0] and "allow" in offer[1].lower() and gone and told and told[-1]["allowed"] == "denied" and told[-1]["subscribed"] is False, (offer, told, gone))
    state["work"] = None
    nctx.close()
    check("and the page raised no errors on the way", not uerr, uerr)
    uctx.close()
    dctx.close()
    actx.close()
    browser.close()
sys.exit(1 if bad else 0)
