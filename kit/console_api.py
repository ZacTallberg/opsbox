#!/usr/bin/env python3
"""Control plane for the operator console.

Runs on the host as the agent account, beside the tmux backbone and the termd bridge. Django (in a
container) cannot see the host's tmux or ~/.claude, so this small service exposes what the
console needs — conversations, live activity, the deploy history — and drives the session
(send a message, start a fresh chat, resume an old one). nginx proxies /console-api/* here,
gated by the same Django session as everything else, and names the admin in X-Console-User.
Every endpoint below acts on that admin's own session `u-<name>`.

Each chat runs in its own tmux window of that session and keeps running when the admin looks at
another one (docs/ADR/0006). The window on screen is the session's active window; opening a chat selects
its window, or starts one for it, and never stops the chat that was on screen.

Endpoints (all JSON):
  GET  /status              site health + which conversation is live + its activity
  GET  /conversations       every conversation: title, activity, snapshot, attention-sorted
  GET  /snapshot?key=<sid>  last lines of a conversation (live pane if active, else file)
  GET  /messages            the chat on screen as clean messages (?have=<stamp> answers `same`)
  GET  /wait?since=<stamp>  answers when the chat on screen changes, or after 15 seconds
  GET  /reply               the assistant's latest message text (+ id), for reading aloud
  GET  /queue               messages waiting to be sent when the agent is next idle
  POST /send   {text}       type a message into the live session now (refused while it is
                            waiting on a permission prompt, where Enter would approve it)
  POST /queue  {text}       hold a message; the dispatcher sends it once the agent is idle
  POST /queue/send-now {id} take a held message out of the queue and send it now
  POST /queue/remove {id}   drop a held message
  POST /new                 start a fresh conversation in its own window
  POST /resume {id}         show another conversation: its running window, or a new one for it
  POST /dismiss {id}        leave a cut off chat as it is: not marked unfinished, not restarted
  POST /interrupt           send ctrl-c to the live session

A site studio that publishes one site also has, switched on by CONSOLE_FEATURES (comma separated):
  versions   GET /deploys /versions /undo-status, POST /undo {n} (runs CONSOLE_UNDO_CMD <n>)
  preview    GET /preview, the live homepage in a framable copy
The operator console has neither: it publishes no single site, so there is nothing to preview or undo.
"""
import datetime
import http.server
import json
import os
import re
import shlex
import subprocess
import threading
import time
import uuid
from urllib.parse import urlparse, parse_qs

HOME = os.path.expanduser("~")
SOCK = os.environ.get("TERM_TMUX_SOCKET", "ops")
CWD = os.environ.get("TERM_CWD", os.path.join(HOME, "work"))
LAUNCH = os.environ.get("TERM_CMD", os.path.join(HOME, "claude-control", "claude-launch.sh"))
STATE_DIR = os.environ.get("CONSOLE_STATE_DIR") or os.path.join(HOME, "claude-control")
LIVE_DIR = os.path.join(STATE_DIR, "live")
OWNERS_DIR = os.path.join(STATE_DIR, "owners")
# Chats kept running at once for one admin. Past this, the chats that have sat finished the longest
# are closed (never one that is working, asking, holding queued messages, or on screen); a closed
# chat is saved and comes back when opened.
MAX_LIVE = int(os.environ.get("CONSOLE_MAX_LIVE", "8"))
USER_RE = re.compile(r"^[a-z0-9]{1,16}$")
PRIMARY = os.environ.get("TERM_TMUX_SESSION", "")  # the backbone's own session; "" outside the units
PORT = int(os.environ.get("API_PORT", "7796"))
HEALTH_HOST = os.environ.get("HEALTH_HOST", "localhost")
APP = os.environ.get("APP_SLUG", "ops")
FEATURES = {f.strip() for f in os.environ.get("CONSOLE_FEATURES", "").split(",") if f.strip()}
UNDO_CMD = shlex.split(os.environ.get("CONSOLE_UNDO_CMD", ""))

_PROJ = os.path.join(HOME, ".claude", "projects",
                     re.sub(r"[/.]", "-", CWD))

# --- activity classification ------------------------------------------------------------
# The screen is read where Claude Code draws its own status, never across everything on it: the
# agent's output can contain any words at all (it reads this file, for one), and words in output
# are not state. "esc to interrupt" counts only in the status area at the foot of the screen; an
# approval question counts only as the dialog Claude Code draws in place of its input box.
_RUN = re.compile(r"esc to interrupt|interrupt to (stop|halt)", re.I)
# Claude Code's own error lines, anchored at the start of a line (after the result marker), so a turn
# that merely talks about rate limits or API errors is not mistaken for one that failed.
_ERR = re.compile(r"^\s*(?:⎿\s*)?(?:API Error\b|Claude (?:AI )?usage limit reached|Credit balance is too low|"
                  r"Invalid API key|Please run /login|OAuth token (?:has )?expired)", re.I | re.M)
_DIALOG_HINT = re.compile(r"Esc to cancel|Enter to confirm|Tab to amend", re.I)
_DIALOG_YES = re.compile(r"^\s*❯\s*1\.\s*Yes\b")
# "Allow this read outside the working directories?" is what auto mode asks the first time a file
# tool reaches outside the work folder (captured in tools/fixtures/claude-2.1.322-read-outside.txt).
_DIALOG_ASK = re.compile(r"^\s*(Do you want[^?]*\?|Would you like[^?]*\?|Allow this [^?]*\?|.*requires confirmation.*)\s*$", re.I)
_CHROME = re.compile(r"bypass permissions|shift\+tab|for shortcuts|auto-?accept|"
                     r"^\?|^/|esc to (cycle|undo)|tokens used|ctrl\+", re.I)


def _foot(text, n):
    return [l for l in (text or "").splitlines() if l.strip()][-n:]


def _dialog(text):
    """The question Claude Code is asking in place of its input box, or None.

    A dialog ends the screen with its key hints ("Esc to cancel · Tab to amend") and has no input box
    or mode line under it. `approve` is true when it is an approval with the cursor on "1. Yes", the
    only case where Enter means yes. Anything else on screen, whatever it says, is not a dialog."""
    foot = _foot(text, 16)
    if not foot or not _DIALOG_HINT.search(foot[-1]) or _RUN.search(foot[-1]):
        return None
    ask = next((i for i in range(len(foot) - 2, -1, -1) if _DIALOG_ASK.match(foot[i])), None)
    approve = ask is not None and any(_DIALOG_YES.match(l) for l in foot[ask + 1:-1])
    return {"approve": approve}


def _status_area(text):
    """The lines under Claude Code's input box: its mode line and key hints. With no input box on
    screen (it is replaced while a dialog is up), the last lines stand in."""
    foot = _foot(text, 8)
    for i in range(len(foot) - 1, -1, -1):
        if foot[i].lstrip().startswith("────"):
            return foot[i + 1:]
    return foot[-3:]


def _classify(text):
    if _dialog(text):
        return "needs-you"
    # The spinner line starts at the left edge; the agent's own text is indented, so a line of
    # output that looks like a spinner is not one.
    if any(_RUN.search(l) for l in _status_area(text)) or \
            any(_SPIN.match(l) and "(" in l for l in _foot(text, 8)):
        return "working"
    if _ERR.search(_since_last_prompt(text or "")):
        return "error"
    return "idle"


def _tmux(*args, timeout=8):
    return subprocess.run(["tmux", "-L", SOCK, *args],
                          capture_output=True, text=True, timeout=timeout)


# --- one tmux session per admin --------------------------------------------------------
# Every request names its admin in X-Console-User, set by nginx from Django's auth answer (a value
# sent by the browser is overwritten). Each admin has a tmux session `u-<name>` with its own
# conversation, queue and markers; nothing one admin does reaches another admin's session.
def _user_session(headers):
    key = (headers.get("X-Console-User") or "").strip()
    return "u-" + key if USER_RE.match(key) else None


def _admin_sessions():
    r = _tmux("list-sessions", "-F", "#S", timeout=6)
    if r.returncode != 0:
        return []
    return [s for s in r.stdout.split() if s.startswith("u-") and USER_RE.match(s[2:])]


def _ensure(s):
    """Start this admin's session if it isn't running (the same shape termd creates)."""
    if _tmux("has-session", "-t", s, timeout=6).returncode == 0:
        return
    # Only ever add a session to the tmux server the backbone unit runs. Started from here, the
    # server would belong to this service and die, with every chat, the next time it restarts.
    if PRIMARY and _tmux("has-session", "-t", PRIMARY, timeout=6).returncode != 0:
        return
    _tmux("new-session", "-d", "-s", s, "-c", CWD, "-x", "180", "-y", "45", LAUNCH, timeout=10)
    _fix_size(s)


def _fix_size(target):
    """Fixed size, never client-driven (see tmux-backbone.sh): set on the one window, not globally."""
    _tmux("set-window-option", "-t", target, "window-size", "manual")
    _tmux("resize-window", "-t", target, "-x", "180", "-y", "45")


# --- one window per chat (docs/ADR/0006) -----------------------------------------------------
# A chat's window carries its conversation id in the tmux window option @conv, set by the launcher
# when it starts Claude and by this service when it opens the window. The session's active window
# is the chat on screen. `live/<session>.id` records that chat so a new session (after a restart of
# the box) opens on it.
def _sidecar(s):
    try:
        with open(os.path.join(LIVE_DIR, f"{s}.id")) as f:
            return f.read().strip()
    except OSError:
        return ""


def _set_sidecar(s, sid):
    try:
        tmp = os.path.join(LIVE_DIR, f"{s}.id.tmp")
        with open(tmp, "w") as f:
            f.write(sid + "\n")
        os.replace(tmp, os.path.join(LIVE_DIR, f"{s}.id"))
    except OSError:
        pass


def _windows(s):
    """Every chat running in this admin's session: [{wid, conv, active}]."""
    r = _tmux("list-windows", "-t", s, "-F", "#{window_id}\t#{window_active}\t#{@conv}", timeout=6)
    if r.returncode != 0:
        return []
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("@"):
            out.append({"wid": parts[0], "active": parts[1] == "1", "conv": parts[2].strip()})
    if len(out) == 1 and not out[0]["conv"]:
        # A window started by a launcher from before windows carried their id: it is the session's
        # only chat, the one the sidecar names.
        sid = _sidecar(s)
        if re.fullmatch(r"[0-9a-fA-F-]{6,40}", sid):
            _tmux("set-option", "-w", "-t", out[0]["wid"], "@conv", sid)
            out[0]["conv"] = sid
    return out


def _current(s, wins=None):
    """The window on screen: {wid, conv, active}, or None when the session has no window."""
    wins = _windows(s) if wins is None else wins
    return next((w for w in wins if w["active"]), wins[0] if wins else None)


def _live_key(s):
    """The conversation id of the chat on screen."""
    w = _current(s)
    return (w["conv"] if w else "") or _sidecar(s)


def _owner(sid):
    """The session that started a conversation; "" (or a non-admin session name) for
    one with no owner on record, which every admin can see and resume."""
    try:
        with open(os.path.join(OWNERS_DIR, sid)) as f:
            return f.read().strip()
    except OSError:
        return ""


def _live_elsewhere(s):
    """Conversations running right now in other admins' sessions: {conversation id: session}."""
    return {w["conv"]: o for o in _admin_sessions() if o != s for w in _windows(o) if w["conv"]}


_SPIN = re.compile(r"^[·✢✳✶✻✽*]\s+([A-Z][\w’'-]*…)\s*(?:\(([^)]*)\))?")
_ELAPSED = re.compile(r"(?:(\d+)h\s*)?(?:(\d+)m\s*)?(\d+)s(?![a-z])")
_TOOL = re.compile(r"^[●⏺]\s+([A-Z]\w*)\((.*?)\)?\s*$")


def _since_last_prompt(text):
    lines = text.splitlines()
    for i in range(len(lines) - 1, -1, -1):
        t = lines[i].strip()
        if re.match(r"❯\s\S", t) and i < len(lines) - 6:
            return "\n".join(lines[i + 1:])
    return "\n".join(lines[-40:])


def _progress(text):
    """The spinner phrase, elapsed seconds and latest tool step of the running turn."""
    lines = [l.strip() for l in (text or "").splitlines()]
    phrase, elapsed, step = "", None, ""
    for t in reversed(lines):
        m = _SPIN.match(t)
        if m:
            phrase = m.group(1)
            e = _ELAPSED.search(m.group(2) or "")
            if e:
                elapsed = int(e.group(1) or 0) * 3600 + int(e.group(2) or 0) * 60 + int(e.group(3))
            break
    for t in reversed([l.strip() for l in _since_last_prompt(text or "").splitlines()]):
        m = _TOOL.match(t)
        if m:
            arg = m.group(2).strip()
            step = (m.group(1) + (" · " + arg if arg else ""))[:120]
            break
    return phrase, elapsed, step


def _last_line(text):
    lines = [l.rstrip() for l in text.splitlines()]
    for l in reversed(lines):
        t = l.strip()
        if t[:1] in ("✻", "●", "⏺", "✶", "✢", "✽", "✳", "·"):
            t = re.sub(r"\s*\((esc to interrupt|ctrl|⎿).*$", "", t).strip("✻●⏺✶✢✽✳· ").strip()
            if len(t) > 2:
                return t[:120]
    for l in reversed(lines):
        t = l.strip().strip("─│╭╮╰╯┌┐└┘ >❯•·").strip()
        if len(t) > 3 and not _CHROME.search(t):
            return t[:120]
    return ""


def _pane(s, lines=0):
    r = _tmux("capture-pane", "-p", "-t", s, timeout=6)
    if r.returncode != 0:
        return None
    if lines:
        body = [l for l in r.stdout.splitlines() if l.strip()]
        return "\n".join(body[-lines:])
    return r.stdout


def _live_activity(s):
    pane = _pane(s)
    if pane is None:
        return {"activity": "offline", "doing": ""}
    return {"activity": _classify(pane), "doing": _last_line(pane)}


# --- reading conversations from the .jsonl transcripts --------------------------------
_META = {}


def _title_and_preview(path):
    """Best-effort AI title + last prompt, cheaply — read only the head and tail."""
    ai_title = first = last_prompt = ""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(16384)
            if size > 32768:
                f.seek(-16384, os.SEEK_END)
                tail = f.read()
            else:
                tail = head
    except OSError:
        return "untitled", ""
    for chunk in (head, tail):
        for line in chunk.split(b"\n"):
            try:
                o = json.loads(line)
            except (ValueError, TypeError):
                continue
            if o.get("type") == "ai-title" and o.get("aiTitle"):
                ai_title = o["aiTitle"]
            elif o.get("type") == "last-prompt" and o.get("lastPrompt"):
                last_prompt = o["lastPrompt"]
            elif not first and o.get("type") == "user" and _typed(o):
                m = o.get("message", {})
                c = m.get("content") if isinstance(m, dict) else None
                if isinstance(c, str):
                    first = c
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and part.get("type") == "text":
                            first = part.get("text", ""); break

    def clean(s):
        s = " ".join((s or "").split())
        if not s or s.startswith(("<", "/", "Caveat:")):
            return ""
        return s[:80]

    return (clean(ai_title) or clean(first) or "New conversation"), clean(last_prompt) or clean(first)


def _digest(path, mtime):
    """What a record's first and last parts say, without reading a long one whole: the first
    thing asked, the last thing asked, the last finished answer, and whether it ends on a request
    with no finished answer (`open`; None when the last part does not show)."""
    cached = _DIGEST.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    d = {"first": "", "ask": "", "answer": "", "open": None, "size": 0}
    try:
        d["size"] = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(65536)
            if d["size"] > 65536:
                f.seek(max(65536, d["size"] - 262144))
                last = f.read().split(b"\n", 1)[-1]
            else:
                last = b""
    except OSError:
        return d
    for part in (head.rsplit(b"\n", 1)[0] if last else head, last):
        # The last part of a long record follows a request that is out of view.
        st = {"out": [], "asked": part is last, "tail": {"open": False, "stopped": False, "at": 0}}
        seen = False
        for line in part.split(b"\n"):
            try:
                o = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(o, dict):
                _feed(st, o)
                seen = seen or o.get("type") in ("user", "assistant")
        for m in st["out"]:
            if m["role"] == "user":
                d["first"] = d["first"] or m["text"]
                d["ask"] = m["text"]
            elif m.get("end"):
                d["answer"] = " ".join(b["text"] for b in m["blocks"] if b["kind"] == "text") or d["answer"]
        if seen:
            d["open"] = st["tail"]["open"]
    _DIGEST[path] = (mtime, d)
    return d


_DIGEST = {}


# --- short names for chats --------------------------------------------------------------
# Claude Code names conversations itself only with its background requests on, and they are off on
# this box. Without names the chat list is a column of first sentences. One small request per
# conversation, after its first finished answer, asks the model for a label; it is asked again
# only when the record has grown eightfold, by when the subject has usually moved.
TITLES = os.path.join(LIVE_DIR, "titles.json")
_TITLE_ASK = ("Name the conversation below in 2 to 4 plain words, the way a person would label a folder for it. "
              "Name the subject, not the first sentence. Capital letter on the first word and on proper names only. "
              "No quotes, no full stop, no emoji. Reply with the name only.")


def _titles():
    try:
        mtime = os.path.getmtime(TITLES)
    except OSError:
        return {}
    if _TITLES.get("at") != mtime:
        try:
            with open(TITLES, encoding="utf-8") as f:
                _TITLES["all"] = json.load(f)
        except (OSError, ValueError):
            _TITLES["all"] = {}
        _TITLES["at"] = mtime
    return _TITLES.get("all") or {}


_TITLES = {}


def _title(conv):
    return ((_titles().get(conv) or {}).get("title") or "")[:48]


def _name_it(d):
    """Ask the model for a name (None when it cannot be had). Runs outside any project folder with
    no tools, no settings and nothing saved, so it is a plain question and answer."""
    words = "First request:\n" + d["first"][:700]
    if d["ask"] and d["ask"] != d["first"]:
        words += "\n\nLatest request:\n" + d["ask"][:500]
    if d["answer"]:
        words += "\n\nLatest answer begins:\n" + d["answer"][:500]
    where = os.path.join(LIVE_DIR, "naming")
    os.makedirs(where, exist_ok=True)
    try:
        r = subprocess.run(
            [os.environ.get("CLAUDE_BIN", "claude"), "-p", words, "--system-prompt", _TITLE_ASK,
             "--model", os.environ.get("CC_MODEL", "fable"), "--effort", "low", "--tools", "",
             "--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config"],
            cwd=where, capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    name = " ".join((r.stdout or "").strip().splitlines()[-1:]).strip(" \"'`*.#").strip()
    if r.returncode != 0 or not name or len(name) > 48 or len(name.split()) > 7:
        return None
    return name


def namer_step():
    """Name one conversation that needs it; True when a request was made."""
    titles = dict(_titles())
    try:
        names = [n for n in os.listdir(_PROJ) if n.endswith(".jsonl")]
    except OSError:
        return False
    todo = []
    for name in names:
        conv, path = name[:-6], os.path.join(_PROJ, name)
        have = titles.get(conv) or {}
        try:
            mtime, size = os.path.getmtime(path), os.path.getsize(path)
        except OSError:
            continue
        if have.get("title") and size < 8 * (have.get("size") or 1):
            continue
        if have.get("failed", 0) >= 3 or time.time() - have.get("tried", 0) < 3600:
            continue
        todo.append((mtime, conv, path, size))
    for mtime, conv, path, size in sorted(todo, reverse=True):
        d = _digest(path, mtime)
        if not d["first"] or not d["answer"]:
            continue
        name = _name_it(d)
        entry = dict(titles.get(conv) or {})
        if name:
            entry = {"title": name, "size": size}
        else:
            entry.update(tried=int(time.time()), failed=entry.get("failed", 0) + 1)
        titles = dict(_titles())
        titles[conv] = entry
        tmp = TITLES + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(titles, f)
        os.replace(tmp, TITLES)
        return True
    return False


def namer_loop():
    time.sleep(20)
    while True:
        try:
            busy = namer_step()
        except Exception:  # noqa: BLE001
            busy = False
        time.sleep(5 if busy else 45)


def conversations(s):
    """This admin's conversations: the ones their session started, plus older ones from before
    sessions were per admin. Another admin's conversations, and anything open in another
    admin's window, are left out. `live` marks the chat on screen; `running` every chat that has
    a window, with what it is doing now."""
    wins = _windows(s)
    cur = _current(s, wins)
    live = (cur["conv"] if cur else "") or _sidecar(s)
    running = {w["conv"]: _live_activity(w["wid"]) for w in wins if w["conv"]}
    elsewhere = _live_elsewhere(s)
    out = []
    try:
        names = os.listdir(_PROJ)
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".jsonl"):
            continue
        sid = name[:-6]
        owner = _owner(sid)
        if sid in elsewhere or (owner.startswith("u-") and owner != s):
            continue
        path = os.path.join(_PROJ, name)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        cached = _META.get(path)
        if cached and cached[0] == mtime:
            title, preview = cached[1]
        else:
            title, preview = _title_and_preview(path)
            _META[path] = (mtime, (title, preview))
        act = running.get(sid)
        # A record that ends on a request with no finished answer, and no agent on it: cut off.
        unfinished = ((not act or act["activity"] in ("idle", "error")) and _digest(path, mtime)["open"] is True
                      and not _dismissed(sid, path))
        out.append({
            "id": sid,
            "title": _title(sid) or title,
            "unfinished": unfinished,
            "preview": (act["doing"] if act and act["activity"] == "working" and act["doing"] else preview)[:120],
            "activity": act["activity"] if act else "idle",
            "live": sid == live,
            "running": bool(act),
            "updated": int(mtime),
        })
    # Attention first (needs-you, error, working), then most-recent.
    rank = {"needs-you": 0, "error": 1, "working": 2, "idle": 3, "offline": 4}
    out.sort(key=lambda c: (0 if c["live"] else 1, rank.get(c["activity"], 5), -c["updated"]))
    return out


def deploys():
    """Recent published changes, from the site repo's git log — the assistant commits on
    every change, so this is always accurate without a separate ledger to keep in sync."""
    r = subprocess.run(
        ["git", "-C", CWD, "log", "-30", "--pretty=%ct%x1f%s"],
        capture_output=True, text=True, timeout=8)
    out = []
    for line in r.stdout.splitlines():
        if "" not in line:
            continue
        ct, summary = line.split("", 1)
        try:
            out.append({"at": int(ct), "summary": summary})
        except ValueError:
            continue
    return out


# --- version history + one-tap rollback, over the deploy ledger -----------------------
LEDGER = os.path.join(HOME, "ledger")
_undo = {"running": False, "target": "", "since": 0, "error": ""}
_undo_lock = threading.Lock()


def _app_slug():
    return APP


def _ledger_lines():
    try:
        with open(os.path.join(LEDGER, _app_slug() + ".jsonl")) as f:
            return [l for l in f if l.strip()]
    except OSError:
        return []


def _publish_seq():
    """The publish history (undo bookkeeping rows skipped, consecutive republishes deduped)."""
    seq = []
    for line in _ledger_lines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("kind") == "undo":
            continue
        if seq and seq[-1].get("sha") == o.get("sha"):
            continue
        seq.append(o)
    return seq


def _live_sha():
    try:
        return status().get("build", "")[len("build-"):]
    except Exception:  # noqa: BLE001
        return ""


def versions():
    """Published versions newest-first, marking whichever is actually live (after an undo the
    live build is an earlier publish, not the newest row)."""
    live = _live_sha()
    out = [{"sha": o.get("sha", ""), "summary": o.get("summary", ""), "at": o.get("at", 0)}
           for o in _publish_seq()]
    out.reverse()
    for e in out:
        e["current"] = bool(live) and e["sha"] == live
    if out and live and not any(e["current"] for e in out):
        out[0]["current"] = True
    return out


def start_undo(n):
    """Kick off `site undo` in the background (a rebuild outlasts the proxy timeout) and
    return the build it will land on, so the console can poll until it's live."""
    if "versions" not in FEATURES or not UNDO_CMD:
        return {"ok": False, "error": "this console has no versions to put back"}
    try:
        n = max(1, int(n))
    except (TypeError, ValueError):
        n = 1
    # target the n-th earlier publish positioned by what's live — the same rule as `site undo`,
    # so undo bookkeeping rows never cause a second undo to pick the build just rolled away from.
    seq = _publish_seq()
    live = _live_sha()
    pos = next((i for i in range(len(seq) - 1, -1, -1) if seq[i].get("sha") == live), len(seq) - 1)
    t = pos - n
    if not (0 <= t < len(seq)):
        return {"ok": False, "error": "there's no earlier version to go back to yet"}
    target = seq[t].get("sha", "")
    with _undo_lock:
        if _undo["running"]:
            return {"ok": False, "error": "already putting a version back"}
        _undo.update(running=True, target=target, since=int(time.time()), error="")

    def run():
        try:
            logp = os.path.join(HOME, "claude-control", "undo.log")
            with open(logp, "ab") as logf:
                subprocess.run([*UNDO_CMD, str(n)], cwd=CWD,
                               stdout=logf, stderr=logf, timeout=1800)
        except Exception as exc:  # noqa: BLE001
            _undo["error"] = str(exc)
        finally:
            _undo["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "target": target}


def undo_status():
    s = dict(_undo)
    s["done"] = (not s["running"]) and bool(s["target"])
    return s


def preview():
    """The live site's homepage, fetched server-side and returned framable, so the console
    can show it in a pane. The public site keeps X-Frame-Options: DENY — only this gated,
    same-origin endpoint serves a framable copy, so no clickjacking surface is opened. Links
    and forms are retargeted to a new tab so the preview stays a view, not a broken browser."""
    import urllib.request

    req = urllib.request.Request("http://127.0.0.1/", headers={
        "Host": HEALTH_HOST, "X-Forwarded-Proto": "https"})
    with urllib.request.urlopen(req, timeout=8) as r:
        html = r.read().decode("utf-8", "replace")
    # Open any click/submit in a new tab so the preview itself never navigates into the
    # public (DENY-framed) site and goes blank.
    if re.search(r"<head[^>]*>", html, re.I):
        html = re.sub(r"(<head[^>]*>)", r'\1<base target="_blank">', html, count=1, flags=re.I)
    return html


# --- tell the owner when they're needed, so they needn't keep the console open -----------
NTFY_ENV = os.environ.get("NTFY_ENV", "/etc/opsbox/ntfy.env")
CONSOLE_URL = f"https://{HEALTH_HOST}/studio/console/"


def _ntfy_cfg():
    d = {}
    try:
        for line in open(NTFY_ENV):
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip()
    except OSError:
        pass
    return d


def _notify_owner(title, message, priority="default", tags=""):
    c = _ntfy_cfg()
    url = c.get("NTFY_URL", "").rstrip("/")
    topic = c.get("NTFY_TOPIC", "")
    token = c.get("NTFY_TOKEN", "")
    if not (url and topic):
        return
    try:
        import urllib.request
        req = urllib.request.Request(
            url + "/" + topic, data=message.encode("utf-8"),
            headers={"Title": title, "Priority": priority, "Tags": tags, "Click": CONSOLE_URL})
        if token:
            req.add_header("Authorization", "Bearer " + token)
        urllib.request.urlopen(req, timeout=8)
    except Exception:  # noqa: BLE001
        pass


# Web Push (webpush.py): the admin turns it on in the menu and their browser hands the page a
# subscription, kept here per admin. The sender's key pair is made once and stays on this box.
try:
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import webpush
except Exception:  # noqa: BLE001  (no `cryptography`: the console runs without notifications)
    webpush = None
PUSH_KEYS = os.path.join(LIVE_DIR, "push-keys.json")
_PUSH_LOCK = threading.Lock()
_SEEN = {}  # admin session -> when a page last had the console in view


def _push_keys():
    with _PUSH_LOCK:
        try:
            with open(PUSH_KEYS, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            keys = webpush.new_keys()
            fd = os.open(PUSH_KEYS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(keys, f)
            return keys


def _subs_file(s):
    return os.path.join(LIVE_DIR, f"{s}.push.json")


def _subs(s):
    try:
        with open(_subs_file(s), encoding="utf-8") as f:
            return [x for x in json.load(f) if isinstance(x, dict) and x.get("endpoint")]
    except (OSError, ValueError):
        return []


def _subs_save(s, subs):
    fd = os.open(_subs_file(s) + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(subs[-6:], f)
    os.replace(_subs_file(s) + ".tmp", _subs_file(s))


def push_key():
    return {"key": _push_keys()["public"] if webpush else ""}


def push_subscribe(s, sub, quiet=False):
    keys = (sub or {}).get("keys") or {}
    if not webpush or not webpush.allowed((sub or {}).get("endpoint")) or not keys.get("p256dh") or not keys.get("auth"):
        return {"ok": False, "error": "not a push subscription"}
    sub = {"endpoint": sub["endpoint"], "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}, "added": int(time.time())}
    with _PUSH_LOCK:
        _subs_save(s, [x for x in _subs(s) if x["endpoint"] != sub["endpoint"]] + [sub])
    if quiet:
        return {"ok": True}
    sent = _push_send(sub, {"title": "Notifications are on", "body": "You will hear when a chat finishes, needs you or stops.",
                            "tag": "hello", "url": CONSOLE_URL})
    return {"ok": True, "sent": sent}


def push_unsubscribe(s, endpoint):
    with _PUSH_LOCK:
        _subs_save(s, [x for x in _subs(s) if x["endpoint"] != endpoint])
    return {"ok": True}


def _push_send(sub, payload, urgency="normal"):
    return webpush.send(sub, payload, _push_keys(), "mailto:console@" + HEALTH_HOST, urgency=urgency)


def _watching(s):
    return time.time() - _SEEN.get(s, 0) < 12


def notify(s, title, message, conv="", urgency="normal", priority="default", tags=""):
    """Tell the admin something happened in a chat: on their phone or browser by Web Push, and by
    ntfy where that is set up. `conv` lets a tap on the notification open that chat."""
    _notify_owner(title, message, priority, tags)
    if not webpush:
        return
    gone = []
    for sub in _subs(s):
        if _push_send(sub, {"title": title, "body": message, "tag": conv or "console", "chat": conv, "url": CONSOLE_URL},
                      urgency) == "gone":
            gone.append(sub["endpoint"])
    if gone:
        with _PUSH_LOCK:
            _subs_save(s, [x for x in _subs(s) if x["endpoint"] not in gone])


def _chat_name(conv):
    path = _transcript(conv)
    return _title(conv) or (_title_and_preview(path)[0] if path and os.path.exists(path) else "New chat")


IDLE_STABLE = 2  # polls of continuous idle after working before we call a turn "finished"


def notifier_step(st, act):
    """Pure transition. `st` is {saw_working, notified, idle_streak}; returns (st, note) where
    note is (title, message, priority, tags) or None. Fires once on the edge out of 'working',
    and only after a short stable spell, so console back-and-forth and pauses between steps
    don't ping. Kept pure so the transition can be proven without the live session."""
    if act == "working":
        st.update(saw_working=True, notified=False, idle_streak=0)
        return st, None
    if not st["saw_working"] or st["notified"]:
        st["idle_streak"] = st["idle_streak"] + 1 if act == "idle" else 0
        return st, None
    if act == "needs-you":
        st["notified"] = True
        return st, ("Needs you", "It is waiting for an answer.", "high", "raising_hand")
    if act == "error":
        st.update(notified=True, saw_working=False)
        return st, ("Stuck", "It hit an error. The console will try it again.", "high", "warning")
    if act == "idle":
        st["idle_streak"] += 1
        if st["idle_streak"] >= IDLE_STABLE:
            st.update(notified=True, saw_working=False)
            return st, ("Done", "It finished and is waiting for you.", "default", "white_check_mark")
    return st, None


def latest_reply(s):
    """The assistant's most recent message text from the live conversation, for reading aloud.
    Comes from the transcript (clean prose) rather than the terminal (TUI chrome). Returns a
    stable id so the browser can tell a new reply from one it has already spoken."""
    import hashlib

    # The live conversation's transcript (see _newest_transcript): a fresh chat reads as empty
    # rather than speaking the previous chat's last reply.
    path = _newest_transcript(s)
    if not path:
        return {"text": "", "id": ""}
    text = last_id = ""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - 65536))  # the tail holds the most recent turn
            chunk = f.read()
    except OSError:
        return {"text": "", "id": ""}
    for line in chunk.split(b"\n"):
        try:
            o = json.loads(line)
        except (ValueError, TypeError):
            continue
        if o.get("type") != "assistant":
            continue
        m = o.get("message", {})
        c = m.get("content") if isinstance(m, dict) else None
        t = ""
        if isinstance(c, str):
            t = c
        elif isinstance(c, list):
            t = " ".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
        t = " ".join(t.split())
        if t:
            text = t
            last_id = o.get("uuid") or hashlib.md5(t.encode("utf-8")).hexdigest()[:12]
    return {"text": text[:1200], "id": last_id}


def _transcript(conv):
    """Where a conversation's record is kept ("" for anything that is not a conversation id)."""
    return os.path.join(_PROJ, conv + ".jsonl") if re.fullmatch(r"[0-9a-fA-F-]{6,40}", conv or "") else ""


def _newest_transcript(s):
    """The transcript of the chat on screen in this admin's session. Its window names the
    conversation, fresh chats included (their id is chosen when the window opens). A fresh chat's
    file does not exist until its first message, and readers treat a missing file as an empty chat,
    so a new chat never shows the previous one. Never fall back to the newest file, which may be
    another chat's or another admin's."""
    return _transcript(_live_key(s))


def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content
                        if isinstance(p, dict) and p.get("type") == "text")
    return ""


def _clean_user(text):
    text = (text or "").strip()
    # hide the wrappers Claude Code injects (command markers, caveats, tool bookkeeping).
    if not text or text.startswith(("<", "Caveat:", "/", "[Request interrupted")):
        return ""
    if "<command-name>" in text or "<local-command" in text or "tool_use_id" in text:
        return ""
    return text


def _typed(o):
    """Whether a transcript `user` row is something the admin typed. Claude Code also records as
    `user` rows the summary it writes when it condenses a long chat, image notes and its own
    reminders: those are for the agent, never the admin's words."""
    return not (o.get("isMeta") or o.get("isCompactSummary") or o.get("isVisibleInTranscriptOnly")
                or o.get("isSidechain"))


def _at(o):
    """When a transcript row was written, in epoch seconds (0 when it does not say)."""
    try:
        return int(datetime.datetime.fromisoformat((o.get("timestamp") or "").replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError):
        return 0


def _tool_card(p):
    """A clean, honest label for a tool action — the real file or the real command, shown plainly
    the way you would to anyone you're building alongside (no euphemisms, no hiding)."""
    name = p.get("name", "")
    inp = p.get("input", {}) or {}
    base = lambda k: os.path.basename(inp.get(k, "") or "") or "a file"
    if name in ("Edit", "MultiEdit"):
        return {"label": "Edited " + base("file_path")}
    if name == "Write":
        return {"label": "Wrote " + base("file_path")}
    if name == "NotebookEdit":
        return {"label": "Edited " + base("notebook_path")}
    if name == "Read":
        return {"label": "Read " + base("file_path")}
    if name in ("Grep", "Glob"):
        return {"label": "Searched the code"}
    if name == "TodoWrite":
        return {"label": "Updated the plan"}
    if name == "Bash":
        return {"mono": True, "label": " ".join((inp.get("command", "") or "").split())[:140]}
    return {"label": name or "…"}


def messages(s, limit=160):
    return chat(s, limit)["messages"]


def _feed(st, o):
    """Take one row of a conversation's record into a reader's state: the chat messages it adds
    and what it says about how the record ends."""
    out, tail = st["out"], st["tail"]
    t = o.get("type")
    m = o.get("message", {})
    c = m.get("content") if isinstance(m, dict) else None
    if t in ("user", "assistant") and not o.get("isSidechain"):
        tail["at"] = _at(o) or tail["at"]
    if t == "attachment":
        a = o.get("attachment") or {}
        # Messages sent while a turn is running are absorbed mid-turn and recorded as a
        # queued_command attachment, not a user entry; without this they vanish from the chat.
        if a.get("type") == "queued_command" and a.get("commandMode", "prompt") == "prompt":
            txt = _clean_user(a.get("prompt") if isinstance(a.get("prompt"), str) else _text_of(a.get("prompt")))
            if txt:
                out.append({"role": "user", "text": txt, "midturn": True, "at": _at(o)})
        return
    if t == "user":
        raw = (_text_of(c) if isinstance(c, list) else c) or ""
        if raw.strip().startswith("[Request interrupted"):
            tail["open"] = tail["stopped"] = True
        # skip tool_result echoes; keep real typed messages
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "tool_result" for p in c):
            return
        if not _typed(o):
            return
        txt = _clean_user(raw)
        if txt:
            out.append({"role": "user", "text": txt, "at": _at(o)})
            tail["open"], tail["stopped"] = True, False
            st["asked"] = True
    elif t == "assistant" and isinstance(c, list):
        failed = bool(o.get("isApiErrorMessage"))
        if m.get("model") == "<synthetic>" and not failed:
            return  # Claude Code's own filler ("No response requested."), not the agent's words
        blocks = []
        for p in c:
            if not isinstance(p, dict):
                continue
            if p.get("type") == "text" and (p.get("text") or "").strip():
                blocks.append({"kind": "text", "text": p["text"]})
            elif p.get("type") == "tool_use":
                card = _tool_card(p)
                card["kind"] = "tool"
                blocks.append(card)
        # An answer is finished when the model ended its turn; a row that stops for a tool is
        # mid-work. A record that ends mid-work with the agent idle was cut off.
        # A request that died on an API error has an error row for an answer: still unfinished.
        ended = m.get("stop_reason") not in (None, "tool_use", "pause_turn") and not failed
        tail["failed"] = failed
        if blocks:
            out.append({"role": "assistant", "blocks": blocks, "at": _at(o), **({"end": True} if ended else {})})
        if ended:
            tail["open"] = tail["stopped"] = False
        elif st["asked"] or failed:
            tail["open"] = True


# A conversation's record only grows, and a long one is tens of megabytes. Each is read once and
# then only what was added since, so asking again costs what is new rather than the whole file.
_READERS = {}
_READ_LOCK = threading.Lock()
_KEEP = 600  # messages held per conversation; the page shows the newest 160


def _reader(path):
    """The up-to-date reader state for a record (call with _READ_LOCK held). Starts over when the
    file is not the one read before: another inode, shorter, or different where reading stopped."""
    try:
        f = open(path, "rb")
    except OSError:
        _READERS.pop(path, None)
        return None
    with f:
        info = os.fstat(f.fileno())
        st = _READERS.get(path)
        if st and st["pos"]:
            f.seek(max(0, st["pos"] - 48))
            same = st["ino"] == info.st_ino and info.st_size >= st["pos"] and f.read(min(48, st["pos"])) == st["mark"]
        else:
            same = False
        if not same:
            st = {"pos": 0, "ino": info.st_ino, "mark": b"", "out": [], "asked": False,
                  "tail": {"open": False, "stopped": False, "at": 0}}
            while len(_READERS) >= 16:
                _READERS.pop(min(_READERS, key=lambda k: _READERS[k]["used"]))
            _READERS[path] = st
        st["used"] = time.time()
        f.seek(st["pos"])
        data = f.read()
        cut = data.rfind(b"\n") + 1  # a row still being written waits for its newline
        for line in data[:cut].split(b"\n"):
            if not line:
                continue
            try:
                _feed(st, json.loads(line))
            except (ValueError, TypeError, AttributeError):
                continue
        if cut:
            st["pos"] += cut
            st["mark"] = (st["mark"] + data[:cut])[-48:]
        if len(st["out"]) > _KEEP:
            del st["out"][:-_KEEP + 200]
    return st


def _stamp(conv, path=None):
    """Changes whenever a conversation's record does."""
    try:
        info = os.stat(path or _transcript(conv))
        return f"{conv}:{info.st_size}:{info.st_mtime_ns}"
    except OSError:
        return f"{conv}:0"


def chat(s, limit=160, have=""):
    """The live conversation as clean chat messages: user text, assistant text, and tool
    actions rendered as friendly cards — for the conversational view (not the raw terminal).
    `tail` says how the record ends: `open` when the last request has no finished answer (the
    agent is still on it, or it was cut off: the page tells which from the agent's state),
    `stopped` when the admin interrupted it, `age` seconds since the last thing written.
    `stamp` names this state of the record; a page that already has it (`have`) is told `same`
    instead of being sent the messages again."""
    conv = _live_key(s)
    path = _transcript(conv)
    stamp = _stamp(conv, path)
    with _READ_LOCK:
        st = _reader(path) if path else None
        msgs = [] if st is None or stamp == have else list(st["out"][-limit:])
        tail = dict(st["tail"]) if st else {"open": False, "stopped": False, "at": 0}
    tail["age"] = max(0, int(time.time()) - tail["at"]) if tail["at"] else 0
    if tail["open"] and path and _dismissed(conv, path):
        tail["dismissed"] = True
    if have and stamp == have:
        return {"id": conv, "stamp": stamp, "same": True, "tail": tail}
    return {"id": conv, "stamp": stamp, "messages": msgs, "tail": tail}


# --- a cut off chat the admin does not mean to continue ---------------------------------
# Dismissing records how long the record was. The chat stops being marked unfinished until it is
# written in again; if it is then cut off again, it says so again.
DISMISSED = os.path.join(LIVE_DIR, "dismissed.json")
_DISMISS_LOCK = threading.Lock()


def _dismissed_all():
    try:
        with open(DISMISSED, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _dismissed(conv, path):
    size = _dismissed_all().get(conv)
    try:
        return size is not None and os.path.getsize(path) == size
    except OSError:
        return False


def dismiss(s, conv):
    path = _transcript(conv)
    owner = _owner(conv)
    if not path or not os.path.exists(path) or (owner.startswith("u-") and owner != s):
        return {"ok": False, "error": "no such conversation"}
    with _DISMISS_LOCK:
        d = _dismissed_all()
        d[conv] = os.path.getsize(path)
        tmp = DISMISSED + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, DISMISSED)
    return {"ok": True}


# --- telling the page the moment something changes ------------------------------------
_PULSE = {}


def _pulse(s):
    """One short string for the chat on screen that changes when its record grows or the agent's
    state changes. Read at most twice a second however many pages are waiting on it."""
    at, v = _PULSE.get(s, (0.0, ""))
    if time.time() - at < 0.45:
        return v
    cur = _current(s)
    conv = (cur["conv"] if cur else "") or _sidecar(s)
    pane = _pane(cur["wid"] if cur else s)
    v = _stamp(conv) + "|" + (_classify(pane) if pane is not None else "offline")
    _PULSE[s] = (time.time(), v)
    return v


def wait(s, since, hold=15.0):
    """Answer as soon as the chat on screen is no longer as the page last saw it (`since`), or
    after `hold` seconds. The page asks again at once, so a new step shows within half a second
    instead of at the next timed poll."""
    end = time.time() + hold
    while True:
        v = _pulse(s)
        if v != since or time.time() >= end:
            return {"stamp": v}
        time.sleep(0.3)


def notifier_loop():
    """Every running chat is watched, on screen or not: a chat that finishes or stops to ask while
    the admin is in another one is announced by its title."""
    states = {}
    while True:
        for s in _admin_sessions():
            try:
                for w in _windows(s):
                    st = states.setdefault((s, w["wid"]), {"saw_working": False, "notified": False, "idle_streak": 0})
                    st, note = notifier_step(st, _live_activity(w["wid"]).get("activity", "offline"))
                    if note:
                        title, message, priority, tags = note
                        if title == "Done":
                            with _READ_LOCK:
                                r = _reader(_transcript(w["conv"]))
                                if r and r["tail"]["open"]:
                                    continue  # idle but not finished: the keeper speaks for this one
                                last = next((m for m in reversed(r["out"]) if m.get("end")), None) if r else None
                            said = " ".join(b["text"] for b in last["blocks"] if b["kind"] == "text") if last else ""
                            message = " ".join(said.replace("*", "").replace("`", "").split())[:160] or message
                        if w["active"] and _watching(s):
                            continue  # they are looking at it
                        notify(s, f"{title}: {_chat_name(w['conv'])}", message, w["conv"],
                               "high" if priority == "high" else "normal", priority, tags)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(12)


# --- driving the session --------------------------------------------------------------
def send_text(s, text):
    """Type a message into a chat. `s` is any tmux target: a session (its chat on screen) or one
    chat's window id."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    if _live_activity(s).get("activity") == "needs-you":
        # Claude Code is showing a dialog in place of its input box: typed text would land in it and
        # the Enter would answer it. Answer the dialog first, or queue the message.
        return {"ok": False, "error": "waiting-on-approval"}
    if _bypass_notice(_pane(s)):
        return {"ok": False, "error": "notice"}
    # send-keys with -l keeps it literal, then a separate Enter so the TUI submits.
    _tmux("send-keys", "-t", s, "-l", text)
    time.sleep(0.05)
    _tmux("send-keys", "-t", s, "Enter")
    # A chat that has only just started takes the text and can drop the Enter that follows it, which
    # leaves the message sitting in the input box. Press Enter again while it is still there.
    probe = " ".join(text.split())[:24]
    for _ in range(3):
        time.sleep(0.35)
        if probe not in _in_box(_pane(s)):
            break
        _tmux("send-keys", "-t", s, "Enter")
    return {"ok": True}


def _in_box(pane):
    """What is typed in Claude Code's input box: the lines between the last two rules on screen,
    when the box is what the screen ends with (only its mode line under it) and no dialog is up."""
    lines = [l for l in (pane or "").splitlines() if l.strip()]
    rules = [i for i, l in enumerate(lines) if l.lstrip().startswith("────")]
    if len(rules) < 2 or len(lines) - rules[-1] > 4 or _dialog(pane):
        return ""
    return " ".join(" ".join(lines[rules[-2] + 1:rules[-1]]).replace("❯", " ").split())


# --- the send queue -------------------------------------------------------------------
# Each admin's held messages live in a small JSON file beside their session id, so they survive a
# restart of this service and every browser that admin has open sees the same queue. Every held
# message names the chat it was written in and is only ever sent to that chat, on screen or not.
# The dispatcher sends a chat's oldest one only when that chat's agent has been idle for two checks
# in a row, then waits for that turn to start before considering the next, so queued messages
# arrive one turn at a time, in order.
_QLOCK = threading.Lock()


def _qfile(s):
    return os.path.join(LIVE_DIR, f"{s}.queue.json")


def _q_load(s):
    try:
        with open(_qfile(s), encoding="utf-8") as f:
            items = json.load(f)
        return [i for i in items if isinstance(i, dict) and i.get("id") and i.get("text")]
    except (OSError, ValueError):
        return []


def _q_save(s, items):
    tmp = _qfile(s) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f)
    os.replace(tmp, _qfile(s))


def _for(items, conv, active=True):
    """The held messages that belong to one chat. One held from before messages named their chat
    belongs to the chat on screen."""
    return [i for i in items if i.get("conv") == conv or (active and not i.get("conv"))]


def queue_list(s, conv=None):
    """The messages held for one chat: the chat on screen unless `conv` names another."""
    conv = _live_key(s) if conv is None else conv
    with _QLOCK:
        return [{"id": i["id"], "text": i["text"], "at": i.get("at", 0)} for i in _for(_q_load(s), conv)]


_SEEN_LOCK = threading.Lock()


def once(s, cid, fn):
    """A message carries the id its page gave it. The page sends it again until it hears an answer,
    so the same id is delivered once and answered the same way every time after."""
    cid = str(cid or "")[:40]
    if not re.fullmatch(r"[0-9a-zA-Z_-]{8,40}", cid):
        return fn()
    path = os.path.join(LIVE_DIR, f"{s}.seen.json")
    with _SEEN_LOCK:
        try:
            with open(path, encoding="utf-8") as f:
                seen = json.load(f)
        except (OSError, ValueError):
            seen = []
        if cid in seen:
            return {"ok": True, "again": True}
        r = fn()
        if r.get("ok"):
            seen = (seen + [cid])[-300:]
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(seen, f)
            os.replace(tmp, path)
        return r


def queue_add(s, text, conv=None):
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    if len(text) > 20000:
        return {"ok": False, "error": "too long"}
    conv = _live_key(s) if conv is None else conv
    with _QLOCK:
        items = _q_load(s)
        if len(items) >= 50:
            return {"ok": False, "error": "queue full"}
        item = {"id": os.urandom(6).hex(), "text": text, "at": int(time.time()), "conv": conv}
        items.append(item)
        _q_save(s, items)
    return {"ok": True, "id": item["id"], "queue": queue_list(s, conv)}


def _q_take(s, qid):
    with _QLOCK:
        items = _q_load(s)
        hit = next((i for i in items if i["id"] == qid), None)
        if hit:
            _q_save(s, [i for i in items if i["id"] != qid])
        return hit


def queue_remove(s, qid):
    return {"ok": bool(_q_take(s, qid)), "queue": queue_list(s)}


def submit(s, text, now=False):
    """The one way a message comes in. It belongs to the chat on screen when it arrives, and this
    service decides what happens to it: straight to that chat's agent when it is free (or when asked
    to cut in), otherwise held here and sent the moment it is free. Neither the page that sent it
    nor that chat has to be on screen again for that to happen."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    w = _current(s)
    target, conv = (w["wid"], w["conv"]) if w else (s, "")
    act = _live_activity(target).get("activity")
    with _QLOCK:
        waiting = len(_for(_q_load(s), conv))
    if now or (act in ("idle", "error") and not waiting):
        r = send_text(target, text)
        if r.get("ok"):
            return {"ok": True, "state": "sent", "queue": queue_list(s, conv)}
    r = queue_add(s, text, conv)
    if r.get("ok"):
        r["state"] = "queued"
    return r


def queue_send_now(s, qid):
    with _QLOCK:
        items = _q_load(s)
        hit = next((i for i in items if i["id"] == qid), None)
    if not hit:
        return {"ok": False, "error": "not queued", "queue": queue_list(s)}
    wins = _windows(s)
    w = next((x for x in wins if hit.get("conv") and x["conv"] == hit["conv"]), None) or _current(s, wins)
    r = send_text(w["wid"] if w else s, hit["text"])
    if r.get("ok"):
        _q_take(s, qid)
    r["queue"] = queue_list(s)
    return r


def dispatch_step(s, w, st):
    """One check of one chat's queue. `w` is the chat's window; `st` its {idle_streak, waiting_since}."""
    with _QLOCK:
        mine = _for(_q_load(s), w["conv"], w["active"])
    if not mine:
        st["idle_streak"] = 0
        return
    act = _live_activity(w["wid"]).get("activity")
    if st["waiting_since"]:
        # A queued message went out: wait for its turn to start (or 30 s) before the next.
        if act == "working" or time.time() - st["waiting_since"] > 30:
            st["waiting_since"] = 0.0
        st["idle_streak"] = 0
        return
    # "error" means the agent is back at its prompt after a failed turn: free to take the next message,
    # the same rule submit() uses. Holding on it would strand the queue until the screen changed.
    st["idle_streak"] = st["idle_streak"] + 1 if act in ("idle", "error") else 0
    if st["idle_streak"] < 2:
        return
    head = mine[0]
    if send_text(w["wid"], head["text"]).get("ok"):
        _q_take(s, head["id"])
        st["waiting_since"] = time.time()
        st["idle_streak"] = 0


def dispatcher_loop():
    states, n = {}, 0
    while True:
        time.sleep(0.6)
        n += 1
        for s in _admin_sessions():
            try:
                for w in _windows(s):
                    dispatch_step(s, w, states.setdefault((s, w["wid"]), {"idle_streak": 0, "waiting_since": 0.0}))
                if n % 100 == 0:
                    _tidy(s)
            except Exception:  # noqa: BLE001
                pass


def interrupt(s):
    _tmux("send-keys", "-t", s, "C-c")
    return {"ok": True}


def _quiet_seconds(s):
    """Seconds since the conversation's record last grew. A long step (a big file being written, a long
    command) adds nothing to the record until it finishes, so the page can say that instead of going silent."""
    try:
        return max(0, int(time.time() - os.path.getmtime(_newest_transcript(s))))
    except OSError:
        return 0


def _bypass_notice(pane):
    """True while the CLI's one-time notice for running without permission prompts is on screen."""
    return bool(pane and "Bypass Permissions mode" in pane and "Yes, I accept" in pane and "Enter to confirm" in pane)


def accept_notice(s):
    """The operator's own tap in the console accepts the notice: move to 'Yes, I accept' and confirm.
    Keys are sent only while the notice is on screen."""
    if not _bypass_notice(_pane(s)):
        return {"ok": False, "error": "no-notice"}
    _tmux("send-keys", "-t", s, "Down")
    time.sleep(0.4)
    if not _bypass_notice(_pane(s)):
        return {"ok": False, "error": "no-notice"}
    _tmux("send-keys", "-t", s, "Enter")
    return {"ok": True}


def respond(s, decision):
    """Answer the dialog Claude Code is showing. Approve presses Enter on "1. Yes"; deny cancels the
    pending action (Esc). A key is sent only while that dialog is on screen, so a repeated click
    cannot answer the next one or type into the conversation, and the answer is only reported as
    given once the dialog has gone."""
    if decision not in ("approve", "deny"):
        return {"ok": False, "error": "bad decision"}
    before = _pane(s)
    d = _dialog(before)
    if not d:
        return {"ok": False, "error": "no-prompt"}
    if decision == "approve" and not d["approve"]:
        return {"ok": False, "error": "not-a-yes-no"}
    _tmux("send-keys", "-t", s, "Enter" if decision == "approve" else "Escape")
    asked = _foot(before, 16)
    for _ in range(15):
        time.sleep(0.2)
        after = _pane(s)
        if not _dialog(after) or _foot(after, 16) != asked:
            return {"ok": True}
    return {"ok": False, "error": "still-asking"}


_PERM_CMD = re.compile(r"(?:Bash|Edit|Write|MultiEdit|Read)\(([^\n)]+)\)")


def _permission_prompt(pane):
    """What the dialog on screen is asking, for the page's card; None when there is no dialog."""
    d = _dialog(pane)
    if not d:
        return None
    cmds = _PERM_CMD.findall("\n".join(_foot(pane, 30)))
    return {"command": (cmds[-1] if cmds else "")[:200], "approve": d["approve"],
            "reason": "needs your ok" if d["approve"] else "is asking a question: answer it in the terminal view"}


def _open(s, sid, background=False):
    """Start a window for one conversation: resumed if it has a record, new under that id if not.
    It becomes the window on screen unless `background`. Returns its window id, "" if it could not
    be started."""
    env = ["-e", "CC_SESSION_ID=" + sid]
    if os.environ.get("CONSOLE_STATE_DIR"):
        env += ["-e", "CONSOLE_STATE_DIR=" + STATE_DIR]
    r = _tmux("new-window", *(["-d"] if background else []), "-P", "-F", "#{window_id}", "-t", s + ":", "-c", CWD, *env, LAUNCH, timeout=10)
    wid = r.stdout.strip()
    if r.returncode != 0 or not wid.startswith("@"):
        return ""
    _tmux("set-option", "-w", "-t", wid, "@conv", sid)
    _fix_size(wid)
    return wid


def _unused(s, w):
    """True for a new chat nobody has written in: no record, nothing held for it, not working."""
    path = _transcript(w["conv"])
    if not path or os.path.exists(path):
        return False
    with _QLOCK:
        if any(i.get("conv") == w["conv"] for i in _q_load(s)):
            return False
    return _live_activity(w["wid"]).get("activity") != "working"


def _show(s, sid):
    """Put one conversation on screen. The chat that was on screen keeps running in its own window."""
    wins = _windows(s)
    prev = _current(s, wins)
    hit = next((w for w in wins if w["conv"] == sid), None)
    if hit:
        _tmux("select-window", "-t", hit["wid"])
    elif not _open(s, sid):
        return False
    _set_sidecar(s, sid)
    if prev and prev["conv"] != sid and _unused(s, prev):
        _tmux("kill-window", "-t", prev["wid"])
    _tidy(s)
    return True


def _has_jobs(wid):
    """True while a chat's agent has processes of its own running (a command it left in the
    background to come back to), though its turn has ended and its screen reads idle."""
    pane_pid = _tmux("display-message", "-p", "-t", wid, "#{pane_pid}").stdout.strip()
    if not pane_pid.isdigit():
        return False
    try:
        rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=6).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return True
    kids = {}
    for pid, ppid in zip(rows[0::2], rows[1::2]):
        kids.setdefault(ppid, []).append(pid)
    return any(kids.get(agent) for agent in kids.get(pane_pid, []))


def _tidy(s):
    """Keep at most MAX_LIVE chats running: close the ones that finished longest ago. A chat that is
    working, asking, running a background command, holding queued messages or on screen is never
    closed, so the count can stay above the limit while that many are busy."""
    wins = _windows(s)
    extra = len(wins) - MAX_LIVE
    if extra <= 0:
        return
    with _QLOCK:
        held = {i.get("conv") for i in _q_load(s)}
    done = []
    for w in wins:
        if w["active"] or not w["conv"] or w["conv"] in held or _KEEPER.get(w["conv"], {}).get("state") == "will":
            continue
        if _live_activity(w["wid"]).get("activity") not in ("idle", "error") or _has_jobs(w["wid"]):
            continue
        try:
            at = os.path.getmtime(_transcript(w["conv"]))
        except OSError:
            at = 0
        done.append((at, w["wid"]))
    for _, wid in sorted(done)[:extra]:
        _tmux("kill-window", "-t", wid)


# --- keeping chats going -----------------------------------------------------------------
# A chat can be cut off mid-step by things that are nobody's decision: the agent's process dying,
# an API error, a usage limit, the tmux server or the whole box restarting. Its record then ends on
# a request with no finished answer while its screen reads idle. The keeper watches every running
# chat and, for a stop it saw happen (or one fresh enough to be sure of), asks the agent to carry
# on: at once, then at widening intervals, then it gives up and says so. It never touches a chat
# the admin stopped, one showing a dialog, or an old unfinished chat the admin has merely opened.
KEEP_TEXT = "Continue from where you stopped. (Sent by the console: the last step ended before the work was finished.)"
KEEP_WAITS = (60, 300, 1200)
KEEP_WAITS_FAILED = (120, 600, 1800) + (3600,) * 9  # an API error or a usage limit: keep trying for hours
_NO_SIGN_IN = re.compile(r"Invalid API key|Please run /login|OAuth token (?:has )?expired|Credit balance is too low", re.I)
_KEEPER = {}


def keeper_step(s, w, k, now=None):
    """One look at one chat. Returns what was done: "" (nothing), "continued", "gave-up", or
    "sign-in" (the agent cannot run at all; asking again would not help)."""
    now = now or time.time()
    act = _live_activity(w["wid"]).get("activity")
    if act == "working":
        k.update(saw=True, idle=0)
        return ""
    if act not in ("idle", "error"):
        k["idle"] = 0
        return ""
    k["idle"] = k.get("idle", 0) + 1
    with _READ_LOCK:
        r = _reader(_transcript(w["conv"]))
        tail = dict(r["tail"]) if r else None
    if not tail or not tail["open"] or tail["stopped"] or _dismissed(w["conv"], _transcript(w["conv"])):
        # Finished, stopped by the admin, or a cut off chat the admin said to leave: not the keeper's.
        k.update(tries=0, next=0, state="", saw=False, revive=False, cut=0)
        return ""
    with _QLOCK:
        if any(i.get("conv") == w["conv"] for i in _q_load(s)):
            return ""  # a held message is about to go to it
    age = now - tail["at"]
    if k.get("cut") != tail["at"]:
        k["cut"] = tail["at"]
        k["mine"] = bool(k.get("saw") or k.get("revive") or k.get("tries") or age <= 180)
    if not k.get("mine"):
        k["state"] = ""
        return ""
    failed = act == "error" or bool(tail.get("failed"))
    if failed and _NO_SIGN_IN.search(_since_last_prompt(_pane(w["wid"]) or "")):
        told, k["state"] = k.get("state") == "sign-in", "sign-in"
        return "" if told else "sign-in"
    waits = KEEP_WAITS_FAILED if failed else KEEP_WAITS
    tries = k.get("tries", 0)
    if tries > len(waits):
        told, k["state"] = k.get("state") == "gave-up", "gave-up"
        return "" if told else "gave-up"
    k["state"] = "will"
    k["due"] = max(k.get("next", 0), tail["at"] + 45)
    if k["idle"] < 4 or now < k["due"]:
        return ""
    if not send_text(w["wid"], KEEP_TEXT).get("ok"):
        return ""
    k.update(tries=tries + 1, next=now + waits[min(tries, len(waits) - 1)], idle=0)
    return "continued"


def _open_note(s):
    return os.path.join(LIVE_DIR, f"{s}.open.json")


def revive(s):
    """After the tmux server or the box restarted: start this admin's session again and reopen the
    chats that were at work when it went down, each in its own window. Returns those chats."""
    try:
        with open(_open_note(s), encoding="utf-8") as f:
            working = [c for c in json.load(f).get("working", []) if os.path.exists(_transcript(c) or "/nonexistent")]
    except (OSError, ValueError):
        return []
    if not working:
        return []
    _ensure(s)
    time.sleep(2)
    if _tmux("has-session", "-t", s, timeout=6).returncode != 0:
        return []  # the tmux server is not back yet; the next look tries again
    have = {w["conv"] for w in _windows(s)} | {_sidecar(s)}
    for conv in working:
        if conv not in have:
            _open(s, conv, background=True)
        _KEEPER.setdefault(conv, {})["revive"] = True
    return working


def keeper_loop():
    noted = {}
    while True:
        time.sleep(10)
        try:
            live = set(_admin_sessions())
            for name in os.listdir(LIVE_DIR):
                s = name[:-len(".open.json")]
                if name.endswith(".open.json") and s.startswith("u-") and USER_RE.match(s[2:]) and s not in live:
                    back = revive(s)
                    if back:
                        _keeper_log(s, "", f"revived {len(back)} chats after a restart")
            for s in _admin_sessions():
                working = []
                for w in _windows(s):
                    if not w["conv"]:
                        continue
                    k = _KEEPER.setdefault(w["conv"], {})
                    did = keeper_step(s, w, k)
                    if k.get("saw") or k.get("state") == "will":
                        working.append(w["conv"])
                    if not did:
                        continue
                    name = _chat_name(w["conv"])
                    _keeper_log(s, w["conv"], f"{did} (try {k.get('tries', 0)}): {name}")
                    seen = w["active"] and _watching(s)
                    if did == "continued" and k.get("tries") == 1 and not seen:
                        notify(s, f"Picked up again: {name}", "It stopped mid-step. The console has restarted it.", w["conv"])
                    elif did == "gave-up":
                        notify(s, f"Stopped: {name}", f"It stopped {k.get('tries', 0)} times in a row and needs you.", w["conv"], "high", "high", "warning")
                    elif did == "sign-in":
                        notify(s, "Sign-in problem on the box", "Claude cannot sign in, so chats cannot run. It needs you.", w["conv"], "high", "high", "warning")
                if noted.get(s) != working:
                    with open(_open_note(s) + ".tmp", "w", encoding="utf-8") as f:
                        json.dump({"working": working}, f)
                    os.replace(_open_note(s) + ".tmp", _open_note(s))
                    noted[s] = working
        except Exception:  # noqa: BLE001
            pass


def _keeper_log(s, conv, what):
    try:
        with open(os.path.join(LIVE_DIR, "keeper.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {s} {conv} {what}\n")
    except OSError:
        pass


def new_conversation(s):
    """A fresh chat in its own window. The chat that was on screen is not stopped."""
    cur = _current(s)
    if cur and _unused(s, cur):
        return {"ok": True, "id": cur["conv"]}
    sid = str(uuid.uuid4())
    if not _show(s, sid):
        return {"ok": False, "error": "could not start a new chat"}
    return {"ok": True, "id": sid}


def resume(s, sid):
    """Show one of this admin's conversations: its window if it is running, a new window that
    resumes it if not. Another admin's conversation, or one running in another admin's session, is
    refused: two windows on one conversation would interleave both admins' messages."""
    if not re.fullmatch(r"[0-9a-fA-F-]{6,40}", sid or ""):
        return {"ok": False, "error": "bad id"}
    owner = _owner(sid)
    if owner.startswith("u-") and owner != s:
        return {"ok": False, "error": "that conversation belongs to another admin"}
    other = _live_elsewhere(s).get(sid)
    if other:
        return {"ok": False, "error": f"that conversation is open in {other[2:]}'s window"}
    if not any(w["conv"] == sid for w in _windows(s)) and not os.path.exists(_transcript(sid)):
        return {"ok": False, "error": "no such conversation"}
    if not _show(s, sid):
        return {"ok": False, "error": "could not open that chat"}
    return {"ok": True, "id": sid}


def status(s):
    health = "unknown"
    build = ""
    try:
        # nginx on loopback with the public Host header; the Cloudflare tunnel terminates TLS
        # in front of this box, so the local hop is plain HTTP.
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1/health/", headers={
            "Host": HEALTH_HOST, "X-Forwarded-Proto": "https"})
        with urllib.request.urlopen(req, timeout=6) as r:
            j = json.loads(r.read().decode())
            health = j.get("status", "unknown")
            build = j.get("build", "")
    except Exception:
        health = "unreachable"
    wins = _windows(s)
    cur = _current(s, wins)
    conv = (cur["conv"] if cur else "") or _sidecar(s)
    pane = _pane(cur["wid"] if cur else s)
    la = {"activity": _classify(pane), "doing": _last_line(pane)} if pane is not None else {"activity": "offline", "doing": ""}
    phrase, elapsed, step = _progress(pane) if la["activity"] == "working" else ("", None, "")
    others = [_live_activity(w["wid"]).get("activity") for w in wins if cur and w["wid"] != cur["wid"]]
    out = {
        "site": health, "build": build,
        "admin": s[2:],
        "live_id": conv,
        "title": _title(conv),
        "keeper": {"state": _KEEPER.get(conv, {}).get("state", ""), "tries": _KEEPER.get(conv, {}).get("tries", 0),
                   "in": max(0, int(_KEEPER.get(conv, {}).get("due", 0) - time.time()))},
        "push": bool(webpush) and bool(_subs(s)),
        "activity": la["activity"], "doing": la["doing"],
        "phrase": phrase, "elapsed": elapsed, "step": step,
        "session_up": bool(wins),
        "notice": "bypass" if _bypass_notice(pane) else "",
        "quiet": _quiet_seconds(s) if la["activity"] == "working" else 0,
        "queue": queue_list(s, conv),
        # The other chats still running in their own windows, so the page can say so.
        "background": {"working": others.count("working"), "needs_you": others.count("needs-you"),
                       "running": len(others)},
        "features": sorted(FEATURES),
    }
    if la["activity"] == "needs-you":
        out["permission"] = _permission_prompt(pane)
    return out


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # quiet
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, code, html):
        body = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # Deliberately no X-Frame-Options here: this same-origin, session-gated copy is meant
        # to be framed by the console. The public site still sends DENY.
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, TypeError):
            return {}

    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        q = parse_qs(urlparse(self.path).query)
        s = _user_session(self.headers)
        if not s:
            return self._send(403, {"error": "no console user"})
        try:
            _ensure(s)
            if path == "/status":
                if q.get("v"):
                    _SEEN[s] = time.time()
                return self._send(200, status(s))
            if path == "/push/key":
                return self._send(200, push_key())
            if path == "/conversations":
                return self._send(200, {"conversations": conversations(s)})
            if path == "/snapshot":
                return self._send(200, {"text": _pane(s, lines=int(q.get("n", ["40"])[0])) or ""})
            if path == "/deploys" and "versions" in FEATURES:
                return self._send(200, {"deploys": deploys()})
            if path == "/versions" and "versions" in FEATURES:
                return self._send(200, {"versions": versions()})
            if path == "/undo-status" and "versions" in FEATURES:
                return self._send(200, undo_status())
            if path == "/reply":
                return self._send(200, latest_reply(s))
            if path == "/queue":
                return self._send(200, {"queue": queue_list(s)})
            if path == "/messages":
                return self._send(200, chat(s, have=q.get("have", [""])[0]))
            if path == "/wait":
                _SEEN[s] = time.time()
                return self._send(200, wait(s, q.get("since", [""])[0]))
            if path == "/preview" and "preview" in FEATURES:
                try:
                    return self._send_html(200, preview())
                except Exception as exc:  # noqa: BLE001
                    return self._send_html(502, f"<p style='font:16px sans-serif;padding:20px'>"
                                                f"The site isn't reachable to preview right now.</p>")
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        # CSRF defence-in-depth: a cross-site HTML <form> can only send simple headers — never a
        # JSON content-type or a custom header. Require one, so a hostile page cannot drive the
        # control plane (type into a root-capable agent, approve its own permission prompt) even
        # if the nginx absent-Origin rule or the Strict-SameSite cookie ever regresses. The
        # console's own fetch() always sends both.
        ct = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ct != "application/json" and not self.headers.get("X-Requested-With") \
                and not self.headers.get("X-CSRFToken"):
            return self._send(403, {"error": "cross-site POST refused (missing non-simple header)"})
        s = _user_session(self.headers)
        if not s:
            return self._send(403, {"error": "no console user"})
        try:
            _ensure(s)
            if path == "/submit":
                body = self._body()
                return self._send(200, once(s, body.get("cid"), lambda: submit(s, body.get("text", ""), bool(body.get("now")))))
            if path == "/send":
                body = self._body()
                return self._send(200, once(s, body.get("cid"), lambda: send_text(s, body.get("text", ""))))
            if path == "/queue":
                body = self._body()
                return self._send(200, once(s, body.get("cid"), lambda: queue_add(s, body.get("text", ""))))
            if path == "/queue/send-now":
                return self._send(200, queue_send_now(s, self._body().get("id", "")))
            if path == "/queue/remove":
                return self._send(200, queue_remove(s, self._body().get("id", "")))
            if path == "/interrupt":
                return self._send(200, interrupt(s))
            if path == "/new":
                return self._send(200, new_conversation(s))
            if path == "/resume":
                return self._send(200, resume(s, self._body().get("id", "")))
            if path == "/undo" and "versions" in FEATURES:
                return self._send(200, start_undo(self._body().get("n", 1)))
            if path == "/dismiss":
                return self._send(200, dismiss(s, self._body().get("id", "")))
            if path == "/respond":
                return self._send(200, respond(s, self._body().get("decision", "")))
            if path == "/notice/accept":
                return self._send(200, accept_notice(s))
            if path == "/push/subscribe":
                body = self._body()
                return self._send(200, push_subscribe(s, body.get("subscription"), bool(body.get("quiet"))))
            if path == "/push/unsubscribe":
                return self._send(200, push_unsubscribe(s, self._body().get("endpoint", "")))
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})
        self._send(404, {"error": "not found"})


if __name__ == "__main__":
    threading.Thread(target=notifier_loop, daemon=True).start()
    threading.Thread(target=dispatcher_loop, daemon=True).start()
    if os.environ.get("CONSOLE_KEEPER", "1") != "0":
        threading.Thread(target=keeper_loop, daemon=True).start()
    if os.environ.get("CONSOLE_NAMES", "1") != "0":
        threading.Thread(target=namer_loop, daemon=True).start()
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
