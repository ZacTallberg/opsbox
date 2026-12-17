"""The console page in a real browser at phone size, against a stand-in control plane.

Run by tools/check_console_page.sh inside a Playwright container. /page holds console.html as the
app renders it for the operator and the app's static files. Fails on any uncaught script error and
on the behaviours of docs/ADR/0006: other chats shown as running, opening one, the approval card, the
line that says what a chat did while the page was away, and one terminal connection at a time.
"""
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

from urllib.parse import urlparse, parse_qs

A, B, C = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002", "cccccccc-0000-4000-8000-00000000000c"
state = {"live": A, "perm": None, "posts": [], "down": False, "signed_out": False, "rev": 1, "hold_resume": False,
         "waits": [], "same": 0, "full": 0}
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
    s = {"site": "ok", "build": "", "admin": "operator", "live_id": state["live"], "title": NAMES[state["live"]], "keeper": state.get("keeper") or {"state": "", "tries": 0, "in": 0}, "push": False, "activity": "needs-you" if state["perm"] else "idle",
         "doing": "", "phrase": "", "elapsed": None, "step": "", "session_up": True, "notice": "", "quiet": 0, "queue": [],
         "background": {"working": 1 if other == B else 0, "needs_you": 0, "running": 1}}
    if state["perm"]:
        s["permission"] = state["perm"]
    return s


def convs():
    return {"conversations": [
        {"id": A, "title": "Open mic list", "preview": "fix the open mic list", "activity": "idle", "live": state["live"] == A, "running": True, "updated": 1797386000},
        {"id": B, "title": "Shareable console", "preview": "Write · README.md", "activity": "working", "live": state["live"] == B, "running": True, "updated": 1797386100},
        {"id": C, "title": "Homelab failover", "preview": "set up failover", "activity": "idle", "live": False, "running": False, "unfinished": True, "updated": 1797000000}]}


def handle(route):
    req = route.request
    path = req.url.split("//", 1)[1].split("/", 1)[1].split("?")[0]
    if path == "studio/console/":
        return route.fulfill(status=200, content_type="text/html; charset=utf-8", path="/page/console.html")
    if path.startswith("static/"):
        f = os.path.join("/page/static", path[len("static/"):])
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
    page.goto("http://console.test/studio/console/")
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
    check("the menu offers the files left for the operator and the sign-in's second step, and no site-studio leftovers",
          "files" in foot and "secondstep" in foot and page.query_selector("#previewtoggle") is None
          and page.query_selector("#tabvers") is None and page.query_selector("#viewsite") is None, foot)
    page.wait_for_timeout(450)  # the drawer has finished sliding in, so the picture shows the list
    page.screenshot(path="/out/console-chats-390.png")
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
    state["perm"] = {"command": "touch probe.txt", "approve": True, "reason": "needs your ok"}
    page.wait_for_selector("#permyes", timeout=12000)
    page.screenshot(path="/out/console-allow-390.png")
    page.click("#permyes")
    page.wait_for_function("!document.getElementById('permyes')", timeout=8000)
    check("Allow sends the answer and the card goes", ("/respond", {"decision": "approve"}) in state["posts"] and "Allowed" in page.inner_text("#toast"), state["posts"][-2:])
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
    page.click("#newbtn")
    page.wait_for_function("document.getElementById('toast').textContent.indexOf('New chat') >= 0", timeout=8000)
    check("New chat asks the service for one and says the last keeps running", any(p == "/new" for p, _ in state["posts"]) and "keeps running" in page.inner_text("#toast"), page.inner_text("#toast"))
    check("no script errors", not errors, errors)
    browser.close()
sys.exit(1 if bad else 0)
