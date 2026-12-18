#!/usr/bin/env python3
"""Control plane for a console: the operator's, or a site studio's (the same file serves each; what
differs between them is set in the service's environment by that console's bring-up).

Runs on the host as the agent account, beside the tmux backbone and the termd bridge. Django (in a
container) cannot see the host's tmux or ~/.claude, so this small service exposes what the
console needs — conversations, live activity, the deploy history — and drives the session
(send a message, start a fresh chat, resume an old one). nginx proxies /console-api/* here,
gated by the same Django session as everything else, and names the admin in X-Console-User.
Every endpoint below acts on that admin's own session `u-<name>`.

Each chat runs in its own tmux window of that session and keeps running when the admin looks at
another one (ADR 0006). The window on screen is the session's active window; opening a chat selects
its window, or starts one for it, and never stops the chat that was on screen.

Endpoints (all JSON):
  GET  /status              site health + which conversation is live + its activity
  GET  /conversations       every conversation: title, activity, snapshot, attention-sorted
  GET  /snapshot?key=<sid>  last lines of a conversation (live pane if active, else file)
  GET  /messages            the chat on screen as clean messages (?have=<stamp> answers `same`)
  GET  /wait?since=<stamp>  answers when the chat on screen changes, or after 15 seconds
  GET  /step?conv=&id=      the whole of one step of a chat: its command and output, its change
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
The operator's console has neither: it publishes no single site, so there is nothing to preview or undo.
Other settings a console's bring-up may give: CONSOLE_NTFY_ENV (where ntfy is configured, if it is),
CONSOLE_CHANGES_LOG (content changes to list with the commits), CONSOLE_MAX_LIVE, CONSOLE_NAMES.
"""
import datetime
import http.server
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import uuid
from urllib.parse import urlparse, parse_qs

HOME = os.path.expanduser("~")
SOCK = os.environ.get("TERM_TMUX_SOCKET", "claude")
CWD = os.environ.get("TERM_CWD", os.path.join(HOME, "site"))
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
PORT = int(os.environ.get("API_PORT", "7792"))
HEALTH_HOST = os.environ.get("HEALTH_HOST", "localhost")
APP = os.environ.get("APP_SLUG", "app")
FEATURES = {f.strip() for f in os.environ.get("CONSOLE_FEATURES", "").split(",") if f.strip()}
# What only one console does lives with that console, not here: CONSOLE_SITE_MODULE names a Python
# file of its own (root-owned, installed by its bring-up). It may define any of
#   status_extra(api, s, w, pane, out)   add to what /status answers for the chat on screen
#   tick(api, s, w)                      called for every chat's window about twice a second
#   sent(api, target, text)              called after a message has been typed into a chat
# `api` gives it everything in this file by name. Whatever goes wrong in it stays in it.
SITE_MODULE = os.environ.get("CONSOLE_SITE_MODULE", "")
_SITE = {"mod": None, "tried": False}


class _Api:
    def __getattr__(self, name):
        return globals()[name]


def _site(hook, *args):
    if not _SITE["tried"]:
        _SITE["tried"] = True
        if SITE_MODULE:
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location("console_site", SITE_MODULE)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _SITE["mod"] = mod
            except Exception:  # noqa: BLE001
                import traceback
                traceback.print_exc()
    fn = getattr(_SITE["mod"], hook, None)
    if fn is None:
        return None
    try:
        return fn(_Api(), *args)
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        return None


# A site whose agent also changes content through a verb of its own, not only by commits, lists those
# changes with the commits: CONSOLE_CHANGES_LOG=<kind>:<path of a .jsonl of {at, summary} rows>.
CHANGES_KIND, _, CHANGES_LOG = os.environ.get("CONSOLE_CHANGES_LOG", "").partition(":")
UNDO_CMD = shlex.split(os.environ.get("CONSOLE_UNDO_CMD", ""))

_PROJ = os.path.join(HOME, ".claude", "projects",
                     re.sub(r"[/.]", "-", CWD))

# --- activity classification ------------------------------------------------------------
# The screen is read where Claude Code draws its own status, never across everything on it: the
# agent's output can contain any words at all (it reads this file, for one), and words in output
# are not state. "esc to interrupt" counts only in the status area at the foot of the screen; an
# approval question counts only as the dialog Claude Code draws in place of its input box.
_RUN = re.compile(r"esc to interrupt|interrupt to (stop|halt)", re.I)
# Claude Code's own error lines: at the left edge, or straight after its result marker. The agent's
# own words are always indented, so an answer that talks about rate limits or API errors, or has a
# line that starts with those words, is not taken for a failed turn. (The first line of a command's
# output sits after the same marker, so output that begins with these words still reads as an
# error on screen; whether a turn failed is decided from the record, not from here.)
_ERR = re.compile(r"^(?:[ \t]*⎿[ \t]*)?(?:API Error\b|You'?re out of usage credits|Claude (?:AI )?usage limit reached|Credit balance is too low|"
                  r"Invalid API key|Please run /login|OAuth token (?:has )?expired)", re.I | re.M)
_DIALOG_HINT = re.compile(r"Esc to cancel|Enter to confirm|Tab to amend", re.I)
_DIALOG_YES = re.compile(r"^\s*❯\s*1\.\s*Yes\b")
# "Allow this read outside the working directories?" is what auto mode asks the first time a file
# tool reaches outside the work folder (tools/fixtures/claude-2.1.322-read-outside.txt).
_DIALOG_ASK = re.compile(r"^\s*(Do you want[^?]*\?|Would you like[^?]*\?|Allow this [^?]*\?|.*requires confirmation.*)\s*$", re.I)
_CHROME = re.compile(r"bypass permissions|shift\+tab|for shortcuts|auto-?accept|"
                     r"^\?|^/|esc to (cycle|undo)|tokens used|ctrl\+", re.I)


# Under its mode line Claude Code can draw more: while helper agents run, a list of them ("● main",
# a row for each, "↓ 2 more"). On 2026-12-17 that list, seven rows high, pushed the input box out of
# the last eight lines this file looked at, and a chat at work with helpers read as idle (ADR 0017).
# So nothing here is found by its distance from the foot of the screen: the input box is found by
# its shape, the status is the block straight under it, and the helpers' list is not the foot.
_PANEL_ROW = re.compile(r"^\s{2,}[●◯○◉◌↑↓]\s")


def _foot(text, n):
    lines = [l for l in (text or "").splitlines() if l.strip()]
    end = len(lines)
    while end and _PANEL_ROW.match(lines[end - 1]):
        end -= 1
    return lines[:end][-n:]


def _box(text):
    """Claude Code's input box: (the lines above it, the lines typed in it, the mode lines under
    it), or None when no input box is on screen (a dialog stands in its place).

    The box is the last two rules at the left edge with the prompt between them; nothing the agent
    prints starts at the left edge. Its mode lines are the block straight under it. Whatever is
    drawn after the next blank line, of any height, is not status."""
    lines = (text or "").splitlines()
    rules = [i for i, l in enumerate(lines) if l.startswith("────────")]
    if len(rules) < 2:
        return None
    top, bottom = rules[-2], rules[-1]
    inside = lines[top + 1:bottom]
    if not inside or not inside[0].lstrip().startswith("❯"):
        return None
    under = []
    for l in lines[bottom + 1:]:
        if l.strip():
            under.append(l)
        elif under:
            break
    return lines[:top], inside, under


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
    box = _box(text)
    if box:
        return box[2]
    foot = _foot(text, 8)
    for i in range(len(foot) - 1, -1, -1):
        if foot[i].lstrip().startswith("────"):
            return foot[i + 1:]
    return foot[-3:]


_SHELLS = re.compile(r"(?:^|·)\s*(\d+)\s+shells?\b")
_MORE = re.compile(r"^\s*[↑↓]\s*(\d+)\s+more\b")


def _helpers(text):
    """What is still running beside the chat's own turn, as Claude Code lists it around its mode
    line: {agents: helper agents at work, shells: commands left running in the background}. With
    the chat's own turn over these are why it is not finished, and nothing else on screen says so."""
    box = _box(text)
    if not box:
        return {"agents": 0, "shells": 0}
    agents = 0
    for l in (text or "").splitlines()[len(box[0]) + len(box[1]) + 2:]:
        more = _MORE.match(l)
        if more:
            agents += int(more.group(1))
        elif _PANEL_ROW.match(l) and l.split()[1:2] != ["main"] and l.split()[0] not in ("↑", "↓"):
            agents += 1
    sh = _SHELLS.search(box[2][0]) if box[2] else None
    return {"agents": agents, "shells": int(sh.group(1)) if sh else 0}


def _spinner_zone(text):
    """Where Claude Code draws its spinner: the four lines above the input box, no further. A
    spinner line higher up is an old one left on screen."""
    box = _box(text)
    return [l for l in box[0] if l.strip()][-4:] if box else _foot(text, 8)


def _classify(text):
    if _dialog(text):
        return "needs-you"
    # The spinner line starts at the left edge; the agent's own text is indented, so a line of
    # output that looks like a spinner is not one.
    if any(_RUN.search(l) for l in _status_area(text)) or \
            any(_SPIN.match(l) and "(" in l for l in _spinner_zone(text)):
        return "working"
    if _ERR.search(_since_last_prompt(text or "")):
        return "error"
    return "idle"


class _NoAnswer:
    """What _tmux gives back when tmux did not answer in time: a failure like any other."""
    returncode, stdout, stderr = 124, "", "tmux did not answer"


class TmuxSilent(Exception):
    """tmux did not answer when asked which windows there are. That is not "there are none": a
    request that needs to know fails (the page keeps what it sent and asks again) and a loop's look
    is given up, where taking it for "no window" opened a second agent on a chat that had one."""


def _tmux(*args, timeout=8):
    try:
        return subprocess.run(["tmux", "-L", SOCK, *args],
                              capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return _NoAnswer()


def _forever(loop):
    """Run one of this service's watching loops for as long as the service runs. A fault in one
    look (tmux slow to answer, a file gone) used to end its thread without a word: held messages
    then stayed held, or nothing was announced, until the service was next restarted."""
    def run():
        while True:
            try:
                loop()
            except Exception:  # noqa: BLE001
                import traceback
                traceback.print_exc()
            time.sleep(2)
    threading.Thread(target=run, daemon=True).start()


# --- one studio session per admin -----------------------------------------
# Every request names its admin in X-Console-User, set by nginx from Django's auth answer (a value
# sent by the browser is overwritten). Each admin has a tmux session `u-<name>` with its own
# conversation, queue and markers; nothing one admin does reaches another admin's session.
def _user_session(headers):
    key = (headers.get("X-Console-User") or "").strip()
    return "u-" + key if USER_RE.match(key) else None


_SESSIONS = []  # every session the tmux server held, as last listed


def _admin_sessions():
    r = _tmux("list-sessions", "-F", "#S", timeout=6)
    if r.returncode != 0:
        _SESSIONS[:] = []
        return []
    _SESSIONS[:] = r.stdout.split()
    return [s for s in _SESSIONS if s.startswith("u-") and USER_RE.match(s[2:])]


_HOOKED = {"at": 0.0}


def hook_primary():
    """Have tmux itself put the backbone's own session back the instant it closes, for as long as
    other sessions (the chats) are still there. keep_primary below does the same from outside, but
    a second or so late, and the backbone's script looks every five: about one time in six it would
    have found the session gone and ended every chat. The hook runs inside the server, at once.
    It does nothing when the server is being stopped (no session is left by then), so a deliberate
    stop still stops. Set again every minute: a new tmux server starts without it."""
    if not PRIMARY or not re.fullmatch(r"[A-Za-z0-9_-]+", PRIMARY) or time.time() - _HOOKED["at"] < 60:
        return
    _HOOKED["at"] = time.time()
    cmd = os.environ.get("TERM_PRIMARY_CMD") or "tail -f /dev/null"
    if not re.fullmatch(r"[A-Za-z0-9_./ -]+", cmd) or not re.fullmatch(r"[A-Za-z0-9_./-]+", CWD):
        return
    want = ("if-shell -F '#{&&:#{==:#{hook_session_name},%s},#{!=:#{server_sessions},0}}' "
            "'new-session -d -s %s -c %s -x 180 -y 45 \"%s\"'" % (PRIMARY, PRIMARY, CWD, cmd))
    _tmux("set-hook", "-g", "session-closed", want, timeout=6)


def keep_primary():
    """The backbone's own session holds nothing but the tmux server's place. When it goes (its one
    process ended by a careless `pkill tail`, or the session closed by hand) the backbone's script
    ends within five seconds and systemd then stops the server, with every chat in it. Seen gone
    while the server still holds chats, it is put back at once, so the script's next look finds it.
    Call after _admin_sessions(), whose listing it reads. True when it put the session back."""
    if not PRIMARY or not _SESSIONS or PRIMARY in _SESSIONS:
        return False
    cmd = os.environ.get("TERM_PRIMARY_CMD") or "tail -f /dev/null"
    r = _tmux("new-session", "-d", "-s", PRIMARY, "-c", CWD, "-x", "180", "-y", "45", cmd, timeout=10)
    if r.returncode != 0:
        return False
    _fix_size(PRIMARY + ":")
    _keeper_log("", "", "the backbone's own session had gone and was put back: every chat kept")
    return True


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
    _touch(_tmux("display-message", "-p", "-t", s + ":", "#{window_id}", timeout=6).stdout.strip(), 30)


def _fix_size(target):
    """Fixed size, never client-driven (see tmux-backbone.sh): set on the one window, not globally."""
    _tmux("set-window-option", "-t", target, "window-size", "manual")
    _tmux("resize-window", "-t", target, "-x", "180", "-y", "45")


# --- one window per chat (ADR 0006) -----------------------------------------------------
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
    if r.returncode == 124:
        raise TmuxSilent(s)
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


_CONV = re.compile(r"[0-9a-fA-F-]{6,40}")


def _named(s, conv="", wins=None):
    """Which chat a request is about: (its conversation id, its window or None). A page names the
    chat it is showing, and what it asks for or sends is about that chat wherever the session's
    screen has been turned since: by another device, another tab, or a tap that has not been
    answered yet. A request that names none (an older page, the terminal) means the chat on screen."""
    wins = _windows(s) if wins is None else wins
    cur = _current(s, wins)
    live = (cur["conv"] if cur else "") or _sidecar(s)
    if not conv or conv == live:
        return live, cur
    return conv, next((w for w in wins if w["conv"] == conv), None)


def _conv_arg(s, value):
    """A conversation id as a request gave it: "" for none, or one that is not a conversation id or
    is another admin's (the request is then about the chat on screen, as it always was)."""
    conv = str(value or "")
    if not _CONV.fullmatch(conv):
        return ""
    owner = _owner(conv)
    if owner.startswith("u-") and owner != s:
        return ""
    return conv


def _owner(sid):
    """The session that started a conversation; "" (or a non-admin session name) for
    conversations with no owner on record, which every admin can still see and resume."""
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


# --- what the agent says between its steps -------------------------------------------------
# Claude Code writes an answer into the record when a turn ends, and its steps as they are taken. The
# words it says in between ("Three reviewers are reading the code; meanwhile I am measuring...") are
# drawn on its screen and written nowhere: on 2026-12-18 a two-hour turn held one such text in its
# record and 216 steps, so the page showed steps and silence. They are read from the screen here:
# a block that begins "● " at the left edge and is not a tool call is the agent's own words, and
# one that is followed by its next step is complete. Complete ones are kept beside the chat
# (live/notes/<conversation>.json) and sent with its messages; the one still being written is in
# /status as `note`. CONSOLE_NOTES=0 turns this off.
NOTES = os.environ.get("CONSOLE_NOTES", "1") != "0"
NOTES_DIR = os.path.join(LIVE_DIR, "notes")
_NOTE_HEAD = re.compile(r"^● (?![A-Z][A-Za-z]*\()(\S.*)$")
_STEP_HEAD = re.compile(r"^(?:● |  )[A-Z][A-Za-z]*\(")  # a tool call: with its bullet, or (while it runs) without
# Lines Claude Code draws with the same bullet that are its own notices, not the agent's words.
_NOT_WORDS = re.compile(r"\(ctrl\+o|\(↓ to manage|^● (?:Agent|Background command|Task|Monitor|Workflow) \"|^● \d+ background ")
_LIST_ITEM = re.compile(r"^(?:[-•*] |\d+[.)] |\s{2,}\S|\||```)")
_NOTES_LOCK = threading.Lock()
_NOTES_MEM = {}   # conversation -> [{at, text, k}] as kept on disk
_NOTE_LIVE = {}   # window -> (key of the block now being written, when it was first seen)


def _note_key(text):
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())[:80]


def _unwrap(block):
    """The lines of one block as the screen drew them (wrapped at its width) put back into
    paragraphs. A blank line parts paragraphs; a list item, a table row or an indented line keeps
    its own line."""
    out, para = [], []
    for line in block + [""]:
        if not line.strip():
            if para:
                out.append(" ".join(para))
                para = []
            if out and out[-1] != "":
                out.append("")
            continue
        if _LIST_ITEM.match(line):
            if para:
                out.append(" ".join(para))
                para = []
            out.append(line.rstrip())
        else:
            para.append(line.strip())
    return "\n".join(out).strip()


def _screen_notes(text):
    """The agent's own words on its screen since the last request, oldest first: [(text, settled)].
    `settled` when its next step follows it on screen; the last one, with nothing after it, is
    still being written (or is the answer that ends the turn, which the record will hold)."""
    lines = _since_last_prompt(text or "").splitlines()
    out, i = [], 0

    def more(l):
        return l.startswith("  ") and not _STEP_HEAD.match(l) and not l.lstrip().startswith("⎿")

    while i < len(lines):
        m = _NOTE_HEAD.match(lines[i])
        if not m or _NOT_WORDS.search(lines[i]):
            i += 1
            continue
        block, j = [m.group(1)], i + 1
        while j < len(lines):
            if lines[j].strip():
                if not more(lines[j]):
                    break
                block.append(lines[j][2:])
                j += 1
                continue
            k = j
            while k < len(lines) and not lines[k].strip():
                k += 1
            if k < len(lines) and more(lines[k]):
                block.append("")
                j = k
                continue
            break
        k = j
        while k < len(lines) and not lines[k].strip():
            k += 1
        settled = k < len(lines) and (lines[k].startswith("● ") or bool(_STEP_HEAD.match(lines[k])))
        # A long note is drawn as a short version of itself, marked as one: the mark is not its words.
        said = re.sub(r"\s*· summary\s*$", "", _unwrap(block))
        if len(_note_key(said)) >= 8:
            out.append((said, settled))
        i = j
    return out


def _notes_file(conv):
    return os.path.join(NOTES_DIR, conv + ".json")


def _notes(conv):
    """The notes kept for a conversation (call with _NOTES_LOCK held)."""
    got = _NOTES_MEM.get(conv)
    if got is None:
        try:
            with open(_notes_file(conv), encoding="utf-8") as f:
                got = [n for n in json.load(f) if isinstance(n, dict) and n.get("text") and n.get("k")]
        except (OSError, ValueError):
            got = []
        if len(_NOTES_MEM) > 48:
            _NOTES_MEM.clear()
        _NOTES_MEM[conv] = got
    return got


def notes_step(w, pane=None, now=None):
    """One look at one chat's screen for words the agent has finished saying. Returns how many were
    kept. `pane` is its screen with some of what has scrolled off it."""
    conv, wid = w.get("conv"), w["wid"]
    if not NOTES or not _transcript(conv):
        return 0
    now = time.time() if now is None else now
    if pane is None:
        r = _tmux("capture-pane", "-p", "-t", wid, "-S", "-90", timeout=6)
        if r.returncode != 0:
            return 0
        pane = r.stdout
    found = _screen_notes(pane)
    live = _NOTE_LIVE.get(wid)
    kept = 0
    with _NOTES_LOCK:
        have = _notes(conv)
        recent = {n["k"] for n in have if now - n["at"] < 7200}
        for n, (said, settled) in enumerate(found):
            k = _note_key(said)
            if not settled:
                if not live or not k.startswith(live[0][:12]):
                    if len(_NOTE_LIVE) > 64:
                        _NOTE_LIVE.clear()
                    _NOTE_LIVE[wid] = live = (k, now)
                continue
            if k in recent:
                continue
            # When it was first seen being written, if that was watched; else now, in screen order.
            at = live[1] if live and k.startswith(live[0][:12]) else now - (len(found) - n) * 0.01
            have.append({"at": round(at, 2), "text": said[:6000], "k": k})
            recent.add(k)
            kept += 1
        if kept:
            del have[:-300]
            try:
                os.makedirs(NOTES_DIR, exist_ok=True)
                with open(_notes_file(conv) + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(have, f)
                os.replace(_notes_file(conv) + ".tmp", _notes_file(conv))
            except OSError:
                pass
    return kept


def _notes_between(conv, since, until, said):
    """The kept notes of a conversation written from `since` up to `until` (epoch seconds; None for
    no end), less any the record holds as a message of its own (`said`: those messages' keys)."""
    if not NOTES:
        return []
    with _NOTES_LOCK:
        have = list(_notes(conv))
    return [n for n in have if n["at"] >= since and (until is None or n["at"] < until)
            and not any(n["k"][:50] == k[:50] for k in said)]


def _live_note(pane):
    """What the agent is saying right now: the last of its words on screen, with no step after it."""
    if not NOTES:
        return ""
    found = _screen_notes(pane or "")
    return found[-1][0][:1500] if found and not found[-1][1] else ""


def _last_line(text):
    box = _box(text)
    lines = [l.rstrip() for l in (box[0] if box else text.splitlines())]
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


# --- a second opinion on "idle" ----------------------------------------------------------
# Reading the screen is reading somebody else's drawing, and the drawing changes: a new Claude Code,
# a list nobody had seen (ADR 0017). So "idle" from the screen is checked against two things that
# do not depend on how the screen is laid out (ADR 0018). tmux knows when a window last wrote
# anything, and Claude Code redraws its spinner and timer every second for as long as a turn runs;
# a finished or cut off chat writes nothing. And the chat's record knows whether its last request
# has a finished answer. A window seen being written to, look after look, for MOVING_FOR seconds,
# under a request with no finished answer, is a chat at work whatever its screen seems to say: it
# reads as working, nothing is typed into it, and once that has lasted the screen that was misread
# is kept in live/misread/ to make a fixture from.
# One write is not work. tmux also counts a window as written to when it is put on screen or
# opened, and Claude Code draws for some seconds when it starts: what this service did to a window
# itself (_touch) is not counted, and a single write, or a few seconds of them, never is.
MOVING = 4       # seconds since a window last wrote, within which it is still being written to
MOVING_FOR = 8   # seconds it must have been written to, look after look, to be a chat at work
MISREAD_FOR = 20  # and for this long before its screen is kept as one the reader got wrong
_WRITES = {}     # window id -> {first, last: when it wrote, as tmux tells it; seen: when last looked at}
_TOUCHED = {}    # window id -> until when what tmux says of it is this service's own doing
_MISREAD = {}
# And the other way round: a chat at work writes its screen every second (its timer ticks). One whose
# screen reads working and has not been written for this long is not working: its agent has frozen
# (the page says so, then the keeper starts it again), or the reading is wrong and it has finished.
STUCK = 45           # seconds unwritten before the page says so
STUCK_RESTART = 180  # and before its agent is started again
STUCK_WATCHED = 20   # seconds the keeper itself must have watched it not move (a clock set forward is not a freeze)
STUCK_HOLD = 600     # seconds between two restarts of one chat
STUCK_TRIES = 3      # times in one turn, after which it is the admin's
_STAMPS = {}         # window id -> (when tmux last said it was written to by its agent, when that was read)
_TOUCH_FROM = {}     # window id -> when this service last touched it
_NO_HELPERS = {"agents": 0, "shells": 0}


def _touch(wid, secs=1.5):
    """This service has just put a window on screen (or, with more seconds, started an agent in
    it): what tmux reports of it until then is not the agent at work."""
    if wid:
        _TOUCH_FROM[wid], _TOUCHED[wid] = time.time(), time.time() + secs
        _WRITES.pop(wid, None)
        if secs > 2:
            _STAMPS.pop(wid, None)  # a new agent in the window: what the last one wrote is no measure of it


def _writing(target):
    """(for how many seconds this chat's window has been seen being written to without a break,
    seconds since it last wrote, its conversation id)."""
    r = _tmux("display-message", "-p", "-t", target, "#{window_id}\t#{window_activity}\t#{@conv}", timeout=6)
    wid, at, conv = (r.stdout.rstrip("\n").split("\t") + ["", "", ""])[:3]
    if r.returncode != 0 or not at.isdigit():
        return 0.0, 1e9, conv
    at, now = int(at), time.time()
    quiet = now - at
    if quiet > MOVING or at <= _TOUCHED.get(wid, 0):
        _WRITES.pop(wid, None)
        return 0.0, quiet, conv
    w = _WRITES.get(wid)
    if not w or now - w["seen"] > 30:
        if len(_WRITES) > 64:
            _WRITES.clear()
        w = _WRITES[wid] = {"first": at, "last": at, "seen": now}
    w["last"], w["seen"] = max(w["last"], at), now
    return float(w["last"] - w["first"]), quiet, conv


def _agent_quiet(wid):
    """Seconds since this window's agent last wrote to it. tmux also stamps a window when it is put
    on screen: a stamp from the moment this service did that is not the agent's, and says nothing.
    (Counted as the agent's, it put off a cut off chat's "Continue" every time the chat was opened.)"""
    r = _tmux("display-message", "-p", "-t", wid, "#{window_activity}", timeout=6)
    at = r.stdout.strip()
    if r.returncode != 0 or not at.isdigit():
        return 0.0  # tmux cannot say: nothing is done to a chat on evidence that is missing
    if _TOUCH_FROM.get(wid, 1e18) - 1 <= int(at) <= _TOUCHED.get(wid, 0):
        return 1e9
    return max(0.0, time.time() - int(at))


def _still(target):
    """(seconds since this chat's agent last wrote to its window, the conversation id, tmux's stamp
    of that write). 0 seconds when tmux cannot say: nothing is done to a chat on evidence that is
    missing. tmux stamps a window when it is put on screen as well: a stamp from the moment this
    service did that is not the agent's, and the one read before it stands."""
    r = _tmux("display-message", "-p", "-t", target, "#{window_id}\t#{window_activity}\t#{@conv}", timeout=6)
    wid, at, conv = (r.stdout.rstrip("\n").split("\t") + ["", "", ""])[:3]
    if r.returncode != 0 or not at.isdigit():
        return 0.0, conv, 0
    at, now = int(at), time.time()
    if _TOUCH_FROM.get(wid, 1e18) - 1 <= at <= _TOUCHED.get(wid, 0):
        was = _STAMPS.get(wid)
        if was and now - was[1] < 15:
            at = was[0]
    if len(_STAMPS) > 64:
        _STAMPS.clear()
    _STAMPS[wid] = (at, now)
    return max(0.0, now - at), conv, at


def _open_tail(conv):
    """Whether a chat's record ends on a request still being answered: no finished answer, not
    stopped by the admin, and not ended by an error (that turn is over, and the keeper's to retry)."""
    path = _transcript(conv)
    if not path:
        return False
    with _READ_LOCK:
        r = _reader(path)
        return bool(r and r["tail"]["open"] and not r["tail"]["stopped"] and not r["tail"].get("failed"))


def _note_misread(conv, pane, what="screen read as idle while the chat worked", folder="misread"):
    """Keep a screen that read as idle while its chat worked, or as working while nothing moved (one
    per chat per ten minutes, the newest twenty), so the reading can be fixed from the real thing."""
    now = time.time()
    if now - _MISREAD.get((conv, folder), 0) < 600:
        return
    _MISREAD[(conv, folder)] = now
    try:
        where = os.path.join(LIVE_DIR, folder)
        os.makedirs(where, exist_ok=True)
        with open(os.path.join(where, time.strftime("%Y%m%dT%H%M%S") + "-" + (conv or "none")[:8] + ".txt"), "w", encoding="utf-8") as f:
            f.write(pane)
        for old in sorted(os.listdir(where))[:-20]:
            os.remove(os.path.join(where, old))
        _keeper_log("", conv, what + "; kept in live/" + folder + "/")
    except OSError:
        pass


def _read(target, pane):
    """What one chat is doing, from its screen and the second opinion above: {activity, doing,
    helpers}, `by: "writes"` when it is the second opinion that says it is working, and `still:
    seconds` (with tmux's `stamp` of its last write) when its screen reads working and has not moved.
    `target` is its window (or a session, for the chat on screen)."""
    if pane is None:
        return {"activity": "offline", "doing": "", "helpers": dict(_NO_HELPERS)}
    out = {"activity": _classify(pane), "doing": _last_line(pane), "helpers": _helpers(pane)}
    if out["activity"] in ("idle", "error"):
        span, _, conv = _writing(target)
        if span >= MOVING_FOR and _open_tail(conv):
            out.update(activity="working", by="writes")
            if span >= MISREAD_FOR:
                _note_misread(conv, pane)
    elif out["activity"] == "working":
        still, conv, stamp = _still(target)
        if still >= STUCK:
            if _open_tail(conv):
                out.update(still=int(still), stamp=stamp)
                if not _box(pane):
                    out["unread"] = True  # no input box: it may be asking something this service cannot read
            else:
                out.update(activity="idle", by="still")
                _note_misread(conv, pane, "screen read as working after the chat had finished")
    return out


def _live_activity(s):
    return _read(s, _pane(s))


def _agents(la):
    """How many helper agents a chat has at work, from what _read answered for it."""
    return (la.get("helpers") or {}).get("agents", 0)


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
        st = {"out": [], "asked": part is last, "steps": {}, "off": 0, "tail": {"open": False, "stopped": False, "at": 0}}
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
            d["at"] = st["tail"]["at"]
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
             "--model", os.environ.get("CC_MODEL", "claude-fable-5-2"), "--effort", "low", "--tools", "",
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
    with _QLOCK:
        held = [i.get("conv") for i in _q_load(s)]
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
                      and not _dismissed(sid, _digest(path, mtime).get("at")))
        out.append({
            "id": sid,
            "title": _title(sid) or title,
            "unfinished": unfinished,
            "preview": (act["doing"] if act and act["activity"] == "working" and act["doing"] else preview)[:120],
            "activity": act["activity"] if act else "idle",
            "helpers": _agents(act) if act else 0,
            "stuck": act.get("still", 0) if act else 0,
            "queued": held.count(sid),  # messages waiting for it: the list says so, whichever chat is open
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
    if not CHANGES_LOG:
        return out
    try:
        with open(CHANGES_LOG, encoding="utf-8") as f:
            for line in f.readlines()[-30:]:
                try:
                    o = json.loads(line)
                    out.append({"at": int(o.get("at", 0)), "summary": o.get("summary", ""), "kind": CHANGES_KIND})
                except (ValueError, TypeError, AttributeError):
                    continue
    except OSError:
        pass
    out.sort(key=lambda o: -o["at"])
    return out[:30]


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


def _site_health():
    """(how the site says it is, the build it serves), asked of the site itself."""
    try:
        # nginx on loopback with the public Host header; the Cloudflare tunnel terminates TLS
        # in front of this box, so the local hop is plain HTTP.
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1/health/", headers={
            "Host": HEALTH_HOST, "X-Forwarded-Proto": "https"})
        with urllib.request.urlopen(req, timeout=6) as r:
            j = json.loads(r.read().decode())
        return _health_word(j), j.get("build", "")
    except Exception:  # noqa: BLE001
        return "unreachable", ""


def _live_sha():
    build = _site_health()[1]
    return build[len("build-"):] if build.startswith("build-") else build


def versions():
    """Published versions newest-first, marking whichever is actually live (after an undo the
    live build is an earlier publish, not the newest row). `back` is how many publishes before
    the live one a row is: what Restore asks for. A row newer than the live one has none: `undo`
    only goes back. When the site cannot say what it serves, the newest row stands for it, the
    same rule start_undo uses."""
    live = _live_sha()
    out = [{"sha": o.get("sha", ""), "summary": o.get("summary", ""), "at": o.get("at", 0)}
           for o in _publish_seq()]
    out.reverse()
    cur = next((i for i, e in enumerate(out) if live and e["sha"] == live), 0)
    for i, e in enumerate(out):
        e["current"] = i == cur
        e["back"] = max(0, i - cur)
    return out


def start_undo(n):
    """Kick off `site undo` in the background (a rebuild outlasts the proxy timeout) and
    return the build it will land on, so the console can poll until it's live."""
    if "versions" not in FEATURES or not UNDO_CMD:
        return {"ok": False, "error": "this console has no versions to put back"}
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 0
    if n < 1:
        # Never guessed at: a page that asked for "0 back" once had the newest version, the live
        # one, rolled away.
        return {"ok": False, "error": "that is the version that is live"}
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
NTFY_ENV = os.environ.get("CONSOLE_NTFY_ENV", "")
NTFY_MIN = os.environ.get("CONSOLE_NTFY_MIN", "")
CONSOLE_URL = f"https://{HEALTH_HOST}/studio/console/"


def _ntfy_cfg():
    d = {}
    try:
        for line in open(NTFY_ENV) if NTFY_ENV else ():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip()
    except OSError:
        pass
    return d


def _notify_owner(title, message, priority="default", tags=""):
    """Say it on the ntfy channel named in CONSOLE_NTFY_ENV: NTFY_URL with NTFY_TOPIC, or NTFY_URL
    alone when it is the topic's whole address. With CONSOLE_NTFY_MIN=high only what needs the
    owner goes there; the rest is for Web Push."""
    c = _ntfy_cfg()
    url = c.get("NTFY_URL", "").strip("'\"").rstrip("/")
    topic = c.get("NTFY_TOPIC", "").strip("'\"")
    token = c.get("NTFY_TOKEN", "").strip("'\"")
    if not url or (NTFY_MIN == "high" and priority not in ("high", "urgent")):
        return
    try:
        import urllib.request
        req = urllib.request.Request(
            url + ("/" + topic if topic else ""), data=message.encode("utf-8"),
            headers={"Title": title.encode("ascii", "replace").decode(), "Priority": priority, "Tags": tags, "Click": CONSOLE_URL})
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
        except FileNotFoundError:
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


def _watching(s, conv=None):
    """Whether a page has this admin's console in view now; with `conv`, whether one is showing
    that chat."""
    return time.time() - _SEEN.get(s if conv is None else (s, conv), 0) < 12


def _saw(s, conv=""):
    """A page is in view, showing this chat (the chat on screen when it names none)."""
    now = time.time()
    if len(_SEEN) > 200:
        for k in [k for k, at in _SEEN.items() if now - at > 60]:
            del _SEEN[k]
    _SEEN[s] = _SEEN[(s, conv or _live_key(s))] = now


def notify(s, title, message, conv="", urgency="normal", priority="default", tags="", relay=True):
    """Tell the admin something happened in a chat: on their phone or browser by Web Push, and by
    ntfy where that is set up (`relay` is off for word that already went there by its own road).
    `conv` lets a tap on the notification open that chat."""
    if relay:
        _notify_owner(title, message, priority, tags)
    if not webpush:
        return
    gone = []
    for sub in _subs(s):
        try:
            sent = _push_send(sub, {"title": title, "body": message, "tag": conv or "console", "chat": conv, "url": CONSOLE_URL}, urgency)
        except Exception:  # noqa: BLE001  (a keys file that cannot be read: said in the journal, the look goes on)
            import traceback
            traceback.print_exc()
            return
        if sent == "gone":
            gone.append(sub["endpoint"])
    if gone:
        with _PUSH_LOCK:
            _subs_save(s, [x for x in _subs(s) if x["endpoint"] not in gone])


def _chat_name(conv):
    path = _transcript(conv)
    return _title(conv) or (_title_and_preview(path)[0] if path and os.path.exists(path) else "New chat")


IDLE_STABLE = 2  # polls of continuous idle after working before we call a turn "finished"
NOTIFY_EVERY = 5  # seconds between the notifier's looks: a question is said within this, "Done" within two or three of it


def notifier_step(st, act, key=""):
    """Pure transition. `st` is {saw_working, notified, idle_streak, asked}; returns (st, note)
    where note is (title, message, priority, tags) or None. A question is announced when it
    appears, whatever came before it: a helper agent can ask long after the chat's own turn ended.
    `key` names the question on screen: one that follows straight after another is a new question.
    The rest fire once on the edge out of 'working', and only after a short stable spell, so
    console back-and-forth and pauses between steps don't ping. Kept pure so the transition can be
    proven without the live session."""
    if act == "needs-you":
        if st.get("asked") == (key or True):
            return st, None
        st.update(asked=key or True, notified=True, idle_streak=0)
        return st, ("Needs you", "It is waiting for an answer.", "high", "raising_hand")
    st["asked"] = False
    if act == "working":
        st.update(saw_working=True, notified=False, idle_streak=0)
        return st, None
    if not st["saw_working"] or st["notified"]:
        st["idle_streak"] = st["idle_streak"] + 1 if act == "idle" else 0
        return st, None
    if act == "error":
        st.update(notified=True, saw_working=False)
        return st, ("Stuck", "It hit an error. The console will try it again.", "default", "warning")
    if act == "idle":
        st["idle_streak"] += 1
        if st["idle_streak"] >= IDLE_STABLE:
            st.update(notified=True, saw_working=False)
            return st, ("Done", "It finished and is waiting for you.", "default", "white_check_mark")
    return st, None


def _ask_words(a):
    """A question in one line, for a notification."""
    if not a:
        return "It is waiting for an answer."
    who = f"Its {a['who']} helper" if a["who"] else "It"
    said = f"{who} wants your OK" + (f": {a['why'] or a['what']}" if a["why"] or a["what"] else "") + "."
    if not a["approve"]:
        return f"{who} is asking a question. Answer it in the terminal view."
    wait = a["limit"] if a["limit"] is not None else ASK_WAIT
    return said + (f" The answer becomes no in {max(1, round(wait / 60))} min and the chat carries on." if wait else "")


def latest_reply(s, conv=""):
    """The assistant's most recent message text from the live conversation, for reading aloud.
    Comes from the transcript (clean prose) rather than the terminal (TUI chrome). Returns a
    stable id so the browser can tell a new reply from one it has already spoken."""
    import hashlib

    # The live conversation's transcript (see _newest_transcript): a fresh chat reads as empty
    # rather than speaking the previous chat's last reply.
    path = _transcript(conv) if conv else _newest_transcript(s)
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


# The rows Claude Code writes as the user's that are its own bookkeeping, by the tag they open with
# (every one found in this box's records on 2026-12-18). A message of the admin's own that merely
# begins with "/" (a path) or "<" (a piece of a page) is the admin's, and is shown.
_WRAPPER = re.compile(r"<(?:task-notification|command-(?:name|message|args)|local-command-[a-z]+|system-reminder|"
                      r"bash-(?:input|stdout|stderr)|user-prompt-submit-hook|[a-z]+(?:-[a-z]+)*-hook)\b")


def _clean_user(text):
    text = (text or "").strip()
    # hide the wrappers Claude Code injects (command markers, caveats, tool bookkeeping).
    if not text or _WRAPPER.match(text) or text.startswith(("Caveat:", "[Request interrupted")):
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


def _one_line(text, n=160):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


# A command that came with no description is said by what it ran, never by its text. Programs whose
# first argument says what was done ("git status" rather than "git"), and their options that take a
# value; words that only start another program, and theirs; words that run nothing worth naming; and
# programs that only look or pass text along, named when a command ran nothing else.
_SUBCOMMANDS = {"git", "docker", "dokku", "systemctl", "apt", "apt-get", "npm", "pip", "pip3", "chatwork",
                "tmux", "cargo", "go", "gh", "kubectl", "virsh"}
_SUB_VALUES = {"git": {"-C", "-c", "--git-dir", "--work-tree"}, "tmux": {"-L", "-S", "-f"}, "docker": {"-H", "--context"},
               "kubectl": {"-n", "--namespace", "--context"}, "npm": {"--prefix"}}
_WRAPPERS = {"sudo": {"-u", "-g", "-C", "-h", "-p", "-U"}, "env": {"-u", "-C"}, "time": set(), "nohup": set(), "exec": set(),
             "command": set(), "timeout": {"-s", "-k"}, "nice": {"-n"}, "xargs": {"-a", "-I", "-n", "-P", "-d", "-L", "-E"},
             "then": set(), "do": set(), "else": set(), "elif": set(), "!": set()}
_SILENT = {"cd", "echo", "printf", "true", "false", "set", "export", "source", ".", "if", "for", "while", "until", "fi", "done",
           "[", "[[", "{", "}", "q", "exit", "return", "local", "read", "wait", "sleep", "test", "break", "continue", "case",
           "esac", "in", "function", "select", "unset", "shift", "trap", ":"}
_LOOKS = {"ls", "cat", "head", "tail", "grep", "rg", "wc", "find", "sort", "cut", "awk", "stat", "file", "tree", "jq",
          "diff", "uniq", "tr", "less", "column", "nl", "basename", "dirname", "seq", "date", "which", "readlink",
          "realpath", "sed", "git status", "git log", "git show", "git diff", "git rev-parse", "git ls-files"}
_CHANGES = {"find": ("-delete", "-exec", "-execdir"), "sort": ("-o",), "awk": ("inplace",), "date": ("-s", "--set")}
_SCRIPTS = {"python": "a Python script", "python3": "a Python script", "node": "a Node script", "bash": "a shell script",
            "sh": "a shell script"}
_HEREDOC = re.compile(r"<<-?\s{0,8}['\"]?(\w{1,40})")
_REDIRECT = re.compile(r"\d{0,2}>>?\s{0,8}&?[^\s;|&()]{0,400}|<{1,3}\s{0,8}[^\s;|&()]{0,400}")
_TO_A_FILE = re.compile(r"(?<![0-9&>])>>?\s{0,8}(?![&>]|/dev/)[^\s;|&()]")


def _say_command(command):
    """What a command with no description of its own did, in a line that is not the command: what
    it ran, in order ("Ran git commit and git push"), or that it only looked. Only its first 6,000
    characters are read, a line at a time: the line is a label and a huge command must not hold up
    the reading of a record."""
    lines, until = [], ""
    for line in (command or "")[:6000].replace("\\\n", " ").split("\n"):
        if until:
            until = "" if line.strip() == until else until
            continue
        m = _HEREDOC.search(line)
        if m:
            until = m.group(1)
        lines.append(line[:m.start()] + " " + line[m.end():] if m else line)
    body = re.sub(r"'[^'\n]{0,2000}'|\"(?:[^\"\\\n]|\\.){0,2000}\"", " q ", "\n".join(lines))
    wrote = bool(_TO_A_FILE.search(body))
    body = _REDIRECT.sub(" ", body)
    ran, looked = [], False
    for part in re.split(r"&&|\|\||[;|\n&]|\$\(|`", body):
        words = [w.strip("()") for w in part.split() if not re.fullmatch(r"[A-Za-z_]\w{0,60}=\S{0,400}", w)]
        words = [w for w in words if w]
        while words and os.path.basename(words[0]) in _WRAPPERS:
            takes = _WRAPPERS[os.path.basename(words[0])]
            words = words[1:]
            while words and (words[0].startswith("-") or re.fullmatch(r"\d+[smhd]?|q", words[0])):
                words = words[2:] if words[0] in takes else words[1:]
        if not words or words[0] in _SILENT or len(words[0]) > 80 or not re.fullmatch(r"[\w./+~-]+", words[0]) \
                or not any(ch.isalpha() for ch in words[0]):
            continue
        prog = os.path.basename(words[0])
        said, rest = prog, words[1:]
        if prog in _SUBCOMMANDS:
            takes, sub = _SUB_VALUES.get(prog, ()), ""
            while rest and not sub:
                if rest[0] in takes:
                    rest = rest[2:]
                elif rest[0].startswith("-") or not re.fullmatch(r"[a-z][\w:-]{0,40}", rest[0]):
                    rest = rest[1:]
                else:
                    sub = rest[0]
            said = (prog + " " + sub).strip()
        changes = (prog == "sed" and any(re.fullmatch(r"-\w{0,6}i\w{0,6}|--in-place\S{0,20}", w) for w in rest)) \
            or any(w in _CHANGES.get(prog, ()) for w in rest)
        if said in _LOOKS and not changes:
            looked = True
            continue
        said = _SCRIPTS.get(prog, said)
        if said not in ran:
            ran.append(said)
    if not ran:
        return "Wrote a file" if wrote else "Looked through files" if looked else "Ran a command"
    more = len(ran) - 2
    if more > 1:
        return "Ran " + ", ".join(ran[:2]) + " and " + str(more) + " more"
    return "Ran " + (ran[0] if len(ran) == 1 else ", ".join(ran[:-1]) + " and " + ran[-1])


def _tool_card(p):
    """One step, said in a line of plain words: what was done and to what, never the code that did
    it. `tool` is the kind of step (the page's icon), `id` what the page asks /step for to show the
    whole of it: the command and its output, the change line by line."""
    name = str(p.get("name") or "")
    inp = p.get("input") if isinstance(p.get("input"), dict) else {}
    base = lambda k: os.path.basename(str(inp.get(k, "") or "").rstrip("/")) or "a file"
    said = lambda k: _one_line(str(inp.get(k, "") or ""), 70)
    tool, label = "dot", ""
    if name in ("Edit", "MultiEdit"):
        tool, label = "edit", "Edited " + base("file_path")
    elif name == "Write":
        tool, label = "edit", "Wrote " + base("file_path")
    elif name == "NotebookEdit":
        tool, label = "edit", "Edited " + base("notebook_path")
    elif name == "Read":
        tool, label = "read", "Read " + base("file_path")
    elif name == "Grep":
        tool = "find"
        label = "Searched for “" + said("pattern") + "”" + (" in " + base("path") if inp.get("path") else "")
    elif name == "Glob":
        tool, label = "find", "Looked for files named “" + said("pattern") + "”"
    elif name == "TodoWrite":
        label = "Updated the plan"
    elif name == "Bash":
        tool = "cmd"
        label = _one_line(str(inp.get("description", "") or "")) or _say_command(str(inp.get("command", "") or ""))
    elif name in ("Agent", "Task"):
        tool, label = "agent", "Helper: " + (said("description") or "a piece of the work")
    elif name == "SendMessage":
        tool, label = "agent", "Message to a helper" + (": " + said("summary") if inp.get("summary") else "")
    elif name == "WebFetch":
        tool, label = "web", "Read " + (re.sub(r"^\w+://|/.*$", "", str(inp.get("url", "") or ""))[:80] or "a web page")
    elif name == "WebSearch":
        tool, label = "web", "Searched the web for “" + said("query") + "”"
    elif name == "Skill":
        label = "Used the " + (said("skill") or "a") + " skill"
    elif name in ("ToolSearch", "ListAgents", "TaskStop", "ScheduleWakeup", "AskUserQuestion"):
        label = {"ToolSearch": "Looked up a tool", "ListAgents": "Listed the helpers", "TaskStop": "Stopped a background job",
                 "ScheduleWakeup": "Set a time to carry on", "AskUserQuestion": "Asked you a question"}[name]
    elif name.startswith("mcp__"):
        label = "Used " + " · ".join(x.replace("_", " ") for x in name.split("__")[1:][::-1])
    else:
        label = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).capitalize() or "A step"
    card = {"label": label, "tool": tool}
    if p.get("id"):
        card["id"] = str(p["id"])
    return card


# --- the whole of one step (ADR 0025) ---------------------------------------------------
# The chat says each step in a line. The page asks here for the rest when the line is tapped: the
# command and what it printed, a change line by line, what a helper was asked and answered. It is
# read from the two rows of the record the reader noted, not from a copy held in memory.
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_STEP_CUT = 30000  # characters of one text sent to the page
_DIFF_CUT = 1500   # lines of one file's change
_PICTURE_CUT = 3000000  # characters of a picture the agent looked at


def _result_text(part):
    """A step's result as the agent was shown it."""
    c = (part or {}).get("content")
    if isinstance(c, list):
        c = "\n".join(x.get("text", "") if x.get("type") == "text" else "[a picture]" if x.get("type") == "image" else ""
                      for x in c if isinstance(x, dict))
    return _REMINDER.sub("", _ANSI.sub("", c if isinstance(c, str) else "")).strip()


def _hunk(h):
    num = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else None
    lines = h.get("lines") if isinstance(h.get("lines"), list) else []
    return {"a": num(h.get("oldStart")), "b": num(h.get("newStart")), "lines": [x for x in lines if isinstance(x, str)]}


def _changes(name, inp, tur, pending=False):
    """The files a step changed, as [{file, new, hunks: [{a, b, lines}]}] where a line starts with
    "+", "-" or a space and a, b are the line numbers the hunk starts at before and after. Taken
    from what Claude Code recorded of the change. For an edit still `pending` (no result yet) it is
    what was asked for; an edit that was refused changed nothing and is given no change."""
    t = tur if isinstance(tur, dict) else {}
    out = []
    whole = lambda body: ["+" + x for x in (body[:-1] if body.endswith("\n") else body).split("\n")]
    patch = [h for h in t["structuredPatch"] if isinstance(h, dict)] if isinstance(t.get("structuredPatch"), list) else []
    if patch:
        out.append({"file": t.get("filePath") or inp.get("file_path") or "", "new": False, "hunks": [_hunk(h) for h in patch]})
    elif t.get("type") == "create" or (name == "Write" and pending):
        body = t.get("content") if isinstance(t.get("content"), str) else str(inp.get("content", "") or "")
        if body:
            out.append({"file": t.get("filePath") or inp.get("file_path") or "", "new": t.get("type") == "create",
                        "hunks": [{"a": None, "b": 1, "lines": whole(body)}]})
    elif name in ("Edit", "MultiEdit") and pending:
        edits = inp.get("edits") if isinstance(inp.get("edits"), list) else [inp]
        hunks = [{"a": None, "b": None, "lines": ["-" + x for x in str(e.get("old_string", "") or "").split("\n")]
                  + ["+" + x for x in str(e.get("new_string", "") or "").split("\n")]} for e in edits if isinstance(e, dict)]
        if hunks:
            out.append({"file": inp.get("file_path") or "", "new": False, "hunks": hunks})
    files = t["bashEditDiff"].get("files") if isinstance(t.get("bashEditDiff"), dict) else None
    for f in files if isinstance(files, list) else []:
        if isinstance(f, dict) and isinstance(f.get("hunks"), list) and f["hunks"]:
            out.append({"file": f.get("filePath") or "", "new": f.get("created") is True,
                        "hunks": [_hunk(h) for h in f["hunks"] if isinstance(h, dict)]})
    for ch in out:
        ch["file"] = _from_home(ch["file"])
        ch["add"] = sum(1 for h in ch["hunks"] for x in h["lines"] if x.startswith("+"))
        ch["del"] = sum(1 for h in ch["hunks"] for x in h["lines"] if x.startswith("-"))
    return out


def _from_home(path):
    home = os.path.expanduser("~")
    path = str(path or "")
    return "~" + path[len(home):] if home != "/" and path.startswith(home + "/") else path


def _step_result(card, part, tur):
    """What a step's result adds to its line in the chat: that it failed, how many lines it changed."""
    card["done"] = True
    if part.get("is_error"):
        card["err"] = True
    done = _changes("", {}, tur)
    add, cut = sum(ch["add"] for ch in done), sum(ch["del"] for ch in done)
    if add or cut:
        card["add"], card["del"] = add, cut


def _row_at(path, off):
    """The row of a record that starts at byte `off`."""
    try:
        with open(path, "rb") as f:
            f.seek(off)
            return json.loads(f.readline())
    except (OSError, ValueError, TypeError):
        return {}


def _row_part(row, kind, key, sid):
    c = (row.get("message") or {}).get("content") if isinstance(row.get("message"), dict) else None
    return next((p for p in c or [] if isinstance(p, dict) and p.get("type") == kind and p.get(key) == sid), None)


def step(s, conv, sid):
    """The whole of one step of a chat, for the page to show: {label, tool, state, at, took, facts,
    parts}. A part is {t: "code" | "out" | "md", label, text, cut} or {t: "diff", file, add, del,
    hunks, cut}; `cut` is how much was left off the end of something long."""
    conv = conv or _live_key(s)
    path = _transcript(conv)
    owner = _owner(conv) if path else ""
    if not path or not os.path.exists(path) or (owner.startswith("u-") and owner != s):
        return {"ok": False, "error": "no such conversation"}
    with _READ_LOCK:
        r = _reader(path)
        w = dict((r["steps"].get(sid) if r else None) or {})
        card = dict(w.get("card") or {})
    use = _row_at(path, w["use"]) if w else {}
    p = _row_part(use, "tool_use", "id", sid)
    if not p:
        return {"ok": False, "error": "no such step"}
    res = _row_at(path, w["res"]) if w["res"] is not None else {}
    part = _row_part(res, "tool_result", "tool_use_id", sid)
    tur = res.get("toolUseResult") if part else None
    t = tur if isinstance(tur, dict) else {}
    name = p.get("name", "")
    inp = p.get("input") if isinstance(p.get("input"), dict) else {}
    shown = _result_text(part)
    failed = bool(part and part.get("is_error"))
    facts, parts = [], []

    def text(kind, label, body, **more):
        body = body if isinstance(body, str) else json.dumps(body, indent=2, ensure_ascii=False)
        body = body.strip("\n")
        if body.strip():
            parts.append({"t": kind, "label": label, "text": body[:_STEP_CUT], "cut": max(0, len(body) - _STEP_CUT), **more})

    def fact(label, value):
        if value:
            facts.append([label, _one_line(str(value), 300)])

    changes = _changes(name, inp, tur, pending=part is None)
    if name == "Bash":
        text("code", "Command", str(inp.get("command", "") or ""))
        out, err = _ANSI.sub("", str(t.get("stdout") or "")), _ANSI.sub("", str(t.get("stderr") or ""))
        err = "\n".join(x for x in err.split("\n") if not x.startswith("Shell cwd was reset to "))
        if part and not t:
            out = shown
        text("out", "Output", out, bad=failed and not err.strip())
        text("out", "Error output", err, bad=failed)
        fact("", "Left running in the background" if inp.get("run_in_background") or t.get("backgroundTaskId") else "")
        fact("", "Stopped before it finished" if t.get("interrupted") else "")
        fact("", t.get("returnCodeInterpretation"))
        if part and not (out.strip() or err.strip() or changes):
            fact("", "It printed nothing")
    elif name in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        if failed or not changes:
            text("out", "What came back", shown, bad=failed)
    elif name == "Read":
        f = t.get("file") if isinstance(t.get("file"), dict) else {}
        fact("File", _from_home(inp.get("file_path")))
        if t.get("type") == "text" and isinstance(f.get("content"), str):
            n, first, total = f.get("numLines") or 0, f.get("startLine") or 1, f.get("totalLines") or 0
            if n and total and n < total:
                fact("Lines", "%d to %d of %d" % (first, first + n - 1, total))
            text("code", "What it read", f["content"])
        elif isinstance(f.get("base64"), str) and str(f.get("type", "")).startswith("image/"):
            d = f.get("dimensions") if isinstance(f.get("dimensions"), dict) else {}
            fact("", "A picture" + (", %s by %s" % (d["originalWidth"], d["originalHeight"]) if d.get("originalWidth") else ""))
            if len(f["base64"]) <= _PICTURE_CUT and re.fullmatch(r"image/(png|jpeg|gif|webp)", f["type"]):
                parts.append({"t": "img", "label": "What it saw", "src": "data:" + f["type"] + ";base64," + f["base64"]})
        else:
            text("out", "What came back", shown, bad=failed)
    elif name in ("Grep", "Glob"):
        fact("Looked for", inp.get("pattern"))
        fact("In", inp.get("path"))
        fact("Only files named", inp.get("glob"))
        text("out", "Found", shown, bad=failed)
    elif name in ("Agent", "Task", "SendMessage"):
        fact("Helper", inp.get("subagent_type") or inp.get("to") or inp.get("recipient"))
        text("md", "Asked", str(inp.get("prompt") or inp.get("message") or inp.get("content") or ""))
        text("md", "Came back", shown, bad=failed)
    elif name in ("WebFetch", "WebSearch"):
        fact("Page", inp.get("url"))
        fact("Searched for", inp.get("query"))
        text("md", "Looking for", str(inp.get("prompt") or ""))
        text("md", "Found", shown, bad=failed)
    else:
        if inp:
            text("code", "Asked for", inp)
        text("out", "What came back", shown, bad=failed)
    for ch in changes:
        room, kept = _DIFF_CUT, []
        for h in ch["hunks"]:
            if room > 0:
                kept.append({"a": h["a"], "b": h["b"], "lines": [x[:2000] for x in h["lines"][:room]]})
            room -= len(h["lines"])
        parts.append({"t": "diff", "file": ch["file"], "new": ch["new"], "add": ch["add"], "del": ch["del"],
                      "hunks": kept, "cut": max(0, -room)})
    more = t["bashEditDiff"].get("moreFiles") if isinstance(t.get("bashEditDiff"), dict) else 0
    if isinstance(more, int) and more > 0:
        fact("", "%d more changed %s not shown" % (more, "file" if more == 1 else "files"))
    at, end = _at(use), _at(res) if part else 0
    return {"ok": True, "id": sid, "conv": conv, "label": card.get("label") or _tool_card(p)["label"],
            "tool": card.get("tool") or _tool_card(p)["tool"], "state": "failed" if failed else "done" if part else "open",
            "at": at, "took": max(0, end - at) if at and end else None, "facts": facts, "parts": parts}


def _live_step(conv):
    """The step a working chat is on, in the words the chat shows it in: the newest step since the
    last request that has no result yet (with a helper and a command started together, the one
    still going). "" between steps and while the agent writes."""
    path = _transcript(conv)
    with _READ_LOCK:
        r = _reader(path) if path else None
        for m in reversed(r["out"][-40:] if r else []):
            if m["role"] != "assistant":
                break
            for b in reversed(m["blocks"]):
                if b["kind"] == "tool" and not b.get("done"):
                    return b["label"]
    return ""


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
        # A step's result is not a message. It says where the result is, and how the step went.
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "tool_result" for p in c):
            for p in c:
                sid = p.get("tool_use_id") if isinstance(p, dict) and p.get("type") == "tool_result" else None
                step = st["steps"].get(sid) if isinstance(sid, str) else None
                if step:
                    step["res"] = st["off"]
                    _step_result(step["card"], p, o.get("toolUseResult"))
            return
        if not _typed(o):
            return
        txt = _clean_user(raw)
        if txt:
            out.append({"role": "user", "text": txt, "at": _at(o)})
            tail["open"], tail["stopped"], tail["failed"] = True, False, False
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
                try:
                    card = _tool_card(p)
                except Exception:  # noqa: BLE001  a step nobody can word is still a step that happened
                    card = {"label": "A step", "tool": "dot"}
                card["kind"] = "tool"
                blocks.append(card)
                if card.get("id"):
                    st["steps"][card["id"]] = {"use": st["off"], "res": None, "card": card}
        # An answer is finished when the model ended its turn; a row that stops for a tool is
        # mid-work. A record that ends mid-work with the agent idle was cut off.
        # A request that died on an API error has an error row for an answer: still unfinished.
        ended = m.get("stop_reason") not in (None, "tool_use", "pause_turn") and not failed
        tail["failed"] = failed
        tail["why"] = " ".join(b["text"] for b in blocks if b["kind"] == "text")[:200] if failed else ""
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
_KEEP = 4000  # messages held per conversation; a page is sent the newest turns and asks for earlier ones
_GEN = [0]
_BOOT = "%x" % int(time.time())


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
            # `base` counts the messages dropped from the front of `out`, so out[i] is message
            # base + i of the record for as long as this reading of it lasts (`gen` names the reading).
            _GEN[0] += 1
            st = {"pos": 0, "ino": info.st_ino, "mark": b"", "out": [], "asked": False, "steps": {}, "off": 0,
                  "base": 0, "gen": "%s.%d" % (_BOOT, _GEN[0]),
                  "tail": {"open": False, "stopped": False, "at": 0}}
            while len(_READERS) >= 48:
                _READERS.pop(min(_READERS, key=lambda k: _READERS[k]["used"]))
            _READERS[path] = st
        st["used"] = time.time()
        f.seek(st["pos"])
        data = f.read()
        cut = data.rfind(b"\n") + 1  # a row still being written waits for its newline
        off = st["pos"]
        for line in data[:cut].split(b"\n"):
            st["off"], off = off, off + len(line) + 1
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
            drop = len(st["out"]) - (_KEEP - 400)
            del st["out"][:drop]
            st["base"] += drop
            held = {b.get("id") for m in st["out"] for b in m.get("blocks", ())}
            st["steps"] = {k: v for k, v in st["steps"].items() if k in held}
    return st


def _turn_start(out, i):
    """The index, at or before `i`, of the request that started the turn message `i` is in."""
    while i > 0 and not (out[i].get("role") == "user" and not out[i].get("midturn")):
        i -= 1
    return max(i, 0)


def _whole_record(path):
    """Every message of a record, read from its start: for a page asking for messages older than
    the reader still holds. None when it cannot be read."""
    st = {"out": [], "asked": False, "steps": {}, "off": 0, "tail": {"open": False, "stopped": False, "at": 0}}
    try:
        with open(path, "rb") as f:
            off = 0
            for line in f:
                if not line.endswith(b"\n"):
                    break
                st["off"], off = off, off + len(line)
                try:
                    _feed(st, json.loads(line))
                except (ValueError, TypeError, AttributeError):
                    continue
    except OSError:
        return None
    return st["out"]


def _stamp(conv, path=None):
    """Changes whenever a conversation's record does."""
    try:
        info = os.stat(path or _transcript(conv))
    except OSError:
        return f"{conv}:0"
    try:
        noted = os.path.getsize(_notes_file(conv)) if NOTES else 0
    except OSError:
        noted = 0
    return f"{conv}:{info.st_size}:{info.st_mtime_ns}" + (f":{noted}" if noted else "")


def chat(s, limit=160, have="", conv="", after="", before=None):
    """One conversation as clean chat messages: user text, assistant text, and tool actions
    rendered as friendly cards — for the conversational view (not the raw terminal). It is the chat
    the page names (`conv`), or the chat on screen for a page that names none.
    `tail` says how the record ends: `open` when the last request has no finished answer (the
    agent is still on it, or it was cut off: the page tells which from the agent's state),
    `stopped` when the admin interrupted it, `age` seconds since the last thing written.
    `stamp` names this state of the record; a page that already has it (`have`) is told `same`
    instead of being sent the messages again.

    Messages are numbered from the start of the record. An answer carries `first` (the number of
    the first message in it), `total`, and `gen` (which reading of the record the numbers belong
    to). A page that holds messages up to number n of that reading asks `after=<gen>:<n>` and is
    sent only what was added (`more`). With neither, it is sent the newest `limit` messages, taken
    back to the request that started the turn they begin in, so a request is never cut from above
    its own work. `before=<n>` asks for the messages that came before number n, the same way."""
    conv = conv or _live_key(s)
    path = _transcript(conv)
    stamp = _stamp(conv, path)
    part = {}
    span = [0, None, []]  # the notes that go with what is sent: from when, until when, and the record's own texts

    def spans(src, lo, end=None):
        span[0] = src[lo].get("at", 0) if lo < len(src) else time.time()
        span[1] = src[end].get("at", 0) or None if end is not None and end < len(src) else None
        span[2] = [_note_key(b["text"]) for m in src[lo:end] for b in m.get("blocks", ()) if b.get("kind") == "text"]

    with _READ_LOCK:
        st = _reader(path) if path else None
        tail = dict(st["tail"]) if st else {"open": False, "stopped": False, "at": 0}
        out, base, gen = (st["out"], st["base"], st["gen"]) if st else ([], 0, "")
        total = base + len(out)
        if st is None or (stamp == have and before is None):
            msgs, first = [], total
        elif before is not None:
            end = max(0, min(int(before), total))
            if end - limit < base and base:
                whole = _whole_record(path) or []
                lo = _turn_start(whole, max(0, end - limit)) if whole else 0
                msgs, first = whole[lo:end], lo
                spans(whole, lo, end)
            else:
                lo = _turn_start(out, max(0, end - limit - base)) if out else 0
                msgs, first = list(out[lo:max(0, end - base)]), base + lo
                spans(out, lo, max(0, end - base))
            part = {"before": end}
        else:
            g, _, n = str(after or "").partition(":")
            if gen and g == gen and n.isdigit() and base <= int(n) <= total:
                msgs, first, part = list(out[int(n) - base:]), int(n), {"more": True}
                spans(out, _turn_start(out, min(len(out) - 1, int(n) - base)) if out else 0)
            else:
                lo = _turn_start(out, max(0, len(out) - limit)) if out else 0
                msgs, first = list(out[lo:]), base + lo
                spans(out, lo)
    tail["age"] = max(0, int(time.time()) - tail["at"]) if tail["at"] else 0
    if tail["open"] and path and _dismissed(conv, tail["at"]):
        tail["dismissed"] = True
    head = {"id": conv, "stamp": stamp, "tail": tail, "total": total, "gen": gen}
    if have and stamp == have and before is None:
        return {**head, "same": True}
    # What the agent said between its steps, which is not in the record (see _screen_notes): the page
    # puts each where it was said, by its time.
    notes = [{"at": n["at"], "text": n["text"], "k": n["k"]} for n in _notes_between(conv, span[0], span[1], span[2])] if st else []
    return {**head, "messages": msgs, "first": first, "notes": notes, **part}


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


def _dismissed(conv, at):
    """Whether the admin said to leave this chat as it was when its last message was written at `at`.
    Told by the time of the last message, not the size of the record: Claude Code adds rows that are
    not messages (its mode, its cost) when a chat is merely opened, and those must not undo it."""
    was = _dismissed_all().get(conv)
    return isinstance(was, dict) and bool(at) and was.get("at") == at


def dismiss(s, conv):
    path = _transcript(conv)
    if not path or not os.path.exists(path):
        return {"ok": False, "error": "no such conversation"}
    owner = _owner(conv)
    if owner.startswith("u-") and owner != s:
        return {"ok": False, "error": "no such conversation"}
    with _READ_LOCK:
        r = _reader(path)
        at = r["tail"]["at"] if r else 0
    with _DISMISS_LOCK:
        d = _dismissed_all()
        d[conv] = {"at": at}
        tmp = DISMISSED + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, DISMISSED)
    return {"ok": True}


# --- telling the page the moment something changes ------------------------------------
_PULSE = {}


def _pulse(s, conv=""):
    """One short string for a chat (the one on screen when none is named) that changes when its
    record grows or its agent's state changes. Read at most twice a second however many pages are
    waiting on it."""
    at, v = _PULSE.get((s, conv), (0.0, ""))
    if time.time() - at < 0.45:
        return v
    conv_, cur = _named(s, conv)
    la = _read(cur["wid"], _pane(cur["wid"])) if cur else _read(s, _pane(s)) if not conv else _closed()
    v = _stamp(conv_) + "|" + la["activity"] + ("+%d" % _agents(la) if _agents(la) else "")
    if la["activity"] == "needs-you" and cur:
        v += "?" + _ask_key(_pane(cur["wid"]))
    elif la["activity"] == "working" and cur and NOTES:
        v += "~" + _note_key(_live_note(_pane(cur["wid"])))[-24:]
    if len(_PULSE) > 64:
        _PULSE.clear()
    _PULSE[(s, conv)] = (time.time(), v)
    return v


def _closed():
    """What a chat with no window is doing: nothing. It is saved, and opens when it is written to."""
    return {"activity": "idle", "doing": "", "helpers": dict(_NO_HELPERS), "closed": True}


def wait(s, since, hold=15.0, conv=""):
    """Answer as soon as the chat the page is showing is no longer as it last saw it (`since`), or
    after `hold` seconds. The page asks again at once, so a new step shows within half a second
    instead of at the next timed poll."""
    end = time.time() + hold
    while True:
        v = _pulse(s, conv)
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
                    st = states.setdefault((s, w["wid"], w["conv"]), {"saw_working": False, "notified": False, "idle_streak": 0})
                    if len(states) > 200:
                        states.clear()
                    pane = _pane(w["wid"])
                    act = _read(w["wid"], pane).get("activity", "offline")
                    st, note = notifier_step(st, act, _ask_key(pane) if act == "needs-you" else "")
                    said_no = ask_step(s, w, act, pane)
                    if said_no:
                        notify(s, f"Answered no for you: {_chat_name(w['conv'])}",
                               "Nobody answered" + (f" its {said_no['who']} helper" if said_no["who"] else "") + " in time"
                               + (f": {said_no['why']}" if said_no["why"] else "") + ". The chat carries on without it.", w["conv"])
                    if note:
                        title, message, priority, tags = note
                        if title == "Needs you":
                            message = _ask_words(_ask(pane))
                        if title == "Done":
                            with _READ_LOCK:
                                r = _reader(_transcript(w["conv"]))
                                if r and r["tail"]["open"]:
                                    continue  # idle but not finished: the keeper speaks for this one
                                last = next((m for m in reversed(r["out"]) if m.get("end")), None) if r else None
                            said = " ".join(b["text"] for b in last["blocks"] if b["kind"] == "text") if last else ""
                            message = " ".join(said.replace("*", "").replace("`", "").split())[:160] or message
                        if _watching(s, w["conv"]) and title != "Needs you":
                            continue  # they are looking at it (a question is said all the same: a page left open on a desk is not a person)
                        notify(s, f"{title}: {_chat_name(w['conv'])}", message, w["conv"],
                               "high" if priority == "high" or title == "Stuck" else "normal", priority, tags)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(NOTIFY_EVERY)


# --- driving the session --------------------------------------------------------------
_TYPED = {}  # window -> (which text, how many bytes of it went in) for a message cut off between pieces


def _type(target, text):
    """Type text into a window exactly as it is. tmux reads a first "-" as an option and a last ";"
    as the end of its command, and refuses a command over about 16 KB: a message that began with a
    dash (a list), or was a long paste, used to be typed not at all and reported sent. True when
    every piece went in. A long one that stopped between pieces is taken up from there the next
    time it is tried, not typed again from its start on top of the half already in the box."""
    data = text.encode("utf-8")
    mark = hashlib.sha1(data).hexdigest()
    was = _TYPED.pop(target, None)
    at = was[1] if was and was[0] == mark else 0
    while at < len(data):
        end = min(len(data), at + 6000)
        while end < len(data) and (data[end] & 0xC0) == 0x80:
            end -= 1  # not through the middle of a character
        piece = data[at:end].decode("utf-8")
        if piece.endswith(";"):
            piece = piece[:-1] + "\\;"
        if _tmux("send-keys", "-t", target, "-l", "--", piece).returncode != 0:
            if at:
                if len(_TYPED) > 32:
                    _TYPED.clear()
                _TYPED[target] = (mark, at)
            return False
        at = end
    return True


def send_text(s, text):
    """Type a message into a chat. `s` is any tmux target: a session (its chat on screen) or one
    chat's window id."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    pane = _pane(s)
    if _read(s, pane).get("activity") == "needs-you":
        # Claude Code is showing a dialog in place of its input box: typed text would land in it and
        # the Enter would answer it. Answer the dialog first, or queue the message.
        return {"ok": False, "error": "waiting-on-approval"}
    if _bypass_notice(pane):
        return {"ok": False, "error": "notice"}
    if _starting(s, pane) or _box(pane or "") is None:
        # No input box on screen: an agent that is starting, or one that has just ended and is
        # being started again in its window. Text typed now is lost. It is held until the box is there.
        return {"ok": False, "error": "starting"}
    if not _type(s, text):
        return {"ok": False, "error": "not typed"}
    # From here the message is in the chat. A fault in what follows (tmux slow to answer) must not
    # be reported as a failure to send: the page would send it again and it would be said twice.
    try:
        time.sleep(0.05)
        if _dialog(_pane(s) or ""):
            # A question came up in the moment between the look above and the typing: an Enter now
            # would answer it. What was typed went to the dialog, not the chat: it is held and typed again.
            return {"ok": False, "error": "waiting-on-approval"}
        _tmux("send-keys", "-t", s, "Enter")
        # A chat that has only just started takes the text and can drop the Enter that follows it, which
        # leaves the message sitting in the input box. Press Enter again while it is still there.
        probe = " ".join(text.split())[:24]
        for _ in range(3):
            time.sleep(0.35)
            if probe not in _in_box(_pane(s) or ""):
                break
            _tmux("send-keys", "-t", s, "Enter")
    except (OSError, subprocess.SubprocessError):
        pass
    _site("sent", s, text)
    return {"ok": True}


def _starting(target, pane):
    """True for a window this service started a moment ago whose agent has not drawn its input box
    yet. Its cleared screen reads idle, and text typed into it is lost: the message is held instead
    and goes in when the box is there."""
    wid = target if str(target).startswith("@") else _tmux("display-message", "-p", "-t", target, "#{window_id}", timeout=6).stdout.strip()
    return time.time() < _TOUCHED.get(wid, 0) and _box(pane) is None


def _in_box(pane):
    """What is typed in Claude Code's input box, when the box is on screen and no dialog is up."""
    box = _box(pane)
    if not box or _dialog(pane):
        return ""
    return " ".join(" ".join(box[1]).replace("❯", " ").split())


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
_TAKEN = []  # ids of messages taken since this service started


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
        if cid in seen or cid in _TAKEN:
            return {"ok": True, "again": True}
        r = fn()
        if r.get("ok"):
            # Kept in memory as well: with the disk full or read-only the note below cannot be
            # written, and the page's every retry of a message already typed typed it again.
            _TAKEN.append(cid)
            del _TAKEN[:-600]
            seen = (seen + [cid])[-300:]
            try:
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(seen, f)
                os.replace(tmp, path)
            except OSError:
                pass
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


def _q_mark(s, qid):
    """Note on a held message that it is being typed into its chat now. False when it is no longer
    on the list (the admin removed it, or sent it now, a moment ago): then it must not be typed."""
    with _QLOCK:
        items = _q_load(s)
        hit = [i for i in items if i["id"] == qid]
        if any(time.time() - i.get("sending", 0) < 5 for i in hit):
            return False  # someone marked it a moment ago and is typing it: two taps on "Send now" typed it twice
        for i in hit:
            i["sending"] = time.time()
        if hit:
            _q_save(s, items)
        return bool(hit)


def _q_unmark(s, qid):
    """The try to type a held message was refused (its agent is not ready): it is free to be tried
    again at the next look. The mark used to stay, and a new chat's first message waited five
    seconds after its agent was ready."""
    with _QLOCK:
        items = _q_load(s)
        hit = [i for i in items if i["id"] == qid and i.pop("sending", None) is not None]
        if hit:
            _q_save(s, items)


def _in_record(conv, text, since):
    """Whether a chat's record holds this message, typed at or after `since`."""
    path = _transcript(conv)
    if not path:
        return False
    with _READ_LOCK:
        st = _reader(path)
        kept = list(st["out"]) if st else []
    want = " ".join((text or "").split())
    # Every message kept, newest first, back to `since`: the turn the message started may have taken
    # any number of steps before this is asked.
    for m in reversed(kept):
        if m.get("at", 0) and m["at"] < since:
            break
        if m.get("role") == "user" and m.get("at", 0) >= since and " ".join((m.get("text") or "").split()) == want:
            return True
    return False


def queue_remove(s, qid, conv=""):
    """Drop a held message. The queue answered is that of the chat the page names (`conv`), or of
    the chat the message was for, never another chat's to be drawn in this one's panel."""
    hit = _q_take(s, qid)
    return {"ok": bool(hit), "queue": queue_list(s, conv or (hit.get("conv") if hit else None) or None)}


_YES = re.compile(r"^(?:ok(?:ay)?|k|yes|yep|yeah|y|sure|approved?|allow(?:ed)?|go(?: ahead)?|do it|proceed|confirm(?:ed)?)[.! ]*$", re.I)


_OPENING = threading.RLock()  # held from "does this chat have a window?" to "now it has"


def _window_for(s, conv):
    with _OPENING:
        return _window_for_(s, conv)


def _window_for_(s, conv):
    """The window of a chat a page named, started in the background if it has none: resumed when it
    has a record, new under that id when the page has only just made it (its "new chat" may still
    be on its way here). None when it cannot be started or is not a chat's id."""
    conv_, w = _named(s, conv)
    if w or not conv:
        return w
    if not os.path.exists(_transcript(conv)):
        # No record: a chat the page made a moment ago, or one that was deleted. A deleted chat is
        # not started again under its old id by a message that was still owed to it (the page puts
        # the words back in the box): that would stand in the way of bringing the real one back.
        if os.path.exists(_deleted_note(conv)) or os.path.exists(os.path.join(DELETED_DIR, conv + ".jsonl")):
            return None
        try:
            if str(uuid.UUID(conv)) != conv.lower():
                return None
        except ValueError:
            return None
    if _live_elsewhere(s).get(conv):
        return None
    wid = _open(s, conv, background=True)
    return {"wid": wid, "conv": conv, "active": False} if wid else None


def submit(s, text, now=False, conv=""):
    """The one way a message comes in. It belongs to the chat it was written in, which the page
    names (`conv`; the chat on screen for a page that names none), and this service decides what
    happens to it: straight to that chat's agent when it is free (or when asked to cut in),
    otherwise held here and sent the moment it is free. Neither the page that sent it nor that chat
    has to be on screen again for that to happen, and a chat that had been closed is opened for it."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    on_screen = True
    if conv:
        w = _window_for(s, conv)
        if not w:
            return {"ok": False, "error": "no such conversation"}
        on_screen = bool(w.get("active"))
    else:
        w = _current(s)
    target, conv = (w["wid"], w["conv"]) if w else (s, "")
    la = _live_activity(target)
    act = la.get("activity")
    if la.get("still"):
        now = False  # a frozen agent reads nothing: the message is held and goes to the one started in its place
    with _QLOCK:
        waiting = len(_for(_q_load(s), conv, on_screen))
    if act == "needs-you" and _YES.match(text) and target in _ASKING and time.time() - _asked_since(target) >= 3:
        # A plain yes typed under a yes/no question that has been on the page is the answer to it.
        a = _ask(_pane(target))
        if a and a["approve"] and respond(target, "approve").get("ok"):
            return {"ok": True, "state": "answered", "conv": conv, "queue": queue_list(s, conv)}
    if now or (act in ("idle", "error") and not waiting):
        r = send_text(target, text)
        if r.get("ok"):
            return {"ok": True, "state": "sent", "conv": conv, "queue": queue_list(s, conv)}
    r = queue_add(s, text, conv)
    if r.get("ok"):
        r["state"], r["conv"] = "queued", conv
        if act == "needs-you":
            r["held"] = "question"  # it cannot be typed into a question: the page says what it waits for
    return r


def queue_send_now(s, qid, named=""):
    with _QLOCK:
        items = _q_load(s)
        hit = next((i for i in items if i["id"] == qid), None)
    if not hit:
        return {"ok": False, "error": "not queued", "queue": queue_list(s, named or None)}
    conv = hit.get("conv") or None
    wins = _windows(s)
    w = next((x for x in wins if conv and x["conv"] == conv), None) or (_window_for(s, conv) if conv else _current(s, wins))
    if conv and not w:
        return {"ok": False, "error": "no such conversation", "queue": queue_list(s, conv)}
    if w and _live_activity(w["wid"]).get("still"):
        return {"ok": False, "error": "not responding", "queue": queue_list(s, conv)}
    if not _q_mark(s, qid):  # the dispatcher took it in this very moment
        return {"ok": False, "error": "not queued", "queue": queue_list(s, conv)}
    r = send_text(w["wid"] if w else s, hit["text"])
    if r.get("ok"):
        _q_take(s, qid)
    else:
        _q_unmark(s, qid)
    r["queue"] = queue_list(s, conv)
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
        # A queued message went out: wait for its turn to start (or 30 s) before the next. A turn
        # too short to be seen at work (it failed at once, or was a command) is over when the
        # message is in the record and the record ends on a finished answer.
        if act == "working" or time.time() - st["waiting_since"] > 30 \
                or (st.get("sent") and _in_record(w["conv"], st["sent"], st["waiting_since"] - 2) and not _open_tail(w["conv"])):
            st["waiting_since"] = 0.0
        st["idle_streak"] = 0
        return
    # "error" means the agent is back at its prompt after a failed turn: free to take the next message,
    # the same rule submit() uses. Holding on it would strand the queue until the screen changed.
    st["idle_streak"] = st["idle_streak"] + 1 if act in ("idle", "error") else 0
    if st["idle_streak"] < 2:
        return
    head = mine[0]
    if time.time() - head.get("sending", 0) < 5:
        return  # being typed right now ("Send now", or this loop a moment ago): not twice
    if head.get("sending") and _in_record(w["conv"], head["text"], head["sending"] - 2):
        # Typed into the chat just before this service was stopped (a kit install, a crash), and so
        # never taken off the list. It is in the chat's record: sending it again would say it twice.
        _q_take(s, head["id"])
        return
    pane = _pane(w["wid"]) or ""
    if _box(pane) is None:
        # Its agent has no input box up yet: looked at again in a moment, with no mark left. A
        # screen that stays that way is one this service cannot read: it is kept, like any other.
        st["nobox"] = st.get("nobox") or time.time()
        if time.time() - st["nobox"] > 30 and not _dialog(pane):
            _note_misread(w["conv"], pane, "no input box on screen for 30 seconds: a held message cannot be typed")
        return
    st["nobox"] = 0
    if not _q_mark(s, head["id"]):
        return
    if send_text(w["wid"], head["text"]).get("ok"):
        _q_take(s, head["id"])
        st["waiting_since"], st["sent"] = time.time(), head["text"]
        st["idle_streak"] = 0
    else:
        _q_unmark(s, head["id"])


def dispatcher_loop():
    states, n = {}, 0
    while True:
        time.sleep(0.6)
        n += 1
        sessions = _admin_sessions()
        try:
            keep_primary()
            if sessions:
                hook_primary()
        except Exception:  # noqa: BLE001
            pass
        for s in sessions:
            try:
                wins = _windows(s)
                for w in wins:
                    _site("tick", s, w)
                    dispatch_step(s, w, states.setdefault((s, w["wid"], w["conv"]), {"idle_streak": 0, "waiting_since": 0.0}))
                    if n % 2 == 0 and NOTES and w["conv"] and _open_tail(w["conv"]):
                        notes_step(w)  # only while a request is being answered: what an old turn left on screen is not this turn's
                if n % 10 == 0:
                    # A message held for a chat that has no window (the tmux server restarted, or
                    # the chat was closed for sitting finished) opens it: nothing else would, and
                    # the message would wait until someone happened to open that chat.
                    with _QLOCK:
                        held = {i.get("conv") for i in _q_load(s)}
                    for conv in held - {w["conv"] for w in wins} - {None, ""}:
                        _window_for(s, conv)
                if len(states) > 200:
                    states.clear()
                if n % 100 == 0:
                    _tidy(s)
            except Exception:  # noqa: BLE001
                pass


_STOP_KEY = {}  # window -> when the key that stops a turn was last pressed in it


def interrupt(s, conv=""):
    """Stop a chat: the one the page names, or the one on screen. The admin's stop is the admin's
    decision: the keeper leaves the chat as it is then, whatever its record goes on to say (a turn
    stopped before its first answer leaves no stopped mark in the record). A frozen agent reads no
    keys: it is started afresh at its prompt.

    The key that stops a turn, pressed twice at an idle prompt, ends the agent. So it is pressed
    once, never again in the same window within four seconds, and not at all for a chat that is
    neither at work on its screen nor, by its record, on a request still being answered."""
    conv, w = _named(s, conv)
    if conv and not w and _windows(s):
        return {"ok": False, "error": "not running"}
    if w and w["conv"]:
        la = _live_activity(w["wid"])
        if la.get("still"):
            dismiss(s, w["conv"])
            if _restart_chat(w):
                _KEEPER.setdefault(w["conv"], {}).update(moved=time.time(), revive=False, saw=False, state="", froze=None)
                _keeper_log(s, w["conv"], "stopped by the admin while not responding: agent started afresh")
            return {"ok": True, "restarted": True}
        if la.get("activity") in ("idle", "error") and not _agents(la) and not _open_tail(w["conv"]):
            return {"ok": True, "idle": True}
        if time.time() - _STOP_KEY.get(w["wid"], 0) < 4:
            return {"ok": True}  # the key went in a moment ago; a second would end the agent
        if len(_STOP_KEY) > 64:
            _STOP_KEY.clear()
        _STOP_KEY[w["wid"]] = time.time()
        conv = w["conv"]
        threading.Timer(2.0, lambda: (dismiss(s, conv), _KEEPER.get(conv, {}).update(saw=False, revive=False))).start()
    _tmux("send-keys", "-t", w["wid"] if w else s, "C-c")
    return {"ok": True}


def _quiet_seconds(s, conv=""):
    """Seconds since the conversation's record last grew. A long step (a big file being written, a long
    command) adds nothing to the record until it finishes, so the page can say that instead of going silent."""
    try:
        return max(0, int(time.time() - os.path.getmtime(_transcript(conv) if conv else _newest_transcript(s))))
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


def respond(s, decision, seen=None):
    """Answer the dialog Claude Code is showing. Approve presses Enter on "1. Yes"; deny cancels the
    pending action (Esc). A key is sent only while that dialog is on screen, so a repeated click
    cannot answer the next one or type into the conversation, and the answer is only reported as
    given once the dialog has gone. `seen` is the question as the page showed it ({command, what}):
    if the one on screen is no longer that one (it timed out and the agent asked the next), nothing
    is pressed, and the page shows the new one."""
    if decision not in ("approve", "deny"):
        return {"ok": False, "error": "bad decision"}
    before = _pane(s)
    d = _dialog(before)
    if not d:
        return {"ok": False, "error": "no-prompt"}
    if seen is not None:
        a = _ask(before) or {}
        if (a.get("command", ""), a.get("what", "")) != (str(seen.get("command") or ""), str(seen.get("what") or "")):
            return {"ok": False, "error": "changed"}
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


_ASK_LIMIT = re.compile(r"automatically block this request in (\d+):(\d\d)")
_ASK_FROM = re.compile(r"·\s*from (?:the |an? )?(.+?)(?: agent)?\s*$")


def _ask(pane):
    """The question on screen, read from the dialog itself: {approve, who, what, command, why,
    limit}. `who` names the helper agent that is asking (empty for the chat's own agent), `what`
    is Claude Code's one-line description, `command` what would run, `why` the reason Claude Code
    gives for asking, `limit` the seconds left before Claude Code says no by itself (None when it
    would wait for ever). None when there is no dialog."""
    d = _dialog(pane)
    if not d:
        return None
    lines = (pane or "").splitlines()
    top = max([i for i, l in enumerate(lines) if l.startswith("────────")], default=-1)
    body = [l for l in lines[top + 1:] if l.strip()]
    clean = lambda l: re.sub(r"^\s*│ ?", "", l).rstrip() if l.lstrip().startswith("│") else l.strip()  # noqa: E731
    rules = [i for i, l in enumerate(body) if l.lstrip().startswith("╌╌╌╌")]
    ask = next((i for i in range(len(body) - 1, -1, -1) if _DIALOG_ASK.match(body[i])), len(body))
    head = body[:rules[0]] if rules else body[:ask]
    who = _ASK_FROM.search(head[0]) if head else None
    what = [clean(l) for l in head[1:] if not clean(l).startswith("Tip:")]
    command = [clean(l) for l in body[rules[0] + 1:rules[1]]] if len(rules) > 1 else []
    after = body[rules[-1] + 1:ask] if rules else []
    limit = next((m for m in (_ASK_LIMIT.search(l) for l in after) if m), None)
    why = [clean(l) for l in after if not _ASK_LIMIT.search(l)]
    # A countdown drawn anywhere in the dialog is not part of what is asked: left in, the question
    # would be a new one every second (announced again each time, and never the one Allow names).
    tick = lambda t: _ASK_LIMIT.sub("", t).strip()  # noqa: E731
    what, command = [tick(l) for l in what], [l for l in command if not _ASK_LIMIT.search(l)]
    return {"approve": d["approve"], "who": who.group(1).strip() if who else "",
            "what": " ".join(x for x in what if x)[:300], "command": "\n".join(command)[:1500], "why": " ".join(why)[:300],
            "limit": int(limit.group(1)) * 60 + int(limit.group(2)) if limit else None}


def _permission_prompt(pane, wid=""):
    """What the dialog on screen is asking, for the page's card; None when there is no dialog.
    `wait` is how many seconds are left before the answer becomes no without anyone giving it:
    Claude Code's own limit where it shows one, this console's (CONSOLE_ASK_WAIT) where it does not."""
    a = _ask(pane)
    if not a:
        return None
    a["reason"] = a["why"] or ("needs your ok" if a["approve"] else "is asking a question: answer it in the terminal view")
    since = _asked_since(wid, pane) if wid else None
    a["wait"] = a["limit"] if a["limit"] is not None else \
        max(0, int(since + ASK_WAIT - time.time())) if ASK_WAIT and a["approve"] and since else None
    return a


# A question nobody answers. Claude Code gives its own agent two minutes and then says no, "to avoid
# holding up an unattended session". It gives a helper agent's question no limit at all: the helper,
# and the chat waiting on it, stand still until someone answers. With CONSOLE_ASK_WAIT set, this
# console says no to such a question after that many seconds, the same answer Claude Code would
# have given, and the chat carries on. It never says yes: only a person does.
ASK_WAIT = int(os.environ.get("CONSOLE_ASK_WAIT") or 0)
_ASKING = {}  # window id -> (which question is on its screen, when that one was first seen)


def _ask_key(pane):
    """A short name for the question on screen: the same for as long as it is the same question."""
    a = _ask(pane)
    return hashlib.sha1("|".join([a["who"], a["what"], a["command"]]).encode("utf-8", "replace")).hexdigest()[:12] if a else ""


def _asked_since(wid, pane=None, now=None):
    """When the question now on this window's screen was first seen. A question that follows
    straight after another starts its own clock: it used to inherit the first one's, and was
    answered no within seconds of appearing."""
    now = time.time() if now is None else now
    key = _ask_key(pane if pane is not None else _pane(wid))
    was = _ASKING.get(wid)
    if not was or was[0] != key:
        if len(_ASKING) > 64:
            _ASKING.clear()
        was = _ASKING[wid] = (key, now)
    return was[1]


def ask_step(s, w, act, pane, now=None):
    """One look at one chat for a question past its time. Returns the question it declined, or None."""
    now = time.time() if now is None else now
    wid = w["wid"]
    if act != "needs-you":
        _ASKING.pop(wid, None)
        return None
    since = _asked_since(wid, pane, now)
    a = _ask(pane)
    if not (ASK_WAIT and a and a["approve"] and a["limit"] is None and now - since >= ASK_WAIT):
        return None
    if not respond(wid, "deny").get("ok"):
        return None
    _ASKING.pop(wid, None)
    _keeper_log(s, w["conv"], f"said no to a question unanswered for {int(now - since)}s"
                + (f" (from the {a['who']} agent)" if a["who"] else "") + (f": {a['why']}" if a["why"] else ""))
    return a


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
    _touch(wid, 30)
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
    with _OPENING:
        return _show_(s, sid)


def _show_(s, sid):
    """Put one conversation on screen. The chat that was on screen keeps running in its own window."""
    wins = _windows(s)
    prev = _current(s, wins)
    hit = next((w for w in wins if w["conv"] == sid), None)
    if hit:
        _touch(hit["wid"])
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
    got = _tmux("display-message", "-p", "-t", wid, "#{pane_pid}")
    pane_pid = got.stdout.strip()
    if got.returncode == 124:
        return True  # tmux did not answer: a chat is not closed on not knowing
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
        la = _live_activity(w["wid"])
        if la.get("activity") not in ("idle", "error") or _agents(la) or _has_jobs(w["wid"]):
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
LOST_TEXT = ("The box or its console restarted while helper agents or background commands you had started were still running. "
             "They are gone. Check what they had finished, start again what is still needed, and carry on. (Sent by the console.)")
KEEP_WAITS = (60, 300, 1200)
KEEP_STILL = 30  # seconds a chat's screen must have been still before it is told to continue
KEEP_WAITS_FAILED = (120, 600, 1800) + (3600,) * 9  # an API error or a usage limit: keep trying for hours
_NO_SIGN_IN = re.compile(r"Invalid API key|Please run /login|OAuth token (?:has )?expired|Credit balance is too low", re.I)
_KEEPER = {}


def keeper_step(s, w, k, now=None):
    """One look at one chat. Returns what was done: "" (nothing), "continued", "gave-up", "sign-in"
    (the agent cannot run at all; asking again would not help), "restarted" (its agent had frozen
    and was started again) or "stuck" (it froze again after STUCK_TRIES restarts)."""
    now = now or time.time()
    la = _live_activity(w["wid"])
    act = la.get("activity")
    if act == "working":
        # Seen at work on its own screen's word, a chat is the keeper's to pick up if it is then cut
        # off. The second opinion alone does not make it so: it only says "not now".
        k["idle"] = 0
        if la.get("by") != "writes":
            k["saw"] = True
        if la.get("still"):
            return _unfreeze(w, k, la, now)
        k.pop("froze", None)
        if k.get("state") == "stuck":
            k["state"] = ""
        return ""
    if act not in ("idle", "error"):
        k["idle"] = 0
        return ""
    k["idle"] = k.get("idle", 0) + 1
    with _READ_LOCK:
        r = _reader(_transcript(w["conv"]))
        tail = dict(r["tail"]) if r else None
    if k.get("lost"):
        # Its own turn had ended and it was waiting on helpers or commands that a restart took away.
        if not tail or tail["open"] or tail["stopped"] or (tail["at"] or -1) != k["lost"]:
            k["lost"] = None  # its record has moved on, or it was the admin who stopped it: not this
        elif k["idle"] >= 3 and send_text(w["wid"], LOST_TEXT).get("ok"):
            k["lost"] = None
            return "told-lost"
        else:
            return ""
    if not tail or not tail["open"] or tail["stopped"] or _dismissed(w["conv"], tail["at"]):
        # Finished, stopped by the admin, or a cut off chat the admin said to leave: not the keeper's.
        if k.get("stuck", 1):
            _tmux("set-option", "-w", "-u", "-t", w["wid"], "@stuck")
        k.update(tries=0, next=0, state="", saw=False, revive=False, cut=0, stuck=0)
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
    if failed and _USAGE.search((tail.get("why") or "") + "\n" + _since_last_prompt(_pane(w["wid"]) or "")):
        did = _fall_back(w, k, now)
        if did:
            return did
    waits = KEEP_WAITS_FAILED if failed else KEEP_WAITS
    tries = k.get("tries", 0)
    if tries > len(waits):
        told, k["state"] = k.get("state") == "gave-up", "gave-up"
        return "" if told else "gave-up"
    k["state"] = "will"
    # A second witness beside the screen: a chat whose helper agents are still writing their own
    # records is at work, whatever its screen was read as.
    k["due"] = max(k.get("next", 0), max(tail["at"], _helpers_wrote(w["conv"])) + 45)
    if k["idle"] < 4 or now < k["due"]:
        return ""
    if _agent_quiet(w["wid"]) + (now - time.time()) < KEEP_STILL:
        # A third witness: its screen wrote something a moment ago. A chat that stopped writes
        # nothing; this one is doing something, however its screen and its record read.
        k["idle"] = 0
        return ""
    if not send_text(w["wid"], KEEP_TEXT).get("ok"):
        return ""
    k.update(tries=tries + 1, next=now + waits[min(tries, len(waits) - 1)], idle=0)
    return "continued"


def _restart_in(conv, la):
    """For the page: seconds until the keeper starts this frozen chat's agent again; -1 when it
    will not, and the chat is the admin's."""
    k = _KEEPER.get(conv, {})
    if not la.get("still"):
        return 0
    if la.get("unread") or k.get("stuck", 0) >= STUCK_TRIES:
        return -1
    return int(max(0, STUCK_RESTART - la["still"], STUCK_HOLD - (time.time() - k.get("moved", 0))))


def _stuck_mark(wid):
    """(times this chat's agent was started again for freezing in this turn, when last): kept on
    its window, so the limits hold when this service is itself restarted."""
    n, at = (_tmux("display-message", "-p", "-t", wid, "#{@stuck}", timeout=6).stdout.split() + ["", ""])[:2]
    return (int(n), int(at)) if n.isdigit() and at.isdigit() else (0, 0)


def _unfreeze(w, k, la, now):
    """A chat whose screen says working and has not been written to: its agent has frozen. Past
    STUCK_RESTART, and watched by this keeper for STUCK_WATCHED of it, start the agent again in its
    own window (the conversation is kept) and mark the chat as one to carry on. Returns what was done."""
    if "stuck" not in k:
        k["stuck"], at = _stuck_mark(w["wid"])
        k["moved"] = max(k.get("moved", 0), at)
    seen = k.get("froze")
    if not seen or seen[0] != la.get("stamp"):
        k["froze"] = seen = (la.get("stamp"), time.monotonic())
    if la["still"] < STUCK_RESTART or time.monotonic() - seen[1] < STUCK_WATCHED:
        return ""
    if la.get("unread") or k["stuck"] >= STUCK_TRIES:
        # A screen without the input box may be a question nobody has taught this service to read,
        # and starting it again three times has not helped: either way it is the admin's.
        told, k["state"] = k.get("state") == "stuck", "stuck"
        if not told:
            _note_misread(w["conv"], _pane(w["wid"]) or "", "screen read as working and did not move; left for the admin", "frozen")
        return "" if told else "stuck"
    if now - k.get("moved", 0) <= STUCK_HOLD:
        return ""
    _note_misread(w["conv"], _pane(w["wid"]) or "", "screen read as working and did not move; agent started again", "frozen")
    if not _restart_chat(w):
        return ""
    k.update(moved=now, tries=0, next=0, revive=True, state="will", stuck=k["stuck"] + 1)
    k.pop("froze", None)
    _tmux("set-option", "-w", "-t", w["wid"], "@stuck", "%d %d" % (k["stuck"], now))
    return "restarted"


def _helpers_wrote(conv):
    """When any helper agent of this chat last wrote to its record (0 with none)."""
    newest = 0.0
    try:
        with os.scandir(os.path.join(_PROJ, conv, "subagents")) as it:
            for e in it:
                if e.name.endswith(".jsonl"):
                    newest = max(newest, e.stat().st_mtime)
    except OSError:
        pass
    return newest


def _open_note(s):
    return os.path.join(LIVE_DIR, f"{s}.open.json")


# --- when the model's usage runs out: carry on with another ----------------------------------
# On 2026-12-17 the account ran out of usage on the console's model at 03:39. Every chat stopped,
# each "Continue" was refused, and nothing moved for two hours though another model still answered.
# The operator's order for that case: swap to the other model and keep working. So: when a chat's
# answer fails for lack of usage, one small real request asks whether CONSOLE_FALLBACK_MODEL
# answers. If it does, its name is written to live/model-override, which the launcher reads each
# time it starts an agent; the chat is started again in its own window on that model and carried
# on. Every 30 minutes the console's own model is asked again; when it answers the override goes
# and chats sitting finished are started again on it. With no fallback set, nothing here acts.
MODEL = os.environ.get("CC_MODEL", "claude-fable-5-2")
FALLBACK = os.environ.get("CONSOLE_FALLBACK_MODEL", "")
OVERRIDE = os.path.join(LIVE_DIR, "model-override")
_USAGE = re.compile(r"out of usage|usage limit reached|usage credits", re.I)
_PINS = ("ANTHROPIC_SMALL_FAST_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
         "ANTHROPIC_DEFAULT_OPUS_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")
_FB = {"asked": 0.0, "told": False, "recheck": 0.0}


def _short(model):
    """claude-fable-5-2 -> Fable, for words the operator reads."""
    m = re.match(r"(?:claude-)?([a-z]+)", model or "")
    return m.group(1).capitalize() if m else (model or "the model")


def model_now():
    """The model new agents start on: the override while one is in force, else the console's own."""
    try:
        with open(OVERRIDE, encoding="utf-8") as f:
            m = re.sub(r"[^A-Za-z0-9._-]", "", f.read(80))
    except OSError:
        m = ""
    return m or MODEL


def _answers(model):
    """One small real request: does this model answer right now?"""
    where = os.path.join(LIVE_DIR, "naming")
    os.makedirs(where, exist_ok=True)
    try:
        r = subprocess.run(
            [os.environ.get("CLAUDE_BIN", "claude"), "-p", "Reply with the single word READY.", "--model", model,
             "--effort", "low", "--tools", "", "--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config"],
            cwd=where, env=dict(os.environ, **{p: model for p in _PINS}), capture_output=True, text=True, timeout=90,
            stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and "READY" in (r.stdout or "")


def _window_model(wid):
    """The model the agent in this window was started on (the launcher writes it on the window)."""
    return _tmux("display-message", "-p", "-t", wid, "#{@model}", timeout=6).stdout.strip() or MODEL


def _restart_chat(w):
    """Start a chat's agent again in its own window, on the model now in force. Its conversation is
    resumed, not lost. Only ever called for a chat that is not at work."""
    env = ["-e", "CC_SESSION_ID=" + w["conv"]]
    if os.environ.get("CONSOLE_STATE_DIR"):
        env += ["-e", "CONSOLE_STATE_DIR=" + STATE_DIR]
    old = _pane_procs(w["wid"])
    if _tmux("respawn-window", "-k", "-t", w["wid"], *env, LAUNCH, timeout=10).returncode != 0:
        return False
    # tmux only hangs up on the old agent, and an agent that has frozen may not hear it: two agents
    # would then write one conversation.
    threading.Thread(target=_reap, args=(old, 4), daemon=True).start()
    _tmux("set-option", "-w", "-t", w["wid"], "@model", model_now())
    _fix_size(w["wid"])
    _touch(w["wid"], 30)
    return True


def _fall_back(w, k, now):
    """A chat's answer failed for lack of usage. Returns what was done, "" for nothing."""
    if now - k.get("moved", 0) < 90:
        return ""  # it has only just been started again
    cur = model_now()
    if _window_model(w["wid"]) != cur:
        # Another model is already in force and this chat is still on the one that ran out.
        if not _restart_chat(w):
            return ""
        k.update(moved=now, tries=0, next=0, idle=0, revive=True)
        return "moved"
    if cur != MODEL or not FALLBACK or FALLBACK == MODEL:
        return ""  # already on the other model (or there is none): the usual retries
    if now - _FB["asked"] < 600:
        return ""
    _FB["asked"] = now
    if not _answers(FALLBACK):
        told, _FB["told"] = _FB["told"], True
        return "" if told else "usage-out"
    tmp = OVERRIDE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(FALLBACK + "\n")
    os.replace(tmp, OVERRIDE)
    _FB.update(told=False, recheck=now)
    if _restart_chat(w):
        k.update(moved=now, tries=0, next=0, idle=0, revive=True)
    return "fell-back"


def recover_step(now=None):
    """While the override is in force, ask the console's own model every 30 minutes. When it
    answers: the override goes, and chats that sit finished on the other model are started again
    (never one at work, asking, cut off, or with a command of its own still running). Returns the
    notification to send, or None."""
    now = now or time.time()
    if model_now() == MODEL or now - _FB["recheck"] < 1800:
        return None
    _FB["recheck"] = now
    if not _answers(MODEL):
        return None
    try:
        os.remove(OVERRIDE)
    except OSError:
        pass
    _FB.update(told=False, asked=0.0)
    for s in _admin_sessions():
        for w in _windows(s):
            if not w["conv"] or _window_model(w["wid"]) == MODEL:
                continue
            with _READ_LOCK:
                r = _reader(_transcript(w["conv"]))
                still_open = bool(r and r["tail"]["open"])
            la = _live_activity(w["wid"])
            if la.get("activity") == "idle" and not _agents(la) and not still_open and not _has_jobs(w["wid"]):
                _restart_chat(w)
    return (f"{_short(MODEL)} is back", "New chats use it again; a chat still at work moves when it finishes.", "")


def _session_born(s):
    """When this admin's tmux session was created ("" when there is none): a new value means the
    tmux server, or the box, has restarted since the last look."""
    r = _tmux("display-message", "-p", "-t", s + ":", "#{session_created}", timeout=6)
    return r.stdout.strip() if r.returncode == 0 else ""


def reconcile(seen):
    """Bring back the chats that were at work, for every admin whose session is not the one last
    seen. The session may be gone (nothing has asked for it yet) or already back: the open page asks
    every few seconds, and the first request after a restart starts the session again with one
    chat in it. Until 2026-12-17 only a session that was gone counted, so with the page open the
    other chats stayed closed and the list of them was then written over as empty. Returns
    {session: chats brought back}."""
    out = {}
    for name in os.listdir(LIVE_DIR):
        s = name[:-len(".open.json")]
        if not (name.endswith(".open.json") and s.startswith("u-") and USER_RE.match(s[2:])):
            continue
        born = _session_born(s)
        if born and seen.get(s) == born:
            continue
        back = revive(s)
        born = _session_born(s)
        if born:
            seen[s] = born  # with no session yet (the tmux server is still coming up) the next look tries again
        if back:
            out[s] = back
    return out


def revive(s):
    """After the tmux server or the box restarted: start this admin's session again and reopen the
    chats that were at work when it went down, each in its own window. A chat whose own turn was
    over while helper agents or commands of its were still running comes back too: what it was
    waiting for is gone, and it is told so (see keeper_step), where it used to wait for ever.
    Returns the chats it had to open (none when the service alone restarted and they all run)."""
    try:
        with open(_open_note(s), encoding="utf-8") as f:
            note = json.load(f)
        exists = lambda c: os.path.exists(_transcript(c) or "/nonexistent")  # noqa: E731
        working = [c for c in note.get("working", []) if exists(c)]
        waiting = [c for c in note.get("waiting", []) if exists(c) and c not in working]
    except (OSError, ValueError, AttributeError):
        return []
    if not working and not waiting:
        return []
    _ensure(s)
    time.sleep(2)
    if _tmux("has-session", "-t", s, timeout=6).returncode != 0:
        return []  # the tmux server is not back yet; the next look tries again
    # The session is newer than the note: the tmux server (or the box) went down after the note
    # was written, and took with it whatever the waiting chats were waiting for. That holds for the
    # chat that was on screen too, which the session itself reopens.
    try:
        restarted = float(_session_born(s) or 0) > os.path.getmtime(_open_note(s))
    except (OSError, ValueError):
        restarted = False
    back = []
    with _OPENING:
        have = {w["conv"] for w in _windows(s)} | {_sidecar(s)}
        for conv in working + waiting:
            if conv not in have:
                _open(s, conv, background=True)
                back.append(conv)
            if conv in waiting and (restarted or conv in back):
                # Told only if its record is still as it was then: a word from the admin since is
                # a new turn, and this is no longer what it needs to hear.
                with _READ_LOCK:
                    r = _reader(_transcript(conv))
                    _KEEPER.setdefault(conv, {})["lost"] = (r["tail"]["at"] if r else 0) or -1
            if conv in working:
                _KEEPER.setdefault(conv, {})["revive"] = True
    return back


# --- a new sign-in to Claude reaches every chat ------------------------------------------
# The backbone's environment holds the sign-in new chats start with (bring-up and the login path
# unit put the file's token there). A chat that is running keeps the one it started with, so one
# started before a change is started again, on the sign-in now in force, as soon as it is idle
# with nothing of its own running. Its conversation is resumed.
_TOK = {"at": 0.0, "now": ""}
_MOVING = {}  # window id -> how many looks in a row it has been free to move


def _tok_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()[:12] if value else ""


def _tok_now():
    if time.time() - _TOK["at"] > 20:
        r = _tmux("show-environment", "-g", "CLAUDE_CODE_OAUTH_TOKEN", timeout=6)
        line = r.stdout.strip() if r.returncode == 0 else ""
        _TOK.update(at=time.time(), now=_tok_hash(line.split("=", 1)[1]) if "=" in line else "")
    return _TOK["now"]


def _window_tok(wid):
    """The sign-in a chat's agent was started with: what the launcher wrote on the window, or
    (a chat started by an earlier kit) what its launcher's own environment holds."""
    r = _tmux("display-message", "-p", "-t", wid, "#{@tok}\t#{pane_pid}", timeout=6).stdout.rstrip("\n").split("\t")
    if r and r[0]:
        return r[0]
    try:
        with open(f"/proc/{int(r[1])}/environ", "rb") as f:
            env = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
        return _tok_hash(env.get(b"CLAUDE_CODE_OAUTH_TOKEN", b"").decode())
    except (OSError, ValueError, IndexError):
        return ""


def login_step(s, w):
    """One look at one chat: start it again when it runs on a sign-in that is no longer the one in
    force and it is free (idle two looks running, nothing held for it, nothing of its own running,
    no request left open). Returns True when it did."""
    wid, now_tok = w["wid"], _tok_now()
    if not now_tok or not w["conv"]:
        return False
    la = _live_activity(wid)
    with _QLOCK:
        held = bool(_for(_q_load(s), w["conv"], w["active"]))
    free = la.get("activity") == "idle" and not _agents(la) and not (la.get("helpers") or {}).get("shells") \
        and not held and not _open_tail(w["conv"]) and time.time() >= _TOUCHED.get(wid, 0)
    if not free:
        _MOVING.pop(wid, None)
        return False
    was = _window_tok(wid)
    if not was or was == now_tok or _has_jobs(wid):
        _MOVING.pop(wid, None)
        return False
    _MOVING[wid] = _MOVING.get(wid, 0) + 1
    if _MOVING[wid] < 2:
        return False
    _MOVING.pop(wid, None)
    return _restart_chat(w)


# --- "sign out every device" reaches what is not a browser session --------------------------
# The app starts a new generation in a file when the admin signs out everywhere (for a lost phone).
# CONSOLE_SIGNOUT_MARK names that file as this account sees it. Notifications subscribed to before
# it changed are dropped here; the terminal bridge closes connections opened before it.
SIGNOUT_MARK = os.environ.get("CONSOLE_SIGNOUT_MARK", "")


def signout_step():
    try:
        at = os.path.getmtime(SIGNOUT_MARK) if SIGNOUT_MARK else 0
    except OSError:
        return 0
    dropped = 0
    for s in _admin_sessions() if at else ():
        with _PUSH_LOCK:
            subs = _subs(s)
            keep = [x for x in subs if x.get("added", 0) > at]
            if len(keep) != len(subs):
                _subs_save(s, keep)
                dropped += len(subs) - len(keep)
    return dropped


def keeper_loop():
    noted, born = {}, {}
    while True:
        time.sleep(10)
        try:
            n = signout_step()
            if n:
                _keeper_log("", "", f"signed out everywhere: {n} notification subscription(s) dropped")
            for s in _admin_sessions():
                for w in _windows(s):
                    if login_step(s, w):
                        _keeper_log(s, w["conv"], f"started again on the new sign-in to Claude: {_chat_name(w['conv'])}")
        except Exception:  # noqa: BLE001
            pass
        try:
            for s, back in reconcile(born).items():
                _keeper_log(s, "", f"reopened {len(back)} chats after a restart")
            said = recover_step()
            if said:
                for s in _admin_sessions():
                    notify(s, *said)
            for s in _admin_sessions():
                working, waiting = [], []
                for w in _windows(s):
                    if not w["conv"]:
                        continue
                    k = _KEEPER.setdefault(w["conv"], {})
                    did = keeper_step(s, w, k)
                    if k.get("saw") or k.get("state") == "will":
                        working.append(w["conv"])
                    else:
                        h = (_live_activity(w["wid"]).get("helpers") or {})
                        if h.get("agents") or h.get("shells") or k.get("lost"):
                            waiting.append(w["conv"])
                    if not did:
                        continue
                    name = _chat_name(w["conv"])
                    _keeper_log(s, w["conv"], f"{did} (try {k.get('tries', 0)}): {name}")
                    if did == "fell-back":
                        notify(s, f"Out of usage on {_short(MODEL)}", f"Chats carry on with {_short(FALLBACK)} until it is back. First: {name}", w["conv"], "high", "high", "warning")
                        continue
                    if did == "usage-out":
                        notify(s, "Out of usage", f"{_short(MODEL)} has run out and {_short(FALLBACK) if FALLBACK else 'no other model'} did not answer either. Chats wait and are tried again.", w["conv"], "high", "high", "warning")
                        continue
                    if did == "moved":
                        continue
                    if did == "told-lost":
                        notify(s, f"Picked up again: {name}", "A restart took away the helpers it was waiting for. It has been told and carries on.", w["conv"])
                        continue
                    if did == "restarted":
                        notify(s, f"Started again: {name}", "Its agent had stopped responding. The console started it again and it carries on from where it was.", w["conv"])
                        continue
                    if did == "stuck":
                        notify(s, f"Not responding: {name}", f"Its agent stopped responding {STUCK_TRIES} times in a row and needs you.", w["conv"], "high", "high", "warning")
                        continue
                    seen = _watching(s, w["conv"])
                    if did == "continued" and k.get("tries") == 1 and not seen:
                        notify(s, f"Picked up again: {name}", "It stopped mid-step. The console has restarted it.", w["conv"])
                    elif did == "gave-up":
                        notify(s, f"Stopped: {name}", f"It stopped {k.get('tries', 0)} times in a row and needs you.", w["conv"], "high", "high", "warning")
                    elif did == "sign-in":
                        notify(s, "Sign-in problem on the box", "Claude cannot sign in, so chats cannot run. It needs you.", w["conv"], "high", "high", "warning")
                if noted.get(s) != (working, waiting):
                    with open(_open_note(s) + ".tmp", "w", encoding="utf-8") as f:
                        json.dump({"working": working, "waiting": waiting}, f)
                    os.replace(_open_note(s) + ".tmp", _open_note(s))
                    noted[s] = (working, waiting)
        except Exception:  # noqa: BLE001
            pass


def _keeper_log(s, conv, what):
    try:
        with open(os.path.join(LIVE_DIR, "keeper.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {s} {conv} {what}\n")
    except OSError:
        pass


def new_conversation(s, sid=""):
    """A fresh chat in its own window. The chat that was on screen is not stopped. A page gives the
    new chat its id itself (`sid`), so it can show it, and take a first message for it, without
    waiting to be told one."""
    if sid:
        try:
            ok = str(uuid.UUID(sid)) == sid.lower() and not os.path.exists(_transcript(sid)) and not _owner(sid)
        except ValueError:
            ok = False
        if not ok and not any(w["conv"] == sid for w in _windows(s)):
            return {"ok": False, "error": "bad id"}
    else:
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


# --- deleting a chat (ADR 0013) ----------------------------------------------------------
# Deleting stops the chat's agent and takes the chat out of the list. Its record is moved aside,
# not destroyed, so the page's Undo (and anyone on the box, for KEEP_DELETED seconds) can put it
# back. A chat in the list always has a record in the projects folder, so moving that is all the
# list needs; the working copies the chat made (`chatwork`) are left where they are.
DELETED_DIR = os.path.join(LIVE_DIR, "deleted")
KEEP_DELETED = 30 * 86400


def _deleted_note(sid):
    return os.path.join(DELETED_DIR, sid + ".json")


def _pane_procs(wid):
    """A chat window's launcher and its agent, as process ids."""
    pane_pid = _tmux("display-message", "-p", "-t", wid, "#{pane_pid}").stdout.strip()
    if not pane_pid.isdigit():
        return []
    try:
        rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=6).stdout.split()
    except (OSError, subprocess.SubprocessError):
        rows = []
    return [pane_pid] + [pid for pid, ppid in zip(rows[0::2], rows[1::2]) if ppid == pane_pid]


def _reap(own, secs):
    """Wait for these processes to go, and end the ones that have not."""
    end = time.time() + secs
    while time.time() < end and any(os.path.exists("/proc/" + p) for p in own):
        time.sleep(0.1)
    for p in own:
        try:
            os.kill(int(p), 9)
        except (OSError, ValueError):
            pass


def _close_window(wid):
    """Close a chat's window and wait until its launcher and agent are gone, so nothing writes to
    the record after it is moved. A command the agent left running in the background is not chased."""
    own = _pane_procs(wid)
    _tmux("kill-window", "-t", wid)
    _reap(own, 5)


def purge_deleted(now=None):
    """Remove what was deleted more than KEEP_DELETED ago. Returns how many chats went."""
    now = now or time.time()
    gone = 0
    try:
        names = os.listdir(DELETED_DIR)
    except OSError:
        return 0
    for name in names:
        if not name.endswith(".json") or name.endswith(".notes.json"):
            continue
        sid = name[:-5]
        try:
            if now - os.path.getmtime(os.path.join(DELETED_DIR, name)) < KEEP_DELETED:
                continue
        except OSError:
            continue
        for path in (os.path.join(DELETED_DIR, sid + ".jsonl"), os.path.join(DELETED_DIR, sid + ".notes.json"), os.path.join(DELETED_DIR, name), os.path.join(OWNERS_DIR, sid)):
            try:
                os.remove(path)
            except OSError:
                pass
        shutil.rmtree(os.path.join(DELETED_DIR, sid), ignore_errors=True)
        gone += 1
    return gone


def delete_conversation(s, sid):
    """Delete one of this admin's chats: stop it if it is running, put another chat on screen if
    it was the one on screen (a new one when no other is running), and move its record aside."""
    if not re.fullmatch(r"[0-9a-fA-F-]{6,40}", sid or ""):
        return {"ok": False, "error": "bad id"}
    owner = _owner(sid)
    if owner.startswith("u-") and owner != s:
        return {"ok": False, "error": "that conversation belongs to another admin"}
    other = _live_elsewhere(s).get(sid)
    if other:
        return {"ok": False, "error": f"that conversation is open in {other[2:]}'s window"}
    path = _transcript(sid)
    wins = _windows(s)
    hit = next((w for w in wins if w["conv"] == sid), None)
    if not hit and not os.path.exists(path):
        return {"ok": False, "error": "no such conversation"}
    was_live = bool(hit and hit["active"])
    if hit:
        if was_live:
            rest = [w for w in wins if w["wid"] != hit["wid"] and w["conv"]]
            if rest:
                def last_written(w):
                    try:
                        return os.path.getmtime(_transcript(w["conv"]))
                    except OSError:
                        return time.time()  # a new chat nobody has written in yet
                nxt = max(rest, key=last_written)
                _touch(nxt["wid"])
                _tmux("select-window", "-t", nxt["wid"])
                _set_sidecar(s, nxt["conv"])
            else:
                fresh = str(uuid.uuid4())
                if not _open(s, fresh):
                    return {"ok": False, "error": "could not start a chat to show in its place"}
                _set_sidecar(s, fresh)
        _close_window(hit["wid"])
    _KEEPER.pop(sid, None)
    with _QLOCK:
        held = [i for i in _q_load(s) if i.get("conv") == sid]
    os.makedirs(DELETED_DIR, exist_ok=True)
    note = {"at": int(time.time()), "by": s, "title": _chat_name(sid), "queue": held}
    try:
        # The note first, whole or not at all: it holds the messages that were waiting for this
        # chat, which leave the queue only once it is written and the record has been moved.
        with open(_deleted_note(sid) + ".tmp", "w", encoding="utf-8") as f:
            json.dump(note, f)
        os.replace(_deleted_note(sid) + ".tmp", _deleted_note(sid))
        if os.path.exists(path):
            os.replace(path, os.path.join(DELETED_DIR, sid + ".jsonl"))
        extra = os.path.join(_PROJ, sid)
        if os.path.isdir(extra):
            shutil.rmtree(os.path.join(DELETED_DIR, sid), ignore_errors=True)
            os.replace(extra, os.path.join(DELETED_DIR, sid))
        if os.path.exists(_notes_file(sid)):
            os.replace(_notes_file(sid), os.path.join(DELETED_DIR, sid + ".notes.json"))
    except OSError as exc:
        return {"ok": False, "error": f"could not move the record: {exc}"}
    with _NOTES_LOCK:
        _NOTES_MEM.pop(sid, None)
    with _QLOCK:
        items = _q_load(s)
        if any(i.get("conv") == sid for i in items):
            _q_save(s, [i for i in items if i.get("conv") != sid])
    with _READ_LOCK:
        _READERS.pop(path, None)
    _META.pop(path, None)
    _PULSE.clear()
    try:
        purge_deleted()
    except OSError:
        pass
    return {"ok": True, "id": sid, "was_live": was_live, "live_id": _live_key(s)}


def restore_conversation(s, sid):
    """Put a deleted chat back in the list (Undo). It is not started: opening it resumes it."""
    if not re.fullmatch(r"[0-9a-fA-F-]{6,40}", sid or ""):
        return {"ok": False, "error": "bad id"}
    owner = _owner(sid)
    if owner.startswith("u-") and owner != s:
        return {"ok": False, "error": "that conversation belongs to another admin"}
    kept, path = os.path.join(DELETED_DIR, sid + ".jsonl"), _transcript(sid)
    if not os.path.exists(kept):
        return {"ok": False, "error": "that chat is no longer kept"}
    if os.path.exists(path):
        return {"ok": False, "error": "a chat with that id is in the list already"}
    try:
        with open(_deleted_note(sid), encoding="utf-8") as f:
            held = [i for i in json.load(f).get("queue", []) if isinstance(i, dict) and i.get("id") and i.get("text")]
    except (OSError, ValueError, AttributeError):
        held = []
    os.replace(kept, path)
    try:
        os.makedirs(NOTES_DIR, exist_ok=True)
        os.replace(os.path.join(DELETED_DIR, sid + ".notes.json"), _notes_file(sid))
    except OSError:
        pass
    extra = os.path.join(DELETED_DIR, sid)
    if os.path.isdir(extra) and not os.path.exists(os.path.join(_PROJ, sid)):
        os.replace(extra, os.path.join(_PROJ, sid))
    try:
        os.remove(_deleted_note(sid))
    except OSError:
        pass
    if held:
        with _QLOCK:
            _q_save(s, _q_load(s) + held)
    return {"ok": True, "id": sid}


def _health_word(j):
    """A site says it is well as {"status": "ok"} or as {"ok": true}."""
    return j.get("status") or ("ok" if j.get("ok") is True else "unknown")


def status(s, conv=""):
    """What one chat is doing, and what the others are: the chat the page names, or the chat on
    screen for a page that names none. A named chat with no window (closed after sitting finished,
    or made by the page a moment ago) is idle: it is saved, and opens when it is written to. One
    that is not a chat at all (deleted on another device) is `gone`, and `screen` names the chat on
    screen for the page to turn to."""
    health, build = _site_health()
    wins = _windows(s)
    on = _current(s, wins)
    screen = (on["conv"] if on else "") or _sidecar(s)
    named = bool(conv) and conv != screen
    conv, cur = _named(s, conv, wins)
    if named and not cur:
        pane, la = "", _closed()
    else:
        pane = _pane(cur["wid"] if cur else s)
        la = _read(cur["wid"] if cur else s, pane)
    phrase, elapsed, _ = _progress(pane) if la["activity"] == "working" else ("", None, "")
    step = _live_step(conv) if la["activity"] == "working" else ""
    # A chat whose own turn has ended while its helpers are still at it is at work, for the count.
    rest = [(w, _live_activity(w["wid"])) for w in wins if w["conv"] != conv and (cur or named)]
    others = ["working" if o.get("activity") == "idle" and _agents(o) else o.get("activity") for _, o in rest]
    out = {
        "site": health, "build": build,
        "admin": s[2:],
        "live_id": conv, "screen": screen, "closed": bool(la.get("closed")),
        "title": _title(conv),
        "keeper": {"state": _KEEPER.get(conv, {}).get("state", ""), "tries": _KEEPER.get(conv, {}).get("tries", 0),
                   "in": max(0, int(_KEEPER.get(conv, {}).get("due", 0) - time.time()))},
        "push": bool(webpush) and bool(_subs(s)),
        "activity": la["activity"], "doing": la["doing"],
        "phrase": phrase, "elapsed": elapsed, "step": step,
        "session_up": bool(wins),
        "notice": "bypass" if _bypass_notice(pane) else "",
        "quiet": _quiet_seconds(s, conv) if la["activity"] == "working" else 0,
        # Seconds its screen has read working without moving: a frozen agent, which the page names
        # and the keeper starts again at `restart_at`.
        "stuck": la.get("still", 0), "restart_in": _restart_in(conv, la),
        # Helper agents at work and commands left running. With the chat's own turn over they are
        # why it is not finished, and the page says so.
        "helpers": la["helpers"],
        "queue": queue_list(s, conv),
        # What it is saying right now, between steps: on its screen and not yet in its record.
        "note": _live_note(pane) if la["activity"] == "working" else "",
        # Whether the chat can be typed into now: with messages held and no input box on its screen
        # (it is starting, or showing something this service cannot read) the page says they wait.
        "box": bool(cur is None or _box(pane or "") is not None or _dialog(pane or "")),
        # The other chats still running in their own windows, so the page can say so.
        "background": {"working": others.count("working"), "needs_you": others.count("needs-you"),
                       "running": len(others)},
        # The other chats that have stopped to ask: a chat waiting for an answer nobody knows it
        # wants is a stalled chat, so the page names it whichever chat is on screen.
        "asking": [{"id": w["conv"], "title": _chat_name(w["conv"])} for w, o in rest if o.get("activity") == "needs-you" and w["conv"]],
        "features": sorted(FEATURES),
    }
    if la["activity"] == "needs-you":
        out["permission"] = _permission_prompt(pane, cur["wid"] if cur else "")
    if named and not cur and not os.path.exists(_transcript(conv)):
        with _QLOCK:
            out["gone"] = not any(i.get("conv") == conv for i in _q_load(s))
    _site("status_extra", s, cur, pane, out)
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
            # Only the page's own heartbeat starts a session for its admin. Reading (a chat's
            # messages, a step, the list) never does: on 2026-12-18 a check that asked for one step
            # under a made-up name left a session, with an agent in it, on the live server.
            if path == "/status":
                _ensure(s)
            conv = _conv_arg(s, q.get("conv", [""])[0])
            if path == "/status":
                if q.get("v"):
                    _saw(s, conv)
                return self._send(200, status(s, conv))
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
                return self._send(200, latest_reply(s, conv))
            if path == "/queue":
                return self._send(200, {"queue": queue_list(s, conv or None)})
            if path == "/messages":
                before = q.get("before", [""])[0]
                return self._send(200, chat(s, have=q.get("have", [""])[0], conv=conv, after=q.get("after", [""])[0],
                                            before=int(before) if before.isdigit() else None))
            if path == "/step":
                return self._send(200, step(s, conv, q.get("id", [""])[0]))
            if path == "/wait":
                _saw(s, conv)
                return self._send(200, wait(s, q.get("since", [""])[0], conv=conv))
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
            if path in ("/submit", "/interrupt", "/respond", "/notice/accept", "/queue/send-now", "/queue/remove", "/warm"):
                # An action names its chat. A name that is given and is not one of this admin's
                # chats fails the action: it must never land on whichever chat is on screen.
                length = int(self.headers.get("Content-Length", 0) or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    peek = json.loads(raw or b"{}")
                except (ValueError, TypeError):
                    peek = {}
                self._body = lambda: peek if isinstance(peek, dict) else {}
                if isinstance(peek, dict) and peek.get("conv") and not _conv_arg(s, peek.get("conv")):
                    return self._send(200, {"ok": False, "error": "no such conversation"})
            if path in ("/submit", "/send", "/queue", "/new", "/resume"):
                _ensure(s)  # these need a session to act in; nothing else starts one
            if path == "/submit":
                body = self._body()
                return self._send(200, once(s, body.get("cid"), lambda: submit(s, body.get("text", ""), bool(body.get("now")),
                                                                               _conv_arg(s, body.get("conv")))))
            if path == "/send":
                body = self._body()
                return self._send(200, once(s, body.get("cid"), lambda: send_text(s, body.get("text", ""))))
            if path == "/queue":
                body = self._body()
                return self._send(200, once(s, body.get("cid"), lambda: queue_add(s, body.get("text", ""))))
            if path == "/queue/send-now":
                body = self._body()
                return self._send(200, queue_send_now(s, body.get("id", ""), _conv_arg(s, body.get("conv"))))
            if path == "/queue/remove":
                body = self._body()
                return self._send(200, queue_remove(s, body.get("id", ""), _conv_arg(s, body.get("conv"))))
            if path == "/interrupt":
                return self._send(200, interrupt(s, _conv_arg(s, self._body().get("conv"))))
            if path == "/notify":
                # The box's own watch (box-health.sh, as root) speaks through here as well as ntfy:
                # Web Push goes from this box straight to the browser's push service, so word still
                # arrives when the droplet that serves ntfy is the thing that is down (ADR 0015).
                b = self._body()
                title, message = str(b.get("title") or "")[:120], str(b.get("message") or "")[:400]
                if not title:
                    return self._send(200, {"ok": False, "error": "empty"})
                urgent = b.get("priority") in ("high", "urgent")
                notify(s, title, message, "", "high" if urgent else "normal", "high" if urgent else "default", str(b.get("tags") or "")[:40], relay=False)
                return self._send(200, {"ok": True})
            if path == "/new":
                return self._send(200, new_conversation(s, str(self._body().get("id") or "")))
            if path == "/warm":
                # Something is being typed for a chat that was closed: have its agent up before it is sent.
                conv = _conv_arg(s, self._body().get("conv"))
                return self._send(200, {"ok": bool(conv and os.path.exists(_transcript(conv)) and _window_for(s, conv))})
            if path == "/resume":
                return self._send(200, resume(s, self._body().get("id", "")))
            if path == "/undo" and "versions" in FEATURES:
                return self._send(200, start_undo(self._body().get("n", 1)))
            if path == "/dismiss":
                return self._send(200, dismiss(s, self._body().get("id", "")))
            if path == "/delete":
                return self._send(200, delete_conversation(s, self._body().get("id", "")))
            if path == "/restore":
                return self._send(200, restore_conversation(s, self._body().get("id", "")))
            if path in ("/respond", "/notice/accept"):
                # About the chat the page is showing: an answer must never reach another chat's question.
                body = self._body()
                conv, w = _named(s, _conv_arg(s, body.get("conv")))
                if body.get("conv") and not w:
                    return self._send(200, {"ok": False, "error": "no-prompt" if path == "/respond" else "no-notice"})
                target = w["wid"] if w else s
                seen = body if "command" in body else None
                return self._send(200, respond(target, body.get("decision", ""), seen) if path == "/respond" else accept_notice(target))
            if path == "/push/subscribe":
                body = self._body()
                return self._send(200, push_subscribe(s, body.get("subscription"), bool(body.get("quiet"))))
            if path == "/push/unsubscribe":
                return self._send(200, push_unsubscribe(s, self._body().get("endpoint", "")))
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})
        self._send(404, {"error": "not found"})


if __name__ == "__main__":
    try:
        purge_deleted()
    except OSError:
        pass
    _forever(notifier_loop)
    _forever(dispatcher_loop)
    if os.environ.get("CONSOLE_KEEPER", "1") != "0":
        _forever(keeper_loop)
    if os.environ.get("CONSOLE_NAMES", "1") != "0":
        _forever(namer_loop)
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
