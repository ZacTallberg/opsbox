# opsbox

A computer you already have, or one that stays on, a domain on Cloudflare, and a Claude subscription, turned into
this:

- **A console in your browser** (and on your phone) where you ask an agent for anything on that box:
  "start a notes app and put it live", "the contact form stopped sending mail, find out why". It runs
  Claude Code with root on the box, keeps working when you close the page, and tells you when it is done.
- **An app from one sentence.** "Make me a habit tracker I can use on my phone, just for me." Then it
  is live at `https://habits.<your domain>`: private to you, with its own tests, and
  used in a phone-sized browser by the agent before it says so. "My partner wants to use it too" is
  the next sentence, and what you had entered is still there after it
  ([what one sentence makes](#what-one-sentence-makes)).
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

## What one sentence makes

Each of these was one sentence typed into the console of a freshly installed box, by a real chat,
with nothing else said and no question asked back. The pictures are the live apps at phone size.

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

## Start here

You do not follow these files by hand. You give them to an agent and answer its questions.

1. Have a **computer** (a Mac, a Windows or Linux laptop, a spare PC, a server: the agent works out where
   the box fits, [docs/WHERE.md](docs/WHERE.md)), a **domain whose DNS is on Cloudflare**, and a **Claude Pro, Max or Team subscription**.
2. Have an invitation. The repository is private, so the one who gave you this sends you
   **[PROMPT.md](PROMPT.md)** with a key of your own in it: one block to paste in a terminal on that
   computer, which fetches the kit and starts Claude Code.
3. Paste the prompt from the same page into Claude Code.

The agent reads this repository, looks at your computer, finds the box a place, installs everything that makes sense there, and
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
| Box commands | `ship`, `chatwork`, `opsbox-app-new`, `opsbox-app-deploy`, `opsbox-mirror`, `opsbox-shot`, `opsbox-try`, `opsbox-notify`, `opsbox-sso`, `opsbox-doctor`, `opsbox-claude-verify`, `opsbox-backup`, `opsbox-canary`, `opsbox-update`, `opsbox-uninstall`, `opsbox-app-secret`, `opsbox-key`, `opsbox-setup`, `opsbox-site-capture`, `opsbox-site-compare` | `bin/`, `kit/`, [docs/APPS.md](docs/APPS.md) |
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
- How much of your subscription's week is left is drawn beside the menu. When the model you chose has
  spent its share, every chat and helper carries on with the stand-in at its next request, and goes back
  when the first is there again; nothing is restarted and nothing is lost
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

## What it was proven on

On fresh Ubuntu 24.04 machines (4 CPUs), December 2026, this version or the one just before it:

- The first block of [PROMPT.md](PROMPT.md) was pasted into a terminal as it stands, by an account whose
  `sudo` asks for a password, and pasted a second time to see that it can be. The installer then ran to the
  end in about 20 minutes on a busy host, and `opsbox-doctor` found nothing wrong.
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

## Read before you rely on it

- **The agent has root.** One sign-in stands between the internet and a root shell that takes
  instructions in English. Use a long password; the console will not open until its second step is
  set up. Read **[docs/SECURITY.md](docs/SECURITY.md)**: what protects it, what that cannot promise,
  and what an independent review found that is still open.
- **It spends your subscription.** Every chat, subagent and background request uses the model you chose: Claude Fable 5.2, with Claude Opus 5.6 while Fable is
  spent, unless you set another.
- **Your Claude plan's terms apply.** This runs Claude Code under your own subscription on your own
  machine for your own use. Sharing one subscription between people is not what it is for.
- **It reads Claude Code's screen.** The console tells "working" from "waiting" by reading the CLI's own
  status line, so the CLI version is pinned and moved deliberately ([docs/RUNBOOK.md](docs/RUNBOOK.md)).

## Map

    PROMPT.md            the prompt to give your agent
    docs/HUMAN-STEPS.md  everything that needs a person
    docs/WHERE.md        where the box can live: a laptop, a spare PC, a rented server
    docs/INSTALL.md      the install, as the agent runs it
    docs/CLOUDFLARE.md   the tunnel: how it works, how to mend it
    docs/ARCHITECTURE.md the parts, how they talk, what protects them
    docs/APPS.md         shipping apps: the contract, new and existing apps, data, sign-in
    docs/SITES.md        rebuilding an existing site here, and proving nothing was lost
    docs/RUNBOOK.md      day two: updates, switching Claude account, rollback, restore, lockout
    docs/SECURITY.md     what protects it, what that cannot promise, and what is still open
    docs/ADR/            the decisions behind the console, and what each one cost
    KIT-SOURCE           which files are made upstream, from which commit, and their hashes
    install/  bin/  kit/  console/  template/  tools/
