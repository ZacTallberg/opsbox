"""On a box: ask its agent for the five apps the way its owner would, at the console, one after another, and keep
what came of each: the answer, how long it took, and pictures of the app. tools/five-apps/five-apps runs it.
    python3 ask.py <folder for the results> [<name of one request>...]
OWNER is the console user's name, HOSTN the console's web name; the password and the second step's code are asked for
unless PW is set (tools/rig/drive.py signs in, and is beside this file or in ../rig).
"""
import glob, json, os, re, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [here, os.path.join(here, "..", "rig")]
out, only = os.path.abspath(sys.argv[1]), sys.argv[2:]
sys.argv = ["drive.py", os.environ.get("AGENT", "")]
from drive import HOSTN, asked, idle, last, new, req, send, sh, status  # signs in
DOMAIN = HOSTN.split(".", 1)[1]
LIMIT = int(os.environ.get("ASK_MINUTES", "40")) * 60  # past this a person has given up


def apps():
    return set(sh("dokku --quiet apps:list").split())


def steps_and_words():
    m = json.loads(last())
    blocks = [b for x in m if x.get("role") != "user" for b in x.get("blocks", ())]
    return (sum(1 for b in blocks if b.get("kind") == "tool"),
            "\n\n".join(b["text"] for b in blocks if b.get("kind") == "text" and b.get("text")))


def pictures(app, to):
    """Its first screen as the owner on a phone, light and dark and whole, on a desktop, and what a stranger sees."""
    script = os.path.join(to, "look.py")
    with open(script, "w") as f:
        f.write("""from box import Box
# signs in with owner="%s"
u = "https://%s.%s/"
def look(box, who, name, full=False):
    try:
        try: page = who("%s")
        except (Exception, SystemExit): page = who(None)  # a public site its owner does not sign in to
        page.goto(u); page.wait_for_timeout(2500); box.shot(page, name, full=full)
    except Exception as e:
        print("could not look:", name, str(e)[:200])
with Box() as box:
    look(box, lambda o: box.phone(owner=o), "phone"); look(box, lambda o: box.phone(owner=o), "phone-whole", True)
    look(box, lambda o: box.phone(owner=o, dark=True), "phone-dark")
    look(box, lambda o: box.desktop(owner=o), "desktop")
    look(box, lambda o: box.phone(), "stranger")
""" % (app, app, DOMAIN, app))
    r = subprocess.run(["sudo", "opsbox-try", script, "--out", to], capture_output=True, text=True, timeout=600)
    sh("chown -R %d %s" % (os.getuid(), to))
    return r.returncode, (r.stdout + r.stderr)[-3000:]


for a in json.load(open(os.path.join(here, "asks.json"))):
    if only and a["name"] not in only:
        continue
    to = os.path.join(out, a["name"]); os.makedirs(to, exist_ok=True)
    before, t0, cards, first_live, d = apps(), time.time(), 0, None, {}
    new(); d = send(a["ask"])
    quiet = 0
    while time.time() - t0 < LIMIT:
        time.sleep(3)
        if asked():
            cards += 1
            open(os.path.join(to, "cards.txt"), "a").write(json.dumps(status().get("permission"))[:600] + "\n")
            req("POST", "/console-api/respond", {"decision": "approve"}); time.sleep(3); continue
        fresh = apps() - before
        if first_live is None and any(re.search(r"build-[0-9a-f]{7}", sh("curl -s -m 5 -L -H 'Host: %s.%s' -H 'X-Forwarded-Proto: https' http://127.0.0.1/healthz http://127.0.0.1/" % (x, DOMAIN))) for x in fresh):
            first_live = round(time.time() - t0)
        # Finished is idle that lasts: between two steps the page can say idle for a moment.
        quiet = quiet + 1 if status().get("activity") == "idle" and time.time() - t0 > 20 else 0
        if quiet >= 8:
            break
    took = round(time.time() - t0 - quiet * 3)
    n, words = steps_and_words()
    made = sorted(x for x in apps() - before if not x.endswith("-next"))
    looked = [pictures(x, to if i == 0 else os.path.join(to, x)) for i, x in enumerate(made[:2]) if i == 0 or not os.makedirs(os.path.join(to, x), exist_ok=True)]
    r = {"name": a["name"], "ask": a["ask"], "why": a["why"], "agent": os.environ.get("AGENT", ""), "taken": d.get("ok") if isinstance(d, dict) else d,
         "seconds": took, "live_after": first_live, "finished": quiet >= 8, "cards": cards, "steps": n, "apps": made, "answer": words,
         "look": looked[0][1] if looked else "", "look_ok": bool(looked) and looked[0][0] == 0,
         "pictures": sorted(os.path.basename(p) for p in glob.glob(os.path.join(to, "*.png")))}
    json.dump(r, open(os.path.join(to, "result.json"), "w"), indent=1)
    print("%-8s %s in %d min, first live after %s, %d steps, asked %d times, %s" % (
        a["name"], "made " + ", ".join(made) if made else "MADE NOTHING", took // 60,
        "%d min" % (first_live // 60) if first_live else "?", n, cards, "%d pictures" % len(r["pictures"])), flush=True)
