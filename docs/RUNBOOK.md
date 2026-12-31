# Day two

Most of this the agent in the console does when asked. It is written down so that you, or an agent
with a shell and no console, can do it too.

## Is everything all right?

    sudo opsbox-doctor            # every part, in plain words; --live also asks the agent one real question
    opsbox-canary status          # each shipped app: does the live page still serve the shipped build
    ship --log                    # recent ships, good and bad
    sudo tail /var/log/opsbox/actions-$(date -u +%Y-%m).jsonl      # what the agent has been doing
    sudo bash ~opsagent/claude-control/box-health.sh status       # the machine itself: disk wear, space and
                                                                   # write rate, newest backup, failed services, memory

The last one runs by itself every 30 minutes (`opsbox-box-health.timer`). A trouble it finds is said
once on your phone through the console's notifications ("Notify me" on the page), again after a day if
it is still there, and once more when it clears. `... box-health.sh writers` names what has written
most to the disk. Every night `opsbox-box-tidy.timer` clears what the box's own work left behind (old
kits, chats' finished working copies, docker layers nothing uses).

## The console will not load, or I am locked out

You need a shell on the box (SSH).

- **The page does not load at all:** `sudo opsbox-doctor`. It separates the app, the host services and
  the tunnel. [CLOUDFLARE.md](CLOUDFLARE.md) has the tunnel walk-through.
- **A bad ship of the console app:** `sudo docker images ops` lists earlier builds;
  `sudo dokku git:from-image ops ops:<earlier sha>` puts one back.
- **A bad kit install:** `ls -dt /opt/opsbox-kit-*` lists installed kits, newest first;
  `sudo bash /opt/opsbox-kit-<earlier sha>/kit/bringup.sh` installs one again. (`ship-console.sh kit`
  does this by itself when an install fails.)
- **Forgot the password:** `sudo opsbox-setup console password`.
- **Lost the phone and the recovery codes:** `sudo dokku run ops python manage.py secondstep off`.
- **"Too many tries":** wait 30 minutes, or `sudo rm -rf /var/lib/dokku/data/storage/ops/throttle`.
- **A chat is stuck:** in the console's menu turn on **Terminal view** to see and type into the real
  terminal. From a shell: `sudo -u <agent> tmux -L ops attach -t u-<your name>` (detach with Ctrl-b d).

## Changing agent: Claude, Gemini or ChatGPT

    sudo opsbox-setup agent use gemini        # or claude, or chatgpt
    sudo opsbox-setup agent use gemini key    # the same, with an API key in place of a plan (gemini or chatgpt)
    sudo opsbox-setup agent use gemini sign-in    # the same, signing in anew over a sign-in that does not work

It installs that maker's program, asks for the sign-in if there is none yet ([HUMAN-STEPS.md](HUMAN-STEPS.md) step 3), asks
it one real question, and only when it has answered moves the console over. Until then nothing is changed. The move
restarts the conversations' backbone: chats stop, and come back on the new agent when opened, each told what was
said in it before (the last 40,000 characters of it). Going back is the same command with the other name, and it works
the same way: the agent you go back to is told what the other one said and was asked in between
([K017](ADR/K017-claude-gemini-or-chatgpt.md)).

**Another Google or ChatGPT account:** `sudo opsbox-setup agent sign-in`, then `sudo opsbox-setup agent verify`. An open chat uses it
from its next message.

**Where a Gemini or ChatGPT sign-in is kept:** `sudo opsbox-doctor` says it. An API key or a ChatGPT plan's is held by
`opsbox-agent-relay`, out of the agent's reach ([SECURITY.md](SECURITY.md)).

    sudo opsbox-setup agent release    # put it back in the agent's home, and leave it there
    sudo opsbox-setup agent hold       # have the relay hold it: asks one real question, and goes back by itself without an answer

- **Chats stopped answering and the doctor names the relay:** `sudo systemctl restart opsbox-agent-relay`; if that is not it, `release`.
- **Before going back by hand to a kit without this relay:** `release` first.

## Switching Claude account

The same as linking one ([HUMAN-STEPS.md](HUMAN-STEPS.md) step 3): `claude setup-token` signed in as
the other account, then

    sudo opsbox-setup agent token        # paste the new token (hidden)
    sudo opsbox-setup agent verify       # one real request: does this account answer

That is the whole job ([ADR 0024](ADR/0024-what-the-second-review-found.md)): new chats use the new
account at once, an idle chat is started again on it within a minute (its conversation resumes), and a
chat at work moves when it finishes. No conversation is ended and nothing is restarted by hand. The
previous token is kept: `sudo opsbox-setup agent previous` goes back.

(`opsbox-setup` runs the setup scripts as they stand on the box today. The folder you first installed
from is not touched by an update, so use the command rather than that folder after the first day.)

The agent in the console can run the first half for you: ask it to "switch Claude account". It starts
`claude setup-token` in a scratch terminal, gives you the link, you authorize and paste back the code
the page shows (a one-time code, not the token), and it stores the token without printing it. That is
how this was done on the box this kit came from, when one account ran out of usage mid-task.

**When usage runs out** (any agent): the console says so on the chat, and the keeper retries for hours. Nothing is
lost. With `OPSBOX_FALLBACK_MODEL` set (new boxes have it), every chat carries on with that model at its
next request and returns by itself. Otherwise wait for the limit to reset, switch account as above, or
change model below.

**A spare account, so that nobody has to be there** ([K008](ADR/K008-the-box-watches-itself-and-a-spare-sign-in.md)):
(Claude only) if you have a second Claude subscription, run `claude setup-token` signed in as it, then

    sudo opsbox-setup agent another second     # paste that token (hidden); "second" is just its name
    sudo opsbox-setup agent sign-ins           # every sign-in kept, in order, and which is in force

From then on, when the account in force runs out of usage or its token stops working, the console
moves every chat to the next one that answers, at each one's next request, and goes back to the first when it is good again. No token is shown by either command.

## Changing the model or how freely the agent acts

Edit `/etc/opsbox/opsbox.env` (`OPSBOX_MODEL`, `OPSBOX_EFFORT`, `OPSBOX_PIN_MODELS`, `OPSBOX_AGENT_FLAGS`),
then install the kit again: `~/work/opsbox/tools/ship-console.sh kit` as the agent, or
`sudo bash /opt/opsbox-kit-<current sha>/kit/bringup.sh`. These settings are part of the unit that
holds the conversations, so **this restarts it**: chats that were at work come back by themselves and
carry on, others resume when opened. `sudo opsbox-setup agent verify` first, so you know the model answers.

## Updating the agent

**Gemini and ChatGPT.** The console does not read their screens: `kit/agent-bridge.py` talks to each through the interface
its maker documents for other programs (Antigravity CLI's `agy acp`, Codex's app server) and draws the screen itself.
Their versions are pinned all the same, because those interfaces move.

1. Move the two lines (`agy-*` or `codex-*`) of `install/pins.lock`, "Moving a pin" below.
2. `tools/check-agents.sh` runs both makers' real programs against stand-in servers: chats, steps, stopping, coming back, errors,
   helpers, the action log and the guard. It needs no account. What fails names the part of `kit/agent-bridge.py` to look at.
3. `tools/check-console.sh`, commit, push, `tools/ship-console.sh kit`, and `sudo opsbox-setup agent install` on each box. A chat at work keeps
   the version it started with until it restarts.

**Claude.** The console reads the CLI's own screen, so the version is pinned, with the sha256 of each of its files,
in `install/pins.lock`, and moved on purpose.

1. Move the three `claude-code` lines of `install/pins.lock` to the new version ("Moving a pin",
   below), then `sudo install/30-agent.sh install` from the checkout: it installs that version at
   `/usr/bin/claude` from the files it has checked. (Running chats keep the old process until they restart.)
2. `tools/probe-claude.sh` from the opsbox checkout. It starts the real CLI in a scratch terminal,
   checks the console's reading of its idle, working and asking screens, and saves the approval dialog
   as `tools/fixtures/claude-<version>-bash-approval.txt`. If a screen is not recognised, the patterns
   at the top of `kit/console_api.py` (`_RUN`, `_DIALOG_*`, `_SPIN`) are what to adjust; the script
   prints the screen it saw.
3. Point the tests at the new fixture where they name the old one, and run `tools/check-console.sh`.
4. Commit, push, `tools/ship-console.sh kit`. A kit puts in the version its pins name, so another box gets it with its
   next update; if it could not be downloaded then, `opsbox-doctor` says so, and `sudo opsbox-setup agent install` tries again.
5. Start a chat on a long step and watch `sudo -u <agent> tmux -L ops list-windows -a -F '#{@conv} #{window_activity}'`
   for a minute: the working chat's number must move every second or two. The console restarts an
   agent whose screen says working and has stopped moving ([ADR 0023](ADR/0023-a-chat-that-says-working-must-be-moving.md)),
   so a version that draws less often would be restarted while it works.

If step 2 or 3 fails and you need the console now: put the old lines back (`git checkout install/pins.lock`)
and run `sudo install/30-agent.sh install` again. It installs the pinned version whichever way that moves.

## Moving a pin

Everything the install downloads is named in `install/pins.lock` with the sha256 of the file itself,
and a file one byte different is refused ([K010](ADR/K010-every-download-by-its-own-sha256.md)). A sum
is read from the file, never copied from a web page alone.

- **A file** (Node.js, the claude CLI's three packages, Antigravity CLI's and Codex CLI's archives, cloudflared, a signing key): download the new
  one into an empty folder, `sha256sum` it, and write the version, the sum and the address on its line.
  Where the maker publishes sums too (Node's `SHASUMS256.txt`, the npm registry's `dist.integrity`),
  they must agree. The amd64 and arm64 lines move together.
- **Lima and Ubuntu's disk image** (`lima-*`, `ubuntu-disk-*`) make the sealed machine on a laptop. Lima's four
  lines move together, from one release's own files; Ubuntu's two are a dated folder of
  cloud-images.ubuntu.com, whose `SHA256SUMS` must agree.
- **dokku** is a version alone (`apt`): apt checks its packages against the pinned signing key.
- **An image:** `docker pull <name>:<tag>`, then
  `docker image inspect -f '{{index .RepoDigests 0}} {{.Created}}' <name>:<tag>` gives its digest and
  the day it was made. Write both on its line, and the same `<name>:<tag>@sha256:<digest>` in the `FROM`
  of `console/Dockerfile` and `template/app/Dockerfile` (`image-python`) or of
  `install/browser.Dockerfile` (`image-browser`).
- **The browser** moves at least every 90 days: a release refuses an older one. Its Python package is the
  image's own version: set it in `install/browser-requirements.txt`, then
  `bin/opsbox-pin-requirements install/browser-requirements.txt --image browser`.
- **Python packages:** after a change to a `requirements.txt`, or a new `image-python`,
  `bin/opsbox-pin-requirements <that requirements.txt>` writes the lock beside it.

Then `tools/test_pins.sh`, and `tools/test_pins.sh --release` before a release (it also holds the
browser's day to the one its image gives).

## Changing the console itself

Ask it. The agent's brief (`kit/operator-CLAUDE.md.tmpl`) tells it how: work in its own copy
(`chatwork opsbox`), add a check to `tools/` for anything that touches the sign-in or the page, land,
then `tools/ship-console.sh app` or `kit`. Both run the full checks first (`kit` straight after `app` does
not repeat them) and put the previous version back on failure.

**Trying it on a new computer first:** on a Linux computer with docker and `/dev/kvm`, `tools/rig/rig fresh claude` makes an Ubuntu
machine, installs the kit from its public address, uses it, restarts it and uses it again (15 minutes; `gemini` and `chatgpt`
too, and `rig update` starts from the release before). `git bundle create kit.bundle HEAD`, then `--bundle kit.bundle`, tries
what you have committed. To see what your agent makes of five everyday requests, with pictures, run
`tools/five-apps/five-apps here <console user>` on the box: it uses the plan you are signed in with, for about an hour (K023).

**Taking improvements from upstream:** `opsbox-update --check` says how far behind the repository you
installed from this box is, lists the changes, names the changed files that run as root here, and gives
the exact version. `opsbox-update --to <that version>` merges it into the box's own copy and
ships the app and the kit. It runs as a job of its own, so it finishes even if the window or the chat that
started it closes; if either half fails, both are put back and the merge is taken out again (K019). With
changes of your own in it, the merged version runs every check first; a signed release as it stands has
passed them (K018). Code taken this way runs as root on your box: it comes only over https or ssh,
and a version that does not continue the last one taken is refused ([SECURITY.md](SECURITY.md)). If the
repository is private, `sudo opsbox-setup updates key` gives the box a key of its own and points its
upstream at it over ssh; add the key it prints to the repository as a read-only deploy key (K009). In a
chat, "update yourself from upstream" does the same. Changes you or your agent made are kept. Where one
of them and an upstream change touch the same lines, nothing is merged and the files are named: ask
the agent to settle them by reading both. The files in `KIT-SOURCE` are made upstream; the checks
refuse an edited one until its line is taken out of `KIT-SOURCE` (it is then yours to keep merged).

## Backups and restoring

`sudo opsbox-backup setup`, in a terminal, turns backups on ([HUMAN-STEPS.md](HUMAN-STEPS.md), step 7).
Every copy is encrypted with your recovery key before it leaves the box, and holds every app's storage
and settings, a consistent copy of every SQLite database, a dump of every Postgres service, `/srv/git`, the
settings in `/etc/opsbox`, the tunnel's credentials, saved keys, and the agent's conversations and notes.
Redis services and a Gemini or ChatGPT sign-in are not in it.

    sudo opsbox-backup                    # copy now, before a risky change for example
    sudo opsbox-backup list               # the copies there are
    sudo opsbox-backup check              # read them back, and restore every database as practice
    sudo opsbox-backup key                # the recovery key again, in a terminal only

It runs every night at 03:40, with the check once a week (`/var/log/opsbox-backup.log`). A failure is said
once on your phone, and once more when it works again. A database that is stopped or cannot be read counts as one,
and the rest is still copied. So does a place whose earlier copies are gone, such as a disk that is not mounted
on the other computer: nothing is written there until you look, or run `setup` again to start over.
`sudo opsbox-doctor` shows the last good copy and the last practice restore. It keeps every copy of the last
three days, then one a day for 30 days
(`OPSBOX_BACKUP_KEEP`), then one a month for a year.

**One app, beside itself.** This makes a second app from the copy, at `shop-look.<domain>`, and leaves
the live one alone. It says how to remove it. It has the app's real settings, so an email it sends is sent.

    sudo opsbox-backup restore shop --as shop-look

**One app, put back.** Its files, databases and settings become those of the copy. What was there is
kept in a folder the command names, and if the app's page answered before and does not afterwards,
or the restore is cut off half way, everything goes back by itself. `--run` takes a copy's name from `list`;
without it the newest is used.

    sudo opsbox-backup restore shop --run 1a2b3c4d

**A whole box, on a new computer.** You need the place and the recovery key.

1. Install the kit there with the same domain and the same names ([INSTALL.md](INSTALL.md)), and leave the
   tunnel for later.
2. Plug in the backup disk, then in a terminal: `sudo opsbox-backup restore-box --from <place>`. It
   asks for the key, brings back the repositories, settings, conversations and the console, and then
   builds each app from its repository at the commit that was live and gives it its data.
   Settings, keys, conversations and console data it replaces are kept in a folder it names, so it can be
   run a second time.
3. It ends with a list of what is left: starting the tunnel, and signing the agent in if it does not answer.

**Copies from before they were encrypted** are dated folders in the same place. They are left as they are, readable by
whoever has the disk; delete them once you trust the new ones.

## Notifications

The console's own (menu → **Notify me**) need nothing. For the canary, and as a second channel for the
console, put an [ntfy](https://ntfy.sh) topic in `/etc/opsbox/ntfy.env`:

    NTFY_URL=https://ntfy.sh
    NTFY_TOPIC=<a long random topic name>
    NTFY_TOKEN=<optional access token>

then `sudo opsbox-setup extras`. Subscribe to the topic in the ntfy app. A topic name is the only secret
on the public ntfy.sh, so make it long, or run your own.

## More agents, confined to one site each

This kit installs one agent with the whole box. The setup it came from also runs agents confined to a
single site, for other people who edit that site: a separate unix account per site with no sudo, a
root-owned deploy command it may run, a hook that refuses anything outside its checkout, and its own
console on its own ports. That is not in this kit. If you build one, name its account in
`OPSBOX_RESTRICTED_USERS` so every kit install proves it cannot reach the operator's console.

## Disk

`ship` removes old images of an app as it goes. Everything else:
`sudo docker system df`, `sudo docker image prune -a` (removes images no container uses, including ways
back), `sudo du -sh /var/lib/dokku/data/storage/*`, `ls -dt /opt/opsbox-kit-*`.
