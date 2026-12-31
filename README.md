# opsbox

**Ask for an app in plain words, from your browser or your phone, and have it live on your own domain.**

opsbox turns a computer you already have, or one that stays on, into a place where an AI agent builds, runs and
looks after your apps: **Claude, Gemini or ChatGPT, whichever you use**. You open a private web page, type "make me a habit tracker I can use on my phone",
and a few minutes later it is at `https://habits.<your domain>`.

<table>
<tr>
<td width="33%"><img src="docs/img/habits.png" alt="A habit tracker: three habits, two ticked today, each with its days in a row"></td>
<td width="33%"><img src="docs/img/potluck.png" alt="A sign-up sheet for a street potluck, with three dishes on it and Remove buttons for the organiser"></td>
<td width="33%"><img src="docs/img/prices.png" alt="The price of bitcoin with a chart of the last seven days"></td>
</tr>
</table>

*Each of these was made from one sentence. [The sentences, and how long each took](#what-one-sentence-makes).*

**On this page:** [Get it](#get-it) · [Claude, Gemini or ChatGPT](#claude-gemini-or-chatgpt) · [What happens on your computer](#what-happens-on-your-computer) ·
[What you are asked for, and where it goes](#what-you-are-asked-for-and-where-it-goes) ·
[Who can see what](#who-can-see-what) · [Before you rely on it](#before-you-rely-on-it) ·
[Taking it off](#taking-it-off) · [What it does](#what-the-console-does) · [What was tested](#what-was-tested)

## Get it

Have these three things first:

- **A computer.** A Mac, a Windows 11 or Linux laptop, a spare PC, or a rented server. On a laptop: 8 GB of
  memory (16 on Windows) and 30 GB of free disk. Your apps are online while that computer is awake.
- **A domain name you own**, with its DNS on Cloudflare. Cloudflare's free plan is enough, and your
  agent walks you through moving the domain there.
- **An account with one of these.** opsbox runs on the plan you have there.
  - **Claude:** a paid plan (Pro, Max or Team).
  - **Gemini:** a Google account. Google AI Pro or Ultra gives the strongest model and room for daily use; the free
    and Plus plans run the smaller one, with little room.
  - **ChatGPT:** Plus, Pro or Business. The smaller plans run out quickly at this kind of work.

### 1. Download it, in a terminal

- **Mac:** open **Terminal**. If it offers to install Apple's command line tools, accept, let that finish and
  paste again.
- **Windows:** open **PowerShell**, run `wsl --install -d Ubuntu-24.04`, restart if it asks, then open **Ubuntu** from
  the Start menu and choose a name and a password. Paste in that Ubuntu window.
- **Linux, or a server you are signed in to:** any terminal. If it says `git` is missing: `sudo apt install -y git`.

```
git clone https://github.com/ZacTallberg/opsbox.git ~/opsbox
bash ~/opsbox/install/start.sh
```

The first line downloads this repository into a folder called `opsbox` in your home folder. The second runs
[a short script](install/start.sh) that says what it will do, asks which agent you use, asks before it changes
anything, and starts that agent. To see what it would do and change nothing, add `--look` to the end of the second line.

**There is no key, token or password in these lines.** The repository is public and downloads without an account.
If somebody sends you a version of these steps with a key in it, use the ones here.

(GitHub's "Download ZIP" is fine for reading. The install needs `git clone`, because updates continue its history.)

### 2. Paste this into your agent

Put your domain and the name you want to sign in with where the CAPITALS are, and paste the whole of it.

```
Set up an "opsbox" for me, starting from this computer: a self-hosted app platform with a browser console where I can ask
an AI agent to build, change and deploy apps on my own domain. Everything you need is in the
repository in this folder, ~/opsbox. Work from it.

My domain is MY-DOMAIN (its DNS is on Cloudflare, or will be: check, and walk me through moving it if
not). I want to sign in to the console as MY-USERNAME. If either of those is still in capitals, ask me.
The console's own agent should be the same as you are, Claude, Gemini or ChatGPT, unless I say otherwise.

How to work:

1. Read README.md, docs/WHERE.md, docs/INSTALL.md and docs/HUMAN-STEPS.md in full before running
   anything. They are written for you. docs/WHERE.md is where the box can live, docs/INSTALL.md the
   order of work and the decisions to make; the scripts in install/ do the work and are safe to run again.

2. Start with `bash install/place.sh`. It changes nothing: it says what this computer is and where the
   box fits, inside it or on another machine. Tell me in a few plain sentences what you found, where you
   would put it and what that means for me (is it offline when this computer sleeps?), ask me the one
   question docs/WHERE.md gives you, and go with my answer. If this computer is one the kit does not
   describe, work out what fits it and say what you would do differently. From then on every install step
   runs on the box, through `install/on-box`.
   If that machine already runs things (a web server on port 80 or 443, Docker containers, a
   cloudflared tunnel, an existing dokku), stop and show me: docs/INSTALL.md "A machine that is
   already in use" says how to fit around them, and I decide.

3. Before each stage, tell me in a sentence what it is about to change and on which machine. Then carry
   the install through to the end without handing me choices you can make yourself.
   Install every piece that makes sense here and tell me which you left out and why.

4. Some steps need me and only me: authorizing Cloudflare, linking my Claude, Gemini or ChatGPT plan, choosing
   the console password, setting up the second sign-in step. docs/HUMAN-STEPS.md has each one. When
   you reach one, stop, tell me exactly what to click or type and what I should see, and wait. Never
   ask me to paste a password or token into this chat: the scripts read them from the terminal, hidden.
   A step that takes a secret (signing the box's agent in, the console password) I run in a second terminal
   window: give me the whole `~/opsbox/install/on-box '...'` line to type there. Never through this chat
   and never as a command run from inside it: what runs that way is kept in this conversation.

5. Before you call anything done, check it yourself and show me the evidence: `sudo opsbox-doctor
   --live` at the end, and the public URL of the console answering through Cloudflare. If something
   fails, read what it says, fix the cause, and run it again; do not work around a failed check.

6. When the console is up and I have signed in, prove the whole thing once: from the console (not from
   here) I will ask the agent to start a small app and put it live. Tell me what to type.

7. If /etc/sudoers.d/opsbox-install is there, on this computer or on the box, it let you use sudo
   without my password during the install: remove that file as the last thing you do with sudo.

8. Finish with: what is installed and where the box is, what is live and at which addresses, how it
   comes back after a restart, what is still waiting on me (backups, notifications), and the three
   commands I am most likely to need.

Care: this box will hold an agent with root that takes instructions through a web page. Do not weaken
anything docs/ARCHITECTURE.md "What protects it" describes to get past a problem; tell me instead.
```

Your agent does the rest, and stops for the few steps that have to be you. Expect under an hour, most of it the
machine working. [Every one of your steps, click by click](docs/HUMAN-STEPS.md).

Gemini and ChatGPT ask before a command that needs the internet or administrator rights, so they will ask often
during the install. Read each one, and allow it when it matches what the agent just told you.

## Claude, Gemini or ChatGPT

The console, the box and everything on this page are the same with each. What differs:

| | Claude | Gemini | ChatGPT |
|---|---|---|---|
| The program it runs | Claude Code | Antigravity CLI, which took the Gemini CLI's place for personal plans | Codex CLI |
| Signing the box in | a token you make once a year | a Google link, and a code you paste back | a link, and a short code you type there |
| Without a plan | | an API key from Google AI Studio, billed by use | an API key from OpenAI, billed by use |
| First model, and the one that steps in when its allowance is spent | Fable 5.2, Opus 5.6 | Gemini 4 Neon, Gemini 4 Hydrogen | GPT-6.3 Astra, GPT-6.2 Sol |
| A second account that takes over by itself | yes | no | no |
| Can the agent read its own sign-in? | no: only root can | yes | yes |
| Is what you say used to improve the maker's models? | your choice, in Claude's privacy settings | **yes, until you turn it off:** run `agy`, type `/config`, turn off **Enable Telemetry**. While it is on, people at Google may read it too | on Plus and Pro **yes, until you turn it off:** ChatGPT, Settings, Data controls |

You can change your mind later. `sudo opsbox-setup agent use gemini` (or `claude`, or `chatgpt`) moves the box over,
and every chat goes on with what was said in it. How each one is joined to the console is in
[docs/ADR/K017](docs/ADR/K017-claude-gemini-or-chatgpt.md).

## What happens on your computer

In order, with where to read the code for each:

| | What happens | What it changes | Code |
|---|---|---|---|
| 1 | You download the repository | one folder, `~/opsbox` | |
| 2 | `start.sh` gets this computer ready | installs your agent's program (Claude Code, Antigravity CLI or Codex CLI) if it is missing, after asking. On a server or in Windows' Ubuntu it also asks to let your account use `sudo` without a password during the install; your agent removes that at the end | [`start.sh`](install/start.sh) |
| 3 | Your agent looks at the computer and recommends where the box should live. You decide | nothing | [`place.sh`](install/place.sh), [guide](docs/WHERE.md) |
| 4 | The box is made | **on a laptop:** a sealed virtual machine in `~/.opsbox`, which cannot see your files. **On a server or spare PC:** that machine itself becomes the box | [`place.sh`](install/place.sh) |
| 5 | The parts are installed on the box | Docker, dokku and nginx to run apps; Cloudflare's tunnel program; the program of the agent you chose; the console; a firewall | [`install/`](install) |
| 6 | Your domain is connected | a tunnel and one DNS record (`*.<your domain>`) in your Cloudflare account, after you press Authorize | [`20-tunnel.sh`](install/20-tunnel.sh) |
| 7 | You sign in to the console and ask for your first app | | |

On a Linux laptop the virtual machine also needs `qemu`, a system package. Windows has one more choice, putting the
box straight into Windows' Ubuntu, and that one gives **no** wall between the box and your files:
[WHERE.md](docs/WHERE.md) says when it is worth it, and your agent tells you before you choose.

What the installer downloads for the box is pinned to an exact version and checked against a fingerprint before it is
used ([`pins.lock`](install/pins.lock)). System packages come from Ubuntu, Docker and dokku, checked by their signing keys.

## What you are asked for, and where it goes

| You give | Where you type it | Where it is kept | What it is for |
|---|---|---|---|
| Your domain, and a sign-in name | the prompt above | the box's settings | the addresses of your apps, and signing in |
| Your computer's password, if `sudo` asks | your own terminal | nowhere: only `sudo` sees it | installing system packages |
| Permission on Cloudflare | Cloudflare's own page: pick the domain, press **Authorize** | a certificate on the box that only root can read | making the tunnel and its DNS record, for that one domain |
| Your agent's sign-in. Claude: a token | a second terminal window; what you paste stays hidden | a file on the box that only root can read | running the console's agent on your plan |
| Gemini: permission on Google's page, and the code it gives | the same second window | a file in the agent's own folder on the box | the same |
| ChatGPT: a short code | OpenAI's page | a file in the agent's own folder on the box | the same |
| A console password, 14 characters or more | a second terminal window, hidden | the box, scrambled (hashed) | signing in to the console |
| A code from an authenticator app | the console's sign-in page | the box | the second half of signing in |
| Keys to other services, only if a job needs one | the console's **Keys** page | the box, readable by root only | that job |

**Passwords, tokens and keys are never typed into a chat.** If anything asks you to paste one into a conversation
with your agent, stop: that is not how this kit works. The nightly backup, once you choose a place for it, holds copies of
these, so that place must be as private as the box.

## Who can see what

- **The author of this kit receives nothing.** It has no analytics and does not report back. GitHub shows a
  repository's owner how many times it was downloaded, not by whom.
- **The maker of the agent you choose** (Anthropic, Google or OpenAI, and only that one) receives what you ask it and what it
  reads to answer, under your own plan and its terms. Whether it may learn from that is [your setting](#claude-gemini-or-chatgpt).
- **Cloudflare** carries the traffic between your visitors and your box, and can technically see it, as with any
  site behind Cloudflare.
- **GitHub** is where your box looks for new versions. A new version goes in only when you choose it, and only if it
  carries the author's signature ([how updates are checked](docs/SECURITY.md#updates-run-as-root)).
- **Notifications**, if you turn them on, travel encrypted through your browser maker's service (Google, Apple or Mozilla).
- **Programs come from their makers:** Ubuntu, Docker, dokku, Node.js, npm, Python's package index, Microsoft's browser image,
  Cloudflare, Lima, and your agent's maker. [The full list, with licences](THIRD-PARTY.md).

Your apps, their data and your conversations are stored on your box.

## Before you rely on it

- **The agent has full control of the box.** Whoever signs in to your console can do anything on that machine, by
  asking. A long password and the second step stand in the way; the console stays shut until both are set up. On a
  laptop, use the sealed machine. [What protects it, what that cannot promise, and what is still open](docs/SECURITY.md).
- **It uses up your plan.** Every chat and helper counts toward your plan's limits, and an agent at work uses far more than
  a conversation does. [The models](#claude-gemini-or-chatgpt) are the maker's strongest, unless you set another.
- **It is for you, under your own plan.** All three makers' terms are for one person: do not share one plan between people.
- **The agent can be wrong, and can be misled by what it reads.** Everything it runs is written to a log first. Keep
  backups, and point it at sites and code you trust.
- **It is young.** It is one person's daily setup, packaged for others, and it has not been run on a real Mac or a real
  Windows computer yet. If yours is one, you are early: please [say how it went](https://github.com/ZacTallberg/opsbox/issues).

## Taking it off

- **From a laptop:** ask your agent, in `~/opsbox`, to delete the box's virtual machine, or run
  `~/.opsbox/lima-*/bin/limactl delete --force opsbox`. Then delete the folders `~/.opsbox` and `~/opsbox`.
- **From a server or spare PC:** `sudo opsbox-uninstall` says what it would remove, and `--remove` does it. Your apps
  and their data stay.
- **In your accounts, in both cases:** end the box's sign-in (Claude: claude.ai, Settings, Claude Code. Gemini:
  myaccount.google.com/connections. ChatGPT: Settings, Security, log out of all devices), and delete the tunnel and the `*` DNS record in
  Cloudflare.

A box that holds apps you care about needs a backup first: deleting the virtual machine deletes them.

## What one sentence makes

Each of these was one sentence typed into the console of a freshly installed box, by a real chat with Claude,
with nothing else said and no question asked back. The pictures are the live apps at phone size, December 2026.

<table>
<tr>
<td width="33%"><img src="docs/img/habits.png" alt="A habit tracker: three habits, two ticked today, each with its days in a row"></td>
<td width="33%"><img src="docs/img/potluck.png" alt="A sign-up sheet for a street potluck, with three dishes on it and Remove buttons for the organiser"></td>
<td width="33%"><img src="docs/img/prices.png" alt="The price of bitcoin with a chart of the last seven days"></td>
</tr>
<tr>
<td valign="top">"Make me a habit tracker I can use on my phone. I want to tick off my habits each day and see my streaks. It is just for me."<br><b>11 min 33 s</b></td>
<td valign="top">"Make a sign-up sheet for our street potluck on Saturday 9 January. Neighbours put their name and the dish they are bringing, no account needed. Only I should be able to remove an entry."<br><b>6 min 7 s</b></td>
<td valign="top">"Make an app that checks the price of bitcoin every hour and shows me a chart of the last week."<br><b>9 min 44 s</b></td>
</tr>
</table>

Nobody told the chats to, and each decided who may open its app (the tracker shows a stranger one
line; the sheet lets anyone add and only the owner remove, with limits on floods), wrote tests, and
kept search engines away from pages with people's names. Then each was asked for a change, with
entries already in the app:

| Then said | Took | |
|---|---|---|
| "My partner Sam wants to use it too, with their own habits and streaks. And let me add a short note to any day." | 14 min 22 s | Sam gets a link that works once and a password of their own; neither sees the other's |
| "It is at 5pm in the front garden of number 14. Let people say how many are coming with them, and show the total at the top." | 2 min 18 s | The three sign-ups already there stayed |
| "Also track ethereum, and tell me on my phone when bitcoin moves more than 5% in a day." | 9 min 14 s | A second chart, and an alert through the console's notifications |

Every entry made before a change was there after it, and each chat had kept a copy of the data
first. Three more were made the same way on the same box, 10 to 15 minutes each:

<table>
<tr>
<td width="33%"><img src="docs/img/quotes.png" alt="The owner's list of quote requests, with one from a customer and a button to ring them"></td>
<td width="33%"><img src="docs/img/rain.png" alt="Will it rain in Bristol today: yes, with the hours and a record of each morning's answer"></td>
<td valign="top">"Make a page where my customers can ask for a quote for garden work: their name, phone number and what they need. Tell me on my phone when one comes in, and let me see them all."<br><br>"Every morning at 7, check whether it will rain today in Bristol and keep a record I can look at."<br><br>"Make me a private app for my reading list: books I want to read, am reading, and have finished, with a rating when I finish one."</td>
</tr>
</table>

A made-up customer then filled in the quote page from a phone-sized browser, and within a minute
the request was on the owner's notification channel under the app's name. What that run changed in
the kit is in
[docs/ADR/K003](docs/ADR/K003-an-app-is-made-from-a-sentence-and-used-before-it-is-called-done.md).

## What the console does

- **An app from one sentence**, live at `https://<app>.<your domain>`: with its own tests, and tried in a
  phone-sized browser before you are told it is ready. The agent works out from your sentence who may open it; ask, and
  it changes that.
- **A change is the next sentence.** What was entered before is still there after it.
- **Your existing site, rebuilt so you can change it by asking.** "Rebuild https://example.com here" makes every page
  again at the same addresses, and is done only when a page-by-page comparison finds every word, picture, link and
  form ([docs/SITES.md](docs/SITES.md)).
- **It checks itself.** Every app put live is checked again every 15 minutes, a version that does not work is put back,
  and `opsbox-doctor` says in plain words what is right, wrong, or waiting on you.

How it is to use:

- Every chat runs in its own window and keeps running when you open another or close the page.
- Each step the agent takes is one line of plain words in the chat. Tap it for the whole step: the
  command and what it printed, or the change line by line.
- Messages sent while the agent is busy are held and delivered in order; "Send now" cuts in.
- A chat that was cut off (a crash, an API error, a reboot) is picked up again by itself.
- When the model you chose has spent its share, the chat carries on with the stand-in, and goes back when the first is
  there again. With Claude how much of the week is left is drawn beside the menu, and every chat and helper moves at its next
  request, with nothing restarted
  ([docs/ADR/K013](docs/ADR/K013-every-agent-reaches-claude-through-a-relay.md)).
- A long step shows what is happening on it while it runs.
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
- Keys to other services (a Cloudflare or DigitalOcean token) are typed on their own page, never in a
  chat, kept where only root can read, and used by the agent without being shown to it.
- **Your box**, from the menu: every app with its address and whether it serves what was shipped,
  what is waiting on you, an update to take, and an earlier version of an app to put back with a tap.
- A message sent through one of your sites reaches your phone, and every new app starts with a
  finished look and a message form that does that.
- Each chat works in its own copy of a repository, so two chats never write over each other.

## What gets installed

| Piece | What it is | Where |
|---|---|---|
| dokku + Docker + nginx | the app platform: one container per app, routed by host name | `install/10-base.sh` |
| Cloudflare tunnel | `*.<domain>` → nginx on the box, outbound only | `install/20-tunnel.sh`, [docs/CLOUDFLARE.md](docs/CLOUDFLARE.md) |
| Claude Code, Antigravity CLI or Codex CLI, on your own plan | the agent | `install/30-agent.sh`, `kit/agent-bridge.py` |
| The console | sign-in app (`console/`) + host services (`kit/`): chats in tmux, a control plane, a terminal bridge | `install/40-console.sh`, [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Box commands | `ship`, `chatwork`, `opsbox-app-new`, `opsbox-app-deploy`, `opsbox-mirror`, `opsbox-shot`, `opsbox-try`, `opsbox-notify`, `opsbox-sso`, `opsbox-doctor`, `opsbox-claude-verify`, `opsbox-backup`, `opsbox-canary`, `opsbox-update`, `opsbox-uninstall`, `opsbox-app-secret`, `opsbox-key`, `opsbox-setup`, `opsbox-site-capture`, `opsbox-site-compare` | `bin/`, `kit/`, [docs/APPS.md](docs/APPS.md) |
| App template | a small Django app born shippable: build stamp, health, storage, optional sign-in through the console | `template/app/` |
| Canary, backup, action log | what keeps it honest when nobody is watching | `install/50-extras.sh`, [docs/RUNBOOK.md](docs/RUNBOOK.md) |

After the install the repository lives on the box as the agent's own (`/srv/git/opsbox.git`), and the
console can change and re-ship itself: ask it to. `opsbox-update` (or "update yourself from upstream" in
a chat) brings later improvements from this repository, checked before they go live and put back if
they do not work.

The console's own files here are not written by hand: they are made from the console this kit came out
of, the one its author uses every day, at the commit named in `KIT-SOURCE` ([docs/ADR/0022](docs/ADR/0022-made-from-the-console-it-came-out-of.md)).

## What was tested

On fresh Ubuntu 24.04 machines (4 CPUs), December 2026, this version or the one just before it:

- The first step on this page (`install/start.sh`), on a new Ubuntu 24.04 as somebody whose `sudo` asks for a password:
  answering no changed nothing, answering yes installed Claude Code and opened it, and running it again was safe. It
  also runs in the version of bash that macOS has.
- The installer ran to the end in about 20 minutes on a busy host, with Claude, with Gemini and with ChatGPT, each on a
  machine of its own, and `opsbox-doctor` found nothing wrong.
- The console's own checks (`tools/check-console.sh`, run before every ship) passed: 924 assertions, the
  page in a real browser at phone size among them.
- One sentence to a real chat, signed in through nginx as a browser would be, had a small app live on the
  machine in under 6 minutes with no question asked. The first model was out of usage at the time: the chat
  was on the stand-in within half a minute, by itself.
- A sign-in to Claude that was refused, and then a good one put in: the chat that was waiting went on by
  itself 21 seconds later.
- Other accounts on the machine (the web server's, an app's, a second person's) cannot reach the service
  that holds the Claude sign-in, before or after a restart of the machine.
- `opsbox-update` took a machine from the previous release to this one: its checks run (all but the browser), the app and the kit
  shipped. That update restarts the conversations' backbone once; both open chats came back by themselves,
  one of them still knowing what it had been told before. A chat opened after a restart of the machine worked.
- `opsbox-uninstall` took the kit off again and left the app that had been made there.

**Gemini and ChatGPT** were tried with Google's and OpenAI's own programs, as this kit installs them, talking to a stand-in
for their servers: no model of theirs has answered through this console yet, and nobody has signed in to it with a real
Google or ChatGPT plan. If you are the first, your agent should check step 3 of the install with you. What was done, from the console's
real page, signed in with the password and the second step:

- A chat answers and remembers; commands run by themselves inside the maker's sandbox and write in the work folder; one that needs
  `sudo` is let out by a card on the page (Gemini) or by the maker's reviewer (ChatGPT), and what the reviewer refuses does not run.
- Stop, going on after it, a spent allowance said in plain words, the move to the spare model and back, every step in the action log.
- One machine went from Gemini to ChatGPT to Claude and back to Gemini. Its chats went with it, and a real Claude model
  told correctly what had been said and run under the other two.
- Google's automatic mode was not on offer to the test's account (one with an API key), so what is described for Gemini here is how the
  kit works without it: more cards. The mode itself, on a personal plan, has not been seen by the author.
- Their builds for ARM computers were started, and no more than that.

Earlier versions, on machines of the same kind:

- Three real chats at the same time, one sentence each, had a private habit tracker, a public sign-up
  sheet and an hourly price chart live in 6 to 12 minutes, and a second sentence changed each with its
  entries kept ([above](#what-one-sentence-makes)). The apps were then used from outside the chats, in a
  phone-sized browser, as a stranger and as the owner: what the chats had said held.
- "Rebuild https://… here so I can maintain it", said to a real chat about a real 20-page
  small-business site: 31 minutes later the site was live as an app at the same addresses, with its
  facts in one file, its own pictures and typeface, a working contact form and an inbox for it, and
  the comparison passing on all 20 pages. "We have a new phone number, change it everywhere" then
  took under 3 minutes and one edited file.
- On a 2-CPU, 4 GB machine (the size of a $5 server) the install took 7 and a half minutes; the console
  opened only after the second sign-in step was set up; a key saved on the Keys page was usable by the
  agent and never shown to it; a release was taken with one tap on **Your box**, every chat kept; and
  `opsbox-uninstall` took it all off and said what only the owner can revoke.

In a sealed machine inside a Linux laptop, made by an account with no `sudo`: the whole install, a
restart, and an update, with none of the box's ports open on the laptop. [docs/WHERE.md](docs/WHERE.md)
says what was proven of each kind of computer.

Not proven: a real Mac and a real Windows computer; and, because they need your accounts, the Cloudflare
login and DNS record (`install/20-tunnel.sh` follows cloudflared's documented commands and verifies the
public URL itself). [docs/INSTALL.md](docs/INSTALL.md) says how the agent should treat a machine that is
different or already in use.

## Finding your way around

    install/start.sh     the first thing you run
    docs/HUMAN-STEPS.md  everything that needs a person
    docs/WHERE.md        where the box can live: a laptop, a spare PC, a rented server
    docs/INSTALL.md      the install, as the agent runs it
    docs/CLOUDFLARE.md   the tunnel: how it works, how to mend it
    docs/ARCHITECTURE.md the parts, how they talk, what protects them
    docs/APPS.md         shipping apps: the contract, new and existing apps, data, sign-in
    docs/SITES.md        rebuilding an existing site here, and proving nothing was lost
    docs/RUNBOOK.md      day two: updates, changing agent or account, rollback, restore, lockout
    docs/SECURITY.md     what protects it, what that cannot promise, and what is still open
    docs/ADR/            the decisions behind the console, and what each one cost
    KIT-SOURCE           which files are made upstream, from which commit, and their hashes
    install/  bin/  kit/  console/  template/  tools/

## Updates, questions and licence

- **Updates:** the console's **Your box** page shows a new version and takes it with a tap, or say "update yourself from
  upstream" in a chat. It is checked before it goes live and put back if it does not work.
- **Questions and problems:** [open an issue](https://github.com/ZacTallberg/opsbox/issues). For a security weakness, use
  [a private report](https://github.com/ZacTallberg/opsbox/security/advisories/new) instead.
- **Licence:** the author has not chosen one for the kit's own files yet, so ordinary copyright applies to them: ask before
  you redistribute or sell it. Other people's work in it keeps its own licence ([THIRD-PARTY.md](THIRD-PARTY.md)).
- opsbox runs Claude Code (Anthropic's), Antigravity CLI (Google's) or Codex CLI (OpenAI's), each as its maker publishes it. It
  is an independent project, not made or endorsed by any of them.
