# Install, as the agent runs it

This file is written for the agent doing the install. The person's side is [HUMAN-STEPS.md](HUMAN-STEPS.md).

**How to work.** Every script in `install/` is idempotent: run it again after fixing whatever stopped
it. Each prints `==>` for a stage, `HUMAN STEP:` where a person is needed, `WARN:` for something to tell
the person, `FATAL:` and a non-zero exit when it could not do its job. Read the output; do not pipe it
away. When a step fails, find the cause. Do not edit a script to get past its own check without saying
so. Settings live in `/etc/opsbox/opsbox.env` (commented; `install/opsbox.env.example` is the template):
change a setting there and re-run the step that reads it.

## Where

First the box needs a place: `bash install/place.sh`, and [WHERE.md](WHERE.md). After that, **every command
on this page runs on the box**, as `install/on-box '<command>'`, whether the box is this machine, a sealed
one inside this computer, or a server elsewhere.

## Which agent

The console on the box drives Claude, Gemini or ChatGPT. Use the one the person pays for, which is almost always the one
you are; ask if they have said anything that points elsewhere. Pass it to step 1 as `--agent claude`, `--agent gemini` or
`--agent chatgpt` (without it, Claude). From there every script follows it: the program, the sign-in, the models, the checks.
It can be changed later in one command ([RUNBOOK](RUNBOOK.md#changing-agent-claude-gemini-or-chatgpt)). If your own tools ask
before each command or run in a sandbox, tell the person which commands need the network and `sudo`, and ask for those.

## The order

You need `sudo` that asks for no password: a command you run has no terminal to type one in. On a
server or in WSL `install/start.sh` asked the person for it (`/etc/sudoers.d/opsbox-install`), and they may have said no. If `00-preflight.sh` says it is
not so, have the person run this in their own terminal on the box, and remove the file when the install is done:
`echo "$(id -un) ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/opsbox-install`

| | Command | What it does | Needs a person |
|---|---|---|---|
| 0 | `bash install/place.sh`, then `vm`, `ssh` or `here` | finds the box a place and puts the kit there; ends with `00-preflight.sh`, which reads the box and changes nothing | which place |
| 1 | `sudo install/10-base.sh --domain D --operator NAME --agent A` (`claude`, `gemini` or `chatgpt`) | settings file, packages, Docker, dokku, firewall, `/srv/git`, the `opsbox-*` commands | no |
| 2 | `sudo install/20-tunnel.sh install` · `login` · `create` | cloudflared, the tunnel, the `*.D` record, the service, a check of the public name | `login` (step 2) |
| 3 | `sudo install/30-agent.sh install` · `sign-in` · `verify` | the agent's own program at its pinned version, its sign-in, its sandbox allowed on Ubuntu, one real question | `sign-in` (step 3) |
| 4 | `sudo install/40-console.sh` · `password` | the agent account and host services, the repository as the agent's own, the console app built, checked and shipped | `password` (step 4) |
| 5 | `sudo install/50-extras.sh` | the canary, notifications, the nightly backup's schedule | no |
| | `sudo opsbox-backup setup` | the backup: a place, the recovery key, the first copy and a practice restore | all of it (step 7) |
| 6 | `sudo opsbox-doctor --live` | everything, in plain words | reading it |

Steps 2 and 3 do not depend on each other, and step 4 does not depend on step 2: without a tunnel the
console is built, shipped and checked against nginx on the box, and `20-tunnel.sh verify` later proves
the public path and switches deploys to checking it too (`OPSBOX_TUNNEL=1`). So when the person is slow
to do a human step, carry on with everything that does not need it, then come back.

A sensible run: 0, report and agree the plan → 1 → `20 install` and `30 install` → ask for human steps
2 and 3 together → `20 create`, `30 verify` → 4 → human step 4 → 5 → doctor → the person signs in, sets
up the second step (human step 5) → the first chat (below) → the person sets up the backup (human step 7).

The person runs `opsbox-backup setup` in their own terminal: it shows the recovery key, which belongs in
no chat. You can check it afterwards with `sudo opsbox-doctor`.

## Decisions to make from the preflight

- **Domain.** `--domain` is the name apps live under: `example.com` gives `ops.example.com` and
  `<app>.example.com`. Check its nameservers are Cloudflare's (`dig +short NS example.com` shows
  `*.ns.cloudflare.com`); if not, human step 1 comes first, but the install can proceed meanwhile.
  A name two levels down (`lab.example.com`) will fail TLS on the free plan: say so before using one.
- **Operator name.** `--operator` is what the person types to sign in: lowercase letters and digits.
- **Memory.** `10-base.sh` sets how many chats run at once and their memory ceiling from the machine's
  memory. Under 4 GB, tell the person it will be tight: one or two chats and small apps.
- **Firewall.** By default ufw is turned on allowing SSH only (the tunnel needs nothing inbound). On a
  cloud VPS with its own firewall, or a machine whose SSH you reach in an unusual way, confirm before
  running: a wrong guess locks the person out. `--firewall none` leaves it alone; `--ssh-from CIDR`
  narrows it; `--lan-cidr` also opens port 80 to the local network.
- **Model.** Each agent has a default, and a second that stands in while the first one's allowance is spent
  (`OPSBOX_MODEL`, `OPSBOX_FALLBACK_MODEL`; empty means the default): Claude `claude-fable-5-2` and `claude-opus-5-6`, Gemini
  `gemini-4-neon-high` and `gemini-4-hydrogen-high`, ChatGPT `gpt-6.3-astra` and `gpt-6.2-sol`. Google's free and Plus plans do not
  include Neon: set `OPSBOX_MODEL=gemini-4-hydrogen-high` there. `30-agent.sh verify` proves the subscription can use it. If the
  plan does not include it, verify says so and names the line to set; set it before the console goes in.
- **Permission mode.** Human step 6. Leave the default unless the person chooses otherwise.

## A machine that is already in use

Anything under "already here" in the preflight is somebody's working setup. Show it to the person and
agree before changing it. What each case means:

- **dokku is already installed.** `10-base.sh` keeps it and only sets the global domain if none matches.
  Check the existing apps' domains first (`sudo dokku domains:report --all`): setting the global domain
  does not rename existing apps, but confirm with the person. Pass `--skip-dokku` to leave dokku alone
  entirely and set the domain by hand.
- **Something else listens on port 80 or 443** (Apache, Caddy, another nginx, a container publishing
  the port). `10-base.sh` refuses to install dokku. Options, in order of preference: move that service
  behind dokku as an app; move it to another port and let dokku's nginx have 80; or use a different
  machine. Do not stop someone's web server to make room without them saying so.
- **Docker is already installed.** dokku's installer uses the existing Docker. Existing containers keep
  running. Containers that publish port 80 or 443 are the case above.
- **A cloudflared tunnel already runs.** Do not create a second one and do not overwrite
  `/etc/cloudflared/config.yml` blind (the script keeps a dated copy, but the running tunnel may be
  configured in the dashboard instead). Add the box's names to the existing tunnel: a `*.D` hostname
  (or one per app) pointing at `http://127.0.0.1:80`, placed after any more specific hostnames, then
  `sudo install/20-tunnel.sh verify`.
- **`/etc/opsbox/opsbox.env` exists.** A previous install. The scripts keep it; read it, and run the
  doctor to see what state it is in before doing anything else.
- **A previous login of Claude Code, Antigravity or Codex under the person's own account** is separate from the
  box's agent and is not touched.

## An image for many machines

`sudo install/10-base.sh --image` installs what every machine shares (packages, Docker, dokku, the
`opsbox-*` commands) with no domain and no settings file, for a disk image to be made from;
`install/50-extras.sh --image --browser` adds the browser image. Each machine made from it then runs
`sudo install/10-base.sh --domain D --operator NAME --agent A`, which writes its settings, gives dokku its domain
(until then dokku's name is `box.invalid`) and turns the firewall on, and the steps after it as usual.
`--image` takes no settings and refuses a machine that already has `/etc/opsbox/opsbox.env`.

## Other systems

The scripts run on Ubuntu 24.04 with systemd, and that is what the box is wherever it lives:
[WHERE.md](WHERE.md) says how to have one inside a Mac, a Windows computer or another Linux, and what to
check before installing on another Debian or Ubuntu directly. What they assume, so you can judge: apt,
systemd units, dokku's Debian package (which brings Docker and nginx), ufw, iptables, tmux 3.4, and
Python 3.12 with `python3-websockets` 10.x and `python3-cryptography` from the distribution.

If you adapt a script, keep the adaptation in the person's copy of the repository with a commit that
says what and why, so the console's agent inherits it.

## The first chat

When the doctor shows nothing wrong, the person signs in at `https://ops.D` and sets up the second
step. Then have them type, in the console:

> Start a small app called hello from the template and put it live. Tell me the build stamp its live
> page serves and how you checked.

The agent there should run `opsbox-app-new hello`, `opsbox-app-deploy`, check the live page and say so.
`https://hello.D` answering in the person's browser is the whole system working: tunnel, wildcard DNS,
dokku, the ship pipeline, the console and the subscription.

## Proving an install without a subscription

`tools/check-agents.sh` runs Google's and OpenAI's real programs against stand-in servers, in a container. For Claude, on a **test machine only**, `tools/test_installed_box.py` signs in through nginx like a browser and
drives a chat against a stand-in for the CLI (`tools/fake_claude.sh`), so the whole path can be proven
before a token exists. Its header says how. It replaces the CLI the console starts and restarts the
conversation holder, so never run it on a box someone is using.

## If you have to stop half way

Everything installed so far keeps working and every script picks up where it left off. Tell the person
which step is next and what it is waiting for. `sudo opsbox-doctor` shows the same thing at any time.

## Taking it out

`sudo opsbox-uninstall` says what it would remove and what it would leave, and changes nothing;
`sudo opsbox-uninstall --remove` does it, after you type the machine's name. Your other apps, their
data, `/srv/git`, dokku and your backups are left alone. What a box cannot do for you, it lists:
end the agent's sign-in at its maker (it prints where), delete the tunnel and the `*` record in Cloudflare, and revoke
any key you saved on the Keys page at the service that issued it.
