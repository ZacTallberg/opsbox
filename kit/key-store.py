#!/usr/bin/env python3
"""Keys the operator gives this box so the agent can act on another service for them (a Cloudflare
or DigitalOcean API token, say). ADR 0028.

A key is typed on the console's Keys page, or at a terminal with `put`; never in a chat. It is kept
in /etc/console-keys, which only root can read, so nothing the agent opens with its file tools can
show it. The agent uses a key without being shown it:

    sudo <this> list                      the keys there are: name, variable, when saved, last check
    sudo <this> run <name> -- <command>   run the command as yourself with the key in its variable;
                                          the key is struck out of everything the command prints
    sudo <this> check <name>              ask the service whether the key works and what it reaches
    sudo <this> put <name> [VARIABLE]     save a key typed at this terminal (hidden) or sent on stdin
    sudo <this> remove <name>
    <this> take <folder>                  (root, from a path unit) take in what the Keys page left

Several keys at once: `run cloudflare,digitalocean -- <command>`.
"""
import base64
import getpass
import json
import os
import pwd
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DIR = os.environ.get("KEYSTORE_DIR", "/etc/console-keys")
NAME = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
VAR = re.compile(r"^[A-Z][A-Z0-9_]{2,60}$")
# A variable that changes how programs load or run is not a place for a key.
NOT_A_VAR = re.compile(r"^(PATH|HOME|SHELL|USER|LOGNAME|IFS|ENV|BASH_ENV|PWD|TERM|LANG|TZ|EDITOR|PAGER|PS[0-9]|LD_.*|PYTHON.*|NODE_OPTIONS|GIT_.*|SSH_.*|SUDO_.*|DOCKER_HOST)$")
KNOWN = {"cloudflare": ["CLOUDFLARE_API_TOKEN"], "digitalocean": ["DIGITALOCEAN_TOKEN", "DIGITALOCEAN_ACCESS_TOKEN"], "github": ["GH_TOKEN"]}
MAX = 4096


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def me():
    return os.path.basename(sys.argv[0])


def need_root():
    if os.geteuid() != 0:
        die(f"run it through sudo: sudo {me()} {' '.join(sys.argv[1:2])} ...", 2)


def clean_value(v):
    v = v.strip()
    if not v or len(v) > MAX or re.search(r"[\x00-\x1f\x7f\s]", v):
        return None
    return v


def variables(name, given=""):
    if given:
        if not VAR.match(given) or NOT_A_VAR.match(given):
            return None
        return [given]
    return KNOWN.get(name) or [re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_TOKEN"]


def paths(name):
    return os.path.join(DIR, name + ".key"), os.path.join(DIR, name + ".json")


def read_meta(name):
    try:
        with open(paths(name)[1], encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def write_private(path, text):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chown(tmp, 0, 0)
    os.replace(tmp, path)


def save(name, value, var=""):
    """Store one key. Returns "" or the reason it was refused. The value is never in a message."""
    if not NAME.match(name):
        return "a key's name is lowercase letters, digits and -, starting with a letter"
    vs = variables(name, var)
    if vs is None:
        return "that variable name cannot hold a key (capital letters, digits and _, and not one that programs read for something else)"
    value = clean_value(value)
    if value is None:
        return "a key is one line with no spaces, at most %d characters" % MAX
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    os.chmod(DIR, 0o700)
    os.chown(DIR, 0, 0)
    write_private(paths(name)[0], value + "\n")
    write_private(paths(name)[1], json.dumps({"vars": vs, "saved": int(time.time()), "check": None}))
    return ""


def load(name):
    if not NAME.match(name):
        return None
    try:
        with open(paths(name)[0], encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def names():
    try:
        return sorted(n[:-4] for n in os.listdir(DIR) if n.endswith(".key") and NAME.match(n[:-4]))
    except OSError:
        return []


def remove(name):
    gone = False
    for p in paths(name):
        try:
            os.remove(p)
            gone = True
        except OSError:
            pass
    return gone


# --- does the service take it, and what does it reach ---------------------------------------
def _ask(url, token, timeout=15):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "User-Agent": "console-keys", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read(2_000_000) or b"{}"), dict(r.headers)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read(200_000) or b"{}"), {}
        except ValueError:
            return e.code, {}, {}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, {}, {}


def check_cloudflare(tok):
    api = "https://api.cloudflare.com/client/v4"
    code, out, _ = _ask(api + "/user/tokens/verify", tok)
    if code == 0:
        return None, "Cloudflare could not be reached from this box just now."
    code2, accts, _ = _ask(api + "/accounts?per_page=5", tok)
    rows = accts.get("result") or [] if code2 == 200 else []
    if not (code == 200 and out.get("success")) and not rows:
        return False, "Cloudflare does not accept this key. It may be mistyped, expired or revoked."
    parts = []
    if rows:
        a = rows[0]
        can = []
        for label, path in (("Pages", "/pages/projects?per_page=1"), ("D1", "/d1/database?per_page=1")):
            c, o, _ = _ask(f"{api}/accounts/{a.get('id')}{path}", tok)
            can.append(f"{label} {'yes' if c == 200 and o.get('success') else 'no'}")
        parts.append(f"Account \"{str(a.get('name', ''))[:60]}\": " + ", ".join(can) + ".")
    else:
        parts.append("It names no account it can work in (Pages and D1 need one).")
    c, z, _ = _ask(api + "/zones?per_page=50", tok)
    n = len(z.get("result") or []) if c == 200 else 0
    parts.append(f"{n} domain{'s' if n != 1 else ''} it can see." if n else "No domains it can see.")
    return True, "Works. " + " ".join(parts)


def check_digitalocean(tok):
    code, out, _ = _ask("https://api.digitalocean.com/v2/account", tok)
    if code == 0:
        return None, "DigitalOcean could not be reached from this box just now."
    if code != 200:
        return False, "DigitalOcean does not accept this key. It may be mistyped, expired or revoked."
    a = out.get("account") or {}
    code2, _, _ = _ask("https://api.digitalocean.com/v2/droplets?per_page=1", tok)
    return True, f"Works. The account is {a.get('status', 'there')} and may run up to {a.get('droplet_limit', '?')} servers; " \
                 + ("it can list servers." if code2 == 200 else "it cannot list servers (the key's scopes leave that out).")


def check_github(tok):
    code, out, heads = _ask("https://api.github.com/user", tok)
    if code == 0:
        return None, "GitHub could not be reached from this box just now."
    if code != 200:
        return False, "GitHub does not accept this key. It may be mistyped, expired or revoked."
    scopes = heads.get("X-OAuth-Scopes") or heads.get("x-oauth-scopes") or ""
    return True, f"Works. It signs in as {str(out.get('login', '?'))[:40]}" + (f" with: {scopes[:120]}." if scopes else ".")


CHECKS = {"cloudflare": check_cloudflare, "digitalocean": check_digitalocean, "github": check_github}


def check(name):
    tok = load(name)
    if tok is None:
        return None, "there is no key called " + name
    fn = CHECKS.get(name)
    ok, text = fn(tok) if fn else (None, "Saved. This box has no way to test a key of this kind; it is tried when it is first used.")
    m = read_meta(name)
    m["check"] = {"ok": ok, "text": text, "at": int(time.time())}
    write_private(paths(name)[1], json.dumps(m))
    return ok, text


def state():
    """What may be shown: never a key."""
    out = []
    for n in names():
        m = read_meta(n)
        out.append({"name": n, "vars": m.get("vars") or variables(n), "saved": m.get("saved") or 0, "check": m.get("check")})
    return out


# --- the Keys page leaves requests in a folder; root takes them in ---------------------------
def take(folder):
    need_root()
    inbox = os.path.join(folder, "in")
    try:
        waiting = sorted(os.listdir(inbox))
    except OSError:
        waiting = []
    said = {}
    for fn in waiting:
        p = os.path.join(inbox, fn)
        try:
            if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > 3 * MAX:
                raise ValueError
            with open(p, encoding="utf-8") as f:
                req = json.load(f)
            if not isinstance(req, dict):
                raise ValueError
        except (OSError, ValueError):
            req = None
        try:
            os.remove(p)  # whatever it was, it does not stay there
        except OSError:
            pass
        if not req:
            continue
        name, act = str(req.get("name", "")), str(req.get("action", ""))
        if not NAME.match(name):
            continue
        if act == "save":
            why = save(name, str(req.get("value", "")), str(req.get("var", "")))
            if why:
                said[name] = why
            else:
                check(name)
        elif act == "check":
            check(name)
        elif act == "remove":
            remove(name)
    out = {"at": int(time.time()), "keys": state(), "refused": said}
    tmp = os.path.join(folder, "state.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(folder, "state.json"))


# --- use a key without seeing it -----------------------------------------------------------
def run(which, command):
    need_root()
    env_add, secrets = {}, []
    for name in which.split(","):
        tok = load(name)
        if tok is None:
            die(f"there is no key called {name} (sudo {me()} list). The operator adds one on the console's Keys page.", 3)
        for v in read_meta(name).get("vars") or variables(name):
            env_add[v] = tok
        secrets.append((name, tok))
    uid = int(os.environ.get("SUDO_UID") or 0)
    gid = int(os.environ.get("SUDO_GID") or 0)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUDO_") and k != "KEYSTORE_DIR"}
    who = {}
    if uid:
        pw = pwd.getpwuid(uid)
        who = {"user": uid, "group": gid, "extra_groups": os.getgrouplist(pw.pw_name, gid)}
        env.update(HOME=pw.pw_dir, USER=pw.pw_name, LOGNAME=pw.pw_name)
    env.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    env.update(env_add)
    # Whatever the command prints is read by the agent and kept in the chat's record: the key is
    # struck out of it, as it stands, as base64 and as it appears in an address.
    strike = []
    for name, tok in secrets:
        mark = f"[the {name} key]".encode()
        b = tok.encode()
        forms = {b, urllib.parse.quote(tok, safe="").encode()}
        # As base64 the key reads differently depending on where it starts in what was encoded
        # ("user:key", a trailing newline): the middle of each of the three readings never changes.
        for shift in (0, 1, 2):
            enc = base64.b64encode(b"x" * shift + b)
            forms.add(enc[4 if shift else 0:len(enc) - (4 if (shift + len(b)) % 3 else 0)])
        for form in forms:
            if len(form) >= 12 or form == b:
                strike.append((form, mark))
    strike.sort(key=lambda x: -len(x[0]))
    hold = max((len(f) for f, _ in strike), default=1) - 1
    try:
        child = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0, **who)
    except (OSError, ValueError) as e:
        die(f"could not run {command[0]}: {e}", 127)
    buf, out = b"", sys.stdout.buffer
    while True:
        chunk = child.stdout.read(65536)
        buf += chunk
        for form, mark in strike:
            buf = buf.replace(form, mark)
        # Keep back what could be the start of a key cut in two by the read.
        keep = 0 if not chunk else min(hold, len(buf))
        if len(buf) > keep:
            out.write(buf[:len(buf) - keep])
            out.flush()
            buf = buf[len(buf) - keep:]
        if not chunk:
            break
    sys.exit(child.wait())


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else ""
    if cmd == "take" and len(a) == 2:
        return take(a[1])
    if cmd == "list":
        need_root()
        rows = state()
        if "--json" in a:
            return print(json.dumps(rows))
        if not rows:
            return print("no keys yet. The operator adds one on the console's Keys page.")
        for r in rows:
            c = r["check"] or {}
            print(f"{r['name']}  as {', '.join(r['vars'])}  saved {time.strftime('%Y-%m-%d', time.gmtime(r['saved']))}  " + (c.get("text") or "not checked yet"))
        return None
    if cmd == "check" and len(a) == 2:
        need_root()
        ok, text = check(a[1])
        print(text)
        sys.exit(0 if ok is not False else 1)
    if cmd == "remove" and len(a) == 2:
        need_root()
        print("removed" if NAME.match(a[1]) and remove(a[1]) else "there is no key called " + a[1])
        return None
    if cmd == "put" and len(a) in (2, 3):
        need_root()
        value = getpass.getpass("the key (it will not be shown): ") if sys.stdin.isatty() else sys.stdin.read(MAX + 2)
        why = save(a[1], value, a[2] if len(a) == 3 else "")
        if why:
            die(why)
        print("saved. " + check(a[1])[1])
        return None
    if cmd == "run" and len(a) >= 4 and a[2] == "--":
        return run(a[1], a[3:])
    print(__doc__.replace("<this>", me()).strip(), file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
