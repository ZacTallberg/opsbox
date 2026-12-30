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
| 3 | Link the Claude subscription | the agent | 2 min |
| 4 | Choose the console password | signing in | 1 min |
| 5 | Set up the second sign-in step | signing in at all | 2 min |
| 6 | Decide how freely the agent acts | the first chat | 1 min |
| 7 | Say where backups go | not losing data | 5 min |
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
- **Claude Code,** to run the install: `install/start.sh` puts it there if it is missing, after asking
  (`curl -fsSL https://claude.ai/install.sh | bash`), and starts it; sign in when it asks. (That sign-in is for the install session. Step 3 links the console's own agent.)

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

## 3. Link the Claude subscription

The console's agent runs on your Claude Pro, Max or Team subscription through a long-lived token. It is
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

Switching to another Claude account later is the same four steps, with `sudo opsbox-setup agent token`
for the last one (it runs the box's current script; the folder you installed from grows old). The
console follows by itself, and the old token is kept so you can go back ([RUNBOOK.md](RUNBOOK.md),
"Switching Claude account").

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

Set in `/etc/opsbox/opsbox.env` as `OPSBOX_CLAUDE_FLAGS`, then install the kit again.

- `--permission-mode auto` (the default): Claude Code runs what it judges safe without asking and
  blocks what it judges risky. When it does stop to ask, the console shows a card with **Allow**.
  Expect one early on: the first time the agent opens a file outside its work folder, Claude Code asks
  whether reads outside it are allowed. Allow answers "yes, and keep allowing".
- `--dangerously-skip-permissions`: it never asks. The first chat then shows a notice, in the console,
  that you accept responsibility for what it runs; nothing is delivered until you accept. This is how
  the setup this came from runs: the point of the console is that you approve nothing.

Either way, every command, edit and fetch the agent makes is written to `/var/log/opsbox/` (one file a month)
before it runs, and the agent cannot rewrite that file.

The first time Claude Code starts for a new account it shows its security notes and asks whether to
trust the folder it is in. The install answers those for the agent's own work folder, because they
would otherwise swallow your first message. What they say, so you have read it: *Claude can make
mistakes; you are responsible for what it does and should review it, especially when it runs code. Only
use it with code you trust, because text it reads can try to instruct it.*

## 7. Say where backups go

Until you do this, your apps' data exists in one place. Give the agent a path on **another disk or a
mounted share** (a USB disk, a NAS mount), and it sets `OPSBOX_BACKUP_DEST` and the nightly job. The
backup holds your Claude token and the tunnel's credentials, so that place must be as private as the
box. The same goes for `OPSBOX_ACTION_LOG_COPY`, the off-box copy of the agent's action log.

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
