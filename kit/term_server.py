#!/usr/bin/env python3
"""termd v4 — a stateless per-client xterm<->WebSocket bridge over a tmux backbone.

WHY tmux (this REPLACES v3's raw ring-buffer replay): Claude Code's TUI repaints in
place using relative-cursor moves (no alt-screen, no clear-screen, no absolute cursor).
Replaying a raw byte history into a terminal — especially at a different width than it
was generated — makes those relative moves land on the wrong rows, so stale frames
survive as stacked DUPLICATES (the duplication bug, worst on mobile). tmux instead owns a
reflow-correct server-side screen + scrollback: each client attaches and receives ONE
coherent repaint at ITS OWN width, and the session lives in tmux's own process tree, so
the Claude conversation survives any termd/transport restart (decoupling).

termd is now a thin bridge: ensure the shared tmux session exists, then per WebSocket
fork a `tmux attach` client sized to that client and pump bytes. No ring buffer, no
replay, no shared winsize, no at-rest scrollback log.

Health: GET /healthz returns 200 iff the tmux session is alive (the watchdog probes this;
a WebSocket port cannot be GET-health-checked, which is what broke the old watchdog).

Roles/env: TERM_PORT · TERM_CWD · TERM_CMD (launch wrapper run INSIDE
tmux) · TERM_TMUX_SOCKET (def 'claude') · TERM_TMUX_SESSION ·
TERM_PRIMARY_CMD (what the primary session runs; each admin's own session `u-<name>`,
named by nginx's X-Console-User header, runs TERM_CMD).
"""
import asyncio
import fcntl
import http
import json
import os
import pty
import re
import signal
import time
import struct
import subprocess
import sys
import termios
from urllib.parse import urlparse, parse_qs

USER_RE = re.compile(r"^[a-z0-9]{1,16}$")

try:
    import websockets
    # The interface this is written for, by its own name: since 14, websockets.serve is another one.
    from websockets.legacy.server import serve
except ImportError:
    sys.stderr.write("termd: missing dependency 'websockets' (pip install websockets)\n")
    raise SystemExit(1)


def _env(n, d):
    v = os.environ.get(n)
    return v if v not in (None, "") else d


HOST = "127.0.0.1"
PORT = int(_env("TERM_PORT", "7791"))
CWD = _env("TERM_CWD", os.path.expanduser("~"))
LAUNCH = _env("TERM_CMD", "claude")
SOCK = _env("TERM_TMUX_SOCKET", "claude")
SESSION = _env("TERM_TMUX_SESSION", "ops")
LIVE_DIR = os.path.expanduser("~/claude-control/live")
SIGNOUT_MARK = os.environ.get("CONSOLE_SIGNOUT_MARK", "")
TERM_MAX_AGE = int(os.environ.get("CONSOLE_TERM_MAX_AGE", str(12 * 3600)))
DEF_COLS, DEF_ROWS = 100, 30
# The shared tmux window is a FIXED size (window-size manual), independent of any browser
# client, so the CLI never wraps its "esc to interrupt" footer that the control plane reads.
FIXED_COLS, FIXED_ROWS = 180, 45


def _tmux(*args, timeout=10):
    return subprocess.run(["tmux", "-L", SOCK, *args],
                          capture_output=True, text=True, timeout=timeout)


def session_alive(target=None):
    try:
        return _tmux("has-session", "-t", target or SESSION, timeout=6).returncode == 0
    except Exception:
        return False


def user_session(headers):
    """The signed-in admin's own tmux session, `u-<name>`. nginx sets X-Console-User
    from Django's auth answer and overwrites any value the browser sent; None if it is missing."""
    key = (headers.get("X-Console-User") or "").strip()
    return "u-" + key if USER_RE.match(key) else None


def ensure_session(target=None):
    """Create a tmux session running the launch wrapper if absent. Idempotent — safe on startup
    and on every connect. The session (and Claude) lives in tmux's own process tree, so it
    persists across termd restarts."""
    target = target or SESSION
    if session_alive(target):
        return
    # The backbone unit owns the tmux server and its primary session. Started from here, the server
    # would belong to this service and die, with every chat, the next time this service restarts.
    if target == SESSION or not session_alive(SESSION):
        return
    _tmux("new-session", "-d", "-s", target, "-c", CWD,
          "-x", str(FIXED_COLS), "-y", str(FIXED_ROWS),
          LAUNCH if target != SESSION else _env("TERM_PRIMARY_CMD", LAUNCH))
    # Fixed server-side size, NEVER client-driven. A narrow attaching browser must not shrink
    # the shared window: below ~50 cols the CLI wraps "esc to interrupt" — the exact string the
    # control plane keys "working" on — and a narrow pane then reads as idle forever (Stop button
    # never arms, notifier never fires). Keep this in lockstep with tmux-backbone.sh.
    # window-size is set on this window only. Set globally, tmux 3.4 segfaults on the next detached
    # new-session, which takes every admin's window down with the server.
    for k, v in (("status", "off"), ("history-limit", "50000"), ("escape-time", "10"), ("mouse", "off")):
        _tmux("set-option", "-g", k, v)
    _tmux("set-window-option", "-g", "aggressive-resize", "off")
    _tmux("set-window-option", "-t", target, "window-size", "manual")
    _tmux("resize-window", "-t", target, "-x", str(FIXED_COLS), "-y", str(FIXED_ROWS))


def _set_winsize(fd, rows, cols):
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ,
                    struct.pack("HHHH", max(1, rows), max(1, cols), 0, 0))
    except OSError:
        pass


async def _health(path, request_headers):
    """websockets process_request hook: answer GET /healthz out-of-band; let WS upgrades
    fall through (return None)."""
    if urlparse(path).path == "/healthz":
        ok = session_alive()
        body = b"ok\n" if ok else b"no-session\n"
        status = http.HTTPStatus.OK if ok else http.HTTPStatus.SERVICE_UNAVAILABLE
        return status, [("Content-Type", "text/plain"),
                        ("Content-Length", str(len(body)))], body
    return None


async def handler(ws):
    """One WebSocket == one tmux attach client, sized to that client. Closing the socket
    detaches only this client; the session keeps running. Each admin attaches only to their
    own session."""
    target = user_session(ws.request_headers)
    if not target:
        await ws.close(1008, "no console user")
        return
    ensure_session(target)
    if not session_alive(target):
        await ws.close(1013, "the chat server is starting")
        return
    q = parse_qs(urlparse(getattr(ws, "path", "") or "").query)
    try:
        cols = max(1, min(500, int(q.get("cols", [DEF_COLS])[0])))
        rows = max(1, min(300, int(q.get("rows", [DEF_ROWS])[0])))
    except (ValueError, TypeError):
        cols, rows = DEF_COLS, DEF_ROWS

    pid, fd = pty.fork()
    if pid == 0:  # child: become a tmux client on this pty
        try:
            os.chdir(CWD)
        except OSError:
            pass
        os.environ["TERM"] = "xterm-256color"
        os.execvp("tmux", ["tmux", "-L", SOCK, "attach-session", "-t", target])
        os._exit(127)

    # parent: size the client's pty BEFORE tmux paints, then pump fd<->ws in order.
    _set_winsize(fd, rows, cols)
    flags = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
    loop = asyncio.get_running_loop()
    outq = asyncio.Queue()

    def on_fd():
        try:
            data = os.read(fd, 65536)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b""
        outq.put_nowait(data)        # b"" == EOF sentinel
        if not data:
            try:
                loop.remove_reader(fd)
            except Exception:
                pass

    loop.add_reader(fd, on_fd)

    async def pump_out():
        while True:
            data = await outq.get()
            if not data:
                return
            try:
                await ws.send(data)
            except Exception:
                return

    async def put(data):
        # The pty does not block, and takes a few kilobytes at a time: a long paste used to be cut
        # off where the first write ended, without a word. Write until it is all in.
        view, tries = memoryview(data), 0
        while view and tries < 400:
            try:
                n = os.write(fd, view)
                view, tries = view[n:], 0
            except (BlockingIOError, InterruptedError):
                tries += 1
                await asyncio.sleep(0.01)

    async def pump_in():
        try:
            async for msg in ws:
                if isinstance(msg, (bytes, bytearray)):
                    await put(bytes(msg))
                    continue
                try:
                    d = json.loads(msg)
                except (ValueError, TypeError):
                    continue
                t = d.get("t")
                if t == "i":
                    await put(d.get("d", "").encode("utf-8", "replace"))
                elif t == "r":
                    _set_winsize(fd, int(d.get("rows", rows)), int(d.get("cols", cols)))
        except Exception:
            pass

    async def until_signed_out():
        # "Sign out every device" in the app starts a new generation in this file. A terminal
        # opened before that belongs to a sign-in that has ended, wherever it is open.
        opened = time.time()
        while True:
            await asyncio.sleep(15)
            # A terminal is checked against the sign-in only when it opens. So it also ends when any
            # sign-out or a change of password happens after it opened (the app touches the second
            # file for those), and after half a day whatever happened: a page that is still signed
            # in opens it again by itself, and one that is not cannot.
            if time.time() - opened > TERM_MAX_AGE:
                await ws.close(1008, "open too long")
                return
            for mark in ((SIGNOUT_MARK, SIGNOUT_MARK + ".terms") if SIGNOUT_MARK else ()):
                try:
                    if os.path.getmtime(mark) > opened:
                        await ws.close(1008, "signed out")
                        return
                except OSError:
                    pass

    out_task = loop.create_task(pump_out())
    in_task = loop.create_task(pump_in())
    gone_task = loop.create_task(until_signed_out())
    try:
        await asyncio.wait({out_task, in_task, gone_task}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        try:
            loop.remove_reader(fd)
        except Exception:
            pass
        for tk in (out_task, in_task, gone_task):
            tk.cancel()
        try:
            os.kill(pid, signal.SIGTERM)   # end THIS tmux attach client (not the session)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass


async def main():
    sys.stderr.write(f"termd v4 (tmux): port={PORT} sock={SOCK} session={SESSION} "
                     f"cwd={CWD} launch={LAUNCH}\n")
    async with serve(handler, HOST, PORT, max_size=None,
                                ping_interval=20, ping_timeout=60,
                                process_request=_health):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
