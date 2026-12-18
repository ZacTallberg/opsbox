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
import sys
import time

from playwright.sync_api import sync_playwright

from urllib.parse import urlparse, parse_qs

A, B, C = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002", "cccccccc-0000-4000-8000-00000000000c"
state = {"live": A, "perm": None, "posts": [], "down": False, "signed_out": False, "rev": 1, "hold_resume": False,
         "waits": [], "same": 0, "full": 0, "deleted": set()}
NAMES = {A: "Open mic list", B: "Shareable console"}


def stamp():
    return "%s:%d" % (state["live"], state["rev"])
TAIL = {A: {"open": False, "stopped": False, "at": 0, "age": 900}, B: {"open": True, "stopped": False, "at": 0, "age": 900}}
LEFT = int(time.time()) - 1200  # when this phone last had chat A on screen
MSGS = {A: [{"role": "user", "text": "fix the open mic list", "at": LEFT - 600},
            {"role": "assistant", "blocks": [{"kind": "tool", "label": "Read views.py"}], "at": LEFT - 500},
            {"role": "assistant", "blocks": [{"kind": "tool", "label": "Edited views.py"}], "at": LEFT + 60},
            {"role": "assistant", "blocks": [{"kind": "tool", "mono": True, "label": "bash deploy.sh"}], "at": LEFT + 120},
            {"role": "assistant", "blocks": [{"kind": "text", "text": "**Checked**\nFixed and live."}], "at": LEFT + 300, "end": True}],
        B: [{"role": "user", "text": "build the shareable repository", "at": LEFT - 900},
            {"role": "assistant", "blocks": [{"kind": "text", "text": "Extracting the console now."}], "at": LEFT - 880},
            {"role": "assistant", "blocks": [{"kind": "tool", "label": "Wrote README.md"}], "at": LEFT - 870}]}
TAIL[A]["at"], TAIL[B]["at"] = LEFT + 300, LEFT - 870


def status():
    other = B if state["live"] == A else A
    s = {"site": "ok", "build": "", "admin": "zac", "live_id": state["live"], "title": NAMES[state["live"]], "keeper": state.get("keeper") or {"state": "", "tries": 0, "in": 0}, "push": False, "activity": "needs-you" if state["perm"] else "working" if state.get("work") else "idle",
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
    if state.get("asking"):
        s["asking"] = state["asking"]
        s["background"]["needs_you"] = len(state["asking"])
    return s


def convs():
    return {"conversations": [x for x in all_convs() if x["id"] not in state["deleted"]]}


def all_convs():
    return [
        {"id": A, "title": "Open mic list", "preview": "fix the open mic list", "activity": "idle", "live": state["live"] == A, "running": True, "updated": 1797386000},
        {"id": B, "title": "Shareable console", "preview": "Write · README.md", "activity": "working", "live": state["live"] == B, "running": True, "updated": 1797386100},
        {"id": C, "title": "Homelab failover", "preview": "set up failover", "activity": "idle", "live": False, "running": False, "unfinished": True, "updated": 1797000000}]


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
        out = {"ok": True, "next": "/studio/console/"} if body.get("code") else {"ok": False, "need": "code"}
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
        out = {}
        if p == "/status":
            out = status()
        elif p == "/conversations":
            out = convs()
        elif p == "/messages":
            if q.get("have", [""])[0] == stamp():
                state["same"] += 1
                out = {"id": state["live"], "stamp": stamp(), "same": True, "tail": TAIL[state["live"]]}
            else:
                state["full"] += 1
                out = {"id": state["live"], "stamp": stamp(), "messages": MSGS[state["live"]], "tail": TAIL[state["live"]]}
        elif p == "/wait":
            state["waits"].append(q.get("since", [""])[0])
            out = {"stamp": stamp() + "|idle"}
        elif p == "/submit" and state.get("midwork"):
            state["midwork"].append(body)
            out = {"ok": True, "state": "sent", "queue": []}
        elif p == "/submit" and state["perm"]:
            if body["text"].strip().lower() == "ok":
                state["perm"] = None; out = {"ok": True, "state": "answered", "queue": []}
            else:
                out = {"ok": True, "state": "queued", "held": "question", "id": "q9", "queue": []}
        elif p == "/submit":
            MSGS[state["live"]].append({"role": "user", "text": body["text"], "at": int(time.time())})
            TAIL[state["live"]].update(age=0)
            state["rev"] += 1
            out = {"ok": True, "state": "sent", "queue": []}
        elif p == "/resume":
            if not state["hold_resume"]:
                state["live"] = body["id"]
            out = {"ok": True, "id": body["id"]}
        elif p == "/new":
            out = {"ok": True, "id": "cccccccc-0000-4000-8000-000000000003"}
        elif p == "/respond":
            state["perm"] = None; out = {"ok": True}
        elif p == "/queue":
            out = {"queue": []}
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
        page.fill('input[name="password"]', "a password")
        hidden_first = page.is_hidden('input[name="code"]')
        page.click("#b")
        page.wait_for_selector('input[name="code"]', state="visible", timeout=8000)
        page.fill('input[name="code"]', "123456")
        page.click("#b")
        page.wait_for_url("**/studio/console/", timeout=10000)
        check("the sign-in form works under its own content policy: password, then the code when asked, then the console",
              hidden_first and len(state["signin"]) == 2 and state["signin"][0].get("password") == "a password"
              and not state["signin"][0].get("code") and state["signin"][1].get("code") == "123456" and not blocked, (state["signin"], blocked))
        del state["signin"]
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=15000)
    page.wait_for_function("document.getElementById('bgbadge').textContent === '1'", timeout=8000)
    check("status shows, and the chats button counts the other chat working",
          "1 more working" in page.get_attribute("#menu", "aria-label") and page.is_visible("#bgbadge"), page.get_attribute("#menu", "aria-label"))
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Fixed and live') >= 0", timeout=10000)
    page.screenshot(path="/out/console-header-390.png", clip={"x": 0, "y": 0, "width": 390, "height": 120})
    check("the header and the tab name the chat on screen", page.inner_text("#brandname") == "Open mic list" and page.title() == "Open mic list", (page.inner_text("#brandname"), page.title()))
    label = page.evaluate("""(function(){var d=document.querySelector('.report .doc'), p=d.querySelectorAll('p');
      return [p.length, p[0].innerHTML, p[1] ? p[1].textContent : '', getComputedStyle(d.querySelector('strong')).fontWeight];})()""")
    check("a bold line stands as a label above the text, not run into it", label[0] == 2 and label[1] == "<strong>Checked</strong>" and label[2] == "Fixed and live." and int(label[3]) >= 600, label)
    # A new step shows without waiting for the timed poll, and an unchanged chat is not sent again.
    page.wait_for_timeout(3200)
    check("an unchanged chat is not downloaded again", state["same"] >= 1 and state["full"] <= 2, (state["same"], state["full"]))
    MSGS[A].insert(4, {"role": "assistant", "blocks": [{"kind": "tool", "label": "Read urls.py"}], "at": LEFT + 200})
    state["rev"] += 1
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('3 steps') >= 0", timeout=6000)
    page.wait_for_timeout(1300)
    check("the page waits on the server for changes and takes up each new state", state["waits"][-1] == stamp() + "|idle" and len(state["waits"]) < 40, state["waits"][-3:])
    page.wait_for_selector(".awayline", timeout=8000)
    line = page.inner_text(".awayline")
    order = page.evaluate("""(function(){var y=function(q){var e=document.querySelector(q);return e?e.getBoundingClientRect().top:-1;};
      var acts=document.querySelectorAll('details.acts');
      return [acts.length, acts[0].getBoundingClientRect().top, y('.awayline'), acts[1].getBoundingClientRect().top, y('.report')];})()""")
    check("coming back shows what was done while away, at the point the page was left",
          "Since you left at" in line and "3 steps" in line and "finished" in line
          and order[0] == 2 and order[1] < order[2] < order[3] < order[4], (line, order))
    fin = page.inner_text(".report .fin")
    check("a finished answer says when it finished and how long it took", fin.startswith("Finished ") and fin.endswith("15 min") and page.query_selector(".cutcard") is None, fin)
    page.screenshot(path="/out/console-away-390.png")
    page.evaluate("window.__socks[window.__socks.length - 1].close(); document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('online'));")
    page.wait_for_timeout(2500)
    socks = page.evaluate("window.__socks.map(function (s) { return s.readyState; })")
    check("a dropped terminal connection is replaced by exactly one", len([r for r in socks if r <= 1]) == 1 and len(socks) == 2, socks)
    st = page.evaluate("(function(){var e=document.querySelector('.brand .st');return [e.scrollWidth, e.clientWidth];})()")
    check("the status line is not cut off", st[0] <= st[1], st)
    wide = page.evaluate("document.documentElement.scrollWidth")
    check("nothing is wider than the phone screen", wide <= 390, wide)
    page.click("#menu")
    page.wait_for_selector(".conv")
    rows = page.eval_on_selector_all(".conv", "els => els.map(e => [e.dataset.id, e.className, e.innerText, e.dataset.running || ''])")
    check("the chat list shows the chats by name, the other one working, a cut off one as unfinished",
          len(rows) == 3 and "live" in rows[0][1] and "working" in rows[1][2] and rows[1][3] == "1"
          and "Homelab failover" in rows[2][2] and "unfinished" in rows[2][2], rows)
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
    state["work"] = None
    state["job"] = {"running": 1, "since": int(time.time()) - 90}
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('still running') >= 0", timeout=8000)
    job = page.is_visible("#chatact") and "still running in the background" in page.inner_text("#chatactx")
    state["job"] = None
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=8000)
    check("plain words, a step count and a command left running show when the service reports them",
          said == ["Editing the home page", "· step 3", "Changing the opening hours"] and job and not page.is_visible("#chatact"), (said, job))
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
    state["midwork"] = None
    state["work"] = None
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('helpers working') >= 0", timeout=8000)
    line = page.inner_text("#chatactx")
    page.wait_for_timeout(9000)
    check("with its own turn over and helpers still at it, the chat says they are still working and is not called cut off",
          line.startswith("6 helpers are still working") and page.is_visible("#chatact") and page.query_selector(".cutcard") is None
          and "dot working" in page.get_attribute("#dot", "class"), (line, page.inner_text("#chat")[-200:]))
    del MSGS[A][had:]
    TAIL[A].clear(); TAIL[A].update(was)
    state["helpers"] = {"agents": 0, "shells": 2}
    state["rev"] += 1
    page.wait_for_function("(document.getElementById('chatactx') || {}).textContent.indexOf('2 commands it started are still running') >= 0", timeout=8000)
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
    page.click("#menu")
    page.wait_for_selector(".conv")
    page.click('.conv[data-id="%s"]' % B)
    page.wait_for_function("document.getElementById('chat').innerText.indexOf('Extracting the console') >= 0", timeout=12000)
    check("opening the other chat asks the service for it and shows its messages",
          ("/resume", {"id": B}) in state["posts"] and "Fixed and live" not in page.inner_text("#chat"), state["posts"])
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
    check("Continue sends the request to carry on", any(p == "/submit" and b.get("text", "").startswith("Continue from where") for p, b in state["posts"]), state["posts"][-2:])
    check("the page says the chat left behind keeps running", "keeps running" in page.inner_text("#toast"), page.inner_text("#toast"))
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
    check("Allow sends the answer and the card goes", ("/respond", {"decision": "approve"}) in state["posts"] and "Allowed. Its helper carries on" in page.inner_text("#toast"), state["posts"][-2:])
    page.wait_for_timeout(9000)
    state["perm"] = {"command": "touch probe.txt", "approve": True, "who": "", "what": "", "why": "", "reason": "needs your ok", "limit": None, "wait": None}
    page.wait_for_selector("#permyes", timeout=12000)
    check("a question with no time limit shows none", "becomes no" not in page.inner_text(".permcard") and "The assistant needs your OK" in page.inner_text(".permcard"), page.inner_text(".permcard"))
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
    state["hold_resume"] = True
    page.click('.conv[data-id="%s"]' % A)
    page.wait_for_timeout(250)
    now = [page.inner_text("#chat"), page.inner_text("#brandname"), page.inner_text("#statetext")]
    page.wait_for_timeout(3200)
    held = page.inner_text("#chat")
    check("a chat chosen from the list shows at once from the view kept on the phone",
          "Fixed and live" in now[0] and "Extracting the console" not in now[0] and now[1] == "Open mic list" and now[2] == "opening…"
          and "Fixed and live" in held and "Extracting the console" not in held, now[1:])
    state["hold_resume"] = False
    state["live"] = A
    page.wait_for_function("document.getElementById('statetext').textContent.indexOf('ready') >= 0", timeout=12000)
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
    def posted(path):
        return [b for p, b in state["posts"] if p == path]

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
    page.click("#newbtn")
    page.wait_for_function("document.getElementById('toast').textContent.indexOf('New chat') >= 0", timeout=8000)
    check("New chat asks the service for one and says the last keeps running", any(p == "/new" for p, _ in state["posts"]) and "keeps running" in page.inner_text("#toast"), page.inner_text("#toast"))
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
    browser.close()
sys.exit(1 if bad else 0)
