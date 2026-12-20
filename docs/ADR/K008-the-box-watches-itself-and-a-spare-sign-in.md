# K008: The box watches itself, refuses what cannot be undone, and keeps a spare sign-in

Date: 2026-12-20. Status: accepted.

## Context
The console this kit is made from had grown six things the kit did not carry, each from something
that went wrong there:
- its one disk was being written at three times the rate anyone knew, and nothing said so;
- a kernel panic left the machine sitting until someone came to it;
- old kits, finished working copies and docker layers filled the disk over weeks;
- an agent that can do anything could also end every conversation, or delete the backups, in one line;
- steps spent one small read at a time used a day's usage by the afternoon;
- one Claude account ran out mid-task, and every chat stopped until a person switched it by hand.

The owner, 2026-12-20: "update all of it so I can give the updated copy to a friend".

## Decided
The kit carries all six, made from the same files as the first console (docs/ADR/0022), with this
box's names given by `kit/bringup.sh`:
- **`box-health.sh`**, every 30 minutes (`opsbox-box-health.timer`): the disk's wear and health
  (smartmontools is installed for it), space, how much is written in a day, the newest backup under
  `OPSBOX_BACKUP_DEST` (left out when none is set), failed services, the tunnel, nginx and docker,
  memory (the floor is a tenth of the machine's, so a 2 GB box is not told of itself all day), a
  restart waiting for security updates. A trouble is told once through the console's notifications,
  again after a day, and when it clears.
- **`kernel.panic = 10`** (`/etc/sysctl.d/60-opsbox-panic.conf`): a panic restarts the machine.
- **`box-tidy.sh`**, nightly (`opsbox-box-tidy.timer`): kits older than the last three, chats'
  working copies that are landed and idle, docker layers nothing uses.
- **`operator-guard.py`**, a hook in root's managed settings, run from a root-owned copy, beside the
  action log's: it refuses stopping or killing the console's tmux server, touching the action log,
  deleting under the backups, and formatting a disk. Everything else it lets by; it is not a
  permission system (docs/ADR/0001 stands). The agent's own `~/.claude/settings.json` is not
  guarded here, as the log's hook does not live in it.
- **`step-nudge.py`**, the same way: after three steps in a row that were each one read it says so
  to the agent, and a helper's brief may not send it to read the brief it is already given.
- **`login-switch.sh`**: `sudo opsbox-setup agent another <name>` keeps a second account's token
  beside the one in force. When that one runs out of usage or stops working, the control service
  moves every chat to the next that answers, and back to the first when it is good again. With one
  sign-in, nothing changes.

## Not carried
The first console's watch on its other server, and a fix to one app's database there: neither is
about this kit.

## Proof
A fresh Ubuntu 24.04 machine (2 processors, 4 GB), 2026-12-20: both timers active and a run of each
clean, `kernel.panic = 10`, `box-health.sh status` printed every check, the guard refused
`tmux kill-server` in a real chat and the chat carried on, a spare sign-in was added and listed
without its token being shown. Then a token that does not work was put in force: the next chat was
answered "401 OAuth access token is invalid", the console moved to a sign-in that works by itself,
and the chat answered.

## What the proof found in the installer
- The first ship of the console stopped at a check of the app template that was right: under
  `pipefail`, `curl ... | grep -q` fails when grep leaves before curl has finished writing. The
  template's check and the outbox's now read to the end.
- After that failed ship, `install/40-console.sh` could not be run again: the console's nginx
  routes were written for an app that had no container, and nginx refused them. Routes and the
  checks through them now wait for an app that is deployed.
- On a virtual disk the watch printed "health ?, ?% of its rated life used". A disk that tells
  nothing of itself is passed over.
