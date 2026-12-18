# opsbox

One Linux box at home or in a rack, a domain on Cloudflare, and a Claude subscription, turned into
this:

- **A console in your browser** (and on your phone) where you ask an agent for anything on that box:
  "start a notes app and put it live", "the contact form stopped sending mail, find out why". It runs
  Claude Code with root on the box, keeps working when you close the page, and tells you when it is done.
- **Apps on your own domain in one command.** Every app is `https://<app>.<your domain>` through a
  Cloudflare tunnel: no ports opened, no address published, no DNS step per app. `ship <app>` builds a
  commit, puts it live, and passes only when the live page serves that exact build; otherwise it puts
  the previous build back.
- **Your existing site, rebuilt so you can maintain it.** "Rebuild https://example.com here": the agent
  takes down every page of the old site, rebuilds it as an app on your box at the same addresses, and
  is not done until a page-by-page comparison finds every word, picture, link and form. From then on a
  change is a sentence ([docs/SITES.md](docs/SITES.md)).
- **A box that checks itself.** A canary re-checks every shipped build every 15 minutes, a nightly backup
  copies what cannot be rebuilt, every action the agent takes is written to a log it cannot rewrite, and
  `opsbox-doctor` says in plain words what is right, wrong, or waiting on you.

It was extracted from a homelab that runs about twenty apps this way.

## Start here

You do not follow these files by hand. You give them to an agent and answer its questions.

1. Have a machine with **Ubuntu 24.04** you can SSH into with sudo (a spare PC, a mini PC, a VM, a VPS),
   a **domain whose DNS is on Cloudflare**, and a **Claude Pro, Max or Team subscription**.
2. On that machine, start Claude Code (`npm install -g @anthropic-ai/claude-code`, then `claude`).
3. Paste the prompt in **[PROMPT.md](PROMPT.md)**.

The agent reads this repository, looks at your machine, installs everything that makes sense there, and
stops only for the handful of things that have to be you: **[docs/HUMAN-STEPS.md](docs/HUMAN-STEPS.md)**
lists them all, click by click, so you can see the whole ask before you start. Expect under an hour, most
of it the machine working.

## What gets installed

| Piece | What it is | Where |
|---|---|---|
| dokku + Docker + nginx | the app platform: one container per app, routed by host name | `install/10-base.sh` |
| Cloudflare tunnel | `*.<domain>` → nginx on the box, outbound only | `install/20-tunnel.sh`, [docs/CLOUDFLARE.md](docs/CLOUDFLARE.md) |
| Claude Code + your subscription | the agent, linked by a long-lived token, never an API key | `install/30-agent.sh` |
| The console | sign-in app (`console/`) + host services (`kit/`): chats in tmux, a control plane, a terminal bridge | `install/40-console.sh`, [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Box commands | `ship`, `chatwork`, `opsbox-app-new`, `opsbox-app-deploy`, `opsbox-mirror`, `opsbox-shot`, `opsbox-sso`, `opsbox-doctor`, `opsbox-backup`, `opsbox-canary`, `opsbox-update`, `opsbox-setup`, `opsbox-site-capture`, `opsbox-site-compare` | `bin/`, `kit/`, [docs/APPS.md](docs/APPS.md) |
| App template | a small Django app born shippable: build stamp, health, storage, optional sign-in through the console | `template/app/` |
| Canary, backup, action log | what keeps it honest when nobody is watching | `install/50-extras.sh`, [docs/RUNBOOK.md](docs/RUNBOOK.md) |

After the install the repository lives on the box as the agent's own (`/srv/git/opsbox.git`), and the
console can change and re-ship itself: ask it to. `opsbox-update` (or "update yourself from upstream" in
a chat) brings later improvements from this repository, checked before they go live and put back if
they do not work.

The console's own files here are not written by hand: they are made from the console this kit came out
of, the one its author uses every day, at the commit named in `KIT-SOURCE` ([docs/ADR/0022](docs/ADR/0022-made-from-the-console-it-came-out-of.md)).

## What the console does

- Every chat runs in its own window and keeps running when you open another or close the page.
- Each step the agent takes is one line of plain words in the chat. Tap it for the whole step: the
  command and what it printed, or the change line by line.
- Messages sent while the agent is busy are held and delivered in order; "Send now" cuts in.
- A chat that was cut off (a crash, an API error, a reboot) is picked up again by itself.
- Notifications to your own browser or phone when a chat finishes, needs you, or stops.
- A chat at work always says so: the page does not trust one reading of the screen to call it stopped.
- An agent that freezes is named within a minute ("Not responding") and started again by itself on
  the same conversation.
- Attach photos and files; the agent hands files back through "Files left for you", and a report it
  writes opens in your browser as a page.
- A long press on a chat deletes it; it can be brought back for 30 days.
- A question nobody answers is said on your phone and answered "no" after three minutes, so a chat
  never waits for good.
- Sign-in is one account, a password plus an authenticator code, with wrong tries limited by browser and
  in total. "Sign out every device" ends open terminals and notifications as well. Every page sends HSTS and a content policy; each app's data is closed to other accounts.
- Each chat works in its own copy of a repository, so two chats never write over each other.

## What it was proven on

On a fresh Ubuntu 24.04 VM (4 CPUs, 6 GB), from this repository as it stands:

- The installer ran end to end in about 8 minutes, and `opsbox-doctor` reported nothing wrong. It was
  run in both orders the guide allows: the Claude token before the console, and after it.
- The console's own checks (`tools/check-console.sh`, run before every ship) passed on that machine:
  336 assertions, the page in a real browser at phone size among them.
- Signed in through nginx like a browser, one sentence to a real Claude chat ("Start a small app called
  hello from the template and put it live") had the app live with its build stamp checked 2 minutes 20
  seconds later. The chat said plainly that the public address could not be checked without a tunnel.
- `opsbox-update` took the machine from the previous published version to this one: it ran the checks,
  shipped the app and the kit, and kept every open chat.
- A real chat on a step 200 seconds long was left alone by the watch for frozen agents.
- A wrong Claude token, put in on purpose and then taken back, was followed by every open chat within
  half a minute each way, with nothing restarted by hand and every conversation kept.

- "Rebuild https://… here so I can maintain it", said to a real chat about a real 20-page
  small-business site: 31 minutes later the site was live as an app at the same addresses, with its
  facts in one file, its own pictures and typeface, a working contact form and an inbox for it, and
  the comparison passing on all 20 pages. "We have a new phone number, change it everywhere" then
  took under 3 minutes and one edited file. The chat also found and fixed a fault in the comparison
  tool on the way ([docs/ADR/K002](docs/ADR/K002-the-comparison-asks-this-box-by-name-links-included.md)).

Not proven by that run, because they need your accounts: the Cloudflare login and DNS record
(`install/20-tunnel.sh` follows cloudflared's documented commands and verifies the public URL itself),
and anything other than Ubuntu 24.04 on x86_64. [docs/INSTALL.md](docs/INSTALL.md) says how the agent
should treat a machine that is different or already in use.

## Read before you rely on it

- **The agent has root.** One sign-in stands between the internet and a root shell that takes
  instructions in English. Use a long password, set up the second step, and read
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) "What protects it".
- **It spends your subscription.** Every chat, subagent and background request uses the model you chose.
- **Your Claude plan's terms apply.** This runs Claude Code under your own subscription on your own
  machine for your own use. Sharing one subscription between people is not what it is for.
- **It reads Claude Code's screen.** The console tells "working" from "waiting" by reading the CLI's own
  status line, so the CLI version is pinned and moved deliberately ([docs/RUNBOOK.md](docs/RUNBOOK.md)).

## Map

    PROMPT.md            the prompt to give your agent
    docs/HUMAN-STEPS.md  everything that needs a person
    docs/INSTALL.md      the install, as the agent runs it
    docs/CLOUDFLARE.md   the tunnel: how it works, how to mend it
    docs/ARCHITECTURE.md the parts, how they talk, what protects them
    docs/APPS.md         shipping apps: the contract, new and existing apps, data, sign-in
    docs/SITES.md        rebuilding an existing site here, and proving nothing was lost
    docs/RUNBOOK.md      day two: updates, switching Claude account, rollback, restore, lockout
    docs/ADR/            the decisions behind the console, and what each one cost
    KIT-SOURCE           which files are made upstream, from which commit, and their hashes
    install/  bin/  kit/  console/  template/  tools/
