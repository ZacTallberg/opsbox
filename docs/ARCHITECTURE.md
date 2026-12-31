# The parts, how they talk, what protects them

## The parts

    ┌─ your phone or laptop ─────────────────────────────────────────────────────────────┐
    │  the console page (console/studio/templates/studio/console.html, a PWA)           │
    └───────────────┬────────────────────────────────────────────────────────────────────┘
                    │ https, through Cloudflare and the tunnel
    ┌─ the box ─────▼────────────────────────────────────────────────────────────────────┐
    │ nginx (dokku's)                                                                    │
    │   /                  → the console app (a container): sign-in, page, uploads, outbox│
    │   /console-api/*     → control plane   127.0.0.1:7796   ┐ only after the app says  │
    │   /console-ws/       → terminal bridge 127.0.0.1:7795   ┘ "this is the operator"   │
    │                                                                                    │
    │ host services, as the agent account (systemd):                                     │
    │   opsbox-tmux    one tmux server; every chat is a window in it running the agent   │
    │   opsbox-api     console_api.py: reads chats, sends messages, queue, keeper, push  │
    │   opsbox-termd   term_server.py: the raw terminal view over a WebSocket            │
    │   opsbox-firewall  only root, nginx and the agent may reach 7795-7796              │
    │ as root, with Claude:                                                              │
    │   opsbox-claude-relay  127.0.0.1:7790, the agent's alone: every request to Claude  │
    │                  goes through it and gets the sign-in and model in force           │
    │ as root, with Gemini or ChatGPT, when it holds the sign-in:                        │
    │   opsbox-agent-relay   127.0.0.1:7789, the agent's alone: puts it into each request│
    │                                                                                    │
    │ dokku: one container per app · /srv/git: bare repositories · cloudflared: the tunnel│
    └────────────────────────────────────────────────────────────────────────────────────┘

**Why the agent is on the host and not in a container:** its job is the box. It runs `dokku`, `docker`,
`systemctl`; a container would have to be given all of that back.

**Why the console app is a container:** it is an ordinary dokku app, shipped and rolled back like any
other, and it holds nothing but the sign-in. It cannot see tmux or the agent's files; nginx joins the
two halves.

**Claude, Gemini or ChatGPT.** The console was made for Claude Code: it starts it in a terminal, reads its status line and reads
its record of the conversation. With either of the others `kit/agent-bridge.py` stands in that place. It takes the same
arguments, draws the same few things on the screen, and writes the same record, while it drives the maker's own program through
the interface that maker documents for it (`agy acp`; Codex's app server). So everything above it, from the page to the queue, is
one set of code for all three. What differs between them is one list, `kit/agents.sh`.

**Why tmux:** Claude Code is a terminal program. tmux holds each chat's terminal whether or not a
browser is attached, so chats survive closed pages and restarts of the other services. The control
plane never parses the model's output for state: it reads the conversation's own record
(`~/.claude/projects/.../<id>.jsonl`) for messages, and Claude Code's own status line for "working".

## One message, end to end

1. The page POSTs `/console-api/submit` with the text and an id of its own.
2. nginx asks the console app `/studio/console/auth` (an `auth_request`): is this session the operator?
   A 204 carries the operator's name; nginx passes it on in `X-Console-User`, overwriting anything the
   browser sent. Anything else is a 403 and the request goes no further.
3. The control plane finds the operator's tmux session and the chat on screen. If that chat's agent is
   idle the text is typed into its window; if it is busy the message is held on disk and sent the
   moment it is free. The same id arriving twice is delivered once.
4. The page waits on `/console-api/wait`, which answers as soon as the chat's record grows or its state
   changes, then fetches only what is new.

## Files and where they live

| What | Where |
|---|---|
| Settings | `/etc/opsbox/opsbox.env` (no secrets) |
| Claude token | `/etc/opsbox/claude.env` (root, 600) |
| Gemini or ChatGPT sign-in: an API key, a ChatGPT plan | `/etc/opsbox/agent-signin/` (root, 700); which is in force: `/etc/opsbox/agent-relay.json` |
| A Google AI plan's sign-in | `/home/<agent>/.gemini/` (the agent's own, closed to other accounts) |
| Their programs, by version | `/opt/opsbox-agents/` (root's), with a link in `/usr/local/bin` |
| Tunnel config and credentials | `/etc/cloudflared/` |
| Kit, installed | `/home/<agent>/claude-control/` (root-owned code; `live/` is the agent's state) |
| Kit, each installed version | `/opt/opsbox-kit-<sha>/` (the way back) |
| The agent's brief and notes | `/home/<agent>/work/CLAUDE.md`, or `AGENTS.md` for Gemini and ChatGPT (replaced by each kit install), `BOX.md` (the agent's own, never replaced) |
| Conversations | `/home/<agent>/.claude/projects/`, whichever agent; Gemini and ChatGPT also keep their own copy in their own folder |
| Repositories | `/srv/git/<name>.git`; checkouts in `/home/<agent>/work/` |
| App data | `/var/lib/dokku/data/storage/<app>/` → `/app/data` in the container |
| Uploads to the agent, files from it | `/var/lib/dokku/data/storage/ops/media/uploads/`, `…/outbox/` |
| Action log | `/var/log/opsbox/actions-<year>-<month>.jsonl` (append-only, one file a month, closed to other accounts) |
| Shipped builds the canary watches | `/var/lib/opsbox/blessed/<app>` |

## What protects it

The agent has passwordless sudo. Everything below exists to make sure only the operator can speak to it.

- **One account.** The console app accepts exactly one username (`OPERATOR_USERNAME`), as a superuser.
  There is no sign-up, no second form, no admin site.
- **Password and code.** A password of 14 characters or more, then a six-digit authenticator code once
  the second step is set up. Five wrong passwords per address lock that address out for 30 minutes; ten
  wrong codes lock code entry for an hour. The counts are kept on disk, so a redeploy does not clear them.
- **The host services have no login of their own** and so must be unreachable except through nginx:
  they listen on loopback only, nginx forwards to them only after the app's 204, a request with a foreign
  `Origin` is refused, a POST without a JSON content type or custom header is refused, and a firewall
  rule lets only root, nginx's account and the agent connect to those ports at all. That last rule is
  what stops any other account on the box (a restricted site agent, a compromised app user) from naming
  itself the operator.
- **Nothing is exposed but the tunnel.** ufw allows SSH; the public reaches nginx only through
  Cloudflare; nginx gives no answer for names no app claimed.
- **Secrets stay in files root owns.** The token never appears on a command line or in the settings file.
  (A Google AI plan's sign-in is in the agent's own home: [SECURITY.md](SECURITY.md).)
  Chats reach Claude through a relay that runs as root and puts the token in, so no chat holds it; the
  relay's port is closed to every account but root and the agent.
  Repositories in `/srv/git` refuse pushes that contain key material.
- **A record the agent cannot rewrite.** Every command, edit and fetch is appended to the action log
  before it runs. The file is append-only for the agent's account; with `OPSBOX_ACTION_LOG_COPY` set, a
  copy leaves the box every five minutes. The agent has sudo, so the log on the box is beyond its
  ordinary reach, not beyond root's: the off-box copy is the one to trust.
- **The agent treats what it reads as information.** Its brief says only the operator's messages in the
  console direct it. That is an instruction to a model, not a mechanism: do not point it at hostile
  content and assume nothing can go wrong.

What is deliberately **not** there: a guard that refuses risky commands. The setup this came from chose
an agent that acts and a record of what it did over an agent that asks. `--permission-mode auto` brings
the agent's own judgement back in (and, for Gemini and ChatGPT, their sandbox); a stricter guard is yours to add. The one
exception is a short list of things that cannot be undone, refused by `kit/operator-guard.py` for all three.

## What stands on what

(With Claude; the other two are held to their documented interfaces, by [the bridge's own checks](RUNBOOK.md#updating-the-agent).) The console depends on details of Claude Code that can change with a release: its status line
("esc to interrupt"), the layout of its approval dialog, the shape of the conversation record, and the
flags `--session-id`, `--resume`, `--disallowedTools`, `--append-system-prompt`, `--add-dir`. The CLI
version is pinned with the sha256 of its files (`install/pins.lock`), auto-update is off in the units, and `tools/fixtures/` holds
real screens from the pinned version that the tests read. Moving the pin is a small job with a procedure
([RUNBOOK.md](RUNBOOK.md)), not something to let happen.
