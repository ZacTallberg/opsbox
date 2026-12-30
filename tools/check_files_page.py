"""The browser half of tools/check_files_page.sh: the Files page of a real app in a scratch
container, driven as the operator at phone size and on a wide screen. With LOOK set it only takes
pictures; without, it makes an outbox of its own and holds the page to what ADR 0037 decided."""
import base64
import json
import os
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
FILES = BASE + "/studio/console/files/"
LOOK = os.environ.get("LOOK", "")
args = sys.argv[1:]
session = open("/share/session").read().strip()
session_name = open("/share/session-name").read().strip() if os.path.exists("/share/session-name") else "sessionid"
convs = open("/share/conversations.json").read()
bad = 0


def opt(key, default=None):
    return args[args.index(key) + 1] if key in args else default


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else "-> " + str(detail)[:400], flush=True)


for _ in range(60):
    try:
        urllib.request.urlopen(BASE + "/health/", timeout=2)
        break
    except Exception:  # noqa: BLE001
        time.sleep(0.5)

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFklEQVR4nGP8z8Dwn4EIwESMolGFDAwAOv8CBxm4SfoAAAAASUVORK5CYII=")
PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 2/Kids[3 0 R 4 0 R]>>endobj\n"
       b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n4 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
       b"trailer<</Root 1 0 R>>\n%%EOF\n")
PAGE = ("<!doctype html><html><head><meta charset='utf-8'><title>The console, reviewed whole</title><style>body{font:16px Georgia;margin:24px;background:#fff8f0}"
        "h1{color:#a33}</style></head><body><h1>The console, reviewed whole</h1><p>What works, what does not, and what to do first.</p>"
        "<script>document.title='a script ran';document.body.setAttribute('data-ran','1')</script></body></html>")
NOTES = ("# How the box is set up\n\nA short account of **every part**.\n\n<img src=x onerror=\"document.body.dataset.owned=1\">\n\n"
         "| Part | Where |\n|---|---|\n| Console | ops |\n\n[the site](https://example.com/) and [a local one](/studio/console/)\n")
CHAT = "0f3c9a1e-1111-4222-8333-444455556666"


def put(name, data, age=0.0):
    p, now = os.path.join("/outbox", name), time.time()
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    os.utime(p, (now - age, now - age))


def trashed(sub=""):
    """What the removals hold: each is a folder of its own in .trash, its notes in .meta inside it."""
    out = []
    for tok in os.listdir("/outbox/.trash") if os.path.isdir("/outbox/.trash") else []:
        d = os.path.join("/outbox/.trash", tok, sub)
        out += [n for n in os.listdir(d) if not n.startswith(".")] if os.path.isdir(d) else []
    return sorted(out)


def seed():
    put("review-2026-12-17.html", PAGE, 60)
    put("review-2026-12-17.pdf", PDF, 50)
    put("box-notes.md", NOTES, 3600)
    put("love-poem.txt", "love is quite shy\n\nat sundrifting noontime\ni catch myself metering\n", 7200)
    put("a_photo.png", PNG, 86400 + 600)
    put("data.bin", b"\x00\x01<html><script>1</script>", 86400 + 900)
    for i in range(1, 5):
        put("old-export-%d.csv" % i, "a,b\n1,%d\n" % i, 86400 * (3 + i))
    put("notes #1 100%?.txt", "odd name", 86400 * 9)
    os.makedirs("/outbox/.meta", exist_ok=True)
    put(".meta/box-notes.md.json", json.dumps({"chat": CHAT, "note": "Written for Angelo, to hand to his own agent."}), 0)
    put(".meta/love-poem.txt.json", json.dumps({"title": "<b>Love</b> is quite shy", "chat": "not a chat id!"}), 0)


def context(browser, wide=False, theme=None):
    ctx = browser.new_context(viewport={"width": 1280, "height": 860} if wide else {"width": 390, "height": 844}, device_scale_factor=2,
                              has_touch=not wide, is_mobile=not wide, color_scheme=theme or "dark")
    ctx.add_cookies([{"name": session_name, "value": session, "url": BASE}])
    ctx.route("**/console-api/conversations", lambda r: r.fulfill(status=200, content_type="application/json", body=convs))
    if theme:
        ctx.add_init_script("try { localStorage.setItem('con.theme', '%s'); } catch (e) {}" % theme)
    return ctx


def watch(page, errors):
    """Errors of the Files page itself. What a page left in the outbox is refused (its script, a
    request of its own) is said on the console too, and is the page being held as paper."""
    page.on("pageerror", lambda e: errors.append("error: " + str(e)))
    page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" and "bare=1" not in m.text
            and "bare=1" not in ((m.location or {}).get("url") or "") else None)


def look(p):
    browser = p.chromium.launch()
    for wide in (False, True):
        ctx = context(browser, wide, opt("--theme", "light"))
        page = ctx.new_page()
        errors = []
        watch(page, errors)
        page.goto(FILES + (opt("--open") + "?view=1" if opt("--open") else ""))
        page.wait_for_timeout(2500)
        if "--all" in args:
            page.evaluate("() => { var b = document.getElementById('showall'); if (b) b.click(); }")
        if opt("--find"):
            page.fill("#q", opt("--find"))
        if opt("--sheet"):
            page.evaluate("n => { var el = Array.prototype.filter.call(document.querySelectorAll('.thing'), function (x) { return x.dataset.thing.indexOf(n) !== -1; })[0]; if (el) el.querySelector('.more').click(); }", opt("--sheet"))
        page.wait_for_timeout(900)
        page.screenshot(path="/out/files-%s-%s.png" % (LOOK, "wide" if wide else "phone"), full_page="--full" in args and not wide)
        print("tools/out/files-%s-%s.png" % (LOOK, "wide" if wide else "phone"), errors[:4] if errors else "")
        ctx.close()
    browser.close()


def checks(p):
    seed()
    browser = p.chromium.launch()
    ctx = context(browser)
    page = ctx.new_page()
    errors = []
    watch(page, errors)
    r = page.goto(FILES)
    page.wait_for_timeout(1200)
    policy = r.headers.get("content-security-policy", "")
    check("the Files page opens for the operator under a policy of its own, with no script but its own", r.status == 200 and "'nonce-" in policy
          and "default-src 'none'" in policy and "unsafe-inline' 'self'" not in policy and "frame-ancestors 'none'" in policy, policy)
    state = page.evaluate("""() => { var q = s => Array.prototype.map.call(document.querySelectorAll(s), e => e.innerText.trim());
      var vis = s => Array.prototype.filter.call(document.querySelectorAll(s), e => e.offsetParent !== null).length;
      return { count: q('.count b')[0], titles: q('.thing .title'), eyes: q('.thing .eye'), shown: vis('.thing'), all: document.querySelectorAll('.thing').length,
        over: document.documentElement.scrollWidth - innerWidth, days: q('.dayh b'), more: q('#showall')[0] || '', from: q('.thing .from'),
        minis: document.querySelectorAll('.cover iframe[sandbox]').length, imgs: document.querySelectorAll('.cover img').length, greek: document.querySelectorAll('.cover .greek').length,
        plates: q('.cover .plate'), find: vis('#q'), kinds: q('#kinds .pill'), tall: document.documentElement.scrollHeight, bold: document.querySelectorAll('.thing .title b').length }; }""")
    check("a page and its PDF are one thing, and the count is of things", state["count"] == "10" and state["all"] == 10, state)
    check("each thing is called what it says it is: a page by its title, Markdown by its heading, anything else by its name read as words",
          state["titles"][:4] == ["The console, reviewed whole", "How the box is set up", "<b>Love</b> is quite shy", "A photo"] and state["bold"] == 0, state["titles"])
    check("the line above a title says its forms and its time", state["eyes"][0].upper().startswith("PAGE + PDF ·") and state["eyes"][1].upper().startswith("TEXT ·"), state["eyes"][:3])
    check("the page is about one phone screen: six things, the rest behind one line", state["shown"] == 6 and "4" in state["more"] and state["tall"] < 844 * 2, (state["shown"], state["more"], state["tall"]))
    check("nothing is wider than the phone", state["over"] <= 0, state["over"])
    check("things are set under their day", [d.upper() for d in state["days"][:2]] == ["TODAY", "YESTERDAY"], state["days"])
    check("a cover is made of the file: the page itself small and inert, the picture, the text's own words, a plate for what has none",
          state["minis"] == 1 and state["imgs"] == 1 and state["greek"] >= 2 and any("BIN" in x.upper() for x in state["plates"]), state)
    check("the chat that made a file is named on it, and a note that is not a chat's name is not taken for one",
          [f for f in state["from"] if f] == ["From Angelo's kit"], state["from"])
    check("there is a box to find by, and a pill for each kind there is", state["find"] == 1 and [k.split()[0] for k in state["kinds"]] == ["All", "Pages", "PDFs", "Text", "Pictures", "Other"], state["kinds"])
    page.screenshot(path="/out/files-check-list.png")

    page.fill("#q", "sundrifting")
    page.wait_for_timeout(150)
    found = page.evaluate("() => Array.prototype.filter.call(document.querySelectorAll('.thing'), e => e.offsetParent !== null).map(e => e.dataset.key)")
    check("the box finds by what a file says, not only by its name", found == ["love-poem"], found)
    page.fill("#q", "angelo")
    page.wait_for_timeout(150)
    found = page.evaluate("() => Array.prototype.filter.call(document.querySelectorAll('.thing'), e => e.offsetParent !== null).map(e => e.dataset.key)")
    check("and by the chat it came from, and by what was noted about it", found == ["box-notes"], found)
    page.fill("#q", "old export 3")
    page.wait_for_timeout(150)
    found = page.evaluate("() => Array.prototype.filter.call(document.querySelectorAll('.thing'), e => e.offsetParent !== null).map(e => e.dataset.key)")
    check("a search looks through what was folded away too", found == ["old-export-3"], found)
    page.fill("#q", "zzzz")
    page.wait_for_timeout(150)
    check("a search that finds nothing says so", page.is_visible("#nomatch") and "Nothing matches" in page.inner_text("#nomatch"), "")
    page.fill("#q", "")
    page.click("#kinds .pill[data-k=pdf]")
    found = page.evaluate("() => Array.prototype.filter.call(document.querySelectorAll('.thing'), e => e.offsetParent !== null).map(e => e.dataset.key)")
    check("a kind's pill shows the things that have that form", found == ["review-2026-12-17"], found)
    page.click("#kinds .pill[data-k='']")
    page.wait_for_timeout(100)
    back = page.evaluate("() => Array.prototype.filter.call(document.querySelectorAll('.thing'), e => e.offsetParent !== null).length")
    check("and All puts the short list back", back == 6, back)
    page.click("#showall")
    check("the one line shows the rest, in place", page.evaluate("() => Array.prototype.filter.call(document.querySelectorAll('.thing'), e => e.offsetParent !== null).length") == 10, "")

    # ---- reading ----
    page.evaluate("() => scrollTo(0, 300)")
    at = page.evaluate("() => scrollY")
    page.click(".thing[data-key='review-2026-12-17'] .open")
    page.wait_for_timeout(900)
    rd = page.evaluate("""() => { var f = document.querySelector('#rbody iframe'); return { open: !document.getElementById('reader').hidden, url: location.pathname + location.search,
      sandbox: f && f.getAttribute('sandbox'), src: f && f.getAttribute('src'), title: document.getElementById('rtitle').innerText, sub: document.getElementById('rsub').innerText }; }""")
    check("a tap on a page opens it in the reader, in a frame that can do nothing, with the page's address in the bar",
          rd["open"] and sorted(rd["sandbox"].split()) == ["allow-popups", "allow-popups-to-escape-sandbox"] and rd["src"].endswith("review-2026-12-17.html?open=1&bare=1") and rd["url"].endswith("review-2026-12-17.html?view=1")
          and rd["title"] == "The console, reviewed whole" and rd["sub"].upper().startswith("PAGE ·"), rd)
    inner = page.frame_locator("#rbody iframe").locator("h1").inner_text()
    ran = page.frame_locator("#rbody iframe").locator("body").get_attribute("data-ran")
    check("the page is there to read and its script did not run", inner == "The console, reviewed whole" and ran is None and page.title() != "a script ran", (inner, ran))
    page.screenshot(path="/out/files-check-reader.png")
    page.click("#rback")
    page.wait_for_timeout(300)
    check("the way back closes it and the list is where it was left", page.is_hidden("#reader") and page.evaluate("() => location.pathname + location.search") == "/studio/console/files/"
          and abs(page.evaluate("() => scrollY") - at) < 4, (page.evaluate("() => scrollY"), at))
    page.click(".thing[data-key='box-notes'] .open")
    page.wait_for_timeout(900)
    md = page.evaluate("""() => { var b = document.getElementById('rbody'); return { h1: (b.querySelector('h1') || {}).innerText, img: b.querySelectorAll('img').length, table: b.querySelectorAll('.tablewrap table').length,
      owned: document.body.dataset.owned || '', links: Array.prototype.map.call(b.querySelectorAll('a'), a => a.getAttribute('href') + ' ' + a.target), text: b.innerText }; }""")
    check("Markdown is set as a page to read, and markup written into it is shown as the characters it is",
          md["h1"] == "How the box is set up" and md["img"] == 0 and md["table"] == 1 and not md["owned"] and "<img src=x" in md["text"]
          and md["links"] == ["https://example.com/ _blank"], md)
    page.go_back()
    page.wait_for_timeout(300)
    check("the browser's own back closes the reader too", page.is_hidden("#reader"), "")
    page.click(".thing[data-key='love-poem'] .open")
    page.wait_for_timeout(700)
    poem = page.evaluate("() => { var b = document.querySelector('#rbody .read'); return b ? [b.className, b.innerText, getComputedStyle(b).whiteSpace] : null; }")
    check("plain text keeps its lines", poem and "plain" in poem[0] and "love is quite shy\n\nat sundrifting noontime" in poem[1] and poem[2] == "pre-wrap", poem)
    page.click("#rback")
    page.wait_for_timeout(300)
    page.click(".thing[data-key='a_photo'] .open")
    page.wait_for_timeout(700)
    check("a picture is shown", page.evaluate("() => { var i = document.querySelector('#rbody .pic img'); return !!i && i.naturalWidth === 8; }"), "")
    page.click("#rback")
    page.wait_for_timeout(300)
    hrefs = page.evaluate("() => ['data', 'old-export-1', 'notes #1 100%?'].map(k => document.querySelector('.thing[data-key=\"' + k + '\"] .open').getAttribute('href'))")
    check("a kind no browser shows is a download from its row, and a name with # ? or % in it keeps its link",
          hrefs[0] == "/studio/console/files/data.bin" and hrefs[1].endswith("old-export-1.csv?view=1") and hrefs[2] == "/studio/console/files/notes%20%231%20100%25%3F.txt?view=1", hrefs)

    # ---- the sheet, removing, putting back ----
    page.click(".thing[data-key='review-2026-12-17'] .more")
    page.wait_for_timeout(500)
    sh = page.evaluate("""() => { var s = document.getElementById('sheet'); return { open: s.open, title: s.querySelector('h3').innerText, names: Array.prototype.map.call(s.querySelectorAll('.fname'), e => e.innerText),
      acts: Array.prototype.map.call(s.querySelectorAll('.form'), f => Array.prototype.map.call(f.querySelectorAll('.pill'), e => e.innerText).join(',')),
      eyes: Array.prototype.map.call(s.querySelectorAll('.form .eye'), e => e.innerText.toUpperCase()), over: s.scrollWidth - s.clientWidth, down: s.querySelector('a[download]').getAttribute('href') }; }""")
    check("the three dots open everything about a thing: each form by name and size, to read, download or copy",
          sh["open"] and sh["title"] == "The console, reviewed whole" and sh["names"] == ["review-2026-12-17.html", "review-2026-12-17.pdf"]
          and sh["acts"][0].startswith("Read,Download") and sh["acts"][1].startswith("Open,Download") and sh["acts"][0].endswith("Copy link")
          and "2 PAGES" in sh["eyes"][1] and sh["over"] <= 0 and sh["down"] == "/studio/console/files/review-2026-12-17.html", sh)
    page.screenshot(path="/out/files-check-sheet.png")
    page.click("#shremove")
    page.wait_for_timeout(1200)
    gone = sorted(n for n in os.listdir("/outbox") if not n.startswith("."))
    kept = trashed()
    after = page.evaluate("() => ({ count: document.querySelector('.count b').innerText, there: !!document.querySelector('.thing[data-key=\"review-2026-12-17\"]'), toast: document.getElementById('toast').innerText, gone: (document.querySelector('.gone summary') || {}).innerText || '' })")
    check("Remove takes every form of the thing off the list and keeps the files where they can be brought back from",
          "review-2026-12-17.html" not in gone and "review-2026-12-17.pdf" not in gone and kept == ["review-2026-12-17.html", "review-2026-12-17.pdf"]
          and after["count"] == "9" and not after["there"] and "Undo" in after["toast"] and " ".join(after["gone"].upper().split()).startswith("1 REMOVED"), (gone, kept, after))
    page.click("#toastb")
    page.wait_for_timeout(1200)
    again = sorted(n for n in os.listdir("/outbox") if n.startswith("review"))
    check("Undo puts it back", again == ["review-2026-12-17.html", "review-2026-12-17.pdf"] and page.evaluate("() => document.querySelector('.count b').innerText") == "10"
          and page.evaluate("() => !document.querySelector('.gone')"), again)
    page.click(".thing[data-key='box-notes'] .more")
    page.wait_for_timeout(400)
    chat = page.evaluate("() => { var c = document.getElementById('shchat'); return c ? c.innerText : ''; }")
    check("the sheet names the chat a thing came from and leads to it", "Angelo's kit" in chat and "Open the chat" in chat, chat)
    page.click("#shremove")
    page.wait_for_timeout(1200)
    note = trashed(".meta")
    check("what was noted about a file goes with it", note == ["box-notes.md.json"] and not os.path.exists("/outbox/.meta/box-notes.md.json"), note)
    with open("/outbox/box-notes.md", "w") as f:
        f.write("# Another file took its name\n")
    page.reload()
    page.wait_for_timeout(900)
    page.click(".gone summary")
    page.click(".gone [data-restore]")
    page.wait_for_timeout(1200)
    names = sorted(n for n in os.listdir("/outbox") if n.startswith("box-notes"))
    check("Put back, from the list of what was removed, never writes over a newer file of the same name: it comes back numbered, with its note",
          names == ["box-notes-2.md", "box-notes.md"] and os.path.exists("/outbox/.meta/box-notes-2.md.json")
          and "From Angelo's kit" in page.inner_text(".thing[data-key='box-notes-2']"), names)

    # ---- new since the last look ----
    page.evaluate("() => localStorage.setItem('files.seen', String(Math.floor(Date.now() / 1000) - 1800))")
    page.reload()
    page.wait_for_timeout(900)
    new = page.evaluate("() => Array.prototype.filter.call(document.querySelectorAll('.thing'), e => getComputedStyle(e.querySelector('.newmark')).display !== 'none').map(e => e.dataset.key)")
    check("what was made since the page was last looked at is marked new, and nothing else", sorted(new) == ["box-notes", "review-2026-12-17"], new)
    check("no script error and nothing refused by the page's policy, through all of it", not errors, errors[:5])

    # ---- links from a chat ----
    r = page.goto(FILES + "review-2026-12-17.html?open=1")
    page.wait_for_timeout(900)
    check("a chat's link to a page opens it in the reader, which has the way back", r.status == 200 and page.url.endswith("review-2026-12-17.html?view=1")
          and page.is_visible("#reader") and page.frame_locator("#rbody iframe").locator("h1").inner_text() == "The console, reviewed whole", page.url)
    page.click("#rback")
    page.wait_for_timeout(300)
    check("and closing it leaves the list", page.is_hidden("#reader") and page.url == FILES and page.is_visible(".count"), page.url)
    r = page.goto(FILES + "review-2026-12-17.html?open=1&bare=1")
    paper = r.headers.get("content-security-policy", "")
    check("the page alone is still paper: no scripts, no origin, and only this site may frame it", r.status == 200 and paper.startswith("sandbox ") and "allow-scripts" not in paper and "allow-same-origin" not in paper and "script-src" not in paper
          and "frame-ancestors 'self'" in paper and page.evaluate("() => document.body.getAttribute('data-ran')") is None and r.headers.get("x-frame-options") == "SAMEORIGIN", paper)
    r = ctx.request.get(FILES + "review-2026-12-17.pdf?open=1", headers={"Sec-Fetch-Dest": "document"})
    check("a PDF's link is still the PDF itself, under no policy that would stop the browser's reader", r.status == 200 and r.headers.get("content-type") == "application/pdf"
          and "attachment" not in r.headers.get("content-disposition", "") and "content-security-policy" not in r.headers, r.headers)
    ctx.close()

    # ---- a wide screen ----
    ctx = context(browser, wide=True, theme="light")
    page = ctx.new_page()
    errors = []
    watch(page, errors)
    page.goto(FILES)
    page.wait_for_timeout(1500)
    w = page.evaluate("""() => { var s = document.getElementById('shelf').getBoundingClientRect(), r = document.getElementById('reader').getBoundingClientRect();
      return { shelf: [Math.round(s.left), Math.round(s.right)], reader: [Math.round(r.left), Math.round(r.right)], title: document.getElementById('rtitle').innerText,
        on: Array.prototype.map.call(document.querySelectorAll('.thing.on'), e => e.dataset.key), url: location.pathname + location.search, theme: document.documentElement.dataset.theme,
        forms: Array.prototype.map.call(document.querySelectorAll('#rforms .pill'), e => e.innerText + ':' + e.getAttribute('aria-pressed')), over: document.documentElement.scrollWidth - innerWidth }; }""")
    check("on a wide screen the list and the open file are side by side, the newest open without being asked, in the console's own theme",
          w["shelf"][1] <= w["reader"][0] + 1 and w["reader"][1] == 1280 and w["title"] == "Another file took its name" and w["on"] == ["box-notes"]
          and w["url"] == "/studio/console/files/" and w["theme"] == "light" and w["over"] <= 0, w)
    page.click(".thing[data-key='review-2026-12-17'] .open")
    page.wait_for_timeout(600)
    forms = page.evaluate("() => Array.prototype.map.call(document.querySelectorAll('#rforms .pill'), e => e.innerText + ':' + e.getAttribute('aria-pressed'))")
    check("a thing in two forms has a pill for each above it, and Download beside them", forms == ["Page:true", "PDF:false"]
          and page.get_attribute("#rdown", "href") == "/studio/console/files/review-2026-12-17.html" and page.is_visible("#rdown"), forms)
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(500)
    check("the arrow keys walk the list, the open file following", page.evaluate("() => Array.prototype.map.call(document.querySelectorAll('.thing.on'), e => e.dataset.key)") == ["box-notes-2"],
          page.inner_text("#rtitle"))
    page.click(".thing[data-key='love-poem'] .open")
    page.wait_for_timeout(600)
    check("a tap in the list changes what is beside it", page.inner_text("#rtitle") == "<b>Love</b> is quite shy" and "love is quite shy" in page.inner_text("#rbody")
          and page.evaluate("() => Array.prototype.map.call(document.querySelectorAll('.thing.on'), e => e.dataset.key)") == ["love-poem"], page.inner_text("#rtitle"))
    page.screenshot(path="/out/files-check-wide.png")
    where = lambda: page.evaluate("() => [location.pathname + location.search, document.getElementById('rtitle').innerText]")
    at = where()
    check("the address is the open file's", at == ["/studio/console/files/love-poem.txt?view=1", "<b>Love</b> is quite shy"], at)
    page.go_back()
    page.wait_for_timeout(500)
    back = where()
    page.go_forward()
    page.wait_for_timeout(500)
    fwd = where()
    check("Back and Forward show what the address says: the list with its newest beside it, then the file again",
          back == ["/studio/console/files/", "Another file took its name"] and fwd == at, (back, fwd))
    page.click("#rbody .read")
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(400)
    check("with the keyboard in the file, the arrow keys are the file's and do not change it", where() == at, where())
    page.click(".thing[data-key='love-poem'] .more")
    page.click("#sh [data-copy]")
    page.wait_for_timeout(500)
    box = page.evaluate("() => { var r = document.getElementById('toast').getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right), getComputedStyle(document.getElementById('toast')).visibility]; }")
    page.keyboard.press("Escape")
    page.wait_for_timeout(3800)
    after = page.evaluate("() => [getComputedStyle(document.getElementById('toast')).visibility, document.getElementById('toastb').hidden]")
    check("a toast sits over the list, inside the window, and once gone it is out of the keyboard's way", box[0] >= 0 and box[1] <= 460 and box[2] == "visible" and after == ["hidden", True], (box, after))
    check("no script error on the wide page", not errors, errors[:5])
    ctx.close()

    # ---- what a second pair of eyes found (ADR 0037, the review) ----
    put("tasks.md", "# Tasks\n\n- [x] a done thing\n- [ ] an open thing\n\n![near](/studio/console/files/?probe=1)\n\n![far](https://example.com/x.png)\n")
    put("golf.md", "# Golf\n\nin Markdown\n", 30)
    put("golf.txt", "golf, plain\n", 30)
    ctx = context(browser)
    page = ctx.new_page()
    errors, asked = [], []
    watch(page, errors)
    page.on("request", lambda r: asked.append(r.url))
    page.goto(FILES + "tasks.md?open=1")
    page.wait_for_timeout(1200)
    md = page.evaluate("() => ({ ticks: document.querySelectorAll('#rbody .tick').length, on: document.querySelectorAll('#rbody .tick.on').length, imgs: document.querySelectorAll('#rbody img').length, "
                       "inert: [document.getElementById('shelf').inert, document.getElementById('top').inert], focus: document.activeElement.id, text: document.getElementById('rbody').innerText })")
    check("a picture in Markdown that is not inside the file is never asked for: not of this site with his session, not of another",
          not [u for u in asked if "probe=1" in u or "example.com" in u] and md["imgs"] == 0 and "near" in md["text"] and not errors, ([u for u in asked if "probe" in u or "example" in u], errors[:2]))
    check("a task list keeps its marks, done and not done", md["ticks"] == 2 and md["on"] == 1, md)
    check("on a phone the open file covers the list: the keyboard starts at its way back and nothing under it takes it", md["inert"] == [True, True] and md["focus"] == "rback", md)
    page.click("#rback")
    page.wait_for_timeout(300)
    check("closing a file that a link landed on leaves the list here, uncovered", page.url == FILES and page.is_hidden("#reader") and page.evaluate("() => document.getElementById('shelf').inert") is False, page.url)
    page.click(".thing[data-key='golf'] .open")
    page.wait_for_timeout(600)
    page.click("#rmore")
    forms = page.evaluate("() => Array.prototype.map.call(document.querySelectorAll('#sh .form .eye b'), e => e.innerText.toUpperCase())")
    page.click("#sh [data-read='1']")
    page.wait_for_timeout(600)
    at = page.evaluate("() => [location.pathname + location.search, document.getElementById('rsub').innerText.toUpperCase().split(' ')[0], document.getElementById('rbody').innerText.trim()]")
    check("two forms of one kind are told apart by their endings, and reading the other one changes the address with it",
          forms == ["MD", "TXT"] and at == ["/studio/console/files/golf.txt?view=1", "TXT", "golf, plain"], (forms, at))
    page.go_back()
    page.wait_for_timeout(400)
    check("and Back from there is the list", page.url == FILES and page.is_hidden("#reader"), page.url)
    page.click(".thing[data-key='golf'] .open")
    page.wait_for_timeout(500)
    page.route("**/studio/console/files-act", lambda r: (time.sleep(1.5), r.continue_())[1])
    page.click("#rmore")
    page.click("#shremove")
    page.wait_for_timeout(250)
    quick = page.evaluate("() => [document.getElementById('reader').hidden, location.pathname + location.search, !!document.querySelector('.thing[data-key=golf]:not([hidden])')]")
    page.wait_for_timeout(2600)
    slow = (sorted(n for n in os.listdir("/outbox") if n.startswith("golf")), trashed(), page.inner_text("#toast"))
    check("Remove from an open file closes it at the tap, before the box has answered, and Undo is still offered when it has",
          quick == [True, "/studio/console/files/", False] and slow[0] == [] and "golf.md" in slow[1] and "golf.txt" in slow[1] and "Undo" in slow[2], (quick, slow))
    page.unroute("**/studio/console/files-act")
    page.click("#toastb")
    page.wait_for_timeout(1200)
    check("and Undo brings both forms back", sorted(n for n in os.listdir("/outbox") if n.startswith("golf")) == ["golf.md", "golf.txt"], "")
    page.fill("#q", "zzzz")
    page.set_viewport_size({"width": 1280, "height": 860})
    page.wait_for_timeout(500)
    stale = page.evaluate("() => [document.getElementById('rtitle').innerText, getComputedStyle(document.querySelector('#reader .bar')).visibility]")
    check("made wide with nothing to show, the other half is empty and says nothing of the last file", stale == ["", "hidden"], stale)
    check("no script error through that either", not errors, errors[:5])
    ctx.close()

    # ---- nothing there ----
    for n in os.listdir("/outbox"):
        if not n.startswith("."):
            os.remove(os.path.join("/outbox", n))
    ctx = context(browser)
    page = ctx.new_page()
    page.goto(FILES)
    page.wait_for_timeout(700)
    check("an empty outbox says what will come to be here, and offers nothing to search", "Nothing here yet" in page.inner_text("#list") and page.is_hidden("#q"), page.inner_text("#shelf")[:200])
    ctx.close()
    browser.close()


convs = convs if LOOK else json.dumps({"conversations": [{"id": CHAT, "title": "Angelo's kit"}, {"id": "ffff0000-aaaa-4bbb-8ccc-ddddeeeeffff", "title": "Another chat"}]})
with sync_playwright() as p:
    look(p) if LOOK else checks(p)
if not LOOK:
    print("files page:", "all ok" if not bad else "%d FAILED" % bad)
sys.exit(1 if bad else 0)
