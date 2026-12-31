# What needs a person

The agent does the install. These are the things it cannot do, because each one is you proving who you
are to somebody else, or you accepting a responsibility. Read them once before you start: it is the
whole ask.

**For the agent:** when you reach one of these, stop and give the person the step in your own words
with the exact command, what they will see, and what to do with it. Never ask for a password, code or
token in the chat. Where a command has to be typed by the person, give them the whole line for a second
terminal window on their computer: `~/opsbox/install/on-box '<command>'` runs it on the box, wherever
the box is ([WHERE.md](WHERE.md)).

| # | Step | Needed for | Time |
|---|---|---|---|
| 0 | A computer, and where the box lives | everything | varies |
| 1 | The domain's DNS on Cloudflare | public addresses | 5 min + waiting |
| 2 | Authorize the tunnel | public addresses | 2 min |
| 3 | Sign the box's agent in: Claude, Gemini or ChatGPT | the agent | 2 min |
| 4 | Choose the console password | signing in | 1 min |
| 5 | Set up the second sign-in step | signing in at all | 2 min |
| 6 | Decide how freely the agent acts | the first chat | 1 min |
| 7 | Choose where backups go, and keep the recovery key | not losing data | 5 min |
| 8 | Optional: notifications, your git host | convenience | 5 min |

Steps 1 to 3 can be done in any order, and the install runs without the tunnel: everything is checked
on the box first and through Cloudflare once the tunnel exists.

---

## 0. A computer, and where the box lives

- **The computer you have** is enough to start: a Mac, a Windows or Linux laptop, a spare PC, a server.
  The agent looks at it and says where the box fits. On a laptop that is a sealed Ubuntu machine inside
  it, which cannot see your files; it wants 8 GB of memory (16 on Windows) and 30 GB of free disk.
- **One thing to decide:** whether the apps must be up while that computer sleeps. If they must, the
  box belongs on something that stays on: a spare PC, or a server you rent with Ubuntu 24.04 and 4 GB of
  memory. It needs outbound internet and nothing inbound: no port forwarding, no static address.
- **What you may be asked for:** your computer's password in a terminal, once; on Windows, a restart; for
  another machine, a line that lets this computer sign in to it. The install makes a separate account on
  the box for the agent; yours stays yours.
- **An agent,** to run the install: `install/start.sh` asks which you use, puts its program there if it is missing, after
  asking, and starts it; sign in when it asks. (That sign-in is for the install session. Step 3 signs in the console's own
  agent.) The programs are Claude Code, Google's Antigravity CLI and OpenAI's Codex CLI, each from its maker's own installer:

      curl -fsSL https://claude.ai/install.sh | bash
      curl -fsSL https://antigravity.google/cli/install.sh | bash
      curl -fsSL https://chatgpt.com/codex/install.sh | sh

- **Gemini and ChatGPT ask more during the install.** Their automatic modes keep commands away from the internet and from
  administrator rights until you allow each one, and an install needs both. Read what is shown and allow it when it is what
  the agent just told you it would do.

## 1. The domain's DNS on Cloudflare

You need a domain you own, with Cloudflare as its DNS. The free plan is enough.

- **Already on Cloudflare:** nothing to do. Decide which name the apps live under. The simple choice is
  the domain itself: apps become `notes.example.com`, the console `ops.example.com`. Existing records
  on other names keep working; the wildcard only catches names nothing else has claimed.
- **Not on Cloudflare yet:**
  1. Sign up at https://dash.cloudflare.com and choose **Add a domain**. Enter the domain, pick **Free**.
  2. Cloudflare shows the DNS records it found. Check your website and mail records are in the list.
  3. It gives you two nameservers. At the company where you bought the domain, replace the nameservers
     with those two. This is the one step that happens outside Cloudflare.
  4. Wait for Cloudflare's email saying the domain is active (minutes to a few hours).
- **Do not use a second-level name like `*.lab.example.com`** unless you pay for Cloudflare's Advanced
  Certificate Manager: the free certificate covers `example.com` and `*.example.com` only, and browsers
  will refuse anything deeper. If the domain is busy and you want separation, a cheap second domain is
  simpler.

## 2. Authorize the tunnel

The agent runs `sudo install/20-tunnel.sh login`. It prints a long link.

1. Open the link in a browser where you are signed in to Cloudflare.
2. Pick the domain from the list.
3. Click **Authorize**.

The command on the box finishes by itself within a few seconds. That is all: the agent then creates the
tunnel, the `*.<domain>` record and the service, and checks the public address.

What you authorized: this box may create tunnels and DNS records **for that one domain**. The proof of
it is `/root/.cloudflared/cert.pem` on the box. If you would rather not leave that on the box, the agent
can remove it after the install; adding a per-app DNS record later would then be done in the dashboard
(with the wildcard record you never need to).

*If you cannot use the link* (a locked-down company account, say): in the Cloudflare dashboard go to
**Zero Trust → Networks → Tunnels → Create a tunnel → Cloudflared**, name it, and copy the token from
the install command it shows. Run `sudo install/20-tunnel.sh token` on the box and paste the token when
asked (it is not shown). Then in the tunnel's **Public Hostname** tab add `*.<domain>` → `HTTP` →
`localhost:80`, and in **DNS → Records** add a proxied `CNAME` named `*` pointing at
`<tunnel id>.cfargotunnel.com`.

## 3. Sign the box's agent in

The console's agent runs under your own account with its maker. Do the part for the agent you chose. Each command goes
in a second terminal window, never through the agent's chat.

### Claude

The agent runs on your Claude Pro, Max or Team subscription through a long-lived token. It is
not an API key and nothing is billed per request.

1. On any machine with Claude Code (the box itself is fine), run: `claude setup-token`
2. It prints a link. Open it in a browser signed in to **the Claude account whose subscription you want
   the box to use**, and click **Authorize**.
3. The page shows a code. Paste it into the waiting command. It prints a token starting `sk-ant-oat`,
   good for a year. It is shown once.
4. In a second terminal window (not through the agent's chat) run:
   `~/opsbox/install/on-box 'sudo install/30-agent.sh token'` and paste the token when asked. It is not
   shown, and it is stored in `/etc/opsbox/claude.env`, readable by root only.

The agent then runs `sudo install/30-agent.sh verify`, which makes one real request and says exactly
what came back. If your plan does not include the configured model (`claude-fable-5-2`), that is where you
find out: it tries the stand-in as well, and says which `OPSBOX_MODEL` line to put in
`/etc/opsbox/opsbox.env` before verifying again.

Whether your chats may be used to improve Claude is your choice, in your account's privacy settings at claude.ai.

Switching to another Claude account later is the same four steps, with `sudo opsbox-setup agent token`
for the last one (it runs the box's current script; the folder you installed from grows old). The
console follows by itself, and the old token is kept so you can go back ([RUNBOOK.md](RUNBOOK.md),
"Switching Claude account").

### Gemini

The agent runs on your Google account's plan. Google AI Pro and Ultra include the first model (Gemini 4 Neon); on the free
and Plus plans set `OPSBOX_MODEL=gemini-4-hydrogen-high` in `/etc/opsbox/opsbox.env` on the box.

1. In the second window run: `~/opsbox/install/on-box 'sudo install/30-agent.sh sign-in'`
2. It prints a long Google link. Open it in a browser signed in to **the Google account whose plan you want the box to use**,
   and allow it.
3. Google's page gives you a code. Paste it into the waiting window. It says "signed in".
4. **Decide whether Google may learn from what you say.** While a setting called **Enable Telemetry** is on, Google keeps
   your conversations, people there may read them, and they are used to improve its products. It starts on for personal
   accounts. To turn it off, on your own computer run `agy`, type `/config`, choose **Enable Telemetry** and switch it off.
   It is saved with your account, so it holds for the box too. Accounts from a company or school have it off already.

### ChatGPT

The agent runs on your ChatGPT plan.

1. In ChatGPT open **Settings, Security** and turn on sign-in with a **device code**, if it is off.
2. In the second window run: `~/opsbox/install/on-box 'sudo install/30-agent.sh sign-in'`
3. It prints a link and a short code. Open the link in a browser signed in to **the account whose plan you want the box to
   use**, and type the code there within 15 minutes. The window says "signed in".
4. **Decide whether OpenAI may learn from what you say.** On Plus and Pro it may until you turn that off: ChatGPT,
   **Settings, Data controls**. Business plans have it off already.

### Gemini or ChatGPT by the use, without a plan

`~/opsbox/install/on-box 'sudo install/30-agent.sh sign-in key'` takes an API key instead (from Google AI Studio, or
from platform.openai.com). It is not shown. Everything the agent does is then billed to that key, so set a spending limit
at the maker first.

### For both of them

The sign-in is a file in the agent's own folder on the box (`~/.gemini` or `~/.codex` of the account `opsagent`), because
their programs keep and renew it themselves. So the agent could read it, where Claude's token is kept from it
([SECURITY.md](SECURITY.md)). The agent then runs `sudo install/30-agent.sh verify`, which asks one real question and says
exactly what came back. To use another account later, run `sudo opsbox-setup agent sign-in` again.

**Changing to another agent later:** `sudo opsbox-setup agent use claude` (or `gemini`, or `chatgpt`) installs it, asks for its
sign-in, checks that it answers, and only then moves the box. Your chats go on with what was said in them.

## 4. Choose the console password

`~/opsbox/install/on-box 'sudo install/40-console.sh password'`, typed in a second terminal window.

It asks twice and shows nothing. 14 characters or more; a few random words is fine. This password plus
step 5 is everything between the internet and an agent with root on your box, so do not reuse one.

There is one account, yours. Nobody else can be added from the page.

## 5. Set up the second sign-in step

Sign in at `https://ops.<domain>` with the password. The console opens nothing until this step is
done: it takes you straight to the page that sets it up.

1. Add the console to an authenticator. Your phone's own Passwords app works, as does any authenticator
   or password manager: tap the link on the phone, or type the key shown.
2. Enter the six-digit code it shows.
3. The page shows eight recovery codes **once**. Put them somewhere that is not the phone.

From then on a sign-in needs the password and a code. Lost the phone and the codes? From a shell on the
box: `sudo dokku run ops python manage.py secondstep off`, then set it up again at once. The agent will
not do this for someone who asks in a chat.

## Keys to other services

When a job needs the agent to act on another service for you (make a server at DigitalOcean, publish
to Cloudflare), it will ask for a key **on the console's Keys page** (menu, **Keys**), never in a chat.
Make the key at the service with only the permissions the job needs, paste it on that page, and the
page tells you what the key reaches. It is kept where only root on your box can read it; the agent can
use it and is never shown it. Remove it there when the job is done, and revoke it at the service.

## 6. Decide how freely the agent acts

Set in `/etc/opsbox/opsbox.env` as `OPSBOX_AGENT_FLAGS`, then install the kit again. The two settings mean the same with
every agent.

- `--permission-mode auto` (the default): the agent's program runs what it judges safe without asking. When it stops to
  ask, the console shows a card with **Allow**.
  - **Claude** blocks what it judges risky. Expect one question early on: the first time the agent opens a file outside its
    work folder, Claude Code asks whether reads outside it are allowed. Allow answers "yes, and keep allowing".
  - **Gemini and ChatGPT** run commands inside a sandbox that has no internet and cannot use `sudo`. A command that needs
    either gets a second look from the maker's own program, which lets through what it finds safe and asks you about the
    rest. Making, checking and shipping apps goes through without asking with Gemini, because the kit names those commands as allowed.
  - **Google does not offer this to every account:** not with an API key, and not to some companies. Commands then
    still run in the sandbox by themselves, and every other one that has to leave it is a card for you to answer. If that is too
    many, the setting below is the other choice.
- `--dangerously-skip-permissions`: it never asks. The first chat then shows a notice, in the console,
  that you accept responsibility for what it runs; nothing is delivered until you accept. This is how
  the setup this came from runs: the point of the console is that you approve nothing.

Either way, every command, edit and fetch the agent makes is written to `/var/log/opsbox/` (one file a month)
before it runs, and the agent cannot rewrite that file.

The first time Claude Code starts for a new account it shows its security notes and asks whether to
trust the folder it is in (the other two ask something like it). The install answers those for the agent's own work folder, because they
would otherwise swallow your first message. What they say, so you have read it: *The agent can make
mistakes; you are responsible for what it does and should review it, especially when it runs code. Only
use it with code you trust, because text it reads can try to instruct it.*

## 7. Choose where backups go, and keep the recovery key

Until you do this, your apps' data exists in one place. In a second terminal window (not through the
agent's chat) run:

    ~/opsbox/install/on-box 'sudo opsbox-backup setup'

1. **Choose a place.** It lists the disks that are plugged in. You can also type a folder on another disk
   or a shared folder (`/mnt/disk/opsbox`), another computer (`sftp:sam@192.168.1.20:/backups/opsbox`),
   or a storage bucket from Backblaze, Cloudflare, Amazon or another S3 provider
   (`s3:https://<provider>/<bucket>`; it asks for the bucket's two keys). For another computer it prints
   one line to add there.
2. **Keep the recovery key.** It is shown once, and you type its last five characters back. Put it in
   your password manager, or on paper away from the box. Everything is encrypted before it leaves the
   box, and this key is the only thing that opens it: if the box is lost and the key with it, so are the
   copies.
3. **Wait for the first copy.** It is made and read back while you watch.

From then on a copy is made every night, and once a week every database in it is restored as practice. If
either fails, your phone hears of it once. `sudo opsbox-backup key`, in a terminal, shows the key again.

`OPSBOX_ACTION_LOG_COPY`, the off-box copy of the agent's action log, is not encrypted: keep it somewhere as private as
the box.

## 8. Optional

- **Notifications:** in the console's menu, **Notify me** turns on notifications for that browser or
  phone. On an iPhone, add the console to the Home Screen first (Share → Add to Home Screen), then turn
  it on from there. Nothing else to set up.
- **Your git host:** the box keeps its own repositories in `/srv/git`. To let the agent push to GitHub
  or another host, add the agent's public key (`opsbox-doctor` and the install both print where it is:
  `/home/<agent>/.ssh/id_ed25519.pub`) as a deploy key on the repositories you choose, with write access
  only where you want it.
- **Pulling the agent's work to your laptop:** `git clone ssh://<you>@<box>/srv/git/<name>.git`. Your
  account on the box is in the `gitops` group, which may read and push every repository there.
