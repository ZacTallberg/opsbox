# Day two

Most of this the agent in the console does when asked. It is written down so that you, or an agent
with a shell and no console, can do it too.

## Is everything all right?

    sudo opsbox-doctor            # every part, in plain words; --live also makes one real Claude request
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

**When usage runs out:** the console says so on the chat, and the keeper retries for hours. Nothing is
lost. Either wait for the limit to reset, switch account as above, or change model below.

**A spare account, so that nobody has to be there** ([K008](ADR/K008-the-box-watches-itself-and-a-spare-sign-in.md)):
if you have a second Claude subscription, run `claude setup-token` signed in as it, then

    sudo opsbox-setup agent another second     # paste that token (hidden); "second" is just its name
    sudo opsbox-setup agent sign-ins           # every sign-in kept, in order, and which is in force

From then on, when the account in force runs out of usage or its token stops working, the console
moves every chat to the next one that answers (an idle chat within a minute, a chat at work when its
step ends) and goes back to the first when it is good again. No token is shown by either command.

## Changing the model or how freely the agent acts

Edit `/etc/opsbox/opsbox.env` (`OPSBOX_MODEL`, `OPSBOX_EFFORT`, `OPSBOX_PIN_MODELS`, `OPSBOX_CLAUDE_FLAGS`),
then install the kit again: `~/work/opsbox/tools/ship-console.sh kit` as the agent, or
`sudo bash /opt/opsbox-kit-<current sha>/kit/bringup.sh`. These settings are part of the unit that
holds the conversations, so **this restarts it**: chats that were at work come back by themselves and
carry on, others resume when opened. `sudo opsbox-setup agent verify` first, so you know the model answers.

## Updating Claude Code

The console reads the CLI's own screen, so the version is pinned and moved on purpose.

1. Install the new version beside nothing live: `sudo npm install -g @anthropic-ai/claude-code@<version>`.
   (Running chats keep the old process until they restart.)
2. `tools/probe-claude.sh` from the opsbox checkout. It starts the real CLI in a scratch terminal,
   checks the console's reading of its idle, working and asking screens, and saves the approval dialog
   as `tools/fixtures/claude-<version>-bash-approval.txt`. If a screen is not recognised, the patterns
   at the top of `kit/console_api.py` (`_RUN`, `_DIALOG_*`, `_SPIN`) are what to adjust; the script
   prints the screen it saw.
3. Point the tests at the new fixture where they name the old one, set `OPSBOX_CLAUDE_VERSION` in
   `install/opsbox.env.example` and in `/etc/opsbox/opsbox.env`, and run `tools/check-console.sh`.
4. Commit, push, `tools/ship-console.sh kit`.
5. Start a chat on a long step and watch `sudo -u <agent> tmux -L ops list-windows -a -F '#{@conv} #{window_activity}'`
   for a minute: the working chat's number must move every second or two. The console restarts an
   agent whose screen says working and has stopped moving ([ADR 0023](ADR/0023-a-chat-that-says-working-must-be-moving.md)),
   so a version that draws less often would be restarted while it works.

If step 2 or 3 fails and you need the console now: `sudo npm install -g @anthropic-ai/claude-code@<old version>`.

## Changing the console itself

Ask it. The agent's brief (`kit/operator-CLAUDE.md.tmpl`) tells it how: work in its own copy
(`chatwork opsbox`), add a check to `tools/` for anything that touches the sign-in or the page, land,
then `tools/ship-console.sh app` or `kit`. Both run the full checks first and put the previous version
back on failure.

**Taking improvements from upstream:** `opsbox-update --check` says how far behind the repository you
installed from this box is, lists the changes, names the changed files that run as root here, and gives
the exact version. `opsbox-update --to <that version>` merges it into the box's own copy, runs every
check and ships the app and the kit; each ship puts the previous one back if it fails, and the merge is
taken back out with it. Code taken this way runs as root on your box: it comes only over https or ssh,
and a version that does not continue the last one taken is refused ([SECURITY.md](SECURITY.md)). In a
chat, "update yourself from upstream" does the same. Changes you or your agent made are kept. Where one
of them and an upstream change touch the same lines, nothing is merged and the files are named: ask
the agent to settle them by reading both. The files in `KIT-SOURCE` are made upstream; the checks
refuse an edited one until its line is taken out of `KIT-SOURCE` (it is then yours to keep merged).

## Backups and restoring

`OPSBOX_BACKUP_DEST` in `/etc/opsbox/opsbox.env` names a folder on another disk or a mounted share;
`sudo opsbox-setup extras` schedules it nightly at 03:40; `sudo opsbox-backup` runs it now. Each run is
a dated folder (unchanged files are hard links to the run before):

    storage/               every app's /var/lib/dokku/data/storage/<app> (database files excluded here)
    sqlite/                a consistent, integrity-checked copy of every SQLite database, at its full path
    postgres/              a dump of every dokku postgres service: <service>.<database>.dump
    git/                   /srv/git
    etc-opsbox/  etc-cloudflared/     settings, the Claude token, the tunnel's credentials
    agent-conversations/  agent-console-state/  agent-notes/

To restore one app's data: stop it (`sudo dokku ps:stop <app>`), copy its folder back from `storage/`,
copy its database from `sqlite/…` over the file in place (or
`sudo dokku postgres:import <service> < postgres/<service>.<db>.dump`), start it, and check the page.

To rebuild a whole box: install on the new machine with the same domain and names, restore `git/` to
`/srv/git` and `etc-opsbox/claude.env`, restore each app's storage, and `ship` each app from its
repository. Images are rebuilt from commits, never restored. For the tunnel either restore
`/etc/cloudflared` (the same tunnel, now served from the new box) or create a new one.

**A backup you have never restored is a hope.** Once, restore one app into a scratch name and look at it.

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
