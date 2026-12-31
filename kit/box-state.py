#!/usr/bin/env python3
"""What the console's "Your box" page shows, and what it may ask for (ADR 0034). Runs as root.

The page is drawn by the app, which sits in a container and faces the internet: it knows nothing of
the box. This writes, into a folder of the app's data, what the page may show; and takes from a
folder only root reads the few things the page may ask for. Nothing the page sends is trusted: each
request is held against what this program itself found.

    box-state.py refresh <dir>          look at the box and write <dir>/state.json
    box-state.py take <dir>             take in what the page left in <dir>/in, then refresh
    box-state.py notices <dir>          pass on what apps left in <storage>/<app>/notices/ (a form was
                                        sent, an order came in) to the operator's phone, and keep the
                                        last few for the page
    box-state.py job <dir> update <version>      (started by take) take an update of the kit
    box-state.py job <dir> back <app> <version>  (started by take) put an earlier build of an app back

Set by the unit that runs it:
    BOX_BLESSED    folder with one file per shipped app: "<build> <address>" (what ship told the canary)
    BOX_LEDGER     the ledger ship keeps (ships.tsv)
    BOX_AGENT      the account that ships
    BOX_SHIP       the ship command (default /usr/local/bin/ship)
    BOX_API        the console's control service (http://127.0.0.1:<port>), for word to the phone
    BOX_CONSOLE    the console's own app: never put back from the page
    BOX_NO_BACK    apps with their own way to ship, space separated: never put back from the page
    BOX_DOCTOR     a command that prints one line per thing that is wrong or waiting on a person
                   ("  WRONG    words" / "  PENDING  words"); empty where there is none
    BOX_HEALTH     what box-health.sh last found, a line each: "<ok|warn|bad>\t<key>\t<words>"
    BOX_UPDATE     the kit's update command; empty where there is none
    BOX_STORAGE    where apps keep their data (default /var/lib/dokku/data/storage)
"""
import concurrent.futures
import json
import os
import pwd
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request

E = os.environ.get
BLESSED, LEDGER, AGENT = E("BOX_BLESSED", ""), E("BOX_LEDGER", ""), E("BOX_AGENT", "")
SHIP, API, CONSOLE = E("BOX_SHIP", "/usr/local/bin/ship"), E("BOX_API", ""), E("BOX_CONSOLE", "ops")
NO_BACK = set(E("BOX_NO_BACK", "").split()) | {CONSOLE}
DOCTOR, UPDATE, STORAGE = E("BOX_DOCTOR", ""), E("BOX_UPDATE", ""), E("BOX_STORAGE", "/var/lib/dokku/data/storage")
GIT_DIR, HEALTH = E("BOX_GIT", "/srv/git"), E("BOX_HEALTH", "")
APP = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
SHA = re.compile(r"^[0-9a-f]{7,40}$")
STAMP = re.compile(rb"build-([0-9a-f]{7,40})")
UPDATE_EVERY, JOB_LIMIT = 3600, 3600


def now():
    return int(time.time())


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def write_json(path, obj, mode=0o644):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def one_line(s, n=200):
    return re.sub(r"\s+", " ", str(s)).strip()[:n]


def as_agent():
    """How to run something as the account that ships: its own home and groups, none of root's."""
    pw = pwd.getpwnam(AGENT)
    env = {"HOME": pw.pw_dir, "USER": pw.pw_name, "LOGNAME": pw.pw_name, "LANG": "C.UTF-8",
           "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
    return {"user": pw.pw_uid, "group": pw.pw_gid, "extra_groups": os.getgrouplist(pw.pw_name, pw.pw_gid), "env": env, "cwd": pw.pw_dir}


def run(argv, timeout=120, agent=False, last=False):
    """(code, what it printed). With `last`, the last line it printed to its output that is not a
    progress note, else the last line of its errors: what to show a person as how it ended."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, errors="replace", **(as_agent() if agent else {}))
        if last:
            outs = [x for x in (r.stdout or "").splitlines() if x.strip() and not x.startswith(("==>", "Running as unit"))]
            errs = [x for x in (r.stderr or "").splitlines() if x.strip() and not x.startswith("Running as unit")]
            return r.returncode, (errs[-1] if r.returncode and errs else (outs[-1] if outs else (errs[-1] if errs else "")))
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired, KeyError, ValueError) as e:
        return 125, str(e)


# --- the apps: what was shipped, and whether that is what answers ----------------------------
def blessed():
    out = {}
    try:
        names = sorted(os.listdir(BLESSED)) if BLESSED else []
    except OSError:
        names = []
    for n in names:
        if not APP.match(n):
            continue
        try:
            with open(os.path.join(BLESSED, n), encoding="utf-8") as f:
                parts = f.readline().split()
        except OSError:
            continue
        if len(parts) >= 2 and SHA.match(parts[0]) and re.match(r"^(https://[A-Za-z0-9.-]+(:\d+)?|http://127\.0\.0\.1:\d+)/[^\s\"'<>]*$", parts[1]):
            out[n] = (parts[0], parts[1])
    return out


def same(a, b):
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


def look(url, sha=""):
    """(status, the build the page says it is) for one address; status 0 when nothing answered.
    An app is asked of nginx on this box first, under its own name, as ship and the tunnel do: before
    the tunnel exists its name leads nowhere, and whether the public address answers is the doctor's
    and the canary's to say. Only what this box's nginx does not serve is asked for out there."""
    m = re.match(r"^https://([A-Za-z0-9.-]+)(/.*)$", url)
    if m and E("BOX_LOCAL", "1") == "1":
        host, path = m.group(1), m.group(2)
        for _ in range(4):  # the app's own redirects on its own name are followed, as a browser would
            status, stamp, where = _look(urllib.request.Request("http://127.0.0.1" + path, headers={
                "Host": host, "X-Forwarded-Proto": "https", "User-Agent": "console-box-watch", "Accept": "text/html,*/*"}))
            n = re.match(r"^(?:https?://%s)?(/[^\s]*)$" % re.escape(host), where or "")
            if 300 <= status < 400 and n:
                path = n.group(1)
                continue
            break
        here = status not in (0, 404, 421) and not 300 <= status < 400
        if here and (not sha or same(stamp, sha)):
            return status, stamp
    else:
        here = False
    # Not served here, or served here with another build (an app this box once held whose address
    # now leads elsewhere): the address itself says what it serves.
    out = _look(urllib.request.Request(url, headers={"User-Agent": "console-box-watch", "Accept": "text/html,*/*"}), follow=True)[:2]
    if here and not same(out[1], sha):
        return status, stamp
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _look(req, follow=False):
    try:
        opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
        with opener.open(req, timeout=10) as r:
            m = STAMP.search(r.read(300_000))
            return r.status, (m.group(1).decode() if m else ""), ""
    except urllib.error.HTTPError as e:
        return e.code, "", e.headers.get("Location", "") if e.headers else ""
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, "", ""


def ledger():
    """Per app, the builds that went live, newest first: [{"sha", "at"}]."""
    out = {}
    try:
        with open(LEDGER, encoding="utf-8", errors="replace") as f:
            rows = f.readlines()[-4000:]
    except OSError:
        rows = []
    for row in rows:
        c = row.rstrip("\n").split("\t")
        if len(c) >= 4 and c[3] == "live" and APP.match(c[1]) and SHA.match(c[2]):
            out.setdefault(c[1], []).append({"sha": c[2], "at": c[0]})
    return {a: list(reversed(v)) for a, v in out.items()}


def subject(app, sha):
    """What a version was, in its commit's own words. The console is shipped from a repository with
    a name of its own (BOX_CONSOLE_REPO); every other app from the one named after it."""
    repo = E("BOX_CONSOLE_REPO") if app == CONSOLE and E("BOX_CONSOLE_REPO") else os.path.join(GIT_DIR, app + ".git")
    code, out = run(["git", "-c", "safe.directory=*", "--git-dir", repo, "log", "-1", "--format=%s", sha], timeout=10)
    return one_line(out, 110) if code == 0 else ""


def apps():
    b, led = blessed(), ledger()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        seen = dict(zip(b, pool.map(lambda n: look(b[n][1], b[n][0]), b)))
    out = []
    for name, (sha, url) in b.items():
        status, stamp = seen[name]
        if status == 0:
            state, words = "down", "not answering"
        elif status >= 500:
            state, words = "down", "answering with an error (%d)" % status
        elif same(stamp, sha):
            state, words = "live", "live"
        elif stamp:
            state, words = "other", "serving build %s, not the %s that was shipped" % (stamp[:7], sha[:7])
        else:
            state, words = "answers", "answering" if status < 400 else "answering %d" % status
        earlier, last = [], None
        for v in led.get(name, []):
            if v["sha"] == last:
                continue
            last = v["sha"]
            earlier.append({"sha": v["sha"][:12], "at": v["at"], "what": subject(name, v["sha"]),
                            "live": v["sha"].startswith(sha) or sha.startswith(v["sha"])})
            if len(earlier) >= 5:
                break
        out.append({"name": name, "url": url, "build": sha[:7], "state": state, "words": words,
                    "can_back": name not in NO_BACK, "versions": earlier})
    return out


# --- what is wrong or waiting, and whether the kit has an update -----------------------------
def doctor():
    if not DOCTOR:
        return None
    code, out = run(shlex.split(DOCTOR), timeout=180)
    rows = []
    for line in out.splitlines():
        m = re.match(r"^\s+(WRONG|PENDING)\s+(.+)$", line)
        if m:
            rows.append({"kind": "wrong" if m.group(1) == "WRONG" else "waiting", "text": one_line(m.group(2), 300)})
    return rows[:30]


def health():
    """What the look at the machines last found, and when; None where nothing looks."""
    try:
        with open(HEALTH, encoding="utf-8", errors="replace") as f:
            rows, at = [r.rstrip("\n").split("\t", 2) for r in f.readlines()[:60]], int(os.path.getmtime(HEALTH))
    except OSError:
        return None
    return {"at": at, "found": [{"level": r[0], "key": r[1][:40], "text": one_line(r[2], 400)} for r in rows
                                if len(r) == 3 and r[0] in ("ok", "warn", "bad")]}


def update(old, fresh=False):
    if not UPDATE:
        return None
    # A check that could not run (the kit's repository not made yet, no network) is not kept: the
    # next look asks again.
    if not fresh and old and not old.get("note") and now() - int(old.get("at") or 0) < UPDATE_EVERY:
        return old
    code, out = run([UPDATE, "--check"], timeout=180, agent=True)
    u = {"at": now(), "behind": 0, "version": "", "lines": [], "root_files": [], "note": ""}
    if code == 10:
        m = re.search(r"^(\d+) changes upstream", out, re.M)
        v = re.search(r"opsbox-update --to ([0-9a-f]{40})\s*$", out, re.M)
        if m and v:
            body = out.split("To take exactly", 1)[0]
            listed, files = body.split("Files changed", 1) if "Files changed" in body else (body, "")
            u.update(behind=int(m.group(1)), version=v.group(1),
                     lines=[one_line(x, 140) for x in re.findall(r"^  [0-9a-f]{7,12} (.+)$", listed, re.M)][:40],
                     root_files=[one_line(x, 80) for x in re.findall(r"^  (\S+)$", files, re.M)][:40])
    elif code != 0:
        u["note"] = one_line(out.strip().splitlines()[-1] if out.strip() else "the check did not run", 200)
    return u


def refresh(d, fresh_update=False):
    old = read_json(os.path.join(d, "state.json"), {})
    state = {"at": now(), "apps": apps(), "doctor": doctor(), "health": health(), "update": update(old.get("update"), fresh_update),
             "job": read_json(os.path.join(d, "job.json"), {}) or None, "notices": read_json(os.path.join(d, "notices.json"), [])[:20],
             "refused": old.get("refused") if now() - int((old.get("refused") or {}).get("at") or 0) < 600 else None}
    write_json(os.path.join(d, "state.json"), state)
    return state


# --- what the page may ask for ---------------------------------------------------------------
def job_running(d):
    j = read_json(os.path.join(d, "job.json"), {})
    return bool(j) and not j.get("done") and now() - int(j.get("started") or 0) < JOB_LIMIT


def start_job(d, args, what):
    write_json(os.path.join(d, "job.json"), dict(what, started=now(), done=0, ok=None, said=""))
    if E("BOX_JOB_INLINE") == "1":  # the checks: no unit, the job runs here
        return job(d, args)
    unit = "console-box-job-%d" % now()
    subprocess.run(["systemd-run", "--quiet", "--collect", "--unit", unit] + ["--setenv=%s=%s" % (k, v) for k, v in os.environ.items() if k.startswith("BOX_")]
                   + [sys.executable, os.path.abspath(__file__), "job", d] + args, check=False)


def take(d):
    inbox = os.path.join(d, "in")
    try:
        waiting = sorted(os.listdir(inbox))
    except OSError:
        waiting = []
    reqs = []
    for fn in waiting[:20]:
        p = os.path.join(inbox, fn)
        try:
            if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > 2000:
                raise ValueError
            with open(p, encoding="utf-8") as f:
                r = json.load(f)
            if isinstance(r, dict):
                reqs.append(r)
        except (OSError, ValueError):
            pass
        try:
            os.remove(p)  # whatever it was, it does not stay there
        except OSError:
            pass
    state = read_json(os.path.join(d, "state.json"), {})
    refused, fresh = None, False
    for r in reqs:
        act, to = str(r.get("action", "")), str(r.get("to", ""))
        if act == "refresh":
            fresh = fresh or bool(r.get("update"))
            continue
        if job_running(d):
            refused = "Something is already under way; wait for it to finish."
            continue
        if act == "update":
            u = state.get("update") or {}
            if UPDATE and SHA.match(to) and len(to) == 40 and to == u.get("version"):
                start_job(d, ["update", to], {"action": "update", "to": to})
            else:
                refused = "That is not the update this box was offered. Look again."
                fresh = True
        elif act == "back":
            app = str(r.get("app", ""))
            row = next((a for a in state.get("apps") or [] if a.get("name") == app), None)
            ok = row and row.get("can_back") and app not in NO_BACK and SHA.match(to) \
                and any(v.get("sha") == to and not v.get("live") for v in row.get("versions") or [])
            if ok:
                start_job(d, ["back", app, to], {"action": "back", "app": app, "to": to})
            else:
                refused = "That is not a version of that app this box can put back."
    state = refresh(d, fresh)
    if refused:
        state["refused"] = {"at": now(), "text": refused}
        write_json(os.path.join(d, "state.json"), state)


def tell(title, message, urgent=False):
    """Word to the operator's phone, through the console's own notifications."""
    if not API or not AGENT:
        return
    try:
        live = E("BOX_LIVE") or os.path.join(pwd.getpwnam(AGENT).pw_dir, "claude-control", "live")
        who = [n[2:-3] for n in os.listdir(live) if n.startswith("u-") and n.endswith(".id")]
    except (OSError, KeyError):
        who = []
    body = json.dumps({"title": title[:120], "message": message[:400], "priority": "high" if urgent else "default"}).encode()
    for w in who:
        if not re.match(r"^[a-z0-9]{1,16}$", w):
            continue
        req = urllib.request.Request(API + "/notify", data=body, headers={"X-Console-User": w, "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=15).read()
        except (urllib.error.URLError, TimeoutError, OSError):
            pass


def job(d, args):
    what = read_json(os.path.join(d, "job.json"), {})
    said, ok = "", False
    if args[:1] == ["update"] and len(args) == 2 and SHA.match(args[1]) and UPDATE:
        code, out = run([UPDATE, "--to", args[1]], timeout=JOB_LIMIT - 60, agent=True, last=True)
        ok = code == 0
        said = one_line(out, 240)
        tell("The update is in" if ok else "The update did not go through", said, urgent=not ok)
    elif args[:1] == ["back"] and len(args) == 3 and APP.match(args[1]) and SHA.match(args[2]) and args[1] not in NO_BACK:
        app, sha = args[1], args[2]
        home = pwd.getpwnam(AGENT).pw_dir
        repo = os.path.join(home, "work", app)
        run(["git", "-C", repo, "fetch", "-q", "origin"], timeout=60, agent=True)
        argv = [SHIP, app, repo, "--commit", sha]
        b = blessed().get(app)
        if b:
            argv += ["--url", b[1]]
        if run(["docker", "image", "inspect", "%s:%s" % (app, sha[:7])], timeout=20)[0] == 0:
            argv += ["--image", "%s:%s" % (app, sha[:7])]
        code, out = run(argv, timeout=JOB_LIMIT - 60, agent=True, last=True)
        ok = code == 0
        said = one_line(out, 240)
        tell(("%s is back on an earlier version" % app) if ok else ("%s could not be put back" % app), said, urgent=not ok)
    else:
        said = "that is not something this box does"
    write_json(os.path.join(d, "job.json"), dict(what, done=now(), ok=ok, said=said))
    refresh(d, fresh_update=True)


# --- word from the apps ----------------------------------------------------------------------
def notices(d):
    kept = read_json(os.path.join(d, "notices.json"), [])
    took = 0
    try:
        names = sorted(os.listdir(STORAGE))
    except OSError:
        names = []
    for app in names:
        folder = os.path.join(STORAGE, app, "notices")
        if not APP.match(app) or os.path.islink(folder) or not os.path.isdir(folder):
            continue
        for fn in sorted(os.listdir(folder))[:20]:
            p = os.path.join(folder, fn)
            n = None
            try:
                if fn.endswith(".json") and not os.path.islink(p) and os.path.isfile(p) and os.path.getsize(p) <= 4000:
                    with open(p, encoding="utf-8") as f:
                        n = json.load(f)
            except (OSError, ValueError):
                n = None
            try:
                os.remove(p)
            except OSError:
                continue  # one that cannot be removed would be said again every time: leave it unsaid
            if not isinstance(n, dict) or not one_line(n.get("title", "")):
                continue
            title, message = one_line(n.get("title"), 80), one_line(n.get("message", ""), 300)
            kept.insert(0, {"app": app, "title": title, "message": message, "at": now()})
            tell("%s: %s" % (app, title), message)
            took += 1
            if took >= 40:
                break
    if took:
        write_json(os.path.join(d, "notices.json"), kept[:50], 0o600)
        state = read_json(os.path.join(d, "state.json"), {})
        if state:
            state["notices"] = kept[:20]
            write_json(os.path.join(d, "state.json"), state)


def main():
    a = sys.argv[1:]
    if os.geteuid() != 0:
        sys.exit("this runs as root, from its units")
    if len(a) >= 2 and a[0] in ("refresh", "take", "notices", "job") and os.path.isdir(a[1]):
        if a[0] == "refresh":
            refresh(a[1], fresh_update="--update" in a)
        elif a[0] == "take":
            take(a[1])
        elif a[0] == "notices":
            notices(a[1])
        else:
            job(a[1], a[2:])
        return
    print(__doc__.strip(), file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
