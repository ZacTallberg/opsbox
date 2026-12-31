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
  GET  /now?conv=           what the chat is doing this second: its running commands and what they print
  GET  /step?conv=&id=      the whole of one step of a chat: its command and output, its change
                            (&agent=<id> for a step of a helper it started)
  GET  /turn?conv=&id=      what the turn that step is in changed, file by file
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
  POST /interrupt           stop a chat: its turn, and the helper agents it has out (ADR 0055)

A site studio that publishes one site also has, switched on by CONSOLE_FEATURES (comma separated):
  versions   GET /deploys /versions /undo-status, POST /undo {n} (runs CONSOLE_UNDO_CMD <n>)
  preview    GET /preview, the live homepage in a framable copy
The operator's console has neither: it publishes no single site, so there is nothing to preview or undo.
It has this one instead:
  usage      /status carries how much of the sign-in's week is left, for every model and for Fable
Other settings a console's bring-up may give: CONSOLE_NTFY_ENV (where ntfy is configured, if it is),
CONSOLE_CHANGES_LOG (content changes to list with the commits), CONSOLE_MAX_LIVE, CONSOLE_NAMES.
"""
import contextlib
import datetime
import http.server
import hashlib
import json
import socket
import stat
import os
import re
import shlex
import shutil
import subprocess
import sys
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
# are closed (never one that is working, asking, holding queued messages, on screen, or finished
# under a minute ago); a closed chat is saved and comes back when opened.
MAX_LIVE = int(os.environ.get("CONSOLE_MAX_LIVE", "8"))
TIDY_GRACE = 60  # seconds a chat that has just finished is kept open past the limit (ADR 0075)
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
# Whether that command also takes "-1": the version after the live one, put back after a Restore.
UNDO_FORWARD = os.environ.get("CONSOLE_UNDO_FORWARD", "") == "1"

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
_ERR = re.compile(r"^(?:[ \t]*⎿[ \t\xa0]*)?(?:API Error\b|You'?re out of usage credits|Claude (?:AI )?usage limit reached|Credit balance is too low|"
                  r"You(?:'|’)?ve (?:reached|hit) your [^\n]{0,40}?limit|"
                  r"Invalid API key|Please run /login|OAuth token (?:has )?expired)", re.I | re.M)
_DIALOG_HINT = re.compile(r"Esc to cancel|Enter to confirm|Tab to amend", re.I)
_DIALOG_YES = re.compile(r"^\s*❯\s*1\.\s*Yes\b")
# The question auto mode asks when no safety check reaches the session has two bare rows with the cursor on
# "No" (tools/fixtures/claude-2.1.322-auto-mode-cannot-check.txt): yes is one row down, then Enter.
_DIALOG_NO_FIRST = re.compile(r"^\s*❯\s*No\s*\n\s*Yes\s*$", re.M)
_DIALOG_ON_YES = re.compile(r"^\s*No\s*\n\s*❯\s*Yes\s*$", re.M)
# "Allow this read outside the working directories?" is what auto mode asks the first time a file
# tool reaches outside the work folder (tools/fixtures/claude-2.1.322-read-outside.txt).
_DIALOG_ASK = re.compile(r"^\s*(Do you want[^?]*\?|Would you like[^?]*\?|Allow this [^?]*\?|.*requires confirmation.*)\s*$", re.I)
# Two questions Claude Code draws in other shapes since 2.1.358 (tools/fixtures/claude-2.1.358-*). One that
# comes while text sits unsent in the input box is drawn over the box, with no cursor on an answer:
# keys go to the text until it is sent or put aside. And a usage limit is followed by a question of
# its own, what to do until the reset, in place of the input box.
_DRAFT_HINT = re.compile(r"^\s*Send or clear your message to answer\b", re.I)
_DRAFT_YES = re.compile(r"^\s*1\.\s*Yes\b")
_LIMIT_ROW = re.compile(r"^\s*(?:❯\s*)?\d\.\s*Stop and wait for (?:the )?limit to reset\b", re.I)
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


def _over_draft(text):
    """The screen above the input box, when a question waits there for the text in the box to be sent
    or put aside; else None."""
    box = _box(text)
    above = [l for l in box[0] if l.strip()] if box else []
    return "\n".join(box[0]) if above and _DRAFT_HINT.match(above[-1]) else None


def _limit_menu(text):
    """True while Claude Code asks what to do about a usage limit it has just reached. It is no
    question for the admin: the console moves the chat on, or waits, by itself."""
    foot = _foot(text, 16)
    return bool(foot and _DIALOG_HINT.search(foot[-1]) and any(_LIMIT_ROW.match(l) for l in foot[-6:-1]))


def _dialog(text):
    """The question Claude Code is asking in place of its input box, or None.

    A dialog ends the screen with its key hints ("Esc to cancel · Tab to amend") and has no input box
    or mode line under it. `approve` is true when it is an approval with the cursor on "1. Yes", where
    Enter means yes, or one with "No" and "Yes" alone and the cursor on "No" (`down`).
    Anything else on screen, whatever it says, is not a dialog.
    `draft` is there, and true, when text unsent in the input box has to be out of the way first."""
    over = _over_draft(text)
    if over is not None:
        foot = _foot(over, 16)
        ask = next((i for i in range(len(foot) - 2, -1, -1) if _DIALOG_ASK.match(foot[i])), None)
        return {"approve": ask is not None and any(_DRAFT_YES.match(l) for l in foot[ask + 1:-1]), "draft": True}
    foot = _foot(text, 16)
    if not foot or not _DIALOG_HINT.search(foot[-1]) or _RUN.search(foot[-1]) or _limit_menu(text):
        return None
    ask = next((i for i in range(len(foot) - 2, -1, -1) if _DIALOG_ASK.match(foot[i])), None)
    approve = ask is not None and any(_DIALOG_YES.match(l) for l in foot[ask + 1:-1])
    down = ask is not None and bool(_DIALOG_NO_FIRST.search("\n".join(foot[ask + 1:-1])))
    return {"approve": True, "down": True} if down else {"approve": approve}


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
# A row of the list stands for one helper and, as "general-purpose (+6)", for the helpers it started.
_UNDER = re.compile(r"^\s*\S+\s+\S+\s+\(\+(\d+)\)")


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
            under = _UNDER.match(l)
            agents += 1 + (int(under.group(1)) if under else 0)
    sh = _SHELLS.search(box[2][0]) if box[2] else None
    return {"agents": agents, "shells": int(sh.group(1)) if sh else 0}


def _spinner_zone(text):
    """Where Claude Code draws its spinner: the four lines above the input box, no further. A
    spinner line higher up is an old one left on screen. A question drawn between the two ("Switch
    model?" during a turn, since 2.1.358) is stepped over."""
    box = _box(text)
    if not box:
        return _foot(text, 8)
    above = [l for l in box[0] if l.strip()]
    if above and _DIALOG_HINT.search(above[-1]):
        above = above[:max([i for i, l in enumerate(above) if l.startswith("────────")], default=len(above))]
    return above[-4:]


def _classify(text):
    if _dialog(text):
        return "needs-you"
    if _limit_menu(text):
        return "error"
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


_FAULTS = {}  # (where, chat, what) -> [when it was last written down, times it has happened since]
_BEAT = {}    # loop -> when it last began a look (time.monotonic), for the service's own watch


def _fault(where, s="", conv=""):
    """Write down the fault being handled: the whole of it in the journal, and a line in
    keeper.log, where "why did nothing happen" is read. The loops used to swallow every fault
    without a word. One fault from one place is written once in ten minutes, with how many times
    it came back in between: a loop that looks twice a second must not fill the disk."""
    import sys
    import traceback
    kind, exc, tb = sys.exc_info()
    last = traceback.extract_tb(tb)[-1] if tb else None
    at = "%s:%d" % (last.name, last.lineno) if last else "?"
    key, now = (where, conv, kind, at), time.time()
    seen = _FAULTS.get(key)
    if seen and now - seen[0] < 600:
        seen[1] += 1
        return
    if len(_FAULTS) > 200:
        _FAULTS.clear()
    _FAULTS[key] = [now, 0]
    traceback.print_exc()
    _keeper_log(s, conv, "fault in %s (%s): %s: %s" % (where, at, kind.__name__ if kind else "fault", " ".join(str(exc).split())[:200])
                + (f" ({seen[1]} more since it was last written down)" if seen and seen[1] else ""))


@contextlib.contextmanager
def _guard(where, s="", conv="", bad=None):
    """One chat's part of a loop's look, or one piece of work in it. A fault in it is written down
    and the look goes on to the next chat: it used to end the look for every chat after it. `bad`
    is a list that is given the fault's place, for a look that must know it was not whole."""
    try:
        yield
    except Exception:  # noqa: BLE001
        _fault(where, s, conv)
        if bad is not None:
            bad.append(conv or where)


def _each(where, s, bad=None):
    """This admin's chats, for a loop to look at one by one; none when they cannot be listed
    (tmux did not answer), which is written down like any other fault."""
    with _guard(where, s, "", bad):
        return _windows(s)
    return []


# --- one studio session per admin -----------------------------------------
# Every request names its admin in X-Console-User, set by nginx from Django's auth answer (a value
# sent by the browser is overwritten). Each admin has a tmux session `u-<name>` with its own
# conversation, queue and markers; nothing one admin does reaches another admin's session.
# A web page cannot send this service a request under the box's own name: but a page whose own
# name is made to resolve to this machine can reach a loopback port under THAT name. Where
# CONSOLE_HOSTS is set (the names nginx hands requests on under), any other name is refused.
_HOSTS = {h.strip().lower() for h in os.environ.get("CONSOLE_HOSTS", "").split(",") if h.strip()}


def _host_ok(headers):
    if not _HOSTS:
        return True
    host = (headers.get("Host") or "").strip().lower()
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name in _HOSTS or name in ("127.0.0.1", "localhost")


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
    """Every chat running in this admin's session: [{wid, conv, active, stopped}]. `stopped` is when
    the admin stopped the chat, for as long as nothing has been written to it since (0 otherwise)."""
    r = _tmux("list-windows", "-t", s, "-F", "#{window_id}\t#{window_active}\t#{@conv}\t#{@stopped}", timeout=6)
    if r.returncode == 124:
        raise TmuxSilent(s)
    if r.returncode != 0:
        return []
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 4 and parts[0].startswith("@"):
            out.append({"wid": parts[0], "active": parts[1] == "1", "conv": parts[2].strip(),
                        "stopped": int(parts[3]) if parts[3].strip().isdigit() else 0})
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


# --- what is happening on the step in hand, as it happens (ADR 0091) ------------------------------
# The record says nothing of a step until it ends. The box does: a command is a process under the
# chat's agent, its programs are named in /proc, and what it prints is a file one of them holds open
# (Claude Code's own, or the one the command sends it to). Between steps the agent's own status line
# tells thinking from writing from waiting for an answer.
_KIDS = [0.0, {}]
_WROTE = {}   # window -> the record's last growth, the tokens counted then, and whether anything moved since
_TICKS = os.sysconf("SC_CLK_TCK")
_TOKENS = re.compile(r"[↓↑]\s*([\d.]+)(k?)\s+tokens")
_ANY_SPIN = re.compile(r"^[·✢✳✶✻✽*]\s+\S.*…\s*\((.*)\)\s*$")
_LIVE_BYTES = 6000
# Programs that hold or trim another's output: named only when nothing else is running.
_HOLDERS = {"bash", "sh", "dash", "zsh", "timeout", "sudo", "nice", "ionice", "env", "xargs", "time", "tee", "cat", "tail", "head",
            "cut", "grep", "sed", "awk", "sort", "tr", "wc", "sleep", "conhost", "setsid", "nohup", "flock", "stdbuf"}
_KEEPS_BACK = {"tail", "head", "cut", "grep", "sed", "awk", "gawk", "mawk", "sort", "uniq", "tr", "wc", "jq"}
_SECRETISH = re.compile(r"(?i)\b([\w-]*(?:token|secret|passw(?:or)?d|api[_-]?key|authorization)[\w-]*[\"']?\s*[=:]\s*)(?:bearer\s+)?[^\s\"',;]{6,}")
_LONG_KEY = re.compile(r"(?<![\w/.-])(?=[\w-]*[a-z])(?=[\w-]*[A-Z])(?=[\w-]*\d)[\w-]{32,}(?![\w/.-])")


def _cmd_key(command):
    return re.sub(r"[^a-z0-9]+", "", str(command or "").lower())[:1500]


def _kids():
    """The processes of the box by their parent: {ppid: [(pid, seconds it has run)]}, a second old at most."""
    at, kids = _KIDS
    if time.time() - at < 1:
        return kids
    kids, up = {}, 0.0
    try:
        with open("/proc/uptime") as f:
            up = float(f.read().split()[0])
        names = [p for p in os.listdir("/proc") if p.isdigit()]
    except (OSError, ValueError):
        names = []
    for p in names:
        try:
            with open("/proc/%s/stat" % p) as f:
                row = f.read().rsplit(")", 1)[1].split()
            kids.setdefault(row[1], []).append((p, max(0, up - int(row[19]) / _TICKS)))
        except (OSError, ValueError, IndexError):
            continue
    _KIDS[:] = [time.time(), kids]
    return kids


def _args(pid):
    try:
        with open("/proc/%s/cmdline" % pid, encoding="utf-8", errors="replace") as f:
            return [a for a in f.read().split("\0") if a]
    except OSError:
        return []


def _under(pid):
    """A process and everything under it, parents first: [(pid, seconds it has run)]."""
    kids, out, queue = _kids(), [], [pid]
    while queue and len(out) < 200:
        for c in kids.get(queue.pop(0), []):
            out.append(c)
            queue.append(c[0])
    return out


def _commands(wid):
    """The commands running under a chat's agent, its helpers' among them: [{pid, key, secs}]."""
    pane_pid = _tmux("display-message", "-p", "-t", wid, "#{pane_pid}").stdout.strip()
    kids, out, queue = _kids(), [], [(pane_pid, 0)]
    while queue:
        pid, deep = queue.pop(0)
        for c, secs in kids.get(pid, []):
            args = _args(c)
            text = args[-1] if len(args) > 2 and args[-2] == "-c" else ""
            if "/shell-snapshots/" in text:
                out.append({"pid": c, "key": _cmd_key(text.split("eval ", 1)[-1]), "secs": int(secs)})
            elif deep < 4:
                queue.append((c, deep + 1))
    return out


def _program(pids):
    """The program at work in a command, named without its arguments, which may hold anything:
    "check_page.py", "docker build". The newest that is not only holding another's output."""
    held = ""
    for pid in reversed(pids):
        args = _args(pid)
        if not args or args[0].startswith("("):
            continue
        name, script = os.path.basename(args[0]).lstrip("-"), ""
        if re.match(r"(python|node|bash|sh|perl|ruby|deno|bun)[\d.]*$", name):
            for a in args[1:]:
                if a in ("-c", "-e", "-"):
                    break
                if not a.startswith("-"):
                    script = os.path.basename(a)
                    break
            if name in _HOLDERS and not script:
                continue
        elif len(args) > 1 and re.fullmatch(r"[a-z][a-z:-]{1,20}", args[1]) and name not in _HOLDERS:
            script = name + " " + args[1]
        said = _one_line(script or name, 40)
        if not re.fullmatch(r"[\w.@+: -]+…?", said):
            continue
        if script or name not in _HOLDERS:
            return said
        held = held or ("" if name in ("bash", "sh", "dash", "zsh") else said)
    return held


def _printed(pids, secs, lines=3, skip=""):
    """What a command has printed last: (lines, seconds since, bytes when it is not text, the file they
    are in, whether lines before them were left off). The copy a `tee` keeps counts too. `skip` is a
    file not to look in."""
    best = None
    for pid in pids:
        for fd in ("1", "2") + (("3", "4", "5") if os.path.basename((_args(pid) or [""])[0]) == "tee" else ()):
            p = "/proc/%s/fd/%s" % (pid, fd)
            try:
                st, src = os.stat(p), os.readlink(p)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_size and st.st_mtime >= time.time() - secs - 2 and (not best or st.st_mtime > best[0]) and src != skip:
                best = (st.st_mtime, st.st_size, p, src)
    if not best:
        return [], None, 0, "", False
    room = max(_LIVE_BYTES, lines * 200)
    src = best[3]
    try:
        with open(best[2], "rb") as f:
            f.seek(max(0, best[1] - room))
            data = f.read(room)
    except OSError:
        return [], None, 0, "", False
    age = max(0, int(time.time() - best[0]))
    if b"\0" in data:
        return [], age, best[1], src, False
    rows = re.split(r"[\r\n]+", _ANSI.sub("", data.decode("utf-8", "replace")))
    rows = [re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", r).rstrip() for r in (rows[1:] if best[1] > room and len(rows) > 1 else rows)]
    rows = [_LONG_KEY.sub("…", _SECRETISH.sub(r"\1…", r))[:300] for r in rows if re.search(r"\w", r)]
    return rows[-lines:], age, 0, src, best[1] > room or len(rows) > lines


def _behind_pipe(pids):
    """True when a command's output goes through a program that passes it on at the end (`| tail`)."""
    for pid in pids:
        if os.path.basename((_args(pid) or [""])[0]) in _KEEPS_BACK:
            try:
                if stat.S_ISFIFO(os.stat("/proc/%s/fd/0" % pid).st_mode):
                    return True
            except OSError:
                continue
    return False


def _live_command(c, lines=3):
    pids = [c["pid"]] + [p for p, _ in _under(c["pid"])]
    out, age, wrote = _printed(pids, c["secs"], lines)[:3]
    return {"secs": c["secs"], "run": _program(pids[1:]), "out": out, "age": age, "wrote": wrote,
            "held": not out and not wrote and _behind_pipe(pids)}


def _between(wid, conv, pane):
    """Between steps: {is: "thinking" | "writing" | "waiting" | "", secs}, from the agent's status line.
    Its token count stands still while a step is written out, so "writing" is what follows thinking or
    a moving count; "waiting" is said only when the step before was seen to end and nothing has moved
    since."""
    said = next((m.group(1) for m in (_ANY_SPIN.match(l.strip()) for l in reversed((pane or "").splitlines())) if m), "")
    m = _TOKENS.search(said)
    tokens = int(float(m.group(1)) * (1000 if m.group(2) else 1)) if m else 0
    try:
        grew = os.path.getmtime(_transcript(conv))
    except OSError:
        return None
    was = _WROTE.get(wid)
    if not was or was["grew"] != grew:
        if len(_WROTE) > 64:
            _WROTE.clear()
        _WROTE[wid] = was = {"grew": grew, "tokens": tokens, "moved": False, "saw": bool(was)}
    was["moved"] = was["moved"] or tokens > was["tokens"] or "thinking" in said or "thought for" in said
    return {"is": "thinking" if "thinking" in said else "writing" if was["moved"] else "waiting" if was["saw"] else "",
            "secs": max(0, int(time.time() - grew))}


def doing_now(s, conv=""):
    """What a chat is doing this second, for the page to ask about every second or so: {commands: [{id,
    label, now, secs, run, out, age, wrote}], between}. `now` is the step it waits on; the others were
    left running. A helper's commands are not among them: they are in the helper's own steps."""
    conv, cur = _named(s, conv)
    if not cur:
        return {"ok": True, "commands": [], "between": None}
    path, got = _transcript(conv), []
    with _READ_LOCK:
        r = _reader(path) if path else None
        steps = [(k, w["cmd"], w["res"] is None, w["card"].get("label") or "") for k, w in r["steps"].items() if w.get("cmd")] if r else []
    for c in _commands(cur["wid"]):
        mine = next((w for w in reversed(steps) if c["key"].startswith(w[1])), None)
        if mine:
            got.append(dict(_live_command(c), id=mine[0], label=mine[3], now=mine[2]))
    got.sort(key=lambda j: (not j["now"], j["secs"]))
    between = None
    if not _live_step(conv):
        pane = _pane(cur["wid"]) or ""
        if _read(cur["wid"], pane)["activity"] == "working":
            between = _between(cur["wid"], conv, pane)
    return {"ok": True, "commands": got[:6], "more": max(0, len(got) - 6), "between": between}


def _kept_file(shown):
    """The file Claude Code said it keeps the output of a command left running in, "" when it named none."""
    m = re.search(r"written to: (/tmp/claude-\d+/[\w./-]+/tasks/\w+\.output)", shown or "")
    return m.group(1) if m and ".." not in m.group(1) else ""


def _left_output(shown):
    """What a command left running printed, from the file Claude Code kept it in: "" when it printed
    nothing, None when that file is gone (what the agent was told then is a note to it about the
    file, not the command's output). A result that names no file is shown as it is."""
    path = _kept_file(shown)
    if not path or os.path.islink(path):
        return shown or ""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - _STEP_CUT))
            return _ANSI.sub("", f.read().decode("utf-8", "replace"))
    except OSError:
        return None


def _shell_file(pid):
    try:
        return os.readlink("/proc/%s/fd/1" % pid)
    except OSError:
        return ""


def _step_command(cmds, key, at, end, kept=""):
    """Which of a chat's running commands a step started, None when that one is over. The words of a
    command do not say: on 2026-12-28 a step that had ended minutes before was shown as running, with
    the lines of the same command started again by a later step. A command left running is the one
    whose shell writes to the file the step was told of; failing that, and for a step still waited
    on, it is one that began after the step was asked for (`at`) and before it was answered (`end`).
    Of two that fit, the one whose words go on least past the step's."""
    now = time.time()
    same = sorted((c for c in cmds if key and c["key"].startswith(key)), key=lambda c: len(c["key"]))
    if kept:
        named = next((c for c in same if _shell_file(c["pid"]) == kept), None)
        if named:
            return named
    return next((c for c in same if (not at or now - c["secs"] >= at - 5) and (not end or now - c["secs"] <= end + 5)), None)


def _command_of(conv, inp, at=0, end=0, shown=""):
    """The running command a step started, for the step opened on the page; None when it is over.
    `own` is the last of what it has put out itself (the file Claude Code keeps, which becomes the
    step's output); `side` the last lines of another file a program of it writes to, named in `file`."""
    w = next((w for o in _admin_sessions() for w in _windows(o) if w["conv"] == conv), None)
    c = _step_command(_commands(w["wid"]), _cmd_key(inp.get("command")), at, end, _kept_file(shown)) if w else None
    if not c:
        return None
    pids = [c["pid"]] + [p for p, _ in _under(c["pid"])]
    own, age, wrote, src, more = _printed(pids[:1], c["secs"], 80)
    side, side_age, side_wrote, file, side_more = _printed(pids, c["secs"], 80, skip=src or "-")
    ages = [a for a in (age, side_age) if a is not None]
    return {"run": _program(pids[1:]), "own": own, "more": more, "file": file, "side": side, "side_more": side_more,
            "wrote": wrote or side_wrote, "age": min(ages) if ages else None,
            "held": not (own or side or wrote or side_wrote) and _behind_pipe(pids)}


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
# The line that closes a turn: the words above it are its answer, which the record holds whole.
_TURN_END = re.compile(r"^✻ (?:\w+ for \d|Waiting for \d+ background )")
_LIST_ITEM = re.compile(r"^(?:[-•*] |\d+[.)] |\s{2,}\S|\||```)")
_BULLET = re.compile(r"^\s*(?:[-•*]|\d+[.)]) +")
_NOTES_LOCK = threading.Lock()
_NOTES_MEM = {}   # conversation -> [{at, text, k}] as kept on disk
_NOTE_LIVE = {}   # window -> (key of the block now being written, when it was first seen)


def _note_key(text):
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())[:80]


def _unwrap(block):
    """The lines of one block as the screen drew them (wrapped at its width) put back into
    paragraphs. A blank line parts paragraphs; a list item, a table row or an indented line keeps
    its own line, and the lines a list item was wrapped onto go back into it."""
    out, para, item = [], [], None
    for line in block + [""]:
        if not line.strip():
            if para:
                out.append(" ".join(para))
                para = []
            if out and out[-1] != "":
                out.append("")
            item = None
            continue
        indent = len(line) - len(line.lstrip())
        bullet = _BULLET.match(line)
        if item is not None and not para and not bullet and indent == item:
            out[-1] += " " + line.strip()
            continue
        item = len(bullet.group(0)) if bullet else None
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
        return l.startswith("  ") and not _STEP_HEAD.match(l) and not l.lstrip().startswith("⎿") and "(ctrl+o" not in l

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
        settled = k < len(lines) and (lines[k].startswith("● ") or bool(_STEP_HEAD.match(lines[k])) or "(ctrl+o" in lines[k])
        # A long note is drawn as a short version of itself, marked as one: the mark is not its words.
        said = re.sub(r"\s*·\s*summary\s*$", "", _unwrap(block))
        if len(_note_key(said)) >= 8 and not (k < len(lines) and _TURN_END.match(lines[k])):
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
    return found[-1][0][:6000] if found and not found[-1][1] else ""


def _note_pane(wid):
    """A chat's screen with what has scrolled off it: words longer than the screen begin up there."""
    r = _tmux("capture-pane", "-p", "-t", wid, "-S", "-250", timeout=6)
    return r.stdout if r.returncode == 0 else ""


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
    # Claude Code's list names helpers long finished, or stopped by the admin, and five at most with
    # "↓ N more", and takes a helper waiting on its own background work for finished: their notes and
    # records say which are at work (ADR 0059, 0063). A screen that lists none is the second witness
    # against a restart, which takes helpers away: then only a helper whose record is growing or whose
    # own background command is still running is counted.
    conv = _conv_of(target)
    crew = _crew(conv) if conv else None
    if crew is not None:
        on = [h for h in crew if h["state"] == "working"]
        if not out["helpers"]["agents"]:
            now, held = time.time(), _held_tasks() or set()
            on = [h for h in on if now - h["updated"] < HELPER_FRESH or _helper_tail(
                os.path.join(_PROJ, conv, "subagents", "agent-" + h["agent"] + ".jsonl"))[1] & held]
        out["helpers"]["agents"] = len(on)
    if out["activity"] in ("idle", "error"):
        span, _, conv = _writing(target)
        if span >= MOVING_FOR and _open_tail(conv):
            out.update(activity="working", by="writes")
            # An input box with helpers listed under it is read rightly: the turn ended to wait for
            # them, and the writes are their own lines counting up. Not a screen to learn from.
            if span >= MISREAD_FOR and not (out["helpers"].get("agents") or out["helpers"].get("shells")):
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


def _conv_of(target):
    """The conversation id of a window (or of a session's chat on screen), "" when tmux cannot say."""
    r = _tmux("display-message", "-p", "-t", target, "#{@conv}", timeout=6)
    return r.stdout.strip() if r.returncode == 0 else ""


def _live_activity(s):
    return _read(s, _pane(s))


def _agents(la):
    """How many helper agents a chat has at work, from what _read answered for it."""
    return (la.get("helpers") or {}).get("agents", 0)


# --- reading conversations from the .jsonl transcripts --------------------------------
_META = {}


# A run of 28 characters or more with a digit in it, and no space, slash or dot: a code, a key or a
# token, which has no place in a list that is open on a phone.
_LONG_RUN = re.compile(r"(?<![\w/.-])(?=[\w+=#~-]*\d)[\w+=#~-]{28,}(?![\w+=#~/.-])")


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
        s = " ".join(_LONG_RUN.sub("(a code)", _said(s, 80)).split())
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
    words = "First request:\n" + _said(d["first"])[:700]
    if d["ask"] and d["ask"] != d["first"]:
        words += "\n\nLatest request:\n" + _said(d["ask"])[:500]
    if d["answer"]:
        words += "\n\nLatest answer begins:\n" + d["answer"][:500]
    r = _small_ask(words, _TITLE_ASK)
    if r is None:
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
        if time.time() - have.get("tried", 0) < min(86400, 3600 * 2 ** max(0, min(have.get("failed", 0), 9) - 1)):
            continue
        todo.append((mtime, conv, path, size))
    for mtime, conv, path, size in sorted(todo, reverse=True):
        d = _digest(path, mtime)
        # From its first message on: a chat whose first turn runs for hours is the one he looks for (ADR 0104).
        if not d["first"]:
            continue
        name = _name_it(d)
        entry = dict(titles.get(conv) or {})
        if name:
            # Named early, a chat is named again once there is much more of it, not at every doubling of nothing.
            entry = {"title": name, "size": max(size, 250000)}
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


def _records_of(s):
    """(id, record, when it last changed) of every chat this admin may see: not another admin's, and
    not one open in another admin's window."""
    elsewhere, out = _live_elsewhere(s), []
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
            out.append((sid, path, os.path.getmtime(path)))
        except OSError:
            continue
    return out


_FINDING = threading.Lock()


def find_chats(s, q):
    """The chats in which these words were said, by the admin or in an answer, newest chat first,
    each with the newest line that says them (ADR 0104). The records are gigabytes, nearly all of it
    what tools printed, so grep picks the lines and only those are read. One search at a time."""
    q = " ".join((q or "").split())[:80]
    if len(q) < 3:
        return {"ok": True, "q": q, "found": []}
    if not _FINDING.acquire(timeout=6):
        return {"ok": False, "error": "busy", "q": q}
    try:
        paths = {path: (sid, mtime) for sid, path, mtime in _records_of(s)}
        if not paths:
            return {"ok": True, "q": q, "found": []}
        r = subprocess.run(["grep", "-a", "-i", "-F", "-Z", "-l", "--", json.dumps(q, ensure_ascii=False)[1:-1], *paths],
                           capture_output=True, timeout=10, env=dict(os.environ, LC_ALL="C.UTF-8"), stdin=subprocess.DEVNULL)
        found, until = [], time.monotonic() + 8
        for path in sorted((p for p in r.stdout.decode("utf-8", "replace").split("\0") if p in paths), key=lambda p: -paths[p][1]):
            if len(found) >= 40 or time.monotonic() > until:
                break
            hit = _last_said(path, q)
            if hit:
                sid = paths[path][0]
                found.append(dict(hit, id=sid, title=_title(sid) or _title_and_preview(path)[0]))
        return {"ok": True, "q": q, "found": found}
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "error": "failed", "q": q}
    finally:
        _FINDING.release()


def _last_said(path, q):
    """The newest thing said in this record that holds these words, as the line around them; None
    when only a tool's output or the agent's own notes do."""
    want, hit = q.lower(), None
    pick = subprocess.Popen(["grep", "-a", "-i", "-F", "--", json.dumps(q, ensure_ascii=False)[1:-1], path],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C.UTF-8"))
    with pick:
        for line in pick.stdout:
            # What a tool printed is a `user` row too, and the long one: it is passed over unread.
            if len(line) > 400000 or b'"tool_result"' in line[:2000] or not (b'"type":"user"' in line or b'"type":"assistant"' in line):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            m = o.get("message") if isinstance(o, dict) and isinstance(o.get("message"), dict) else {}
            c = m.get("content")
            text = c if isinstance(c, str) else "\n".join(b.get("text") or "" for b in c or () if isinstance(b, dict) and b.get("type") == "text")
            if o.get("type") == "user" and (not _typed(o) or text.startswith("<")):
                continue
            text = " ".join(re.sub(r"\*\*|`|^\s*(?:[-*]|#+)\s+", "", _said(text), flags=re.M).split())
            at = text.lower().find(want)
            if at >= 0:
                a = max(0, at - 40)
                a = text.rfind(" ", 0, a) + 1 if a else 0
                hit = {"line": _LONG_RUN.sub("(a code)", ("\u2026" if a else "") + text[a:at + len(q) + 110]),
                       "yours": o.get("type") == "user", "at": _at(o)}
    return hit


def conversations(s):
    """This admin's conversations: the ones their session started, plus older ones from before
    sessions were per admin. Another admin's conversations, and anything open in another
    admin's window, are left out. `live` marks the chat on screen; `running` every chat that has
    a window, with what it is doing now."""
    wins = _windows(s)
    cur = _current(s, wins)
    live = (cur["conv"] if cur else "") or _sidecar(s)
    running = {w["conv"]: _live_activity(w["wid"]) for w in wins if w["conv"]}
    with _QLOCK:
        held = [i.get("conv") for i in _q_load(s)]
    out = []
    for sid, path, mtime in _records_of(s):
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
            # A chat at work is said by the step it is on, in the chat's own words, not by its screen.
            "preview": ((_live_step(sid, last=True) or preview) if act and act["activity"] == "working" else preview)[:120],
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
    """(how the site says it is, the build it serves), asked of the site itself: /health/ (JSON), or
    where a site has none, /healthz ("ok build-<sha>")."""
    # nginx on loopback with the public Host header; the Cloudflare tunnel terminates TLS
    # in front of this box, so the local hop is plain HTTP.
    import urllib.request
    for path in ("/health/", "/healthz"):
        try:
            req = urllib.request.Request("http://127.0.0.1" + path, headers={
                "Host": HEALTH_HOST, "X-Forwarded-Proto": "https"})
            with urllib.request.urlopen(req, timeout=6) as r:
                said = r.read(4096).decode()
            if path == "/health/":
                j = json.loads(said)
                return _health_word(j), j.get("build", "")
            m = re.match(r"(\w+) (build-[0-9a-f]+)\s*$", said)
            if m:
                return m.group(1), m.group(2)
        except Exception:  # noqa: BLE001
            continue
    return "unreachable", ""


def _live_sha():
    build = _site_health()[1]
    return build[len("build-"):] if build.startswith("build-") else build


def versions():
    """Published versions newest-first, marking whichever is actually live (after an undo the
    live build is an earlier publish, not the newest row). `back` is how many publishes before
    the live one a row is: what Restore asks for. A row newer than the live one (a Restore went past
    it) counts below zero where the site's command goes forward too, and has none where it does not. When the site cannot say what it serves, the newest row stands for it, the
    same rule start_undo uses."""
    live = _live_sha()
    out = [{"sha": o.get("sha", ""), "summary": o.get("summary", ""), "at": o.get("at", 0)}
           for o in _publish_seq()]
    out.reverse()
    cur = next((i for i, e in enumerate(out) if live and e["sha"] == live), 0)
    for i, e in enumerate(out):
        e["current"] = i == cur
        e["back"] = i - cur if UNDO_FORWARD else max(0, i - cur)
    return out


def _undo_asked(who, target, summary, ok):
    """Who pressed Restore, on what, and whether it took: the ledger's own row has no name, and the
    operator is texted what a studio's admin does (tools/studio-heard.py, ADR 0060)."""
    try:
        with open(os.path.join(LIVE_DIR, "undone.jsonl"), "a") as f:
            f.write(json.dumps({"at": int(time.time()), "who": who, "sha": target, "summary": summary, "ok": ok}) + "\n")
    except OSError as exc:
        # live/ is the service's own; claude-control/ is root's in a studio, and written there it was
        # refused in silence, so no Restore was ever texted (2026-12-31).
        print(f"restore not written down: {exc}", file=sys.stderr, flush=True)


def start_undo(n, who=""):
    """Kick off `site undo` in the background (a rebuild outlasts the proxy timeout) and
    return the build it will land on, so the console can poll until it's live."""
    if "versions" not in FEATURES or not UNDO_CMD:
        return {"ok": False, "error": "this console has no versions to put back"}
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 0
    if n == 0 or (n < 0 and not UNDO_FORWARD):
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
        return {"ok": False, "error": "there's no version there to put back"}
    target = seq[t].get("sha", "")
    with _undo_lock:
        if _undo["running"]:
            return {"ok": False, "error": "already putting a version back"}
        _undo.update(running=True, target=target, since=int(time.time()), error="")

    def run():
        ok = False
        try:
            logp = os.path.join(HOME, "claude-control", "undo.log")
            with open(logp, "ab") as logf:
                ok = subprocess.run([*UNDO_CMD, str(n)], cwd=CWD,
                                    stdout=logf, stderr=logf, timeout=1800).returncode == 0
        except Exception as exc:  # noqa: BLE001
            _undo["error"] = str(exc)
        finally:
            if not ok and not _undo["error"]:
                _undo["error"] = "it was not put back"
            _undo["running"] = False
            _undo_asked(who, target, seq[t].get("summary", ""), ok)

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
    owner goes there; the rest is for Web Push. Returns how it went, for the line kept of every
    notification: "off" (no channel), "skipped" (not for this channel), "ok", or "failed: why"."""
    c = _ntfy_cfg()
    url = c.get("NTFY_URL", "").strip("'\"").rstrip("/")
    topic = c.get("NTFY_TOPIC", "").strip("'\"")
    token = c.get("NTFY_TOKEN", "").strip("'\"")
    if not url:
        return "off"
    if NTFY_MIN == "high" and priority not in ("high", "urgent"):
        return "skipped"
    try:
        import urllib.request
        req = urllib.request.Request(
            url + ("/" + topic if topic else ""), data=message.encode("utf-8"),
            headers={"Title": title.encode("ascii", "replace").decode(), "Priority": priority, "Tags": tags, "Click": CONSOLE_URL})
        if token:
            req.add_header("Authorization", "Bearer " + token)
        urllib.request.urlopen(req, timeout=8)
        return "ok"
    except Exception as exc:  # noqa: BLE001
        return "failed: " + (str(exc) or type(exc).__name__).replace(url, "(the channel)")[:120]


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


PHONES = os.path.join(LIVE_DIR, "push-devices.json")
_UNHEARD = {}


def push_state(device, said):
    """What one browser says of its own notifications, kept by its name: whether it may show them,
    whether they were switched off or put off there, whether it holds a subscription. The box can
    see that nothing is subscribed, and only the browser knows why (ADR 0103)."""
    row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "allowed": re.sub(r"[^a-z]", "", str(said.get("allowed", "")))[:12],
           **{k: bool(said.get(k)) for k in ("off", "later", "subscribed", "installed")}}
    with _PUSH_LOCK:
        try:
            with open(PHONES, encoding="utf-8") as f:
                rows = json.load(f)
        except (OSError, ValueError):
            rows = {}
        rows[re.sub(r"[^\w ./;:()-]", "", device or "")[:160] or "a browser"] = row
        rows = dict(sorted(rows.items(), key=lambda kv: kv[1].get("at", ""))[-12:])
        with open(PHONES + ".tmp", "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)
        os.replace(PHONES + ".tmp", PHONES)
    return {"ok": True}


def push_unheard(s):
    """How many of this admin's finished and waiting chats were announced since a browser last
    showed one, and the day of the first: what "nothing is subscribed" has cost."""
    try:
        mtime = os.path.getmtime(NOTIFIED)
    except OSError:
        return {}
    if _UNHEARD.get(s, (0,))[0] != mtime:
        n, since = 0, ""
        try:
            with open(NOTIFIED, encoding="utf-8") as f:
                for line in f:
                    try:
                        o = json.loads(line)
                    except ValueError:
                        continue
                    if o.get("to") != s:
                        continue
                    if o.get("browsers"):
                        n, since = 0, ""
                    elif o.get("kind") in ("done", "ask") and not o.get("again"):
                        n, since = n + 1, since or str(o.get("at", ""))[:10]
        except OSError:
            return {}
        _UNHEARD[s] = (mtime, {"n": n, "since": since} if n else {})
    return _UNHEARD[s][1]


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
                            "tag": "hello", "url": CONSOLE_URL, "kind": "info", "at": int(time.time())})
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


# What kind of news a notification is, for the icon the browser shows it with: told from the tag
# the same word goes to ntfy under.
_NOTE_KINDS = (("white_check_mark", "done"), ("raising_hand", "ask"), ("warning", "warn"))


def _blurb(text, n=170):
    """The start of an answer as a notification can show it: no markdown marks, no code, cut where
    a sentence ends when one ends in reach, at a word otherwise, and said to be cut."""
    text = re.sub(r"```.*?(?:```|$)", " ", text or "", flags=re.S)
    text = re.sub(r"\[([^\]\n]{1,200})\]\([^)\s]{1,500}\)", r"\1", text)
    text = re.sub(r"^[ \t]{0,8}(?:[#>]+|[-*+])[ \t]+", "", text, flags=re.M)
    text = " ".join(re.sub(r"[*`|]+", "", text).split())
    if len(text) <= n:
        return text
    cut = text[:n]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if end >= n * 0.45:
        return cut[:end + 1]
    return cut[:cut.rfind(" ")].rstrip(",;:") + "…" if " " in cut else cut[:n - 1] + "…"


# A finished chat's notification is written for the lock screen it is read on, not cut from the
# answer: one small request, the way a chat is named, for what is now true and what, if anything,
# the answer needs from the reader (ADR 0030, amendment). It is asked off the notifier's own loop,
# one at a time, and when it cannot be had the start of the answer is sent as before.
_NOTE_ASK = ("You write what a phone notification says when a piece of work has finished, for the person who asked for it. "
             "They read it on a lock screen to decide whether to open the chat.\n\n"
             "Reply with exactly two lines and nothing else:\n"
             "Outcome: what is now true, or what was found. Lead with the result, not with what was done to get it.\n"
             "Needs: what the answer needs from them (a decision, an approval, a step only they can take), or the single word none. "
             "Something merely worth knowing is not a need.\n\n"
             "Each at most 100 characters. Plain words, the way you would tell them in passing. No markdown, no quotes, no emoji, "
             "no commit ids or build numbers, no \"I\".")
_NOTE_LOCK = threading.Lock()


def _note_parse(text):
    """(outcome, what it needs) from the model's two lines, the second "" when it needs nothing;
    None when the reply is not in that form."""
    got = {}
    for line in (text or "").splitlines():
        m = re.match(r"\s{0,4}(outcome|needs)\s{0,2}:\s{0,4}(.{0,400})$", line, re.I)
        if m and m.group(1).lower() not in got:
            got[m.group(1).lower()] = " ".join(m.group(2).strip(" \"'`*").split())
    outcome, needs = got.get("outcome", ""), got.get("needs", "")
    if needs.lower().strip(" .") in ("none", "nothing", "no", "n/a"):
        needs = ""
    if not outcome or len(outcome) > 180 or len(needs) > 180:
        return None
    return outcome, needs


def _note_words(asked, said):
    """Ask the model what a finished chat's notification should say: (outcome, needs) or None."""
    words = "They asked:\n" + (asked or "")[:700] + "\n\nThe answer they were given:\n" + (said if len(said) <= 3600 else said[:2600] + "\n[...]\n" + said[-900:])
    with _NOTE_LOCK:
        r = _small_ask(words, _NOTE_ASK, timeout=40)
    return _note_parse(r.stdout) if r and r.returncode == 0 else None


def _spell(sec):
    sec = max(0, int(sec))
    return "%ds" % sec if sec < 60 else "%d min" % round(sec / 60) if sec < 3600 else "%dh %dm" % (sec // 3600, sec % 3600 // 60)


def _turn_facts(out):
    """(what was asked, what was answered, "12 min · 34 steps") for the last finished turn of a
    record's messages; ("", "", "") when it has none."""
    i = next((n for n in range(len(out) - 1, -1, -1) if out[n].get("end")), -1)
    if i < 0:
        return "", "", ""
    a = _turn_start(out, i)
    asked = out[a].get("text", "") if out[a].get("role") == "user" else ""
    said = " ".join(b["text"] for b in out[i]["blocks"] if b["kind"] == "text")
    steps = sum(1 for m in out[a:i + 1] for b in m.get("blocks", ()) if b["kind"] == "tool")
    took = (out[i].get("at") or 0) - (out[a].get("at") or 0) if asked else 0
    facts = [_spell(took)] if took >= 20 else []
    if steps:
        facts.append("%d step%s" % (steps, "" if steps == 1 else "s"))
    return asked, said, " · ".join(facts)


def _say_done(s, conv, asked, said, facts, fallback, priority, tags, left=None):
    """Tell the admin a chat's turn is over, in words written for the notification. When the answer
    needs something from them it says so first, under a title and an icon that say so too. `left`
    is what the chat still has running (helpers, commands): its turn is over but it is not done, it
    will carry on by itself when they report, and that is said quietly instead of "Done"."""
    got = _note_words(asked, said) if said else None
    if _watching(s, conv):
        return  # they opened it while the words were being written
    name = _chat_name(conv)
    agents, shells = (left or {}).get("agents", 0), (left or {}).get("shells", 0)
    running = " and ".join(x for x in ("%d helper%s" % (agents, "" if agents == 1 else "s") if agents else "",
                                       "%d command%s" % (shells, "" if shells == 1 else "s") if shells else "") if x)
    if got and got[1]:
        notify(s, f"Asks you: {name}", "\n".join(x for x in (got[1], got[0], facts) if x), conv, "normal", priority, "raising_hand")
    elif running:
        notify(s, f"Still going: {name}", "\n".join(x for x in (got[0] if got else _blurb(said) or fallback, running + " still running" + (" · " + facts if facts else "")) if x),
               conv, "low", "low", "", quiet=True)
    else:
        notify(s, f"Done: {name}", "\n".join(x for x in (got[0] if got else _blurb(said) or fallback, facts) if x), conv, "normal", priority, tags)


def notify(s, title, message, conv="", urgency="normal", priority="default", tags="", relay=True, quiet=False, page=""):
    """Tell the admin something happened in a chat: on their phone or browser by Web Push, and by
    ntfy where that is set up (`relay` is off for word that already went there by its own road).
    `conv` lets a tap on the notification open that chat. `quiet` is word that should be there to
    read and not make the phone sound. `page` is one of the console's own pages a tap opens instead."""
    kind = next((k for tag, k in _NOTE_KINDS if tag in (tags or "")), "info")
    payload = {"title": title, "body": message, "tag": conv or "console", "chat": conv, "url": CONSOLE_URL,
               "kind": kind, "at": int(time.time()), **({"quiet": True} if quiet else {}), **({"page": page} if page else {})}
    said = _notify_owner(title, message, priority, tags) if relay else "off"
    reached, failed = _push_all(s, _subs(s) if webpush else [], payload, urgency)
    _noted(s, title, message, kind, conv, reached, said, len(failed))
    if said.startswith("failed") or failed:
        threading.Thread(target=_notify_again, args=(s, title, message, conv, kind, priority, tags, urgency, payload,
                                                     said.startswith("failed"), failed), daemon=True).start()


def _push_all(s, subs, payload, urgency):
    """Send one notification to these browsers: (how many it reached, the ones a send failed for).
    A browser that has gone is forgotten."""
    gone, reached, failed = [], 0, []
    for sub in subs:
        try:
            sent = _push_send(sub, payload, urgency)
        except Exception:  # noqa: BLE001  (a keys file that cannot be read: said in the journal, the look goes on)
            import traceback
            traceback.print_exc()
            failed.append(sub)
            break
        reached += sent == "ok"
        if sent == "gone":
            gone.append(sub["endpoint"])
        elif sent != "ok":
            failed.append(sub)
    if gone:
        with _PUSH_LOCK:
            _subs_save(s, [x for x in _subs(s) if x["endpoint"] not in gone])
    return reached, failed


NOTIFY_RETRY = 20  # seconds before a notification that did not go out is sent once more


def _notify_again(s, title, message, conv, kind, priority, tags, urgency, payload, ntfy, subs):
    """A send that failed is tried once more, a little later and apart from the loop that said it
    (a push service that answered 500, the droplet's ntfy away for a moment): until 2026-12-18 a
    failure was swallowed and the word was simply never said. How the second try went is a line
    of its own in the record of what was told."""
    time.sleep(NOTIFY_RETRY)
    said = _notify_owner(title, message, priority, tags) if ntfy else "off"
    reached, failed = _push_all(s, subs, payload, urgency)
    _noted(s, title, message, kind, conv, reached, said, len(failed), again=True)


NOTIFIED = os.path.join(LIVE_DIR, "notified.log")


def _noted(s, title, message, kind, conv, reached, ntfy="off", push_failed=0, again=False):
    """Keep what the admin was told, a line each: when "the notification said something odd" is
    asked about later, this is where it is read. The newest few hundred are kept. Each line says
    how the sending went: the browsers it reached and the ones it failed for, and the ntfy channel's
    answer ("ok", "off", "skipped" for word that is not for that channel, or "failed: why"). A
    line with "again" is the second try of the one before it."""
    try:
        if os.path.exists(NOTIFIED) and os.path.getsize(NOTIFIED) > 300000:
            with open(NOTIFIED, encoding="utf-8") as f:
                kept = f.readlines()[-300:]
            with open(NOTIFIED + ".tmp", "w", encoding="utf-8") as f:
                f.writelines(kept)
            os.replace(NOTIFIED + ".tmp", NOTIFIED)
        fd = os.open(NOTIFIED, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "to": s, "kind": kind, "title": title, "body": message,
                                "chat": conv, "browsers": reached, "push_failed": push_failed, "ntfy": ntfy,
                                **({"again": True} if again else {})}, ensure_ascii=False) + "\n")
    except OSError:
        pass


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


# The rows a command typed into the box writes as the user's (a /model the console typed to move a
# chat where it stands: the caveat, the command, what it printed). They are no turn of the chat's: a
# failed answer stays the record's last word, and a dismissed one stays dismissed (ADR 0078).
_LOCAL_COMMAND = re.compile(r"\s*<(?:local-command-[a-z]+|command-(?:name|message|args))>")


def _local_command(content):
    return bool(_LOCAL_COMMAND.match(_text_of(content)))


def _clean_user(text):
    text = (text or "").strip()
    # hide the wrappers Claude Code injects (command markers, caveats, tool bookkeeping).
    if not text or _WRAPPER.match(text) or text.startswith(("Caveat:", "[Request interrupted")):
        return ""
    if "<command-name>" in text or "<local-command" in text or "tool_use_id" in text:
        return ""
    return text


_MARK = "[attached: "


def _said(text, room=0):
    """A message as its words. A file attached to it travels at its end, each on a line of its own,
    `[attached: <path>]`, which is what the agent reads (ADR 0036). In a chat's name and in the
    line under it the file is named, not spelled out. Claude Code's own copy of the last message
    has its lines run together and is cut at 200 characters, so the end of the text is what is
    read, not its lines, and a marker the cut fell inside still counts. `room` is how long the
    answer may be: the words give way, the file's name stays."""
    text = text or ""

    def markers(rest):
        found = []
        while rest.endswith("]"):
            at = rest.rfind(_MARK)
            inner = rest[at + len(_MARK):-1] if at >= 0 else ""
            name = inner.rsplit("/", 1)[-1]
            if at < 0 or not name or "]" in inner or "\n" in inner or (at > 0 and not rest[at - 1].isspace()):
                break
            found.insert(0, name)
            rest = rest[:at].rstrip()
        return rest, found

    rest, more = text.rstrip(), 0
    if rest.endswith("\u2026"):
        body = rest[:-1].rstrip()
        at = body.rfind("[")
        part = body[at:] if at >= 0 else ""
        if part and "]" not in part and "\n" not in part and (part.startswith(_MARK) or _MARK.startswith(part)) \
                and (at == 0 or body[at - 1].isspace()):
            rest, more = body[:at].rstrip(), 1  # the cut fell inside a marker: a file whose name cannot be read
        elif markers(body)[1]:
            rest = body  # or between two
    rest, names = markers(rest)
    names += [""] * more
    if not names:
        return text
    words = " ".join(rest.split()) if room else rest
    files = "%d files" % len(names) if len(names) > 1 else re.sub(r"^\d{8}-\d{6}-", "", names[0]) or "a file"
    if room and words and len(words) + len(files) + 3 > room:
        words = words[:max(8, room - len(files) - 4)].rstrip() + "\u2026"
    return words + " \u00b7 " + files if words else files


def _typed(o):
    """Whether a transcript `user` row is something the admin typed. Claude Code also records as
    `user` rows the summary it writes when it condenses a long chat, image notes and its own
    reminders: those are for the agent, never the admin's words. So is what it tells the agent about
    its helpers and background commands ("2 background agents were stopped by the user: ..."), which
    it marks as coming from a task, in plain words with no tag around them."""
    return not (o.get("isMeta") or o.get("isCompactSummary") or o.get("isVisibleInTranscriptOnly")
                or o.get("isSidechain") or _from_a_job(o))


def _from_a_job(o):
    """Whether a `user` row is word from a helper or background command, not from a person."""
    origin = o.get("origin")
    return isinstance(origin, dict) and origin.get("kind") not in (None, "human")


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


_STALE_HINT = re.compile(r"modified \d+ files? you've previously read: (.{1,4000}?)\. Call Read")


def _touched(tur):
    """Files a command changed with nothing recorded of how: Claude Code says only that files it had
    read are not as it read them, naming the first few. (the names, how many more it did not name)."""
    hint = tur.get("staleReadFileStateHint") if isinstance(tur, dict) else None
    m = _STALE_HINT.search(hint) if isinstance(hint, str) else None
    if not m:
        return [], 0
    names, more = m.group(1), re.search(r",? and (\d{1,6}) more$", m.group(1))
    if more:
        names = names[:more.start()]
    return [x.strip() for x in names.split(", ") if x.strip()][:40], int(more.group(1)) if more else 0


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
    if isinstance(tur, dict) and tur.get("backgroundTaskId"):
        card["bg"] = True
    names, unnamed = _touched(tur)
    if names or unnamed:
        card["files"] = len(names) + unnamed


# A helper agent's own steps are in a record of its own, beside the chat's: <chat>/subagents/
# agent-<id>.jsonl, with a note (agent-<id>.meta.json) that names the step of the chat that started it.
_HELPER_NOTES = {}


def _helper_notes(conv):
    """{step id: (helper id, finished, what it was asked to do)} for the helpers a chat started, from
    the notes Claude Code keeps beside their records. A note is replaced when its helper finishes,
    however it ended."""
    d = os.path.join(_PROJ, conv, "subagents")
    try:
        seen = os.stat(d).st_mtime_ns
    except OSError:
        return {}
    # Read again when the folder has changed, and in any case after a few seconds: a folder's time
    # moves in steps of a few milliseconds, and a note replaced inside one step would be missed.
    return _helper_notes_read(d, seen)[1]


def _helper_notes_read(d, seen):
    hit = _HELPER_NOTES.get(d)
    if not hit or hit[0] != seen or time.time() - hit[2] > 3:
        found, stopped, going, info = {}, [], [], {}
        for name in os.listdir(d):
            if name.startswith("agent-") and name.endswith(".meta.json"):
                try:
                    with open(os.path.join(d, name), encoding="utf-8") as f:
                        at = os.fstat(f.fileno()).st_mtime
                        note = json.load(f)
                except (OSError, ValueError):
                    continue
                if isinstance(note, dict) and isinstance(note.get("toolUseId"), str):
                    agent = name[len("agent-"):-len(".meta.json")]
                    found[note["toolUseId"]] = (agent, note.get("finished") is True,
                                                  _one_line(str(note.get("description") or ""), 120))
                    # `own`: started by the chat itself, not by one of its helpers (those are in its steps).
                    info[agent] = {"sid": note["toolUseId"], "done": note.get("finished") is True, "at": at,
                                   "stopped": note.get("stoppedByUser") is True, "own": not note.get("parentAgentId"),
                                   "parent": str(note.get("parentAgentId") or ""),
                                   "label": found[note["toolUseId"]][2]}
                if isinstance(note, dict):
                    if note.get("stoppedByUser") is True:
                        stopped.append(at)
                    elif note.get("finished") is not True:
                        going.append(at)
        while len(_HELPER_NOTES) >= 24:
            _HELPER_NOTES.pop(next(iter(_HELPER_NOTES)))
        hit = _HELPER_NOTES[d] = (seen, found, time.time(), stopped, going, info)
    return hit


LINGER = 60  # seconds Claude Code may go on listing a helper the admin has stopped (about 30 were seen)


def _stopped_helpers(conv, now=None):
    """(how many of a chat's helpers the admin stopped within the last LINGER seconds, how many it has
    started since the last of those and not finished). Read from Claude Code's notes of its helpers,
    which say a helper was stopped the moment it is; its screen lists it for a while longer."""
    d = os.path.join(_PROJ, conv, "subagents") if _transcript(conv) else ""
    try:
        seen = os.stat(d).st_mtime_ns
    except OSError:
        return 0, 0
    now = time.time() if now is None else now
    stopped, going = _helper_notes_read(d, seen)[3:5]
    lately = [at for at in stopped if now - at < LINGER]
    return (len(lately), sum(1 for at in going if at > max(lately))) if lately else (0, 0)


def _helper_of(conv, sid):
    """The id of the helper a step started, "" when it started none (or its record is gone)."""
    return _helper_notes(conv).get(sid, ("", False, ""))[0]


def _helper_done(conv, agent):
    """Whether a helper has finished, by its note: True, False, or None when no note says."""
    return next((done for who, done, _ in _helper_notes(conv).values() if who == agent), None)


def _helper_path(conv, agent):
    """A helper's own record, "" when there is none by that id for this chat."""
    if not re.fullmatch(r"[0-9A-Za-z_-]{4,64}", agent or "") or not _transcript(conv):
        return ""
    path = os.path.join(_PROJ, conv, "subagents", "agent-" + agent + ".jsonl")
    return path if os.path.isfile(path) or _unpack(path) else ""


def _unpack(path):
    """Put back a record the nightly tidy packed (box-tidy.sh, ADR 0101). It keeps its own old time,
    so the next tidy packs it again."""
    packed, part = path + ".zst", f"{path}.{uuid.uuid4().hex}.part"
    try:
        at = os.stat(packed).st_mtime
        subprocess.run(["zstd", "-dqf", "-o", part, "--", packed], check=True, timeout=60,
                       stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.utime(part, (at, at))
        os.replace(part, path)
        os.unlink(packed)
    except (OSError, subprocess.SubprocessError):
        with contextlib.suppress(OSError):
            os.unlink(part)
    return os.path.isfile(path)


# Which of a chat's helpers are at work (ADR 0059). Claude Code's own list under its mode line goes on
# naming helpers that finished hours ago and shows five of them at most, so on 2026-12-22 a chat with
# two helpers at work was said to have twelve. Their notes say it: a helper is at work while its note
# does not say finished and its record has moved within HELPER_QUIET; one that finished is at work
# again when its record moves after its note (a message resumed it), or while the chat's newest word
# of it is that it stopped "waiting on its own background work" (it carries on when that reports).
HELPER_WAIT = 3 * 3600
_WAITING = "waiting on its own background work"
_TASK_NOTE = re.compile(r"<task-id>([0-9A-Za-z_-]{4,64})</task-id>.*?<summary>([^<]*)</summary>", re.S)
_HELPER_START = {}


def _helper_info(conv):
    """{helper id: {sid, done, at (its note's time), stopped, own, label}} for a chat's helpers, None
    when the chat has no notes of helpers at all."""
    d = os.path.join(_PROJ, conv or "-", "subagents")
    try:
        seen = os.stat(d).st_mtime_ns
    except OSError:
        return None
    return _helper_notes_read(d, seen)[5]


def _helper_news(conv):
    """{helper id: the newest word the chat had of it}, from the notices in its record."""
    path = _transcript(conv)
    if not path:
        return {}
    with _READ_LOCK:
        r = _reader(path)
        return dict(r.get("jobs") or {}) if r else {}


# A helper's note says "finished" whenever its turn ends, also when it ended to wait on background
# work of its own and will go on when that reports, and Claude Code tells the chat it "completed"
# (ADR 0063). On 2026-12-23 the Hothouse chat had ten helpers at work, five of them so, and the page
# could say none. So a helper is at work while a
# command it left in the background is still running (its output file, which Claude Code names
# <task>.output, is held open by a process: a witness no restart leaves behind), and while its record
# ends mid-turn after its note (a message resumed it). It is done when its last turn ended with
# nothing of its own still out.
HELPER_FRESH = 120
HELPER_HELD = 12 * 3600  # how long a helper's own background command keeps it counted at work
_HELPER_TAIL = {}
_HELD = [0.0, None]
# One reader at a time (ADR 0108): two that shared a bookmark each moved it, it ran past the end of the
# file, and the record, hundreds of megabytes of it, was read again from the top without end.
_TAIL_LOCK = threading.Lock()
_HELD_LOCK = threading.Lock()
_TAILS_KEPT = {}


def _helper_tail(path):
    """(whether a helper's record ends on a finished answer, the ids of the background work it
    started), read on from where the last call stopped."""
    try:
        f = open(path, "rb", buffering=1 << 20)
    except OSError:
        return True, set()
    with f, _TAIL_LOCK:
        info = os.fstat(f.fileno())
        st = _HELPER_TAIL.get(path)
        if not st or st["ino"] != info.st_ino or info.st_size < st["pos"]:
            while len(_HELPER_TAIL) >= 256:
                _HELPER_TAIL.pop(next(iter(_HELPER_TAIL)))
            st = _HELPER_TAIL[path] = {"ino": info.st_ino, "pos": 0, "final": False, "tasks": set()}
        f.seek(st["pos"])
        # A line at a time: read whole, a record of hundreds of megabytes stood in memory three times over.
        for line in f:
            if not line.endswith(b"\n"):
                break
            st["pos"] += len(line)
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict) or o.get("type") not in ("user", "assistant"):
                continue
            m = o.get("message") if isinstance(o.get("message"), dict) else {}
            st["final"] = o["type"] == "assistant" and m.get("stop_reason") == "end_turn"
            r = o.get("toolUseResult")
            if isinstance(r, dict):
                for k in ("backgroundTaskId", "taskId"):
                    if isinstance(r.get(k), str) and re.fullmatch(r"[0-9A-Za-z_-]{4,64}", r[k]):
                        st["tasks"].add(r[k])
        return st["final"], set(st["tasks"])


def _tail_file():
    return os.path.join(LIVE_DIR, "helper-tails.json")


def tails_keep():
    """Write the bookmarks down, so a restart reads on from them and not 1.9 GB from the top (ADR 0109)."""
    with _TAIL_LOCK:
        kept = {p: [st["ino"], st["pos"], st["final"], sorted(st["tasks"])] for p, st in _HELPER_TAIL.items()}
    if kept == _TAILS_KEPT.get("was"):
        return
    with open(_tail_file() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(kept, f)
    os.replace(_tail_file() + ".tmp", _tail_file())
    _TAILS_KEPT["was"] = kept


def tails_load():
    """The bookmarks the last run left. One that no longer fits its record is dropped by _helper_tail."""
    try:
        with open(_tail_file(), encoding="utf-8") as f:
            for p, (ino, pos, final, tasks) in json.load(f).items():
                _HELPER_TAIL[str(p)] = {"ino": int(ino), "pos": int(pos), "final": bool(final), "tasks": set(tasks)}
    except (OSError, ValueError, TypeError, AttributeError):
        pass


def _held_tasks():
    """The background commands still running, by id: those whose <id>.output file under Claude
    Code's task folders a process holds open. None when the processes cannot be read."""
    with _HELD_LOCK:
        if time.time() - _HELD[0] >= 3:
            _HELD[:] = [time.time(), _held_now()]
        return _HELD[1]


def _held_now():
    held = set()
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        pids = None
    for pid in pids or ():
        try:
            fds = os.listdir("/proc/%s/fd" % pid)
        except OSError:
            continue
        for fd in fds:
            try:
                link = os.readlink("/proc/%s/fd/%s" % (pid, fd))
            except OSError:
                continue
            if link.endswith(".output") and "/tasks/" in link:
                held.add(link.rsplit("/", 1)[1][:-7])
    return held if pids is not None else None


def _helper_state(n, updated, news, alive, now, path=""):
    """working | done | stopped, for one helper's note `n`, when its record last moved and (`path`)
    the record itself."""
    if n["stopped"]:
        return "stopped"
    if not alive:
        return "done" if n["done"] else "stopped"
    final, tasks = _helper_tail(path) if path else (True, set())
    waits = _WAITING in (news or "")
    held = _held_tasks() if tasks or waits else set()
    if tasks and held and tasks & held and now - updated < HELPER_HELD:
        return "working"
    if not n["done"]:
        return "working" if now - updated < HELPER_QUIET else "stopped"
    if not final and updated > n["at"] + 1 and now - updated < HELPER_QUIET:
        return "working"
    if held is None and waits and now - n["at"] < HELPER_WAIT:
        return "working"
    return "done"


def _crew(conv, alive=True, since=None, now=None):
    """A chat's helpers at work, then (with `since`) those that finished after it, oldest first, each
    helper's own helpers just after it: {agent, step, label, state, started, updated, under}. `under`
    is the helper that started it ("" for the chat itself; its step is in that helper's record).
    None when the chat has no notes."""
    info = _helper_info(conv)
    if info is None:
        return None
    now = time.time() if now is None else now
    news, out = None, []
    for agent, n in info.items():
        if now - n["at"] > 86400 and n["done"]:
            continue
        path = os.path.join(_PROJ, conv, "subagents", "agent-" + agent + ".jsonl")
        try:
            updated = os.path.getmtime(path)
        except OSError:
            path, updated = "", n["at"]
        if n["done"] and news is None and alive and now - n["at"] < HELPER_WAIT:
            news = _helper_news(conv)
        state = _helper_state(n, updated, (news or {}).get(agent), alive, now, path)
        if state != "working" and not (since is not None and state == "done" and n["at"] >= since):
            continue
        started = _HELPER_START.get(path)
        if started is None and path:
            try:
                with open(path, "rb") as f:
                    started = _at(json.loads(f.readline() or b"{}")) or int(updated)
            except (OSError, ValueError):
                started = int(updated)
            while len(_HELPER_START) >= 256:
                _HELPER_START.pop(next(iter(_HELPER_START)))
            _HELPER_START[path] = started
        out.append({"agent": agent, "step": n["sid"], "label": n["label"] or "A piece of the work", "state": state,
                    "started": started or int(updated), "updated": int(updated), "under": "" if n["own"] else n["parent"]})
    out.sort(key=lambda h: (h["state"] != "working", h["started"]))
    kids, shown = {}, {h["agent"] for h in out}
    for h in out:
        if h["under"] in shown:
            kids.setdefault(h["under"], []).append(h)
    ordered = []

    def busy(h, depth=0):
        return h["state"] == "working" or (depth < 8 and any(busy(k, depth + 1) for k in kids.get(h["agent"], [])))

    def put(h):
        ordered.append(h)
        for k in kids.pop(h["agent"], []):
            put(k)
    for h in sorted((h for h in out if h["under"] not in shown), key=lambda h: not busy(h)):
        put(h)
    return ordered


def _helper_work(conv, sid, given="", answered=True):
    """What the helper a step started has done, from its own record: (its id, its steps as the chat
    words steps, its last finished answer, whether it is still at it). Still at it is what its note
    says, not how its record ends: a helper that died leaves a record that stops mid-step. With no
    note, it is at work for as long as its step in the chat has no result (`answered`)."""
    agent = _helper_of(conv, sid) or (given if isinstance(given, str) else "")
    path = _helper_path(conv, agent)
    if not agent or not (path or sid in _helper_notes(conv)):
        return "", [], "", False
    done = _helper_done(conv, agent)
    n = (_helper_info(conv) or {}).get(agent)
    if n and path and done:
        # A note says finished also when its helper waits on work of its own or was resumed (ADR 0063).
        try:
            done = _helper_state(n, os.path.getmtime(path), _helper_news(conv).get(agent), True, time.time(), path) != "working"
        except OSError:
            pass
    rows, said = [], ""
    if path:
        with _READ_LOCK:
            r = _reader(path)
            out = r["out"] if r else []
            rows = [dict(b) for m in out for b in m.get("blocks", ()) if b["kind"] == "tool"]
            said = next((" ".join(b["text"] for b in m["blocks"] if b["kind"] == "text") for m in reversed(out) if m.get("end")), "")
    return agent, rows, said, (not done) if done is not None else not answered


# A helper is said to have stopped, not to be at work, when its chat has no agent running or its own
# record has not moved for this long (a helper waiting on a long command writes nothing meanwhile).
HELPER_QUIET = 1800
HELPERS_SHOWN = 30


def helpers(s):
    """Every helper this admin's chats have at work, and those that ended in the last day, newest
    first (ADR 0052): what the page's Helpers panel lists, whichever chat is open. Each is {conv,
    chat, step (the chat's step that started it, which opens it), label, state: working | done |
    stopped, started, updated}, and one at work also {steps, doing}: how many steps in, and its last."""
    elsewhere = _live_elsewhere(s)
    alive = {w["conv"] for w in _windows(s) if w["conv"]}
    now = time.time()
    try:
        names = os.listdir(_PROJ)
    except OSError:
        names = []
    found = []
    for conv in names:
        d = os.path.join(_PROJ, conv, "subagents")
        try:
            if now - os.stat(d).st_mtime > 86400 and conv not in alive:
                continue
        except OSError:
            continue
        if conv in elsewhere or not _chat_record(s, conv):
            continue
        news = None
        for agent, n in (_helper_info(conv) or {}).items():
            path = os.path.join(d, "agent-" + agent + ".jsonl")
            try:
                updated = os.path.getmtime(path)
            except OSError:
                continue
            if now - updated > 86400:
                continue
            if n["done"] and news is None and conv in alive and now - n["at"] < HELPER_WAIT:
                news = _helper_news(conv)
            state = _helper_state(n, updated, (news or {}).get(agent), conv in alive, now, path)
            found.append((state != "working", -updated, conv, n["sid"], agent, n["label"], state, updated,
                          "" if n["own"] else n["parent"]))
    found.sort()
    # Every helper at work is listed (ADR 0066: on 2026-12-23 47 were, and 30 were shown); those that
    # ended, up to HELPERS_SHOWN.
    at_work = sum(1 for f in found if f[0] is False)
    out, titles = [], {}
    for _, _, conv, sid, agent, said, state, updated, under in found[:at_work + HELPERS_SHOWN]:
        path = os.path.join(_PROJ, conv, "subagents", "agent-" + agent + ".jsonl")
        try:
            with open(path, "rb") as f:
                started = _at(json.loads(f.readline() or b"{}"))
        except (OSError, ValueError):
            started = 0
        if conv not in titles:
            chat = os.path.join(_PROJ, conv + ".jsonl")
            try:
                mtime = os.path.getmtime(chat)
            except OSError:
                mtime = None
            cached = _META.get(chat)
            if mtime is not None and not (cached and cached[0] == mtime):
                cached = _META[chat] = (mtime, _title_and_preview(chat))
            titles[conv] = _title(conv) or (cached[1][0] if cached else "") or "A chat"
        h = {"conv": conv, "chat": titles[conv][:60], "step": sid, "label": said or "A piece of the work",
             "state": state, "started": started or int(updated), "updated": int(updated), "under": under}
        if state == "working":
            _, rows, _, _ = _helper_work(conv, sid)
            h["steps"] = len(rows)
            h["doing"] = _one_line(rows[-1].get("label", ""), 120) if rows else ""
        out.append(h)
    return {"ok": True, "working": sum(1 for h in out if h["state"] == "working"), "helpers": out}


def _crew_view(conv, working):
    """The open chat's helpers for its strip, while `working` (the count both witnesses agree on) is
    not 0: those at work with their step count and newest step, then those that finished this turn
    (since he last wrote), every one at work and up to 16 rows in all. Those at work beyond the count
    are left out."""
    if not working:
        return []
    path = _transcript(conv)
    since = 0
    if path:
        with _READ_LOCK:
            r = _reader(path)
            since = (r["tail"].get("typed") or 0) if r else 0
    out = []
    for h in _crew(conv, since=since) or []:
        if h["state"] == "working":
            if working <= 0:
                continue
            working -= 1
            _, rows, _, _ = _helper_work(conv, h["step"])
            h["steps"] = len(rows)
            h["doing"] = _one_line(rows[-1].get("label", ""), 120) if rows else ""
        elif len(out) >= 16:
            continue
        out.append(h)
    return out


def _chat_record(s, conv):
    """The record of a chat this admin may read, "" otherwise."""
    path = _transcript(conv)
    owner = _owner(conv) if path else ""
    return path if path and os.path.exists(path) and not (owner.startswith("u-") and owner != s) else ""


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


def step(s, conv, sid, agent=""):
    """The whole of one step of a chat, for the page to show: {label, tool, state, at, took, facts,
    parts}. A part is {t: "code" | "out" | "md", label, text, cut}, {t: "diff", file, add, del,
    hunks, cut}, {t: "img", src} or {t: "steps", agent, rows} (what a helper did, each row a step
    of its own that `agent` opens); `cut` is how much was left off the end of something long."""
    conv = conv or _live_key(s)
    path = _chat_record(s, conv)
    if not path:
        return {"ok": False, "error": "no such conversation"}
    if agent:
        path = _helper_path(conv, agent)
        if not path:
            return {"ok": False, "error": "no such step"}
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
    live = False
    if name == "Bash":
        text("code", "Command", str(inp.get("command", "") or ""))
        out, err = _ANSI.sub("", str(t.get("stdout") or "")), _ANSI.sub("", str(t.get("stderr") or ""))
        err = "\n".join(x for x in err.split("\n") if not x.startswith("Shell cwd was reset to "))
        if part and not t:
            out = shown
        left = t.get("backgroundTaskId") or (inp.get("run_in_background") and part)
        run = _command_of(conv, inp, _at(use), _at(res) if part else 0, shown if left else "") if part is None or left else None
        kept = ""
        if run:
            # Zac, 2026-12-28, of "Printed so far": "I have no idea what this is, is it a roll-up of
            # the system prompt?". So each block says in a sentence what it is and what becomes of it.
            live = True
            text("out", "Output so far", "\n".join(run["own"]), tail=True,
                 note="The command is still running. This is what it has put out up to now: it grows until the command ends, and then its whole output is here."
                      + (" Only its last %d lines are shown while it runs." % len(run["own"]) if run["more"] else ""))
            fact("Program at work", run["run"])
            fact("Last line", "%d seconds ago" % run["age"] if (run["own"] or run["side"]) and run["age"] >= 5 else "")
            fact("Writing to the file", _from_home(run["file"]))
            text("out", "The end of that file", "\n".join(run["side"]), tail=True,
                 note="The command is still running and is writing to the file named above. These are the last %slines of that file; lines that were in it before the command began can be among them."
                      % ("%d " % len(run["side"]) if run["side_more"] else ""))
            fact("Written", "%.1f MB so far, and it is not text" % (run["wrote"] / 1048576) if run["wrote"] else "")
            if not (run["own"] or run["side"] or run["wrote"]):
                fact("", "Its output comes when it ends" if run["held"] else "No output yet")
        elif left:
            kept = _left_output(shown)
            text("out", "Output", kept or "")
        if not left:
            text("out", "Output", out, bad=failed and not err.strip())
        text("out", "Error output", err, bad=failed)
        fact("", ("Running in the background" if run else "Ran in the background") if inp.get("run_in_background") or t.get("backgroundTaskId") else "")
        fact("", "Stopped before it finished" if t.get("interrupted") else "")
        fact("", t.get("returnCodeInterpretation"))
        if kept is None:
            fact("", "Its output is no longer kept on the box")
        elif part and not run and not (out.strip() or err.strip() or changes or kept.strip()):
            fact("", "No output")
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
            text("code", "What it read", f["content"], file=_from_home(inp.get("file_path")),
                 **({"from": first} if isinstance(first, int) and not isinstance(first, bool) else {}))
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
        # A helper sent off on its own answers "started" at once; what it found is in its own record.
        who, rows, said, going = _helper_work(conv, sid, t.get("agentId"), part is not None) if name != "SendMessage" else ("", [], "", False)
        if rows:
            parts.append({"t": "steps", "label": "What it did", "agent": who, "rows": rows[-300:],
                          "more": max(0, len(rows) - 300), "going": going})
        if going:
            fact("", "Still at work" + (": %d steps so far" % len(rows) if rows else ""))
        elif who and rows and not rows[-1].get("done"):
            fact("", "It stopped before it finished")
        # Its own last answer; failing that what the chat was told, unless that is only "started".
        text("md", "Came back", said or (shown if failed or not (t.get("isAsync") or going) else ""), bad=failed)
        live = going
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
        kept, cut = _fit(ch["hunks"], _DIFF_CUT)
        parts.append({"t": "diff", "file": ch["file"], "new": ch["new"], "add": ch["add"], "del": ch["del"], "hunks": kept, "cut": cut})
    names, unnamed = _touched(tur)
    for f in names:
        fact("Also changed", f + " (no line-by-line record of it)")
    if unnamed:
        fact("Also changed", "%d more %s, not named in the record" % (unnamed, "file" if unnamed == 1 else "files"))
    more = t["bashEditDiff"].get("moreFiles") if isinstance(t.get("bashEditDiff"), dict) else 0
    if isinstance(more, int) and more > 0:
        fact("", "%d more changed %s not shown" % (more, "file" if more == 1 else "files"))
    at, end = _at(use), _at(res) if part else 0
    if name == "Bash" and parts and parts[0]["t"] == "code":
        parts[0]["lang"] = "sh"
    # `going`: the answer will change by itself. A helper still at work, or a step of such a helper with no result yet.
    live = live or bool(agent and part is None and _helper_done(conv, agent) is False)
    return {"ok": True, "id": sid, "conv": conv, "agent": agent, "going": live, "label": card.get("label") or _tool_card(p)["label"],
            "tool": card.get("tool") or _tool_card(p)["tool"], "state": "failed" if failed else "done" if part else "open",
            "at": at, "took": max(0, end - at) if at and end else None, "facts": facts, "parts": parts}


def _fit(hunks, room):
    """As many lines of a change as there is room for: (the hunks kept, the lines left off)."""
    kept = []
    for h in hunks:
        if room > 0:
            kept.append({"a": h["a"], "b": h["b"], "lines": [x[:2000] for x in h["lines"][:room]]})
        room -= len(h["lines"])
    return kept, max(0, -room)


_TURN_CUT = 6000  # lines of change one turn's account sends


def turn(s, conv, sid):
    """What the turn a step belongs to changed, file by file: every change Claude Code recorded in
    it, by the agent and by the helpers it started, each under the step that made it. A file a
    command changed with no record of how is named without lines (`blind`)."""
    conv = conv or _live_key(s)
    path = _chat_record(s, conv)
    if not path:
        return {"ok": False, "error": "no such conversation"}
    with _READ_LOCK:
        r = _reader(path)
        out = r["out"] if r else []
        i = next((n for n in range(len(out) - 1, -1, -1) if any(b.get("id") == sid for b in out[n].get("blocks", ()))), -1)
        if i < 0:
            return {"ok": False, "error": "no such step"}
        a = _turn_start(out, i)
        z = next((n for n in range(i + 1, len(out)) if out[n].get("role") == "user" and not out[n].get("midturn")), len(out))
        cards = [dict(b) for m in out[a:z] for b in m.get("blocks", ()) if b.get("kind") == "tool" and b.get("id")]
        where = {c["id"]: r["steps"][c["id"]]["res"] for c in cards if c["id"] in r["steps"]}
        asked = out[a].get("text", "") if out[a].get("role") == "user" else ""
        at0, at1 = out[a].get("at") or 0, out[z - 1].get("at") or 0
    files, room, count, unnamed = {}, [_TURN_CUT], [len(cards)], [0]

    def whole(name, folder):
        # A command names a file from the folder it ran in. It is the same file as one an edit named
        # in full only when it is there, in that folder, by that name.
        full = os.path.normpath(os.path.join(folder, name)) if isinstance(folder, str) and folder.startswith("/") and not name.startswith("/") else name
        return _from_home(full) if os.path.isfile(full) else name

    def entry(name):
        return files.setdefault(name, {"file": name, "new": False, "add": 0, "del": 0, "parts": [], "by": []})

    def take(record, agent, cards, where, depth):
        for c in cards:
            if (c.get("add") or c.get("del") or c.get("files")) and where.get(c["id"]) is not None:
                row = _row_at(record, where[c["id"]])
                tur = row.get("toolUseResult")
                for ch in _changes("", {}, tur):
                    e = entry(ch["file"])
                    kept, cut = _fit(ch["hunks"], room[0])
                    room[0] = max(0, room[0] - sum(len(h["lines"]) for h in ch["hunks"]))
                    e["new"], e["add"], e["del"] = e["new"] or ch["new"], e["add"] + ch["add"], e["del"] + ch["del"]
                    e["parts"].append({"id": c["id"], "agent": agent, "label": c["label"], "hunks": kept, "cut": cut})
                names, more = _touched(tur)
                unnamed[0] += more
                for name in names:
                    e = entry(whole(name, row.get("cwd")))
                    if c["label"] not in e["by"]:
                        e["by"].append(c["label"])
            if c.get("tool") == "agent" and depth < 3:
                who = _helper_of(conv, c["id"])
                sub = _helper_path(conv, who)
                if sub:
                    with _READ_LOCK:
                        hr = _reader(sub)
                        theirs = [dict(b) for m in (hr["out"] if hr else []) for b in m.get("blocks", ()) if b["kind"] == "tool" and b.get("id")]
                        there = {x["id"]: hr["steps"][x["id"]]["res"] for x in theirs if x["id"] in hr["steps"]}
                    count[0] += len(theirs)
                    take(sub, who, theirs, there, depth + 1)

    take(path, "", cards, where, 0)
    listed = sorted(files.values(), key=lambda e: (not e["parts"], e["file"]))
    for e in listed:
        e["blind"] = not e["parts"]
    return {"ok": True, "conv": conv, "asked": _one_line(asked, 200), "steps": count[0], "at": at1,
            "took": max(0, at1 - at0) if at0 and at1 else None, "files": listed, "unnamed": unnamed[0],
            "add": sum(e["add"] for e in listed), "del": sum(e["del"] for e in listed)}


def _live_step(conv, last=False):
    """The step a working chat is on, in the words the chat shows it in: the newest step since the
    last request that has no result yet (with a helper and a command started together, the one
    still going). "" between steps and while the agent writes; with `last`, the step it has just
    finished then, for a list that should say more than "working". "" once its answer has ended."""
    path = _transcript(conv)
    with _READ_LOCK:
        r = _reader(path) if path else None
        newest = ""
        for m in reversed(r["out"][-40:] if r else []):
            if m["role"] != "assistant" or m.get("end"):
                break
            for b in reversed(m["blocks"]):
                if b["kind"] == "tool" and not b.get("done"):
                    return b["label"]
                newest = newest or (b["label"] if b["kind"] == "tool" else "")
    return newest if last else ""


def messages(s, limit=160):
    return chat(s, limit)["messages"]


def _feed(st, o):
    """Take one row of a conversation's record into a reader's state: the chat messages it adds
    and what it says about how the record ends."""
    out, tail = st["out"], st["tail"]
    t = o.get("type")
    m = o.get("message", {})
    c = m.get("content") if isinstance(m, dict) else None
    if t in ("user", "assistant") and not o.get("isSidechain") and not (t == "user" and _local_command(c)):
        tail["at"] = _at(o) or tail["at"]
    if t in ("user", "queue-operation", "attachment"):
        # The newest word of each helper (finished, or waiting on its own background work): see _crew.
        said = c if t == "user" else o.get("content") if t == "queue-operation" else (o.get("attachment") or {}).get("prompt")
        if isinstance(said, str) and "<task-notification>" in said:
            for tid, what in _TASK_NOTE.findall(said):
                st.setdefault("jobs", {})[tid] = what
    if t == "attachment":
        a = o.get("attachment") or {}
        # Messages sent while a turn is running are absorbed mid-turn and recorded as a
        # queued_command attachment, not a user entry; without this they vanish from the chat.
        # One from another chat's agent is recorded the same way, marked as a peer's: never his words.
        if a.get("type") == "queued_command" and a.get("commandMode", "prompt") == "prompt" and _typed(a):
            txt = _clean_user(a.get("prompt") if isinstance(a.get("prompt"), str) else _text_of(a.get("prompt")))
            if txt:
                out.append({"role": "user", "text": txt, "midturn": True, "at": _at(o)})
                tail["typed"], tail["woke"] = _at(o) or tail.get("typed", 0), 0
        return
    if t == "user":
        raw = (_text_of(c) if isinstance(c, list) else c) or ""
        if raw.strip().startswith("[Request interrupted"):
            tail["open"] = tail["stopped"] = True
            tail["woke"] = 0
        # A step's result is not a message. It says where the result is, and how the step went.
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "tool_result" for p in c):
            for p in c:
                sid = p.get("tool_use_id") if isinstance(p, dict) and p.get("type") == "tool_result" else None
                step = st["steps"].get(sid) if isinstance(sid, str) else None
                if step:
                    step["res"] = st["off"]
                    _step_result(step["card"], p, o.get("toolUseResult"))
                    took = (_at(o) - step["at"]) if step.get("at") and _at(o) else 0
                    if took >= 3:
                        step["card"]["took"] = took
            return
        if not _typed(o):
            # Word from a helper or a background command starts a turn nobody asked for: `woke` is
            # when, until that turn ends or a person writes (see stopped_step).
            if _from_a_job(o) and not o.get("isSidechain") and raw.strip():
                tail["woke"] = _at(o) or 1
            return
        txt = _clean_user(raw)
        if txt:
            out.append({"role": "user", "text": txt, "at": _at(o)})
            tail["open"], tail["stopped"], tail["failed"] = True, False, False
            tail["typed"], tail["woke"] = _at(o) or tail.get("typed", 0), 0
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
                    st["steps"][card["id"]] = {"use": st["off"], "res": None, "card": card, "at": _at(o)}
                    if p.get("name") == "Bash" and isinstance(p.get("input"), dict):
                        st["steps"][card["id"]]["cmd"] = _cmd_key(p["input"].get("command"))
        # An answer is finished when the model ended its turn; a row that stops for a tool is
        # mid-work. A record that ends mid-work with the agent idle was cut off.
        # A request that died on an API error has an error row for an answer: still unfinished.
        ended = m.get("stop_reason") not in (None, "tool_use", "pause_turn") and not failed
        tail["failed"] = failed
        tail["err"] = str(o.get("error") or "") if failed else ""  # the CLI's own kind for it: "rate_limit" when the account's limit refused it
        tail["why"] = " ".join(b["text"] for b in blocks if b["kind"] == "text")[:200] if failed else ""
        if blocks:
            out.append({"role": "assistant", "blocks": blocks, "at": _at(o), **({"end": True} if ended else {})})
        if ended:
            tail["open"] = tail["stopped"] = False
            tail["woke"] = 0
        elif st["asked"] or failed:
            tail["open"] = True


# A conversation's record only grows, and a long one is tens of megabytes. Each is read once and
# then only what was added since, so asking again costs what is new rather than the whole file.
_READERS = {}
_READ_LOCK = threading.Lock()
_KEEP = 4000  # messages held per conversation; a page is sent the newest turns and asks for earlier ones
_GEN = [0]
_BOOT = "%x" % int(time.time())


_CATCHING = {}  # record -> Event: a long reading of it under way with _READ_LOCK let go
BIG_READ = 4 << 20


def _trim(st, keep):
    if len(st["out"]) > keep:
        drop = len(st["out"]) - (_KEEP - 400)
        del st["out"][:drop]
        st["base"] += drop
        held = {b.get("id") for m in st["out"] for b in m.get("blocks", ())}
        st["steps"] = {k: v for k, v in st["steps"].items() if k in held}


def _catch_up(st, f):
    """Read what was added to the record since `st` stopped, a line at a time; a row still being
    written waits for its newline."""
    f.seek(st["pos"])
    off = st["pos"]
    for line in f:
        if not line.endswith(b"\n"):
            break
        st["off"], off = off, off + len(line)
        if len(line) > 1:
            try:
                _feed(st, json.loads(line))
            except (ValueError, TypeError, AttributeError):
                pass
            _trim(st, _KEEP + 2000)
    if off > st["pos"]:
        st["pos"] = off
        f.seek(max(0, off - 48))
        st["mark"] = f.read(min(48, off))
    _trim(st, _KEEP)


def _reader(path):
    """The up-to-date reader state for a record (call with _READ_LOCK held). Starts over when the
    file is not the one read before: another inode, shorter, or different where reading stopped.
    A long reading (a helper's record is a hundred megabytes and more, and after a restart every one
    is read from its start) is done with _READ_LOCK let go, so that every other record and the page
    go on meanwhile: on 2026-12-23 the service held the lock five minutes after a restart and
    systemd's watchdog killed it. Who asks for that same record waits for it."""
    while path in _CATCHING:
        ev = _CATCHING[path]
        _READ_LOCK.release()
        try:
            ev.wait(900)
        finally:
            _READ_LOCK.acquire()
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
        st["used"] = time.time()
        if info.st_size - st["pos"] > BIG_READ:
            ev = _CATCHING[path] = threading.Event()
            _READ_LOCK.release()
            try:
                _catch_up(st, f)
            finally:
                _READ_LOCK.acquire()
                _CATCHING.pop(path, None)
                ev.set()
        else:
            _catch_up(st, f)
        if _READERS.get(path) is not st:
            while len(_READERS) >= 48:
                _READERS.pop(min(_READERS, key=lambda k: _READERS[k]["used"]))
            _READERS[path] = st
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
        _BEAT["notifier"] = time.monotonic()
        for s in _admin_sessions():
            for w in _each("the notifier", s):
                with _guard("the notifier", s, w["conv"]):
                    st = states.setdefault((s, w["wid"], w["conv"]), {"saw_working": False, "notified": False, "idle_streak": 0})
                    if len(states) > 200:
                        states.clear()
                    pane = _pane(w["wid"])
                    la = _read(w["wid"], pane)
                    act = la.get("activity", "offline")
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
                                asked, said, facts = _turn_facts(r["out"]) if r else ("", "", "")
                            if not _watching(s, w["conv"]):
                                threading.Thread(target=_say_done, args=(s, w["conv"], asked, said, facts, message, priority, tags, la.get("helpers")), daemon=True).start()
                            continue
                        if _watching(s, w["conv"]) and title != "Needs you":
                            continue  # they are looking at it (a question is said all the same: a page left open on a desk is not a person)
                        notify(s, f"{title}: {_chat_name(w['conv'])}", message, w["conv"],
                               "high" if priority == "high" or title == "Stuck" else "normal", priority, tags)
        time.sleep(NOTIFY_EVERY)


# --- driving the session --------------------------------------------------------------
_TYPED = {}  # window -> (which text, how many bytes of it went in) for a message cut off between pieces
_TYPING = threading.Lock()  # a message and the console's own /model (ADR 0044) are never typed into one box together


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


def send_text(s, text, claim=None):
    """Type a message into a chat. `s` is any tmux target: a session (its chat on screen) or one
    chat's window id. `claim`, for a held message, is asked under the typing lock the moment before
    its keys go in whether it is still held: a removal that came first is honoured, not typed (ADR 0074)."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    pane = _past_limit_menu(s, _pane(s))
    if _read(s, pane).get("activity") == "needs-you":
        # Claude Code is showing a dialog in place of its input box: typed text would land in it and
        # the Enter would answer it. Answer the dialog first, or queue the message.
        return {"ok": False, "error": "waiting-on-approval"}
    if _bypass_notice(pane):
        return {"ok": False, "error": "notice"}
    if _STOPPING:
        wid = s if str(s).startswith("@") else _tmux("display-message", "-p", "-t", s, "#{window_id}", timeout=6).stdout.strip()
        if time.time() < _STOPPING.get(wid, 0):
            # Its helpers are being stopped with keys of their own: text typed between them would
            # break them up. It is held, and goes in a moment later.
            return {"ok": False, "error": "stopping"}
    if _starting(s, pane) or _box(pane or "") is None:
        # No input box on screen: an agent that is starting, or one that has just ended and is
        # being started again in its window. Text typed now is lost. It is held until the box is there.
        return {"ok": False, "error": "starting"}
    with _TYPING:
        if claim and not claim():
            return {"ok": False, "error": "removed"}
        return _send_typed(s, text)


def _send_typed(s, text):
    if not _type(s, text):
        return {"ok": False, "error": "not typed"}
    # From here the message is in the chat. A fault in what follows (tmux slow to answer) must not
    # be reported as a failure to send: the page would send it again and it would be said twice.
    try:
        time.sleep(0.05)
        d = _dialog(_pane(s) or "")
        if d and not d.get("draft"):
            # A question came up in the moment between the look above and the typing: an Enter now
            # would answer it. What was typed went to the dialog, not the chat: it is held and typed again.
            # (One that waits for the text in the box leaves the Enter to the message.)
            return {"ok": False, "error": "waiting-on-approval"}
        _tmux("send-keys", "-t", s, "Enter")
        # A chat that has only just started takes the text and can drop the Enter that follows it, which
        # leaves the message sitting in the input box. Press Enter again while it is still there.
        probe = " ".join(text.split())[:24]
        for _ in range(3):
            time.sleep(0.35)
            pane = _pane(s) or ""
            if _dialog(pane) or probe not in _in_box(pane):
                break
            _tmux("send-keys", "-t", s, "Enter")
    except (OSError, subprocess.SubprocessError):
        pass
    # Written to again: it is no longer a chat the admin stopped (see stopped_step).
    _tmux("set-option", "-w", "-u", "-t", s, "@stopped")
    _site("sent", s, text)
    threading.Thread(target=_see_off, args=(s, text), daemon=True).start()
    return {"ok": True}


SEE_OFF = 20.0  # seconds a message just typed is watched for, when nothing yet shows that it went


def _see_off(s, text, every=0.5):
    """Press Enter again for a message that is still in the box after `_send_typed` has let go of it.
    On a busy machine an agent that has just started draws what was typed only seconds later: the box
    looks empty, so the message looks gone, and its Enter was dropped (ADR 0105). Nobody waits for this.
    It ends at the first sign that the message went or is not to go: the agent at work, a question on
    screen, a stopped chat, or the words seen in the box and then gone from it (words that come back
    after that were put there by a stop)."""
    want, seen = "".join(text.split()), False
    try:
        wid = s if str(s).startswith("@") else _tmux("display-message", "-p", "-t", s, "#{window_id}", timeout=6).stdout.strip()
        until = time.time() + SEE_OFF
        while wid and time.time() < until:
            time.sleep(every)
            with _TYPING:
                pane = _pane(wid) or ""
                if _dialog(pane) or _classify(pane) == "working":
                    return
                box = "".join(_in_box(pane).split())
                there = bool(box) and (box == want or bool(re.fullmatch(r"\[Pastedtext#\d+(\+\d+lines)?\]", box)))
                if there:
                    if _tmux("display-message", "-p", "-t", wid, "#{@stopped}", timeout=6).stdout.strip():
                        return
                    seen = True
                    _tmux("send-keys", "-t", wid, "Enter")
                elif seen:
                    return
    except (OSError, subprocess.SubprocessError):
        pass


def _starting(target, pane):
    """True for a window this service started a moment ago whose agent has not drawn its input box
    yet. Its cleared screen reads idle, and text typed into it is lost: the message is held instead
    and goes in when the box is there."""
    wid = target if str(target).startswith("@") else _tmux("display-message", "-p", "-t", target, "#{window_id}", timeout=6).stdout.strip()
    return time.time() < _TOUCHED.get(wid, 0) and _box(pane) is None


def _in_box(pane):
    """What is typed in Claude Code's input box, when the box is on screen and takes the keys."""
    box = _box(pane)
    if not box or not (_dialog(pane) or {"draft": True}).get("draft"):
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
        hit = [i for i in items if i["id"] == qid and (i.pop("sending", None), i.pop("typing", None)) != (None, None)]
        if hit:
            _q_save(s, items)


# A removal tells the truth about the message (ADR 0074). The page used to say "Removed", with an
# Undo, whatever the answer: on 2026-12-23 a message taken off just as the chat took it was answered
# all the same, and its Undo would have sent it a second time. So a held message is claimed under
# the typing lock the moment before its keys go in: a removal that came first stops it, and one
# that comes after is refused and says it has gone.
TYPING_HOLD = 15  # seconds a removal is refused after a held message's keys began to go in
_Q_GONE = {}      # held message id -> "sent" or "removed", for a removal or "Send now" that comes after


def _q_claim(s, qid):
    """True, and noted on the message, when it is still held: its keys go in now."""
    with _QLOCK:
        items = _q_load(s)
        hit = [i for i in items if i["id"] == qid]
        for i in hit:
            i["typing"] = time.time()
        if hit:
            _q_save(s, items)
        return bool(hit)


def _gone(qid, why):
    """Note what became of a held message taken off its list."""
    if len(_Q_GONE) > 300:
        _Q_GONE.clear()
    _Q_GONE[qid] = why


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
    the chat the message was for, never another chat's to be drawn in this one's panel. One whose
    keys are going into its chat is not dropped ("sending"); one already gone says how ("sent",
    "removed"), or "gone" when this service no longer knows."""
    with _QLOCK:
        items = _q_load(s)
        hit = next((i for i in items if i["id"] == qid), None)
        err = "sending" if hit and time.time() - hit.get("typing", 0) < TYPING_HOLD else "" if hit else _Q_GONE.get(qid, "gone")
        if not err:
            _q_save(s, [i for i in items if i["id"] != qid])
    if not err:
        _gone(qid, "removed")
    out = {"ok": not err, "queue": queue_list(s, conv or (hit.get("conv") if hit else None) or None)}
    if err:
        out["error"] = err
    return out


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
    shown = _pane(target) if act == "needs-you" and _YES.match(text) and target in _ASKING else None
    if shown and time.time() - _asked_since(target, shown) >= 3:
        # A plain yes typed under a yes/no question that has been on the page is the answer to it, and to no other.
        a = _ask(shown)
        if a and a["approve"] and respond(target, "approve", a).get("ok"):
            return {"ok": True, "state": "answered", "conv": conv, "queue": queue_list(s, conv)}
    tried = {}
    # A chat he stopped takes what he writes next at once, ahead of what it holds from before the
    # stop (see dispatch_step): writing to it is what ends the stop.
    if now or (act in ("idle", "error") and (not waiting or (w or {}).get("stopped"))):
        tried = send_text(target, text)
        if tried.get("ok"):
            return {"ok": True, "state": "sent", "conv": conv, "queue": queue_list(s, conv)}
    r = queue_add(s, text, conv)
    if r.get("ok"):
        r["state"], r["conv"] = "queued", conv
        if act == "needs-you":
            r["held"] = "question"  # it cannot be typed into a question: the page says what it waits for
        elif tried.get("error") == "starting":
            r["held"] = "starting"  # no work to wait for: its agent has no input box up yet
    return r


def queue_send_now(s, qid, named=""):
    with _QLOCK:
        items = _q_load(s)
        hit = next((i for i in items if i["id"] == qid), None)
    if not hit:
        return {"ok": False, "error": _Q_GONE.get(qid, "not queued"), "queue": queue_list(s, named or None)}
    conv = hit.get("conv") or None
    wins = _windows(s)
    w = next((x for x in wins if conv and x["conv"] == conv), None) or (_window_for(s, conv) if conv else _current(s, wins))
    if conv and not w:
        return {"ok": False, "error": "no such conversation", "queue": queue_list(s, conv)}
    if w and _live_activity(w["wid"]).get("still"):
        return {"ok": False, "error": "not responding", "queue": queue_list(s, conv)}
    if not _q_mark(s, qid):  # the dispatcher took it in this very moment: it is going in, as asked
        return {"ok": False, "error": _Q_GONE.get(qid, "sending"), "queue": queue_list(s, conv)}
    r = send_text(w["wid"] if w else s, hit["text"], claim=lambda: _q_claim(s, qid))
    if r.get("ok"):
        _q_take(s, qid)
        _gone(qid, "sent")
    elif r.get("error") != "removed":
        _q_unmark(s, qid)
    r["queue"] = queue_list(s, conv)
    return r


def dispatch_step(s, w, st):
    """One check of one chat's queue. `w` is the chat's window; `st` its {idle_streak, waiting_since}."""
    with _QLOCK:
        mine = _for(_q_load(s), w["conv"], w["active"])
    if w.get("stopped"):
        # He stopped this chat (ADR 0055): what he queued before the stop waits for him, in its
        # panel, and only what he writes after it goes in by itself. On 2026-12-23 a queued message
        # went in 1.3 seconds after Stop and the chat was at work again (ADR 0074).
        mine = [i for i in mine if i.get("at", 0) > w["stopped"]]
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
        _gone(head["id"], "sent")
        return
    pane = _past_limit_menu(w["wid"], _pane(w["wid"]) or "")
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
    r = send_text(w["wid"], head["text"], claim=lambda: _q_claim(s, head["id"]))
    if r.get("ok"):
        _q_take(s, head["id"])
        _gone(head["id"], "sent")
        st["waiting_since"], st["sent"] = time.time(), head["text"]
        st["idle_streak"] = 0
    elif r.get("error") != "removed":
        _q_unmark(s, head["id"])


def dispatcher_loop():
    states, n = {}, 0
    while True:
        time.sleep(0.6)
        n += 1
        _BEAT["dispatcher"] = time.monotonic()
        sessions = _admin_sessions()
        try:
            keep_primary()
            if sessions:
                hook_primary()
        except Exception:  # noqa: BLE001
            _fault("the dispatcher")
        for s in sessions:
            try:
                wins = _windows(s)
                for w in wins:
                    with _guard("the dispatcher", s, w["conv"]):
                        _site("tick", s, w)
                        if w.get("stopped"):
                            stopped_step(s, w)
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
                _fault("the dispatcher", s)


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
            if _restart_chat(w, really=True):
                _KEEPER.setdefault(w["conv"], {}).update(moved=time.time(), revive=False, saw=False, state="", froze=None, cut_off=None)
                _keeper_log(s, w["conv"], "stopped by the admin while not responding: agent started afresh")
            return {"ok": True, "restarted": True}
        agents = _agents(la)
        own = la.get("activity") not in ("idle", "error") or _open_tail(w["conv"])
        if not own and not agents:
            return {"ok": True, "idle": True}
        if time.time() - _STOP_KEY.get(w["wid"], 0) < 4:
            return {"ok": True}  # the key went in a moment ago; a second would end the agent
        if len(_STOP_KEY) > 64:
            _STOP_KEY.clear()
        _STOP_KEY[w["wid"]] = now = time.time()
        conv = w["conv"]
        # Stopped means stopped until the admin writes to it again: noted on its window, so that a
        # turn it starts by itself (see stopped_step) is stopped too, and a restart of this service
        # does not forget.
        _tmux("set-option", "-w", "-t", w["wid"], "@stopped", str(int(now)))
        threading.Timer(2.0, lambda: (dismiss(s, conv), _KEEPER.get(conv, {}).update(saw=False, revive=False))).start()
        if own:
            _tmux("send-keys", "-t", w["wid"], "C-c")
        if agents:
            if len(_STOPPING) > 64:
                _STOPPING.clear()
            _STOPPING[w["wid"]] = now + 6
            threading.Thread(target=_stop_helpers, args=(s, dict(w, stopped=int(now)), agents), daemon=True).start()
            return {"ok": True, "helpers": agents}
        threading.Thread(target=_stop_late_helpers, args=(s, dict(w, stopped=int(now))), daemon=True).start()
        return {"ok": True}
    _tmux("send-keys", "-t", w["wid"] if w else s, "C-c")
    return {"ok": True}


# --- a stop stops all of it, and it stays stopped (ADR 0055) ------------------------------
# The key that stops a turn leaves the chat's helper agents running, and Claude Code starts the chat
# again by itself when one of them reports, or when a command it left in the background ends. On
# 2026-12-18 the operator stopped a chat that had four helpers out: its turn ended within half a
# second and the page went on saying "4 helpers are still working. It carries on by itself when they
# report." So a stop also stops the helpers (Claude Code's own key for that, pressed twice), and a
# chat the admin stopped does nothing more until the admin writes to it: a turn it starts by itself
# in the meantime is stopped as it starts. Commands it left running are not touched; what they
# report waits for the admin's next message.
_STOPPING = {}  # window -> until when its helpers are being stopped: nothing is typed into it meanwhile
_WOKE = {}      # window -> (the turn it started by itself, when that turn was last stopped, how many times)
STOP_WATCH = 6  # seconds a chat is watched closely after its helpers are stopped, for the turn that starts


def _stop_helpers(s, w, agents):
    """Stop the helper agents of a chat the admin has just stopped, then the turn that Claude Code
    starts to tell the agent so."""
    wid, conv = w["wid"], w["conv"]
    done = False
    try:
        before = _stopped_helpers(conv)[0], (_pane(wid) or "").count("All background agents stopped")
        time.sleep(0.15)
        for _ in range(3):
            # The first press asks "again to stop background agents"; the second stops them.
            _tmux("send-keys", "-t", wid, "C-x", "C-k")
            time.sleep(0.25)
            _tmux("send-keys", "-t", wid, "C-x", "C-k")
            end = time.time() + 1.5
            while time.time() < end and not done:
                time.sleep(0.15)
                pane = _pane(wid) or ""
                done = _stopped_helpers(conv)[0] > before[0] or pane.count("All background agents stopped") > before[1] \
                    or not _helpers(pane)["agents"]
            if done:
                break
        _keeper_log(s, conv, "stopped by the admin with %d helper(s) out: %s" % (agents, "they were stopped too" if done else "they could not be stopped"))
    finally:
        _STOPPING.pop(wid, None)
    end = time.time() + STOP_WATCH
    while time.time() < end and not stopped_step(s, w):
        time.sleep(0.2)


def _stop_late_helpers(s, w):
    """A helper that was starting as the admin pressed Stop is on no screen yet when the helpers are
    counted, and the key that stops the turn leaves it running. The chat is watched for a few seconds
    more, and a helper that turns up is stopped like the rest. A chat written to again is let be."""
    wid, end = w["wid"], time.time() + STOP_WATCH
    try:
        while time.time() < end:
            time.sleep(0.3)
            agents = _helpers(_pane(wid) or "")["agents"]
            if _tmux("display-message", "-p", "-t", wid, "#{@stopped}").stdout.strip() != str(w["stopped"]):
                return
            if agents:
                _STOPPING[wid] = time.time() + 6
                return _stop_helpers(s, w, agents)
    except (OSError, subprocess.SubprocessError):
        pass


def stopped_step(s, w, now=None):
    """One look at a chat the admin stopped and has not written to since. If it has started a turn
    by itself (on word from a helper or a background command) and is at work on it, that turn is
    stopped. Returns True when the key was pressed."""
    at, wid, conv = w.get("stopped") or 0, w["wid"], w.get("conv")
    if not at or not conv:
        return False
    with _READ_LOCK:
        r = _reader(_transcript(conv))
        tail = dict(r["tail"]) if r else {}
    if (tail.get("typed") or 0) > at:
        # Written to since, from the terminal view: it is no longer a stopped chat.
        _tmux("set-option", "-w", "-u", "-t", wid, "@stopped")
        return False
    woke = tail.get("woke") or 0
    if woke < at - 1:
        return False
    now = time.time() if now is None else now
    was = _WOKE.get(wid)
    if was and was[0] == woke and (was[2] >= 3 or now - was[1] < 3):
        return False
    # Only on its own screen's word that a turn is running: the key does nothing to a turn, and
    # pressed twice at a prompt it opens a list that stands in the way of the next message.
    if _classify(_pane(wid) or "") != "working":
        return False
    _tmux("send-keys", "-t", wid, "Escape")
    if len(_WOKE) > 64:
        _WOKE.clear()
    _WOKE[wid] = (woke, now, (was[2] if was and was[0] == woke else 0) + 1)
    _keeper_log(s, conv, "stopped by the admin, it started again by itself on word from a helper or a background command: stopped again")
    return True


def _quiet_seconds(s, conv=""):
    """Seconds since the conversation's record last grew. A long step (a big file being written, a long
    command) adds nothing to the record until it finishes, so the page can say that instead of going silent."""
    try:
        return max(0, int(time.time() - os.path.getmtime(_transcript(conv) if conv else _newest_transcript(s))))
    except OSError:
        return 0


_ACCEPT_ROW = re.compile(r"^\s*(?:❯\s*)?(?:\d\.\s*)?Yes, I accept\s*$")


def _bypass_notice(pane):
    """True while the CLI's one-time notice for running without permission prompts is being asked.

    Asked, not quoted: the notice ends the screen, its key hints last and "Yes, I accept" straight
    above them. On 2026-12-31 a chat that had printed a scratch agent's notice was taken for one
    being asked: the page covered itself with it again after every tap, and his messages were held."""
    foot = _foot(pane, 16)
    return bool(len(foot) > 2 and foot[-1].strip().lower().startswith("enter to confirm")
                and any(_ACCEPT_ROW.match(l) for l in foot[-4:-1])
                and any("Bypass Permissions mode" in l for l in foot))


def _past_limit_menu(target, pane):
    """`pane`, with Claude Code's question about a usage limit put away first (Esc: neither answer is
    given) when that is what is on screen. Until then the chat has no input box: nothing can be typed
    and it cannot be moved to another model."""
    if not _limit_menu(pane):
        return pane
    _tmux("send-keys", "-t", target, "Escape")
    for _ in range(20):
        time.sleep(0.1)
        pane = _pane(target) or ""
        if not _limit_menu(pane):
            break
    return pane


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
    """Answer the dialog Claude Code is showing. Approve presses Enter on "Yes"; deny cancels the
    pending action (Esc). A key is sent only while that dialog is on screen, so a repeated click
    cannot answer the next one or type into the conversation, and the answer is only reported as
    given once the dialog has gone. `seen` is the question as the page showed it ({who, command, what}):
    if the one on screen is no longer that one (it timed out and the agent asked the next), nothing
    is pressed, and the page shows the new one. The same is looked at again after every wait in here."""
    if decision not in ("approve", "deny"):
        return {"ok": False, "error": "bad decision"}
    before = _pane(s)
    d = _dialog(before)
    if not d:
        return {"ok": False, "error": "no-prompt"}
    asks = lambda a: tuple(str((a or {}).get(k) or "") for k in ("who", "command", "what"))  # noqa: E731
    first = _ask(before)
    if seen is not None and asks({"who": first["who"], **seen}) != asks(first):
        return {"ok": False, "error": "changed"}
    if decision == "approve" and not d["approve"]:
        return {"ok": False, "error": "not-a-yes-no"}
    if d.get("draft"):
        # Text left unsent in the box holds the keys: Claude Code's own ctrl+s puts it aside. The
        # answer is given only to the same question, once it takes keys.
        _tmux("send-keys", "-t", s, "C-s")
        for _ in range(20):
            time.sleep(0.2)
            before = _pane(s)
            d = _dialog(before)
            if d and not d.get("draft"):
                break  # (between the two drawings there is a moment with neither on screen)
        if not d:
            return {"ok": False, "error": "no-prompt"}
        if d.get("draft"):
            return {"ok": False, "error": "still-asking"}
        if asks(_ask(before)) != asks(first) or (decision == "approve" and not d["approve"]):
            return {"ok": False, "error": "changed"}
    if decision == "approve" and d.get("down"):
        _tmux("send-keys", "-t", s, "Down")
        for _ in range(15):
            time.sleep(0.1)
            before = _pane(s)
            if _DIALOG_ON_YES.search("\n".join(_foot(before, 16))):
                break
        else:
            return {"ok": False, "error": "still-asking"}
        # The same question still, not one that took its place while the cursor moved.
        if asks(_ask(before)) != asks(first):
            return {"ok": False, "error": "changed"}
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
    lines = ((_over_draft(pane) if d.get("draft") else pane) or "").splitlines()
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
    closed, so the count can stay above the limit while that many are busy. Nor is one whose record
    changed in the last minute: its Done is said from its window, two looks after it finished, and
    with that many busy it would be the first to go (ADR 0075)."""
    wins = _windows(s)
    extra = len(wins) - MAX_LIVE
    if extra <= 0:
        return
    with _QLOCK:
        held = {i.get("conv") for i in _q_load(s)}
    done = []
    for w in wins:
        if w["active"] or not w["conv"] or w["conv"] in held or _KEEPER.get(w["conv"], {}).get("state") in ("will", "out", "sign-in"):
            continue
        la = _live_activity(w["wid"])
        if la.get("activity") not in ("idle", "error") or _agents(la) or _has_jobs(w["wid"]):
            continue
        try:
            at = os.path.getmtime(_transcript(w["conv"]))
        except OSError:
            at = 0
        if time.time() - at < TIDY_GRACE:
            continue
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
# An agent can take another model where it stands, but not another sign-in: a swap, or a frozen agent,
# starts it again, and the helpers it had at work end with it. It is told which, by name (ADR 0078).
CUT_TEXT = ("Continue from where you stopped. Your agent was started again, and these helper agents you had at work were cut off: {}. "
            "Check what they had finished and start again what is still needed. (Sent by the console: the last step ended before the work was finished.)")
SWAP_TEXT = ("The console started your agent again {} while helper agents or background commands you had "
             "started were still running{}. They are gone. Check what they had finished, start again what is still needed, and carry on. (Sent by the console.)")
LOST_BY = {"swap": "on the sign-in now in force", "froze": "after it froze"}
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
    if act == "error":
        _past_limit_menu(w["wid"], _pane(w["wid"]) or "")
    if act == "working" or _agents(la):
        k["worked"] = now  # (it, or a helper of its, is spending usage: see _usage_wanted)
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
        cut = _cut_off(k)
        if not tail or tail["open"] or tail["stopped"] or (tail["at"] or -1) != k["lost"]:
            k.update(lost=None, lost_by=None, cut_off=None)  # its record has moved on, or it was the admin who stopped it: not this
        elif k["idle"] >= 3 and send_text(w["wid"], SWAP_TEXT.format(LOST_BY[k["lost_by"]], ": " + cut if cut else "")
                                          if k.get("lost_by") in LOST_BY else LOST_TEXT).get("ok"):
            k.update(lost=None, lost_by=None, cut_off=None)
            return "told-lost"
        else:
            return ""
    if not tail or not tail["open"] or tail["stopped"] or _dismissed(w["conv"], tail["at"]):
        # Finished, stopped by the admin, or a cut off chat the admin said to leave: not the keeper's.
        if k.get("stuck", 1):
            _tmux("set-option", "-w", "-u", "-t", w["wid"], "@stuck")
        k.update(tries=0, next=0, state="", saw=False, revive=False, cut=0, stuck=0, cut_off=None, lost_by=None)
        return ""
    with _QLOCK:
        held = any(i.get("conv") == w["conv"] for i in _q_load(s))
    age = now - tail["at"]
    failed = act == "error" or bool(tail.get("failed"))
    # What this service did to the chat is written on its window, so that a restart of the service
    # (which every change of sign-in causes) does not forget it: an agent started again since the
    # answer failed has been moved already, and only has to be told to carry on.
    # (A record's times are whole seconds: a start counts as after the failure from the next second on.)
    born = _window_born(w["wid"]) if failed else 0
    born = born if born >= tail["at"] + 1 else 0
    if born:
        k["moved"] = max(k.get("moved", 0), born)
    swapped = 0
    if failed and _relayed(w["wid"]):
        # On the relay a swap made since the refusal has moved the chat already (ADR 0076): it only
        # has to be told to carry on. A sign-in put in by hand (the first one, or a new one for one that
        # ran out) is a swap too: only live/signin tells of it, and it changes when the sign-in does.
        swapped = float(login_now().get("at") or 0)
        for f in (OVERRIDE, SIGNIN_NOTE):
            try:
                swapped = max(swapped, os.path.getmtime(f))
            except OSError:
                pass
        swapped = swapped if swapped >= tail["at"] + 1 else 0
        if swapped:
            k["moved"] = max(k.get("moved", 0), swapped)
    behind = failed and (_off_model(w["wid"]) or bool(_tok_now() and _window_tok(w["wid"]) not in ("", _tok_now())))
    if k.get("cut") != tail["at"]:
        k["cut"] = tail["at"]
        # A refused answer is never something the admin chose: it is the keeper's for six hours,
        # whoever saw it happen (a service started since then saw nothing).
        k["mine"] = bool(k.get("saw") or k.get("revive") or k.get("tries") or age <= 180 or bool(born)
                         or (failed and age <= 21600 and (tail.get("err") == "rate_limit" or behind or swapped)))
    if not k.get("mine"):
        k["state"] = ""
        return ""
    restarted = failed and k.get("moved", 0) >= tail["at"] and now - k.get("moved", 0) < 180
    words = _refusal_words(tail, _pane(w["wid"]) or "") if failed else ""
    if failed and not restarted and _NO_SIGN_IN.search(words):
        did = _other_login(w, k, now, model_now(), last=True)
        if did:
            return did
        told, k["state"] = k.get("state") == "sign-in", "sign-in"
        return "" if told else "sign-in"
    # (A failed chat still on a sign-in or model that is no longer the one in force is moved
    # whatever its words: asking would ask the new one, which answers.)
    if failed and not restarted and (tail.get("err") == "rate_limit" or _USAGE.search(words) or behind
                                     or ((LOGIN_SWITCH or FALLBACK) and _not_answering(k, tail["at"], now))):
        did = _fall_back(w, k, now)
        if did:
            return did
        if _off_model(w["wid"]):
            # Its move to the model in force could not be typed yet (a question on its screen, words in
            # its box, helpers at work): "Continue" would be refused on the model that ran out. The
            # next look tries the move again.
            k["state"] = "will"
            return ""
        # Nothing was found to move it to. While what is in force still refuses, "Continue" would
        # only be refused again (on 2026-12-18 thirteen chats were each told three times): the
        # chat waits, says so, and is carried on by the first look after something answers.
        if k.get("moved", 0) < tail["at"] and not _in_force_answers(now, tail["at"]):
            k["state"] = "out"
            return ""
    if held:
        return ""  # a held message is about to go to it
    waits = KEEP_WAITS_FAILED if failed else KEEP_WAITS
    tries = k.get("tries", 0)
    if tries > len(waits):
        told, k["state"] = k.get("state") == "gave-up", "gave-up"
        return "" if told else "gave-up"
    k["state"] = "will"
    # A second witness beside the screen: a chat whose helper agents are still writing their own
    # records is at work, whatever its screen was read as.
    k["due"] = max(k.get("next", 0), max(tail["at"], _helpers_wrote(w["conv"])) + 45)
    # A chat that was started again since its answer failed (moved to another sign-in or model)
    # has nothing left to wait for but its own agent coming up: two looks at its prompt, not 45 s.
    fresh = failed and k.get("moved", 0) >= tail["at"] and not k.get("tries")
    if k["idle"] < (2 if fresh else 4) or (now < k["due"] and not fresh):
        return ""
    if _agent_quiet(w["wid"]) + (now - time.time()) < KEEP_STILL:
        # A third witness: its screen wrote something a moment ago. A chat that stopped writes
        # nothing; this one is doing something, however its screen and its record read.
        k["idle"] = 0
        return ""
    cut = _cut_off(k, tail)
    if not send_text(w["wid"], CUT_TEXT.format(cut) if cut else KEEP_TEXT).get("ok"):
        return ""
    k.update(tries=tries + 1, next=now + waits[min(tries, len(waits) - 1)], idle=0, cut_off=None)
    return "continued"


def _cut_off(k, tail=None):
    """The helpers a restart of this chat's agent cut off, by name, as _restart_chat found them at
    work ("" for none, and for a chat whose record has gone on since: that restart is not what it
    is carried on from)."""
    if tail and (tail.get("at") or 0) > k.get("cut_at", float("inf")):
        return ""
    return "; ".join(str(x) for x in (k.get("cut_off") or []) if x)[:800]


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
    if not _restart_chat(w, really=True):
        return ""
    k.update(moved=now, tries=0, next=0, revive=True, state="will", stuck=k["stuck"] + 1)
    k.pop("froze", None)
    _tmux("set-option", "-w", "-t", w["wid"], "@stuck", "%d %d" % (k["stuck"], now))
    if k.get("cut_off"):
        # Its own turn had ended and it was waiting on the helpers this restart cut off: its record
        # reads finished, so nothing else would tell it they are gone.
        with _READ_LOCK:
            r = _reader(_transcript(w["conv"]))
            tail = dict(r["tail"]) if r else None
        if tail and not tail["open"] and not tail["stopped"]:
            k.update(lost=tail["at"] or -1, lost_by="froze")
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
# time it starts an agent, and the chat takes that model where it stands (Claude Code's own /model)
# and is carried on. Every 30 minutes the console's own model is asked again; when it answers the
# override goes and every chat takes it back where it stands. With no fallback set, nothing here acts.
MODEL = os.environ.get("CC_MODEL") or "claude-fable-5-2"
FALLBACK = os.environ.get("CONSOLE_FALLBACK_MODEL", "")
OVERRIDE = os.path.join(LIVE_DIR, "model-override")
# The words change with the CLI ("You're out of usage credits" on 17 December, "You've reached your
# Fable limit. /model to switch models." on the 18th, which this did not know: every chat stopped
# and nothing moved). So the words are only the fast way: see _not_answering for the sure one.
_USAGE = re.compile(r"out of usage|usage limit|usage credits|(?:reached|hit) your [^\n]{0,40}?limit|limit reached|/model to switch models|/usage-credits", re.I)
_PROBE = {"at": 0.0, "bad": 0}
# The names through which Claude Code takes a model from its environment. Each holds an agent, or
# the helpers it starts, to one model whatever is chosen after it (ADR 0078): none reaches a request.
_MODEL_NAMES = ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
                "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_FABLE_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
                "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL_FORCE", "CLAUDE_CODE_WORKFLOW_SUBAGENT_MODEL")
_FB = {"asked": 0.0, "told": False, "recheck": 0.0}


AGENT_NAME = os.environ.get("CONSOLE_AGENT_NAME") or "Claude"  # whose agent this is, in words a person reads


def _short(model):
    """claude-opus-5-6 -> Opus, for words the operator reads. Another maker's puts its number first
    (gemini-4-neon-high -> Neon, gpt-6.3-astra -> Astra): the shareable kit runs those too."""
    m = re.match(r"(?:claude-|gemini-|gpt-)?(?:[\d.]+-)*([a-z]+)", model or "")
    return m.group(1).capitalize() if m else (model or "the model")


def _own_meter():
    """The meter that reads the console's own model's week (ADR 0061): Fable has a week of its own;
    any other model (Opus, since 2026-12-23) is held by the week of every model."""
    return "fable" if _short(MODEL) == "Fable" else "week"


def model_now():
    """The model new agents start on: the override while one is in force, else the console's own."""
    try:
        with open(OVERRIDE, encoding="utf-8") as f:
            m = re.sub(r"[^A-Za-z0-9._-]", "", f.read(80))
    except OSError:
        m = ""
    return m or MODEL


def _model_env(model):
    """This service's environment for one request of `model`: none of _MODEL_NAMES but the small
    model, which is `model` too, so that the request asks that model and no other."""
    env = {k: v for k, v in os.environ.items() if k not in _MODEL_NAMES}
    env["ANTHROPIC_SMALL_FAST_MODEL"] = model
    return env


def _claude_p(model, words, system="", timeout=90, more=(), env=None):
    """One request of the model with no tools, no settings and nothing saved: what it printed and
    its exit code, or None when it could not be made. Where there is a switch every request goes
    through it, which reads the one in force as root and asks as the agent (ADR 0071, 0073): a
    sign-in the service was started with is the one in force only until the next swap. The words go
    on standard input there, as sudo writes a command line whole to the system log."""
    where = os.path.join(LIVE_DIR, "naming")
    os.makedirs(where, exist_ok=True)
    try:
        if LOGIN_SWITCH:
            cmd = LOGIN_SWITCH + ["ask", model]
            if system:
                told = os.path.join(where, "ask-%s.txt" % hashlib.sha256(system.encode()).hexdigest()[:12])
                if not os.path.isfile(told):
                    with open(told + ".tmp", "w", encoding="utf-8") as f:
                        f.write(system)
                    os.replace(told + ".tmp", told)
                cmd += ["--system", told]
            return subprocess.run(cmd + (["--stream"] if "stream-json" in more else []), input=words, cwd=where,
                                  capture_output=True, text=True, timeout=timeout)
        return subprocess.run(
            [os.environ.get("CLAUDE_BIN", "claude"), "-p", words, *(("--system-prompt", system) if system else ()), "--model", model,
             "--effort", "low", "--tools", "", "--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config", *more],
            cwd=where, env=env or _model_env(model), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def _small_ask(words, system, timeout=90):
    """A few words from the model the chats are on now, or from the other one when that refuses. Both
    asks this serves (a chat's name, a notification's words) used to go to the console's own model
    alone, and stood unanswered for as long as it was spent (ADR 0103)."""
    r = None
    for model in dict.fromkeys(m for m in (model_now(), FALLBACK or MODEL) if m):
        r = _claude_p(model, words, system=system, timeout=timeout)
        if r is None or r.returncode == 0:
            break
    return r


def _one_word(model, *more):
    """One small real request of this model, with the sign-in in force: what it printed and its
    exit code, or None when it could not be made."""
    return _claude_p(model, "Reply with the single word READY.", more=more)


def _answers(model):
    """One small real request: does this model answer right now?"""
    r = _one_word(model)
    return bool(r) and r.returncode == 0 and "READY" in (r.stdout or "")


def _not_answering(k, at, now):
    """A chat's answer failed and its words say nothing this service knows. The sure test is to
    ask: one small real request on the sign-in and model in force. True once that has been refused
    twice running, half a minute or more apart (one refusal can be the moment the chat's own failed
    in). A failure that was followed by an answer is not asked about again: it was passing."""
    if k.get("answered") == at:
        return False
    if now - _PROBE["at"] >= 30:
        _PROBE["at"] = now
        if _answers(model_now()):
            _PROBE["bad"] = 0
            k["answered"] = at
        else:
            _PROBE["bad"] += 1
    return _PROBE["bad"] >= 2


def _in_force_answers(now, at=0):
    """Does the sign-in and model in force answer? Asked at most once in five minutes, and again
    for a failure newer than the last answer (a "yes" from before it says nothing about it)."""
    if now - _PROBE.get("asked", 0) >= 300 or _PROBE.get("for", 0) < at:
        _PROBE.update(asked=now, ok=_answers(model_now()))
        _PROBE["for"] = at
    return _PROBE.get("ok", True)


def _refusal_words(tail, pane):
    """A failure's own words: the record's, and the lines Claude Code drew for it since the last
    prompt (under its result marker, or an error line at the left edge). Never the agent's own
    text: a chat that was writing about usage limits or sign-ins is not thereby out of either."""
    drawn = [l for l in _since_last_prompt(pane or "").splitlines() if l.lstrip().startswith("⎿") or _ERR.search(l)]
    return (tail.get("why") or "") + "\n" + "\n".join(drawn)


def _off_model(wid):
    """This chat's agent runs on the console's model or on its stand-in, and not on the one of the
    two that is in force now. (A model a console's own launch hook chose is not one to move from.)"""
    m = _window_model(wid)
    return m != model_now() and m in (MODEL, FALLBACK) and not _relayed(wid)


def _window_born(wid):
    """When this service last started the chat's agent again, or moved it, after its answer failed, to
    another model where it stood: written on its window, so a restart of the service does not forget
    it. 0 when it never has."""
    try:
        return float(_tmux("display-message", "-p", "-t", wid, "#{@born}", timeout=6).stdout.strip() or 0)
    except ValueError:
        return 0


def _window_model(wid):
    """The model the agent in this window runs on: the one in force for a chat on the relay (it puts
    that one into each request), else the one it was started on (the launcher writes it on the window)."""
    got = _tmux("display-message", "-p", "-t", wid, "#{@model}\t#{@relay}", timeout=6).stdout.strip().split("\t")
    if len(got) > 1 and got[1] == "1" and got[0] in (MODEL, FALLBACK):
        return model_now()
    return got[0] or MODEL


_RELAY = {"at": 0.0, "up": False}


def _relay_up():
    """The relay answers (looked at most every 15 s): chats started now reach Claude through it."""
    now = time.monotonic()
    if now - _RELAY["at"] < 15:
        return _RELAY["up"]
    _RELAY["at"], up = now, False
    try:
        with open(os.path.join(STATE_DIR, "relay-port"), encoding="utf-8") as f:
            port = int(f.read().strip() or 0)
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            up = True
    except (OSError, ValueError):
        pass
    _RELAY["up"] = up
    return up


def _relayed(wid):
    """This chat's agent reaches Claude through the relay (ADR 0076): the sign-in and the model in force
    are put into each of its requests and its helpers', so a swap has reached it already."""
    return _tmux("display-message", "-p", "-t", wid, "#{@relay}", timeout=6).stdout.strip() == "1" and _relay_up()


def _restart_chat(w, really=False):
    """Start a chat's agent again in its own window, on the sign-in and model now in force. Its
    conversation is resumed, not lost; the helpers it had at work end with it, and their names are
    kept for the words that carry it on (ADR 0078). Only ever called for a chat that is not at work.
    A chat on the relay is on what is in force already: it is not started again (nothing of it is
    stopped) unless `really`, for an agent that froze, that the admin stopped, or that an earlier
    launcher left pinned to a model; True, so the caller carries it on as it would."""
    if not really and _relayed(w["wid"]):
        return True
    env = ["-e", "CC_SESSION_ID=" + w["conv"]]
    if os.environ.get("CONSOLE_STATE_DIR"):
        env += ["-e", "CONSOLE_STATE_DIR=" + STATE_DIR]
    old = _pane_procs(w["wid"])
    cut = [h["label"] for h in (_crew(w["conv"]) or []) if h.get("state") == "working" and not h.get("under")]
    if _tmux("respawn-window", "-k", "-t", w["wid"], *env, LAUNCH, timeout=10).returncode != 0:
        return False
    # tmux only hangs up on the old agent, and an agent that has frozen may not hear it: two agents
    # would then write one conversation.
    threading.Thread(target=_reap, args=(old, 4), daemon=True).start()
    _tmux("set-option", "-w", "-t", w["wid"], "@model", model_now())
    _tmux("set-option", "-w", "-t", w["wid"], "@born", "%.3f" % time.time())
    _KEEPER.setdefault(w["conv"], {}).update(cut_off=cut, cut_at=time.time())
    _fix_size(w["wid"])
    _touch(w["wid"], 30)
    return True


# --- when the sign-in itself runs out, or stops working: carry on with another ---------------
# One account out of usage on every model, or a token that was revoked, used to stop every chat
# until the operator signed in again by hand. With CONSOLE_LOGIN_SWITCH set (the command that runs
# login-switch.sh as root), other sign-ins are kept beside the one in force (ADR 0031). The order of
# what is tried: the console's own model on the next sign-in that answers, then the other model on
# the sign-in in force, then the other model on another sign-in. Every half hour the sign-ins ahead
# of the one in force are asked again, and the first that answers is put back. Putting one in force
# is a change to the one file every console follows, so the studios move with this console.
LOGIN_SWITCH = shlex.split(os.environ.get("CONSOLE_LOGIN_SWITCH", ""))
LOGIN_NOTE = os.path.join(LIVE_DIR, "login-now")
_LG = {"asked": 0.0, "recheck": 0.0}


def login_now():
    """Which sign-in is in force, as the switch last noted it: {name, place, of, at, why}; {} with
    no switch or no note. No token is in it."""
    if not LOGIN_SWITCH:
        return {}
    try:
        with open(LOGIN_NOTE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d.get("name") else {}
    except (OSError, ValueError):
        return {}


def _switch(verb, model, last=False):
    """Ask the switch to put another sign-in in force (`next`: any other that answers on this
    model; `home`: one ahead of the one in force). The name of the one it chose, "" for none.
    `last`: one with only the end of its week left will do too."""
    if not LOGIN_SWITCH or not re.fullmatch(r"[A-Za-z0-9._-]+", model or ""):
        return ""
    # A sign-in whose week of the console's own model is spent is not one to move to (ADR 0044): it
    # still answers, and would be left again a minute later.
    # Nor, on any model, one whose week of every model is (ADR 0098).
    spent = sorted(set(_spent() if model == MODEL else ()) | set(() if last else _week_spent()))
    try:
        r = subprocess.run(LOGIN_SWITCH + (["--skip", ",".join(spent)] if spent else []) + [verb, model],
                           capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    said = (r.stdout or "").strip().splitlines()
    name = said[-1].strip() if r.returncode == 0 and said and re.fullmatch(r"[a-z0-9-]+", said[-1].strip()) else ""
    if name:
        # The file's watch gives the backbone the new sign-in within seconds, and this service takes
        # it from there (ADR 0065): until it has, a look made now would still ask on the old one, and
        # move a second time. A switch to the one in force changes nothing and is not waited for.
        was, end = _tok_now(), time.time() + 40
        while time.time() < end:
            if _tok_now() != was:
                break
            time.sleep(1)
    return name


def _other_login(w, k, now, model, last=False):
    """A chat cannot go on with the sign-in it has. Returns "moved" when another is already in
    force and the chat was started again on it, "new-login" when another was found and put in
    force, "" for nothing. `last`: one near the end of its week is taken when there is no other."""
    tok = _tok_now()
    if tok and _window_tok(w["wid"]) not in ("", tok):
        if now - k.get("moved", 0) < 90 or not _restart_chat(w):
            return ""
        k.update(moved=now, tries=0, next=0, idle=0, revive=True)
        return "moved"
    note = login_now()
    if not LOGIN_SWITCH or now - _LG["asked"] < 600 or (note.get("why") in ("fallback", "back") and now - note.get("at", 0) < 600):
        return ""  # asked, or moved, within the last ten minutes (the note's time outlives a restart of this service)
    _LG["asked"] = now
    if not (_switch("next", model) or (last and _week_spent() and _switch("next", model, last=True))):
        return ""
    if model == MODEL:
        try:
            os.remove(OVERRIDE)  # the console's own model answers there: the stand-in for it goes before the chat is started
        except OSError:
            pass
    _PROBE.update(asked=0.0, bad=0)
    if _restart_chat(w):
        k.update(moved=now, tries=0, next=0, idle=0, revive=True)
    return "new-login"


def login_news():
    """Once for each change of the sign-in in force: (title, words, priority) to tell the admin,
    or None. Kept in a file, so a restart of this service neither repeats it nor loses it."""
    now = login_now()
    if not now:
        return None
    key = "%s:%s" % (now.get("name"), now.get("at"))
    told = os.path.join(LIVE_DIR, "login-told")
    try:
        with open(told, encoding="utf-8") as f:
            if f.read().strip() == key:
                return None
    except OSError:
        pass
    try:
        with open(told + ".tmp", "w", encoding="utf-8") as f:
            f.write(key + "\n")
        os.replace(told + ".tmp", told)
    except OSError:
        return None
    where = "sign-in %s of %s (%s)" % (now.get("place"), now.get("of"), now.get("name"))
    if now.get("why") == "fallback":
        return ("Carrying on with another sign-in", f"The sign-in in force ran out of usage or stopped working. Chats carry on with {where}, "
                "and go back by themselves when one ahead of it answers again.", "high")
    if now.get("why") == "back":
        return ("Back on an earlier sign-in", f"It answers again. Chats are on {where}; one still at work moves when it finishes.", "default")
    return None


def _fall_back(w, k, now):
    """A chat's answer failed for lack of usage. Returns what was done, "" for nothing."""
    if now - k.get("moved", 0) < 90:
        return ""  # it has only just been started again
    # The console's own model on another sign-in comes before another model on this one: also
    # while the other model is in force (it is then the way back as well as the way on).
    cur = model_now()
    did = _other_login(w, k, now, MODEL)
    if did:
        return did
    if _window_model(w["wid"]) != cur:
        # Another model is already in force and this chat is still on the one that ran out.
        return "moved" if _move_here(w, k, cur) else ""
    if not FALLBACK or FALLBACK == MODEL:
        return ""  # there is no other model: the usual retries
    if now - _FB["asked"] < 600:
        return ""
    _FB["asked"] = now
    if cur != MODEL:
        # The other model is in force and is refused too: the same model on another sign-in is what is left.
        if _other_login_on_other_model(w, k, now):
            return "new-login"
        told, _FB["told"] = _FB["told"], True
        return "" if told else "usage-out"
    if not _answers(FALLBACK):
        # Nothing answers on the sign-in in force. The other model on another sign-in is the last thing to try.
        if not _other_login_on_other_model(w, k, now):
            told, _FB["told"] = _FB["told"], True
            return "" if told else "usage-out"
        return "new-login"
    tmp = OVERRIDE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(FALLBACK + "\n")
    os.replace(tmp, OVERRIDE)
    _FB.update(told=False, recheck=now)
    _PROBE.update(asked=0.0, bad=0)
    _move_here(w, k, FALLBACK)
    return "fell-back"


def _move_here(w, k, model):
    """Move a chat whose answer failed to `model` where it stands, and have it carried on: Claude
    Code's own /model, so that its helpers still at work go on and the next ones it starts take
    `model` with it (ADR 0078). Started again on it only when that cannot be typed (a question on
    its screen, words in its box) and nothing of its own is running. A chat on the relay is typed
    nothing: the relay gives its next request the model in force (ADR 0076), and a /model typed
    there would hold it to that model past the stand-in. True when it moved."""
    if not _relayed(w["wid"]):
        _MOVING_IN_PLACE.add(w["wid"])
        try:
            ok = _in_place(w["wid"], model)
        finally:
            _MOVING_IN_PLACE.discard(w["wid"])
        if ok:
            # (Marked as a start is: a restart of this service finds it moved since its answer failed.)
            _tmux("set-option", "-w", "-t", w["wid"], "@born", "%.3f" % time.time())
        else:
            la = _live_activity(w["wid"])
            if _agents(la) or (la.get("helpers") or {}).get("shells") or _has_jobs(w["wid"]) or not _restart_chat(w):
                return False
    k.update(moved=time.time(), tries=0, next=0, idle=0, revive=True)
    return True


def _other_login_on_other_model(w, k, now):
    tok = _tok_now()
    # (After a refusal the last few percent of another's week are better than none.)
    if not LOGIN_SWITCH or not (_switch("next", FALLBACK) or (_week_spent() and _switch("next", FALLBACK, last=True))):
        return False
    with open(OVERRIDE + ".tmp", "w", encoding="utf-8") as f:
        f.write(FALLBACK + "\n")
    os.replace(OVERRIDE + ".tmp", OVERRIDE)
    _FB.update(told=False, recheck=now)
    end = time.time() + 40
    while time.time() < end:
        if _tok_now() != tok:
            break
        time.sleep(1)
    if _restart_chat(w):
        k.update(moved=now, tries=0, next=0, idle=0, revive=True)
    return True


def recover_login(now=None):
    """While a sign-in other than the first choice is in force: every half hour, ask the ones ahead
    of it on the console's own model, and put the first that answers back in force. With it the
    other model's stand-in goes too. True when it went back."""
    now = now or time.time()
    note = login_now()
    # Only a move this console made itself is undone by it (a fallback, or a step back that stopped
    # short of the first choice): a sign-in put in force by hand stays.
    # And not within half an hour of the move (told from the note's own time, which a restart of
    # this service does not forget): an account that comes and goes must not have every chat
    # started again each minute.
    if not LOGIN_SWITCH or note.get("place", 1) <= 1 or note.get("why") not in ("fallback", "back") \
            or now - note.get("at", 0) < 1800 or now - _LG["recheck"] < 1800:
        return False
    _LG["recheck"] = now
    if not _switch("home", MODEL):
        return False
    try:
        os.remove(OVERRIDE)
    except OSError:
        pass
    _FB.update(told=False, asked=0.0)
    _PROBE.update(asked=0.0, bad=0)
    return True


def recover_step(now=None):
    """While the override is in force, ask the console's own model every 30 minutes. When it
    answers: the override goes, and every chat takes it back where it stands (_in_place_all).
    Returns the notification to send, or None."""
    now = now or time.time()
    try:
        since = os.path.getmtime(OVERRIDE)  # (a restart of this service does not forget when the override began)
    except OSError:
        since = 0
    if model_now() == MODEL or now - max(_FB["recheck"], since) < 1800:
        return None
    _FB["recheck"] = now
    # A model a few percent from the end of its week still answers: asked, it would be taken back
    # and left again within the hour (ADR 0044). It is not asked until that week starts again.
    if _held_back(now) or not _answers(MODEL):
        # Not on the sign-in in force. Another may have it: put in force (the switch waits until this
        # service holds it), the next look here finds the model answering.
        if _switch("next", MODEL):
            _FB["recheck"] = 0.0
        return None
    try:
        os.remove(OVERRIDE)
    except OSError:
        pass
    _FB.update(told=False, asked=0.0)
    _PROBE.update(asked=0.0, bad=0)
    _in_place_all(MODEL)
    return (f"{_short(MODEL)} is back", "Every chat takes it back where it stands, with nothing stopped, and new chats start on it.", "")


# --- before the wall: moving while the model still answers (ADR 0044) -----------------------
# On 2026-12-18 Fable ran out at 19:03 and every chat stood still; a move made after a refusal
# still costs each chat that refusal and a minute. The reading held of the sign-in in force (ADR
# 0033) says when the console's own model is RESERVE from the end of its week, and the move is
# made then: to another kept sign-in not known to be spent, else to the stand-in model. Every
# chat is moved where it stands, at work or not, by Claude Code's own /model, which it takes for
# its next step with no restart. The stand-in is kept until that week starts again. A chat's
# helpers already running stay on the model they started on; the next ones it starts take the new
# one, as nothing in its environment holds them to a model (ADR 0078).
RESERVE = min(0.5, max(0.0, float(os.environ.get("CONSOLE_MODEL_RESERVE") or 0.05)))
# Kept apart for each meter: a sign-in spent of Fable is not spent of Opus (ADR 0061).
SPENT_FILE = os.path.join(LIVE_DIR, "model-spent.json" if _own_meter() == "fable" else "model-spent-week.json")
_AHEAD = {"at": 0.0, "busy": False, "failed": 0.0, "back": 0.0, "week": 0.0}
_MOVING_IN_PLACE = set()
_SWITCH_ASK = re.compile(r"^\s*Switch model\?\s*$")
_SWITCH_YES = re.compile(r"^\s*❯\s*1\.\s*Yes, switch to ")


def _own_week():
    """The reading held of the console's own model's week on the sign-in in force ({used, resets,
    at}), or None. Fable's own week for a console on Fable, the week of every model for another."""
    return _usage_held()["windows"].get(_own_meter())


def _near_end(w, now):
    """Within RESERVE of the end of that week, and the week not over (a reading that did not say
    when it ends is taken to last seven days from when it was read)."""
    return bool(w) and w["used"] >= 1 - RESERVE and not _ended(w, now) \
        and (bool(w.get("resets")) or now - (w.get("at") or 0) < 7 * 86400)


def _spent_file(now, path=None):
    try:
        with open(path or SPENT_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {k: int(v) for k, v in d.items() if isinstance(k, str) and _SIGNIN_NAME.fullmatch(k)
            and type(v) in (int, float) and now < v < 1e11} if isinstance(d, dict) else {}


def _spent(now=None):
    """{sign-in: when its week of the console's own model starts again}, for each sign-in a reading
    found within RESERVE of the end of it: the sign-in in force when it was left (kept in a file,
    since every change of sign-in restarts this service), and the others the meter's sheet read."""
    now = now or time.time()
    out = _spent_file(now)
    for e in _signins_held().get("signins", []):
        w = e["windows"].get(_own_meter())
        if _near_end(w, now) and w.get("resets"):
            out.setdefault(e["name"], int(w["resets"]))
    return out


def _spent_keep(name, resets, now, path=None):
    path = path or SPENT_FILE
    d = _spent_file(now, path)
    if d.get(name) == int(resets):
        if path == _week_file():
            os.utime(path)  # found so again: a reading from before now does not lift it (_week_spent)
        return
    d[name] = int(resets)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def _week_file():
    return os.path.join(LIVE_DIR, "model-spent-week.json")


def _week_spent(now=None):
    """{sign-in: when its week starts again}, for each whose week of every model was found within
    RESERVE of its end (as _spent is for the console's own model's). A reading of that sign-in taken
    after the mark, and well clear of the line, outranks it (as in ADR 0056: the week was started
    again early, or a fresh account was kept under that name)."""
    now = now or time.time()
    out = _spent_file(now, _week_file())
    try:
        marked = os.path.getmtime(_week_file()) if out else 0
    except OSError:
        marked = now
    for e in _signins_held().get("signins", []):
        w = e["windows"].get("week")
        if _near_end(w, now) and w.get("resets"):
            out.setdefault(e["name"], int(w["resets"]))
        elif w and (w.get("at") or 0) > marked and not _ended(w, now) and w["used"] < 1 - 2 * RESERVE:
            out.pop(e["name"], None)
    return out


def _file_signin():
    """(name, mark) of the sign-in the file itself holds, as the switch lists it: the note goes on
    naming the last one it moved to when another is put into the file by hand (ADR 0024)."""
    try:
        r = subprocess.run(LOGIN_SWITCH + ["--wait", "20", "list"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return "", ""
    m = re.search(r"^\d+ ([a-z0-9-]+) ([0-9a-f]{12}) in-force$", r.stdout or "", re.M)
    return m.groups() if m else ("", "")


def _week_ahead(now):
    """The week of every model within RESERVE of its end on the sign-in in force, for a console whose
    own model has a week of its own (Fable): past it neither model answers there, so another sign-in
    is put in force first, on the console's own model if one has any, else on the stand-in. One put
    in force by hand is left too: there is no model left to move to on it. True when it moved (ADR 0098)."""
    if not LOGIN_SWITCH or _own_meter() == "week":
        return False
    if _spent_file(now, _week_file()) and now - _signins_held()["at"] > 6 * 3600:
        signins_read(now)  # one passed over is read now and then, so that one with room again is found
    w = _usage_held()["windows"].get("week")
    if not _near_end(w, now) or now - _AHEAD["week"] < 600:
        return False
    name, mark = _file_signin()
    if not name or mark != signin_mark():
        _AHEAD["week"] = now - 540  # a move is on its way: that reading is of the one before. Looked at again in a minute
        return False
    _AHEAD["week"] = now  # none to move to: asked again in ten minutes
    _spent_keep(name, w.get("resets") or now + 7 * 86400, now, _week_file())
    left = max(0, round((1 - w["used"]) * 100))
    for model in (MODEL, FALLBACK):
        if not model or not _switch("next", model):
            continue
        if model == MODEL:
            try:
                os.remove(OVERRIDE)
            except OSError:
                pass
        elif model_now() != model:
            with open(OVERRIDE + ".tmp", "w", encoding="utf-8") as f:
                f.write(model + "\n")
            os.replace(OVERRIDE + ".tmp", OVERRIDE)
        _FB.update(told=False, recheck=now)
        _PROBE.update(asked=0.0, bad=0)
        _AHEAD["week"] = 0.0
        _keeper_log("", "", f"The week had {left}% left on {name}: another sign-in put in force on {_short(model)} before it ran out")
        return True
    if now - _signins_held()["at"] > 3600:
        signins_read(now)  # what is held of the others may be old: read before the next look
    return False


def _held_back(now):
    """Not the time to go back to the console's own model: the reading held says it is within
    RESERVE of the end of its week on the sign-in in force, or that sign-in was found so before."""
    note = login_now()
    w, name = _own_week(), note.get("name") or ""
    if _near_end(w, now) or name not in _spent(now):
        return _near_end(w, now)
    # A reading of that week outranks the mark (ADR 0056: the week was started again early, or he put
    # a fresh account in force under that name) when it was taken after the mark was written and after
    # this sign-in was put in force (until this service starts again on it, the reading held is the
    # last sign-in's), and is well clear of the line, so that a reading wavering at it moves nothing.
    marks = _spent_file(now)
    try:
        marked = os.path.getmtime(SPENT_FILE) if name in marks else 0
    except OSError:
        marked = now
    read = (w or {}).get("at") or 0
    if not w or read <= max(marked, note.get("at") or 0) or w["used"] >= 1 - 2 * RESERVE:
        return True
    for e in _signins_held().get("signins", []):
        r = e["windows"].get(_own_meter())
        if e["name"] == name and _near_end(r, now) and (r.get("at") or 0) >= read:
            return True  # the sheet read it near the end later still
    if name in marks:
        marks.pop(name)
        try:
            with open(SPENT_FILE + ".tmp", "w", encoding="utf-8") as f:
                json.dump(marks, f)
            os.replace(SPENT_FILE + ".tmp", SPENT_FILE)
        except OSError:
            return True
    return False


def _in_place(wid, model):
    """Move one chat's agent to `model` with Claude Code's own /model, with no restart. Typed only
    into an empty input box with no question on screen; the yes is given only to its own confirm
    ("Switch model?", the cursor on "1. Yes, switch to ..."). True when the screen says it was set;
    the window is then marked with the model."""
    with _TYPING:
        pane = _past_limit_menu(wid, _pane(wid))
        box = _box(pane)
        if not box or _dialog(pane) or len(box[1]) != 1 or box[1][0].strip() != "❯":
            return False
        typed = "/model " + model
        if not _type(wid, typed):
            return False
        # A long chat redraws slowly: 0.05s after typing, the box of one at 188k tokens still read
        # empty, the move was given up with the words left in the box, and with the box no longer
        # empty it was never tried again (2026-12-21, two chats left on Fable with "/model" unsent).
        # So wait for the words to show; and given up, take back what was typed.
        seen = ""
        for _ in range(40):
            time.sleep(0.05)
            seen = _in_box(_pane(wid))
            if seen == typed:
                break
        # A question that came up between the look and the typing would take the Enter as its yes.
        if seen != typed or _tmux("send-keys", "-t", wid, "Enter").returncode != 0:
            if seen and typed.startswith(seen):
                _tmux("send-keys", "-t", wid, *(["BSpace"] * len(seen)))
            return False
    said = re.compile(r"Set model to " + re.escape(_short(model)))
    yes = False
    for _ in range(20):
        time.sleep(0.5)
        pane = _pane(wid)
        box = _box(pane)
        if box and any(said.search(l) for l in box[2] + [l for l in box[0] if l.strip()][-3:]):
            _tmux("set-option", "-w", "-t", wid, "@model", model)
            return True
        lines = pane.splitlines()
        if not yes and any(_SWITCH_ASK.match(l) for l in lines) and any(_SWITCH_YES.match(l) for l in lines):
            yes = _tmux("send-keys", "-t", wid, "Enter").returncode == 0
    return False


def _in_place_all(model):
    """Every chat on one of the console's two models is moved to the one it should run (`model`, on
    the sign-in in force) where it stands, at work or free, one after another, away from the keeper's
    own look (each takes a few seconds). Once at a time. Nothing is started again to change model:
    the helpers a chat starts next take the new one with it (ADR 0078). A free chat still on an
    earlier sign-in is login_step's, which starts it again on the one in force. Both ways: to the
    stand-in before the wall, and back from it (three chats sat on Opus for hours after Fable came
    back on 2026-12-19 until they were moved by hand)."""
    if _AHEAD["busy"]:
        return
    _AHEAD["busy"] = True

    def each():
        try:
            now_tok = _tok_now()
            for s in _admin_sessions():
                for w in _windows(s):
                    m = _window_model(w["wid"])
                    if not w["conv"] or m not in (MODEL, FALLBACK) or _relayed(w["wid"]):
                        continue  # (a chat on the relay takes the model in force at its next request: ADR 0076)
                    tok = _window_tok(w["wid"])
                    if model == m:
                        continue
                    free = _free(s, w)
                    if now_tok and tok and tok != now_tok and free and not _has_jobs(w["wid"]):
                        continue  # login_step starts it again on the sign-in in force, and so on the model in force
                    with _guard("moving before the wall" if model == FALLBACK else "moving back from the stand-in", s, w["conv"]):
                        path = _transcript(w["conv"])
                        try:
                            before = os.stat(path) if free else None
                        except OSError:
                            before = None
                        _MOVING_IN_PLACE.add(w["wid"])
                        try:
                            if _in_place(w["wid"], model):
                                _keeper_log(s, w["conv"], f"moved to {_short(model)} where it stands: {_chat_name(w['conv'])}")
                                if before:
                                    _keep_written_time(path, before)
                        finally:
                            _MOVING_IN_PLACE.discard(w["wid"])
        finally:
            _AHEAD["busy"] = False
    threading.Thread(target=each, daemon=True).start()


def _keep_written_time(path, before):
    """Put back when a free chat's record was last written, once the rows the /model typed into it
    wrote there are in (their size holds still): the list of chats, the tidy and the chat opened
    next go by that time, and a move of model is no turn of the chat's (ADR 0078). Left as it is
    while the record still grows: the chat is at work again."""
    size = before.st_size
    try:
        for _ in range(10):
            time.sleep(0.3)
            st = os.stat(path)
            if st.st_size == size != before.st_size:
                os.utime(path, ns=(st.st_atime_ns, before.st_mtime_ns))
                return
            size = st.st_size
    except OSError:
        pass


def ahead_step(now=None):
    """One look (the keeper's): when the console's own model is within RESERVE of the end of its
    week on the sign-in in force, move before it runs out. Returns the notification to send, or None."""
    now = now or time.time()
    if now - _AHEAD["at"] < 60:
        return None
    if _week_ahead(now):
        _AHEAD["at"] = now
        return None  # login_news says it, from the note the switch left
    if model_now() != MODEL:
        if FALLBACK and model_now() == FALLBACK:
            _AHEAD["at"] = now
            _in_place_all(FALLBACK)  # a chat started, or left at a question, since the move
        return None
    if FALLBACK and FALLBACK != MODEL and now - _AHEAD["back"] >= 60:
        _AHEAD["back"] = now
        _in_place_all(MODEL)  # one left on the stand-in that is not free to be started again
    w = _own_week()
    if not _near_end(w, now) or now - _AHEAD["failed"] < 600:
        return None
    _AHEAD["at"] = now
    note = login_now()
    name = note.get("name") or ""
    if name:
        _spent_keep(name, w.get("resets") or now + 7 * 86400, now)
    left = max(0, round((1 - w["used"]) * 100))
    # A sign-in he put in force by hand stays in force (ADR 0031): only the model moves.
    if note.get("why") != "chosen" and _switch("next", MODEL):
        _PROBE.update(asked=0.0, bad=0)
        _keeper_log("", "", f"{_short(MODEL)} had {left}% left on {name or 'the sign-in in force'}: another sign-in put in force before it ran out")
        return None  # login_news says it, from the note the switch left
    if not FALLBACK or FALLBACK == MODEL or not _answers(FALLBACK):
        _AHEAD["failed"] = now  # nothing to move to: asked again in ten minutes, not every minute
        return None
    with open(OVERRIDE + ".tmp", "w", encoding="utf-8") as f:
        f.write(FALLBACK + "\n")
    os.replace(OVERRIDE + ".tmp", OVERRIDE)
    _FB.update(told=False, recheck=now)
    _PROBE.update(asked=0.0, bad=0)
    _keeper_log("", "", f"{_short(MODEL)} had {left}% left on every sign-in: chats moved to {_short(FALLBACK)} before it ran out")
    _in_place_all(FALLBACK)
    back = time.strftime(" on %a %d %b at %H:%M UTC", time.gmtime(w["resets"])) if w.get("resets") else " when its week starts again"
    return (f"Chats moved to {_short(FALLBACK)} before {_short(MODEL)} ran out",
            f"{left}% of {_short(MODEL)} was left, and no other sign-in has any. Every chat changed model where it stands, "
            f"with nothing stopped; new chats start on {_short(FALLBACK)}. {_short(MODEL)} comes back by itself{back}.", "")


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
                    _KEEPER.setdefault(conv, {}).update(lost=(r["tail"]["at"] if r else 0) or -1, lost_by=None)
            if conv in working:
                _KEEPER.setdefault(conv, {})["revive"] = True
    return back


# --- a new sign-in to Claude reaches every chat ------------------------------------------
# The backbone's environment holds the sign-in new chats start with (bring-up and the login path
# unit put the file's token there). A chat that is running keeps the one it started with, so one
# started before a change is started again, on the sign-in now in force, as soon as it is idle
# with nothing of its own running. Its conversation is resumed.
_MOVING = {}  # window id -> how many looks in a row it has been free to move
# Which sign-in that is (ADR 0071): live/signin holds its kind (plan: a Claude plan's token; key: an
# API key; none) and its mark, the first 12 hex of its sha256, never the token. login-apply.sh writes
# it once the backbone holds the sign-in, so a service that holds none itself knows it too. Until
# the file is there, the sign-in this service was started with stands for it.
SIGNIN_NOTE = os.path.join(LIVE_DIR, "signin")
_SIGNIN = {"key": None, "got": None}


def _tok_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()[:12] if value else ""


def signin_now():
    """{kind, mark} of the sign-in in force. No token is in it."""
    try:
        st = os.stat(SIGNIN_NOTE)
        key = (SIGNIN_NOTE, st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key and key != _SIGNIN["key"]:
        try:
            with open(SIGNIN_NOTE, encoding="utf-8") as f:
                d = json.loads(f.read(4096))
        except (OSError, ValueError):
            d = None
        kind, mark = (d.get("kind"), d.get("mark")) if isinstance(d, dict) else (None, None)
        ok = kind == "none" or (kind in ("plan", "key") and isinstance(mark, str) and re.fullmatch(r"[0-9a-f]{12}", mark))
        _SIGNIN.update(key=key, got={"kind": kind, "mark": mark if kind != "none" else ""} if ok else None)
    if key and _SIGNIN["got"]:
        return dict(_SIGNIN["got"])
    tok, api = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", ""), os.environ.get("ANTHROPIC_API_KEY", "")
    return {"kind": "plan" if tok else "key" if api else "none", "mark": _tok_hash(tok or api)}


def signin_mark():
    return signin_now()["mark"]


def signin_kind():
    return signin_now()["kind"]


def _tok_now():
    return signin_mark()


def _window_tok(wid):
    """The sign-in a chat's agent was started with: what the launcher wrote on the window, or
    (a chat started by an earlier kit, kept for one release) what its launcher's environment holds."""
    r = _tmux("display-message", "-p", "-t", wid, "#{@tok}\t#{pane_pid}\t#{@relay}", timeout=6).stdout.rstrip("\n").split("\t")
    if len(r) > 2 and r[2] == "1":
        # With the relay down a chat on it has no sign-in at all: one that differs from the one in
        # force, so that it is started again (on the token, by its launcher) like any chat left behind.
        return _tok_now() if _relay_up() else "relay-down"
    if r and r[0]:
        return r[0]
    try:
        with open(f"/proc/{int(r[1])}/environ", "rb") as f:
            env = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
        return _tok_hash(env.get(b"CLAUDE_CODE_OAUTH_TOKEN", b"").decode())
    except (OSError, ValueError, IndexError):
        return ""


def _free(s, w):
    """A chat that can be started again with nothing lost: idle, no helper or shell of its own at
    work, nothing held for it, no request left open, and not just put on screen."""
    la = _live_activity(w["wid"])
    with _QLOCK:
        held = bool(_for(_q_load(s), w["conv"], w["active"]))
    return la.get("activity") == "idle" and not _agents(la) and not (la.get("helpers") or {}).get("shells") \
        and not held and not _open_tail(w["conv"]) and time.time() >= _TOUCHED.get(w["wid"], 0)


def login_step(s, w):
    """One look at one chat: start it again when it runs on a sign-in that is no longer the one in
    force, or was started by a launcher that left a model pinned in its environment (ADR 0078), or is
    not on the relay while the relay answers (ADR 0076), and it is free (idle two looks running, nothing held for it, nothing of its own running, no request
    left open). A model alone is never a reason: a chat takes it where it stands. Returns True
    when it did."""
    wid, now_tok = w["wid"], _tok_now()
    if not w["conv"]:
        return False
    if not _free(s, w) or wid in _MOVING_IN_PLACE:
        _MOVING.pop(wid, None)
        return False
    was, pinned = _window_tok(wid) if now_tok else "", _pinned(wid)
    # (A chat started before the relay is started again on it once, when free: from then on no swap moves it.)
    if not ((was and was != now_tok) or pinned or (_relay_up() and not _relayed(wid))) or _has_jobs(wid):
        _MOVING.pop(wid, None)
        return False
    _MOVING[wid] = _MOVING.get(wid, 0) + 1
    if _MOVING[wid] < 2:
        return False
    _MOVING.pop(wid, None)
    return _restart_chat(w, really=pinned)


def _pinned(wid):
    """The chat's agent was started by a launcher from before ADR 0078, which left names in its
    environment holding it and its helpers to one model. Today's writes on the window the names it
    left (@pins, "none" for none); a chat it started is never started again for them, which would
    only leave them again."""
    r = _tmux("display-message", "-p", "-t", wid, "#{@pins}", timeout=6)
    return r.returncode == 0 and not r.stdout.strip()


SWAP_WAIT = int(os.environ.get("CONSOLE_SWAP_WAIT", "600"))


def swap_step(s, w, k, now=None):
    """One look at one chat that is not free: a chat at work on a sign-in that is no longer the one
    in force is started again on the one in force and carried on (ADR 0070). An agent cannot change
    its sign-in while it runs, so a swap that waited for each chat to be free never reached the ones
    that mattered (2026-12-23: seven chats, none moved in an hour). Between two steps it moves at
    once; with a command, a helper or a shell of its own running it is given SWAP_WAIT to finish
    them, then moved anyway. What sat unsent in its box is held and sent to it again. True when moved."""
    now = now or time.time()
    if _relay_up():
        return False  # (on the relay a chat is on what is in force; one not on it yet moves when free)
    wid, now_tok = w["wid"], _tok_now()
    was = _window_tok(wid) if now_tok and w["conv"] else ""
    if not was or was == now_tok:
        k.pop("behind", None)
        return False
    if wid in _MOVING_IN_PLACE or time.time() < _TOUCHED.get(wid, 0) or _free(s, w):
        return False
    since = k.setdefault("behind", now)
    pane = _pane(wid) or ""
    la = _read(wid, pane)
    if la.get("activity") == "needs-you" or _box(pane) is None:
        return False
    h = la.get("helpers") or {}
    busy = bool(h.get("agents") or h.get("shells") or _has_jobs(wid))
    if busy and now - since < SWAP_WAIT:
        return False
    typed = _in_box(pane)
    with _READ_LOCK:
        r = _reader(_transcript(w["conv"]))
        tail = dict(r["tail"]) if r else None
    if not _restart_chat(w):
        return False
    k.pop("behind", None)
    if typed and not typed.startswith("/model "):
        queue_add(s, typed, w["conv"])
    if tail and tail["open"] and not tail["stopped"]:
        k.update(moved=now, tries=0, next=0, revive=True, state="will")
        k.pop("cut", None)
    elif tail and busy and not tail["stopped"]:
        k.update(lost=tail["at"], lost_by="swap")
    return True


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
    noted, born, looks = {}, {}, 0
    while True:
        time.sleep(10)
        _BEAT["keeper"] = time.monotonic()
        looks += 1
        if looks % 12 == 0:
            _give_back()
        try:
            n = signout_step()
            if n:
                _keeper_log("", "", f"signed out everywhere: {n} notification subscription(s) dropped")
            for s in _admin_sessions():
                for w in _each("the keeper", s):
                    with _guard("the keeper", s, w["conv"]):
                        if login_step(s, w):
                            _keeper_log(s, w["conv"], f"started again on the new sign-in to Claude: {_chat_name(w['conv'])}")
        except Exception:  # noqa: BLE001
            _fault("the keeper")
        with _guard("the keeper"):
            for s, back in reconcile(born).items():
                _keeper_log(s, "", f"reopened {len(back)} chats after a restart")
        with _guard("the keeper"):
            _tok_now()
            recover_login()
            said = recover_step()
            if said:
                for s in _admin_sessions():
                    notify(s, *said)
        with _guard("the keeper"):
            said = ahead_step()
            if said:
                for s in _admin_sessions():
                    notify(s, *said)
        with _guard("the keeper"):
            news = login_news()
            if news:
                for s in _admin_sessions():
                    notify(s, news[0], news[1], "", "high" if news[2] == "high" else "normal", news[2], "warning" if news[2] == "high" else "white_check_mark")
        # (Each chat in a guard of its own: a fault in one used to end the look for every chat after
        # it, and the list of chats at work, which a restart of the box reads, is left as it was.)
        for s in _admin_sessions():
            working, waiting, bad = [], [], []
            for w in _each("the keeper", s, bad):
                with _guard("the keeper", s, w["conv"], bad):
                    if not w["conv"]:
                        continue
                    k = _KEEPER.setdefault(w["conv"], {})
                    if swap_step(s, w, k):
                        _keeper_log(s, w["conv"], f"moved to the new sign-in while at work, to carry on: {_chat_name(w['conv'])}")
                        working.append(w["conv"])
                        continue
                    did = keeper_step(s, w, k)
                    if k.get("saw") or k.get("state") in ("will", "out", "sign-in"):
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
                        notify(s, f"{AGENT_NAME} is not answering", f"{_short(MODEL)} does not answer{' on any sign-in' if LOGIN_SWITCH else ''}, and neither does {_short(FALLBACK) if FALLBACK else 'any other model'}. Chats wait and are tried again.", w["conv"], "high", "high", "warning")
                        continue
                    if did in ("moved", "new-login"):
                        continue  # (a new sign-in is told once, from the switch's own note: see login_news)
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
                        notify(s, "Sign-in problem on the box", f"{AGENT_NAME} cannot sign in, so chats cannot run. It needs you.", w["conv"], "high", "high", "warning")
            if not bad and noted.get(s) != (working, waiting):
                with _guard("the keeper", s):
                    with open(_open_note(s) + ".tmp", "w", encoding="utf-8") as f:
                        json.dump({"working": working, "waiting": waiting}, f)
                    os.replace(_open_note(s) + ".tmp", _open_note(s))
                    noted[s] = (working, waiting)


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


# --- how much of the week is left ------------------------------------------------------------
# With "usage" among CONSOLE_FEATURES the page draws how much of the sign-in's week is left: for
# every model, and for Fable alone (ADR 0033). Claude Code gives a status line only the first of
# the two, and the address behind its own /usage screen refuses a box that asks it often. Every
# answer carries both, so a reading is one small real request, as `_answers` makes, read for the
# rate-limit event that comes with it. What starts a reading is a chat's own step, not a clock:
# while a page has the console in view, one is taken when a chat on this box has worked since the
# last (no more often than USAGE_LIVE seconds: a reading is some 3,600 cached tokens, a hundredth
# of one step of a long chat). Use from anywhere else (his laptop, the studios) is looked for
# every USAGE_EVERY, and no reading is taken sooner than that after one that failed.
# It is kept in a file with a fingerprint of the sign-in it is of, so a restart of this service
# costs no request and another sign-in's figures are never shown as this one's.
USAGE_EVERY = int(os.environ.get("CONSOLE_USAGE_EVERY") or 600)
USAGE_LIVE = max(15, int(os.environ.get("CONSOLE_USAGE_LIVE") or 30))
USAGE_IDLE = 1800
USAGE_FILE = os.path.join(LIVE_DIR, "usage.json")
_METERS = (("week", "seven_day"), ("fable", "seven_day_overage_included"), ("session", "five_hour"))
_METER = {"tried": 0.0, "held": None, "ok": True}


def _usage_num(v, lo, hi):
    """A number that was read, kept inside what it can be; None for anything else (a string, NaN)."""
    return min(hi, max(lo, v)) if type(v) in (int, float) and lo - 1 < v < float("inf") else None


def _usage_parse(text):
    """The windows in what `claude -p --output-format stream-json` printed, as {week|fable|session:
    {used: 0 to 1, resets: epoch seconds}}. A window the request was refused for is used up."""
    out = {}
    for line in (text or "").splitlines():
        if '"rate_limit_event"' not in line:
            continue
        try:
            info = json.loads(line).get("rate_limit_info")
        except (ValueError, AttributeError):
            continue
        if not isinstance(info, dict):
            continue
        wins = info.get("unifiedWindows") if isinstance(info.get("unifiedWindows"), dict) else {}
        for key, name in _METERS:
            w = wins.get(name)
            used = _usage_num(w.get("utilization"), 0.0, 1.0) if isinstance(w, dict) else None
            if used is not None:
                out[key] = {"used": float(used), "resets": int(_usage_num(w.get("resetsAt"), 0, 1e11) or 0)}
            if info.get("status") == "rejected" and info.get("rateLimitType") == name:
                out[key] = {"used": 1.0, "resets": int(_usage_num(info.get("resetsAt"), 0, 1e11) or (out.get(key) or {}).get("resets", 0))}
    return out


def _usage_held():
    """The reading held, of the sign-in in force: {tok, windows: {key: {used, resets, at}}}.
    What the file holds is taken only in that shape: a file that was damaged is an empty reading,
    never a fault in every status the page asks for."""
    tok = signin_mark()
    held = _METER["held"]
    if held is None:
        try:
            with open(USAGE_FILE, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = None
        d = d if isinstance(d, dict) else {}
        wins = {}
        for key, _ in _METERS:
            w = d["windows"].get(key) if isinstance(d.get("windows"), dict) else None
            used = _usage_num(w.get("used"), 0.0, 1.0) if isinstance(w, dict) else None
            if used is not None:
                wins[key] = {"used": used, "resets": int(_usage_num(w.get("resets"), 0, 1e11) or 0), "at": int(_usage_num(w.get("at"), 0, 1e11) or 0)}
        held = {"tok": d.get("tok") if isinstance(d.get("tok"), str) else "", "windows": wins}
        # A reading that failed is remembered across a restart of this service too.
        if held["tok"] == tok and (_usage_num(d.get("tried"), 0, 1e11) or 0) > _METER["tried"]:
            _METER.update(tried=_usage_num(d.get("tried"), 0, 1e11), ok=d.get("ok") is True)
    if held.get("tok") != tok:
        # Another sign-in: what was tried on the last one (a failed reading holds the next off ten
        # minutes) is not this one's. A restart cleared it until the service followed the sign-in.
        held = {"tok": tok, "windows": {}}
        _METER.update(tried=0.0, ok=True)
    _METER["held"] = held
    return held


def _usage_keep(held, tried, ok):
    _METER.update(tried=tried, ok=ok)
    try:
        with open(USAGE_FILE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(dict(held, tried=int(tried), ok=ok), f)
        os.replace(USAGE_FILE + ".tmp", USAGE_FILE)
    except OSError:
        pass


def _ended(w, now):
    return bool(w.get("resets")) and w["resets"] <= now


def usage_now(now=None):
    """What the page is sent: for each window read, the percent of it left, when it starts again
    and when that was read. A window that has started again since is left out: its figure is of
    the week before."""
    now = now or time.time()
    wins = _usage_held()["windows"]
    return {"every": USAGE_LIVE, "windows": [
        {"key": key, "left": max(0, min(100, round((1 - wins[key]["used"]) * 100))),
         "resets": int(wins[key].get("resets") or 0), "at": int(wins[key].get("at") or 0)}
        for key, _ in _METERS if key in wins and not _ended(wins[key], now)]}


def _usage_wanted(now=None):
    """How old a reading may be, in seconds, for whoever would see a new one. With a page in view
    (in the last minute and a half): USAGE_LIVE when a chat here, or a helper of one, has been at
    work since the reading held (the figures have moved), else USAGE_EVERY (they move only by use
    from somewhere else). With no page: USAGE_EVERY while a chat is at work; with nobody there 0, or
    USAGE_IDLE once USAGE_WARN of the week is used and there may be another sign-in to move to.
    ("At work" is the keeper having read its screen so, not "a chat the keeper is looking after":
    one it gave up on, or one waiting days for an answer, would keep this asking for nobody.)"""
    now = now or time.time()
    page = any(0 <= now - at < 90 for at in list(_SEEN.values()))
    worked = max([k.get("worked") or 0 for k in list(_KEEPER.values())] or [0])
    read = max([w.get("at") or 0 for w in _usage_held()["windows"].values()] or [0])
    recent = 0 <= now - worked < 90
    # A chat's work moves the figures: they are read after it whether or not a page is open, so the
    # one a page finds when it opens already counts every use made on this box (Zac, 2026-12-18:
    # "I don't want to see a stale value").
    if read < worked <= now and (page or recent):
        return USAGE_LIVE
    if page or recent:
        return USAGE_EVERY
    # The studios and the runners spend the same sign-in with nobody here, and only this console moves
    # them off it: near the end of the week it goes on looking, and one not read yet (it has just been
    # moved to) is read (ADR 0098).
    w = _usage_held()["windows"].get("week")
    return USAGE_IDLE if LOGIN_SWITCH and (not w or w["used"] >= USAGE_WARN and not _ended(w, now)) else 0


def usage_step(wanted, now=None):
    """One look: take a reading when one is wanted and the one held is `wanted` seconds old (see
    _usage_wanted), or is of a week that has ended. Never two inside `wanted` seconds, and after
    one that failed none for USAGE_EVERY; what was held stays. A window the answer did not speak
    of (Fable's, while chats are on another model) keeps its last figure until it starts again.
    True when a reading was taken."""
    now = now or time.time()
    held = _usage_held()
    wins = held["windows"]
    newest = max([w.get("at") or 0 for w in wins.values()] or [0])
    fresh = 0 <= now - newest < wanted and not any(_ended(w, now) for w in wins.values())
    if not wanted or fresh or 0 <= now - _METER["tried"] < (wanted if _METER["ok"] else max(wanted, USAGE_EVERY)):
        return False
    _usage_keep(held, now, False)
    # Asked of the console's own model even while chats carry on with another: an answer from the
    # other speaks of the week alone, and Fable's figure then stood still (34 minutes on 2026-12-18,
    # showing 1% left). A refusal for lack of Fable still carries both figures, and costs nothing.
    # So a console on another model with Fable as its stand-in asks Fable (ADR 0061): the week of
    # every model, its own meter, comes with it.
    r = _one_word(FALLBACK if _short(MODEL) != "Fable" and _short(FALLBACK) == "Fable" else MODEL, "--output-format", "stream-json", "--verbose")
    read = _usage_parse(r.stdout if r else "")
    if not read or signin_mark() != held["tok"]:
        return False
    keep = {k: w for k, w in wins.items() if k not in read and not _ended(w, now)}
    keep.update({k: dict(w, at=int(now)) for k, w in read.items()})
    new = {"tok": held["tok"], "windows": keep}
    _usage_keep(new, now, True)
    _METER["held"] = new
    return True


USAGE_WARN = 0.8  # the part of a week used at which the admin is told, once
USAGE_TOLD = os.path.join(LIVE_DIR, "usage-told.json")
_USAGE_WORDS = {"week": "The week", "fable": "Fable"}


def usage_warn_step(tell, now=None):
    """Once for each week of each sign-in: say when the week for every model, or the console's own
    model's, has passed USAGE_WARN on the sign-in in force. On 2026-12-18 the first anyone heard of
    a week running down was every chat standing still. It is read from the reading held, so no
    request is made for it, and what was said is kept in a file: a restart of this service does not
    say it again. `tell(title, words)` says it and answers whether anyone was there to be told.
    Returns the windows it spoke of."""
    now = now or time.time()
    held = _usage_held()
    try:
        with open(USAGE_TOLD, encoding="utf-8") as f:
            told = json.load(f)
    except (OSError, ValueError):
        told = {}
    told = {k: v for k, v in told.items() if type(v) in (int, float) and now - v < 14 * 86400} if isinstance(told, dict) else {}
    due = []
    for key in ("week", "fable"):
        w = held["windows"].get(key)
        if not w or w["used"] < USAGE_WARN or _ended(w, now):
            continue
        # A week is named by when it ends; one that does not say is taken to last seven days from the telling.
        was = told.get(held["tok"] + ":" + key)
        if was is not None and (abs(was - w["resets"]) < 3600 if w.get("resets") else now - was < 7 * 86400):
            continue
        due.append(key)
    if not due:
        return []
    wins = held["windows"]
    name = login_now().get("name")
    lines = ["%s: %d%% used%s." % (_USAGE_WORDS[k], round(wins[k]["used"] * 100),
                                   time.strftime(", starts again %a %d %b %H:%M UTC", time.gmtime(wins[k]["resets"])) if wins[k].get("resets") else "") for k in due]
    if not tell("%s is %d%% used" % (_USAGE_WORDS[due[0]], round(wins[due[0]]["used"] * 100)),
                "\n".join(lines + ["On the sign-in in force" + (f" ({name})" if name else "") + ". The rings in the console's header list the others."])):
        return []
    told.update({held["tok"] + ":" + k: wins[k].get("resets") or int(now) for k in due})
    try:
        with open(USAGE_TOLD + ".tmp", "w", encoding="utf-8") as f:
            json.dump(told, f)
        os.replace(USAGE_TOLD + ".tmp", USAGE_TOLD)
    except OSError:
        pass
    return due


def _tell_all(title, message, priority="high", tags="warning"):
    """Say something that is about no one chat to every admin with a session. False with nobody there."""
    sessions = _admin_sessions()
    for s in sessions:
        notify(s, title, message, "", "normal", priority, tags)
    return bool(sessions)


# A page that has just opened, or come back to the front, must not show the figure it finds held,
# which can be ten minutes old (Zac, 2026-12-18: "I don't want to see a stale value"): it asks for
# one, and a reading is taken there and then unless the one held is younger than USAGE_FRESH.
USAGE_FRESH = 15
_USAGE_LOCK = threading.Lock()  # one reading at a time: the loop and a page's ask never make two


def usage_fresh(now=None):
    """What the page is sent, after a reading taken now if the one held is older than USAGE_FRESH
    (none after one that failed in the last USAGE_EVERY: the page then shows what is held, dimmed)."""
    with _USAGE_LOCK:
        usage_step(USAGE_FRESH, now)
    return usage_now(now)


def usage_loop():
    while True:
        time.sleep(5)
        with _USAGE_LOCK:
            usage_step(_usage_wanted())
        usage_warn_step(_tell_all)


# --- every kept sign-in's week (ADR 0033, amendment) ----------------------------------------------------
# The rings are the sign-in in force. On 2026-12-18 it ran out of Fable with two more kept beside
# it, and nothing on the page said which of the three had any left, nor could the page put one in
# force: with every chat stopped there was no agent to ask. So the sheet the rings open lists every
# kept sign-in with what is left of its week, and any of them can be put in force from there, by
# this service and not by an agent. A reading of them all is one small real request each (the
# switch makes them as root, each with its own token, and prints only Claude Code's own lines
# about limits), so one is taken only when the sheet asks, no more often than SIGNINS_EVERY.
SIGNINS_EVERY = int(os.environ.get("CONSOLE_SIGNINS_EVERY") or 120)
SIGNINS_FILE = os.path.join(LIVE_DIR, "usage-signins.json")
_SIGNINS = {"asked": 0.0, "busy": False, "held": None}
_SIGNINS_LOCK = threading.Lock()
_SIGNIN_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")
_NO_KEY = re.compile(r"Invalid API key|Please run /login|expired|revoked|authenticat|Not logged in", re.I)


def _signins_parse(text):
    """What `login-switch.sh usage <model>` printed, as [{name, in_force, answer, windows}] in the
    order they are kept. `answer` is how that sign-in met the request: "ok" (it answered), "out"
    (refused for lack of usage: told by the refusal's code and the limit it names, whatever its
    words), "broken" (the sign-in no longer works) or "none" (nothing could be read)."""
    blocks, cur = [], None
    for line in (text or "").splitlines():
        if line.startswith("== "):
            # A heading that is not a sign-in's takes what follows it with it: those lines are
            # nobody's, least of all the sign-in's before.
            m = re.fullmatch(r"== (%s) (in-force|standby)" % _SIGNIN_NAME.pattern, line.strip())
            cur = {"name": m.group(1), "in_force": m.group(2) == "in-force", "lines": []} if m else None
            if cur:
                blocks.append(cur)
        elif cur:
            cur["lines"].append(line)
    out = []
    for b in blocks:
        wins, answer = _usage_parse("\n".join(b["lines"])), "none"
        for line in b["lines"]:
            try:
                d = json.loads(line) if '"result"' in line else None
            except ValueError:
                d = None
            if not isinstance(d, dict) or d.get("type") != "result":
                continue
            said = str(d.get("result") or "")
            if d.get("is_error") is False and "READY" in said:
                answer = "ok"
            elif d.get("api_error_status") in (401, 403) or _NO_KEY.search(said):
                answer = "broken"
            elif d.get("api_error_status") == 429 or _USAGE.search(said):
                answer = "out"
        if answer == "none" and any(w["used"] >= 1 for w in wins.values()):
            answer = "out"
        out.append({"name": b["name"], "in_force": b["in_force"], "answer": answer, "windows": wins})
    return out


def _signins_held():
    """The readings held: {at, signins: [{name, in_force, answer, at, windows: {key: {used, resets, at}}}]}.
    Taken from the file only in that shape, as the rings' own reading is."""
    held = _SIGNINS["held"]
    if held is None:
        try:
            with open(SIGNINS_FILE, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = None
        rows = []
        for e in (d.get("signins") if isinstance(d, dict) and isinstance(d.get("signins"), list) else []):
            if not isinstance(e, dict) or not isinstance(e.get("name"), str) or not _SIGNIN_NAME.fullmatch(e["name"]):
                continue
            wins = {}
            for key, _ in _METERS:
                w = e["windows"].get(key) if isinstance(e.get("windows"), dict) else None
                used = _usage_num(w.get("used"), 0.0, 1.0) if isinstance(w, dict) else None
                if used is not None:
                    wins[key] = {"used": used, "resets": int(_usage_num(w.get("resets"), 0, 1e11) or 0), "at": int(_usage_num(w.get("at"), 0, 1e11) or 0)}
            rows.append({"name": e["name"], "in_force": e.get("in_force") is True, "at": int(_usage_num(e.get("at"), 0, 1e11) or 0),
                         "answer": e.get("answer") if e.get("answer") in ("ok", "out", "broken", "none") else "none", "windows": wins})
        held = {"at": int(_usage_num(d.get("at"), 0, 1e11) or 0) if isinstance(d, dict) else 0, "signins": rows[:12]}
        _SIGNINS["held"] = held
    return held


def _signins_keep(held):
    _SIGNINS["held"] = held
    try:
        with open(SIGNINS_FILE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(held, f)
        os.replace(SIGNINS_FILE + ".tmp", SIGNINS_FILE)
    except OSError:
        pass


def _signins_take(now=None):
    """One reading of every kept sign-in. A sign-in that gave no figures this time keeps the ones
    it had (until their week ends); one that is no longer kept is dropped."""
    now = now or time.time()
    read = []
    try:
        # The switch is told to give up on its turn before this does: one left waiting would make
        # its requests after nobody is listening for them.
        r = subprocess.run(LOGIN_SWITCH + ["--wait", "30", "usage", MODEL], capture_output=True, text=True, errors="replace",
                           timeout=240, stdin=subprocess.DEVNULL)
        read = _signins_parse(r.stdout) if r.returncode == 0 else []
        if read:
            before = {e["name"]: e for e in _signins_held()["signins"]}
            rows = []
            for e in read:
                old = before.get(e["name"]) or {}
                wins = {k: w for k, w in (old.get("windows") or {}).items() if k not in e["windows"] and not _ended(w, now)}
                wins.update({k: dict(w, at=int(now)) for k, w in e["windows"].items()})
                rows.append({"name": e["name"], "in_force": e["in_force"], "answer": e["answer"], "windows": wins,
                             "at": int(now) if e["windows"] or e["answer"] != "none" else int(old.get("at") or 0)})
            _signins_keep({"at": int(now), "signins": rows})
    except Exception:  # noqa: BLE001  (whatever went wrong, the next reading must still be allowed)
        read = []
    finally:
        _SIGNINS["busy"] = False
    return bool(read)


def signins_read(now=None):
    """The sheet is open: take a reading of every sign-in, unless one is being taken or the one
    held is newer than SIGNINS_EVERY. True when one was started."""
    now = now or time.time()
    if "usage" not in FEATURES or not LOGIN_SWITCH:
        return False
    with _SIGNINS_LOCK:
        if _SIGNINS["busy"] or 0 <= now - max(_SIGNINS["asked"], _signins_held()["at"]) < SIGNINS_EVERY:
            return False
        _SIGNINS.update(busy=True, asked=now)
    threading.Thread(target=_signins_take, daemon=True).start()
    return True


def signins_now(now=None):
    """What the sheet is sent: every kept sign-in in order, with the percent left of each window
    read for it. Which one is in force is what the switch last noted, not what was true at the
    reading; its figures are the rings' own when those are newer."""
    now = now or time.time()
    held, note = _signins_held(), login_now()
    # The note is the switch's word on a move; a sign-in put into the file by hand (ADR 0024) leaves
    # it naming the one before, and the reading, which looked at the file itself, then knows better.
    force = note.get("name") if note.get("at", 0) >= held["at"] else None
    rows = []
    for e in held["signins"]:
        on = e["name"] == force if force else e["in_force"]
        wins, at = dict(e["windows"]), e["at"]
        if on:
            for k, w in _usage_held()["windows"].items():
                if w.get("at", 0) > (wins.get(k) or {}).get("at", 0):
                    wins[k] = w
                    at = max(at, w["at"])
        rows.append({"name": e["name"], "in_force": on, "answer": e["answer"], "at": at, "windows": [
            {"key": key, "left": max(0, min(100, round((1 - wins[key]["used"]) * 100))), "resets": int(wins[key].get("resets") or 0)}
            for key, _ in _METERS if key in wins and not _ended(wins[key], now)]})
    return {"every": SIGNINS_EVERY, "reading": bool(_SIGNINS["busy"]), "at": held["at"], "can_use": bool(LOGIN_SWITCH), "signins": rows}


def signin_use(s, name):
    """The operator chose a sign-in on the page: put it in force. Every console follows the file
    the switch writes (this service takes the backbone's sign-in, without a restart). Every chat on the
    relay, and every helper of it, is on it from its next request (ADR 0076). One chosen by hand stays until another is chosen or it stops
    answering (ADR 0031)."""
    name = str(name or "")
    if "usage" not in FEATURES or not LOGIN_SWITCH:
        return {"ok": False, "error": "no-switch"}
    if not _SIGNIN_NAME.fullmatch(name) or name not in [e["name"] for e in _signins_held()["signins"]]:
        return {"ok": False, "error": "no-such-sign-in"}
    try:
        # Told to wait twenty seconds for its turn, the switch has given up (exit 75, nothing done)
        # before this stops listening: a move reported as not made must not be made minutes later.
        r = subprocess.run(LOGIN_SWITCH + ["--wait", "20", "use", name], capture_output=True, text=True, errors="replace",
                           timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "error": "failed"}
    if r.returncode != 0:
        # 75: the switch is held, because this service is moving sign-ins itself right now.
        return {"ok": False, "error": "busy" if r.returncode == 75 else "failed"}
    _keeper_log(s, "", f"sign-in {name} put in force from the page")
    return {"ok": True, "name": name}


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
        # Which sign-in to Claude the chats are on, when there is more than one (no token: a name and its place).
        "login": {k2: v for k2, v in login_now().items() if k2 in ("name", "place", "of", "why")},
        # What the chats are on (ADR 0071): plan, key or none, never the token or its mark.
        "signin_kind": signin_kind(),
        "title": _title(conv),
        "keeper": {"state": _KEEPER.get(conv, {}).get("state", ""), "tries": _KEEPER.get(conv, {}).get("tries", 0),
                   "in": max(0, int(_KEEPER.get(conv, {}).get("due", 0) - time.time()))},
        "push": bool(webpush) and bool(_subs(s)),
        **({"unheard": push_unheard(s)} if webpush and not _subs(s) else {}),
        "activity": la["activity"], "doing": la["doing"],
        "phrase": phrase, "elapsed": elapsed, "step": step,
        "session_up": bool(wins),
        "notice": "bypass" if _bypass_notice(pane) else "",
        "quiet": _quiet_seconds(s, conv) if la["activity"] == "working" else 0,
        # Seconds its screen has read working without moving: a frozen agent, which the page names
        # and the keeper starts again at `restart_at`.
        "stuck": la.get("still", 0), "restart_in": _restart_in(conv, la),
        # The admin stopped it and has not written to it since: it does nothing more until they do.
        "stopped": bool(cur and cur.get("stopped")),
        # Helper agents at work and commands left running. With the chat's own turn over they are
        # why it is not finished, and the page says so.
        "helpers": la["helpers"],
        # Each of them, for the strip at the top of the chat (ADR 0059).
        "crew": _crew_view(conv, la["helpers"].get("agents", 0)) if cur else [],
        "queue": queue_list(s, conv),
        # What it is saying right now, between steps: on its screen and not yet in its record.
        "note": _live_note(_note_pane(cur["wid"])) if cur and la["activity"] == "working" else "",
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
    if "usage" in FEATURES:
        out["usage"] = usage_now()
    if la["activity"] == "needs-you":
        out["permission"] = _permission_prompt(pane, cur["wid"] if cur else "")
    if named and not cur and not os.path.exists(_transcript(conv)):
        with _QLOCK:
            out["gone"] = not any(i.get("conv") == conv for i in _q_load(s))
    _site("status_extra", s, cur, pane, out)
    return out


# --- the service watches itself ----------------------------------------------------------------
# Nothing asked this service's own port whether it still answered: a hung one stayed hung until
# someone noticed the page had stopped. Where its unit sets WatchdogSec, systemd expects a word
# from it and starts it again when the word stops coming. The word is passed on only when the port
# has answered /alive the way it would answer the page: the loops that were started have each begun
# a look lately, and the locks every request takes can be had.
ALIVE_LIMITS = {"dispatcher": 300, "notifier": 300, "keeper": 900}  # seconds a loop may go without beginning a look
# (Taken out of the environment: what this service starts must not be handed systemd's socket.)
NOTIFY_SOCKET = os.environ.pop("NOTIFY_SOCKET", "")
WATCHDOG_USEC = int(os.environ.pop("WATCHDOG_USEC", "") or 0)
_WATCH = {"said": 0.0}


def alive(now=None):
    now = time.monotonic() if now is None else now
    late = sorted(name for name, at in list(_BEAT.items()) if now - at > ALIVE_LIMITS.get(name, 900))
    held = []
    for name, lock in (("queue", _QLOCK), ("records", _READ_LOCK)):
        if lock.acquire(timeout=5):
            lock.release()
        else:
            held.append(name)
    return {"ok": not late and not held, "late": late, "held": held}


def _sd_notify(word):
    """Say a word to systemd on the socket it gave this service; False where there is none."""
    addr = NOTIFY_SOCKET
    if not addr:
        return False
    import socket
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as so:
            so.sendto(word.encode(), "\0" + addr[1:] if addr[0] == "@" else addr)
        return True
    except OSError:
        return False


def _ask_alive():
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/alive" % PORT, timeout=20) as r:
            return r.status == 200, ""
    except urllib.error.HTTPError as exc:
        return False, exc.read(300).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:200]


def watchdog_step(ask=_ask_alive, now=None):
    """One look: ask the port, and pass the word to systemd only on a good answer. A bad one is
    written down, once in ten minutes. True when the word was passed on."""
    now = time.time() if now is None else now
    ok, why = ask()
    if ok:
        return _sd_notify("WATCHDOG=1")
    if now - _WATCH["said"] >= 600:
        _WATCH["said"] = now
        _keeper_log("", "", "the service's own port did not answer as alive (systemd starts it again if this goes on): " + " ".join(why.split()))
    return False


def watchdog_loop():
    every = max(5.0, WATCHDOG_USEC / 4e6)
    while True:
        time.sleep(every)
        watchdog_step()


# --- a page that asks again must not make a slow answer slower (ADR 0109) -----------------------
# The page gives up on a look after a few seconds and asks again; the look it gave up on went on
# running. On 2026-12-31 that was 127 looks at once at the same records, and none ever finished.
# So one look of a kind runs at a time, and all who ask during it share the next one, which begins
# after they asked: nobody is shown something older than their question.
_SHARED = {}
_LOOKS_LOCK = threading.Lock()
LOOK_WAIT = 25  # seconds one who shares a look waits for it (nginx gives up at 30)


class Busy(Exception):
    pass


def together(key, make, wait=None):
    wait = LOOK_WAIT if wait is None else wait
    mine = {"done": threading.Event(), "out": None, "fault": None}
    with _LOOKS_LOCK:
        at = _SHARED.setdefault(key, {"run": None, "next": None})
        before = at["run"]
        if before is None:
            at["run"] = share = mine
        elif at["next"] is None:
            at["next"] = share = mine
        else:
            share = at["next"]
    if share is not mine:
        if not share["done"].wait(wait):
            raise Busy("the console is busy")
        if share["fault"] is not None:
            raise share["fault"]
        return share["out"]
    if before is not None and not before["done"].wait(wait):
        with _LOOKS_LOCK:
            if at["next"] is mine:
                at["next"] = None
        mine["fault"] = Busy("the console is busy")
        mine["done"].set()
        raise mine["fault"]
    if before is not None:
        with _LOOKS_LOCK:
            at["run"], at["next"] = mine, None
    try:
        mine["out"] = make()
        return mine["out"]
    except Exception as exc:
        mine["fault"] = exc
        raise
    finally:
        with _LOOKS_LOCK:
            if at["next"] is None:
                _SHARED.pop(key, None)
        mine["done"].set()


# The watch above asks whether the locks can be had, and through those nine minutes they could: what
# hung was every answer the page was waiting for. So the looks themselves are timed. One that has run
# JAM_AFTER seconds means the page is getting nothing: where every thread stands is written to
# live/stalls/, and the service ends, for systemd to start again. The chats are not in it and go on.
JAM_AFTER = 30
JAM_APART = 600  # not twice in this many seconds: a restart that did not help is not repeated without end
_LOOKING = {}  # thread -> (when its look began, what it is)


@contextlib.contextmanager
def timed(what):
    me = threading.get_ident()
    _LOOKING[me] = (time.monotonic(), what)
    try:
        yield
    finally:
        _LOOKING.pop(me, None)


def jammed(now=None):
    """The looks that have run too long, longest first: [(seconds, what)]."""
    now = time.monotonic() if now is None else now
    return sorted(((int(now - at), what) for at, what in list(_LOOKING.values()) if now - at > JAM_AFTER), reverse=True)


def jam_step(end=os._exit, now=None):
    """One look for a jam. True when it was one and the service was ended for it."""
    stuck = jammed(now)
    if not stuck:
        return False
    folder = os.path.join(LIVE_DIR, "stalls")
    os.makedirs(folder, exist_ok=True)
    past = sorted(os.listdir(folder))
    if past and time.time() - os.path.getmtime(os.path.join(folder, past[-1])) < JAM_APART:
        return False
    import faulthandler
    with open(os.path.join(folder, time.strftime("%Y%m%d-%H%M%S.txt", time.gmtime())), "w", encoding="utf-8") as f:
        f.write("\n".join("%ds %s" % one for one in stuck) + "\n\n")
        f.flush()
        faulthandler.dump_traceback(file=f, all_threads=True)
    for old in past[:-19]:
        os.remove(os.path.join(folder, old))
    _keeper_log("", "", f"{len(stuck)} of the page's looks got no answer, the longest for {stuck[0][0]}s ({stuck[0][1]}): the service is started again; live/stalls/ says where it stood")
    # Not in the middle of typing a message or writing the queue, unless that is what hangs.
    _TYPING.acquire(timeout=10)
    _QLOCK.acquire(timeout=5)
    end(75)
    return True


def jam_loop():
    kept = 0.0
    while True:
        time.sleep(5)
        jam_step()
        if time.monotonic() - kept > 30:
            kept = time.monotonic()
            tails_keep()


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

    def _look(self, key, make):
        """Answer one of the page's looks: shared with whoever asks the same, and timed."""
        def run():
            with timed("/" + " ".join(str(k) for k in key if k)):
                return make()
        try:
            out = together(key, run)
        except Busy as exc:
            return self._send(503, {"error": str(exc)})
        self._send(200, out)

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
        if not _host_ok(self.headers):
            return self._send(403, {"error": "not this console's name"})
        if path == "/alive":  # (asked by the service's own watch, which is no admin; it says nothing of any chat)
            a = alive()
            return self._send(200 if a["ok"] else 503, a)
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
                return self._look(("status", s, conv), lambda: status(s, conv))
            if path == "/push/key":
                return self._send(200, push_key())
            if path == "/conversations":
                return self._look(("conversations", s), lambda: {"conversations": conversations(s)})
            if path == "/find":
                return self._send(200, find_chats(s, q.get("q", [""])[0]))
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
            if path == "/usage/signins" and "usage" in FEATURES:
                return self._send(200, signins_now())
            if path == "/queue":
                return self._send(200, {"queue": queue_list(s, conv or None)})
            if path == "/messages":
                before = q.get("before", [""])[0]
                have, after = q.get("have", [""])[0], q.get("after", [""])[0]
                before = int(before) if before.isdigit() else None
                return self._look(("messages", s, conv, have, after, before),
                                  lambda: chat(s, have=have, conv=conv, after=after, before=before))
            if path == "/step":
                return self._send(200, step(s, conv, q.get("id", [""])[0], q.get("agent", [""])[0]))
            if path == "/now":
                return self._look(("now", s, conv), lambda: doing_now(s, conv))
            if path == "/turn":
                return self._send(200, turn(s, conv, q.get("id", [""])[0]))
            if path == "/helpers":
                return self._look(("helpers", s), lambda: helpers(s))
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
        if not _host_ok(self.headers):
            return self._send(403, {"error": "not this console's name"})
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
                page = str(b.get("open") or "")
                notify(s, title, message, "", "high" if urgent else "normal", "high" if urgent else "default", str(b.get("tags") or "")[:40], relay=False,
                       page=page if re.fullmatch(r"/studio/console/[a-z0-9-]{1,40}/", page) else "")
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
                return self._send(200, start_undo(self._body().get("n", 1), s))
            if path == "/usage/signins" and "usage" in FEATURES:
                signins_read()
                return self._send(200, signins_now())
            if path == "/usage/now" and "usage" in FEATURES:
                return self._send(200, {"usage": usage_fresh()})
            if path == "/usage/use" and "usage" in FEATURES:
                return self._send(200, signin_use(s, self._body().get("name", "")))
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
            if path == "/push/state":
                return self._send(200, push_state(self.headers.get("User-Agent", ""), self._body()))
            if path == "/push/unsubscribe":
                return self._send(200, push_unsubscribe(s, self._body().get("endpoint", "")))
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})
        self._send(404, {"error": "not found"})


def _give_back():
    """What was freed and is still held goes back to the box. A long record read once left the
    service at gigabytes until its next restart."""
    try:
        import ctypes
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        pass


def _few_arenas():
    """One heap for the service's threads and not one each. A thread a request, and glibc gives
    up to eight heaps a core, each kept at the size of the largest record it once read: 900 MB on
    2026-12-31, for records that hold 120 (ADR 0103)."""
    try:
        import ctypes
        ctypes.CDLL(None).mallopt(-8, 2)  # M_ARENA_MAX
    except (OSError, AttributeError):
        pass


if __name__ == "__main__":
    _few_arenas()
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
    if "usage" in FEATURES:
        _forever(usage_loop)
    tails_load()
    if NOTIFY_SOCKET:  # (only where systemd will start it again)
        _forever(jam_loop)
    if WATCHDOG_USEC and NOTIFY_SOCKET:
        _forever(watchdog_loop)
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
