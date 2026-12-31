# Where the box lives

The box is an Ubuntu 24.04 machine. It does not have to be a machine you own a second of: it can be a
sealed one inside your laptop, a spare PC in a cupboard, or one you rent. This page is for the agent
doing the install; the person's part is a sentence or two of it, said by the agent.

    bash install/place.sh        looks at the computer you are on, changes nothing, says what fits

| The person has | Where the box goes | Command | Proven |
|---|---|---|---|
| A Mac (Apple chip or Intel, macOS 13.5 or newer, 8 GB or more) | a sealed Ubuntu machine inside it | `bash install/place.sh vm` | not on a real one ([below](#what-was-proven)) |
| A Linux laptop or desktop, any distribution | the same | `bash install/place.sh vm` | yes |
| Windows 11 with 16 GB or more | the same, made from inside Windows' own Ubuntu (WSL) | `bash install/place.sh vm`, then `awake` | not on a real one |
| Windows 10, or a small Windows laptop | another machine; or, with its cost said, straight into WSL | `ssh`, or `here` | not on a real one |
| A spare PC or a server with Ubuntu 24.04, and they are signed in to it | that machine | `bash install/place.sh here` | yes |
| A spare PC, a mini PC, a Raspberry Pi 5 or a server elsewhere in the house | that machine, over SSH | `bash install/place.sh ssh user@host` | yes; ARM in parts ([below](#what-was-proven)) |
| Nothing that stays on | a rented Ubuntu 24.04 server, 4 GB or more | `bash install/place.sh ssh root@address` | yes |

## Choosing

Run `place.sh`, read what it recommends, and ask **one** question, with your recommendation in it:
does anyone but you need to reach these apps while this computer is asleep?

- **No** (their own tools, trying it out): the computer they have. Say plainly that the console and
  every app are offline while it sleeps or is off, and come back when it wakes.
- **Yes** (a business site, a sign-up sheet, alerts at 7 in the morning): a machine that stays on. A
  spare PC costs nothing; a rented server with 4 GB is a few dollars a month. Renting is theirs to do:
  tell them to choose Ubuntu 24.04 and to give it their SSH key, and take it from the address.

It can move later. A box is its repositories, its apps' data and one settings folder:
[RUNBOOK.md](RUNBOOK.md), "Backups and restoring", says how to rebuild it on another machine under the
same names. So starting on the laptop is a fair first step, and worth saying.

## Running the install on the box

Once a place is chosen, the kit is on the box in `~/opsbox`, and **every command in
[INSTALL.md](INSTALL.md) is run on the box, not on the person's computer**:

    install/on-box 'sudo install/10-base.sh --domain example.com --operator sam'

- The two steps that take a secret are typed by the person in **a second terminal window on their own
  computer**: `~/opsbox/install/on-box 'sudo install/30-agent.sh token'` and
  `~/opsbox/install/on-box 'sudo install/40-console.sh password'`. Never in the chat, never as `! `.
- `install/on-box` with nothing after it opens a terminal on the box. The person keeps that way in.
- To change a script for this machine, change it here, commit it with what and why, and
  `install/on-box --send`. The box's copy moves to your commit, and the console's agent inherits it.
- Where the box is this machine itself, `on-box` just runs the command. Use it all the same.

## What each place is

**A sealed machine (`vm`).** [Lima](https://lima-vm.io) makes it, from a download checked by its
sha256, into `~/.opsbox`: nothing is installed on a Mac, and on Linux only `qemu` is. It takes half the
computer's processors and memory, at most 4 and 8 GB, and disk only as it fills (`--cpus`, `--memory`,
`--disk` change that). Three things keep it sealed, and none is to be loosened: no folder of the
computer is inside it, none of its ports is opened on the computer, and none of the person's keys goes
in. It does reach the internet and the home network, as any computer in the house does. It starts by
itself with the computer (on a Mac, when somebody signs in). `~/.opsbox/lima-*/bin/limactl` with
`stop opsbox`, `start opsbox` or `delete opsbox` switches it off, on, or removes it with all that is in it.

*Keeping a Mac awake* is the person's choice: System Settings, Battery (or Energy), "Prevent automatic
sleeping when the display is off", with the power adapter in. A closed lid still sleeps.

**Windows.** The kit needs Linux, and Windows has one: in PowerShell, `wsl --install -d Ubuntu-24.04`,
restart if it asks, open **Ubuntu** from Start and choose a name and a password. Everything after that
happens in that Ubuntu window, the first two lines of the README included.

- *Sealed machine inside it (the one to want).* Windows 11 lends WSL its virtualisation, so `vm` works
  there as on Linux. WSL gets half the computer's memory; if `place.sh` says that is too little, put
  `memory=10GB` under `[wsl2]` in `%UserProfile%\.wslconfig` and run `wsl --shutdown`.
- *Straight into WSL (`here`).* It works without that, and it is **no wall**: the agent has root there,
  and root in WSL can open the computer's own drives. Say that in those words and let the person decide.
  Every WSL distribution also shares one network, so the box's firewall reaches the others and Docker
  Desktop. If they go ahead, give it a distribution of its own, and in `/etc/wsl.conf` put
  `enabled=false` under both `[automount]` and `[interop]` as the last step: it is tidiness, not a wall.
- *Staying on.* Windows stops WSL when no window holds it. `bash install/place.sh awake` has Windows
  start it at every sign-in and hold it (one entry under the person's own Run key, and it prints how to
  take it out). Run it before switching interop off.

**Another machine (`ssh`).** It needs Ubuntu 24.04 and an account with `sudo`, or root. If this computer
cannot sign in yet, the script says what the person types, once. The first install step turns on the
machine's firewall with SSH left open; a rented server's own firewall in its dashboard needs SSH in and
nothing else.

**This machine (`here`).** For somebody signed in on the machine the box will be. If it already runs
things, read [INSTALL.md](INSTALL.md), "A machine that is already in use": a sealed machine beside them
(`vm`) is often the simpler answer, since nothing there has to move.

## Another Linux

- **It can run a sealed machine** (Fedora, Arch, an older Ubuntu, a NAS with KVM): use `vm`. The box is
  then the Ubuntu 24.04 this was proven on, and there is nothing to adapt.
- **Debian 12 or Ubuntu 22.04, directly:** likely to work, unproven. Check `python3-websockets` is 10.x
  or 11.x (the terminal bridge uses the older server API) and tmux is 3.2 or newer, and run
  `tools/check-console.sh` after step 3: it proves the kit against the tmux and Python that are there.
- **No apt or no systemd:** not directly. `vm`, or another machine.

## When it does not fit

You are the one who can see this computer. If a step here does not suit it, find what does and keep to
what the box needs: Ubuntu 24.04 with systemd, 4 GB of memory, 25 GB of disk, outbound internet, a way in
for you, and a wall between it and the person's own files. Any virtual machine program they already use
(UTM, VMware, Hyper-V, Proxmox) can make one; give it no shared folders, then `place.sh ssh` it. Tell the
person what you are doing differently before you do it. If a download is gone or refused, take the
maker's current one, check it against the maker's own published sums, and move its line in
`install/pins.lock` ([RUNBOOK.md](RUNBOOK.md), "Moving a pin").

## What was proven

December 2026. Each line says what was done, so you know what is new ground on the computer you are on.

- **A sealed machine on a Linux laptop** (x86_64), made by an ordinary account with no `sudo`. The whole
  install ran through `on-box` and the doctor found nothing wrong. From the laptop itself, none of the
  box's ports answered. After the laptop's account was ended and started again the machine came up by
  itself, and the doctor was clean about two minutes later. A later version then reached it with
  `on-box --send`, and `install/40-console.sh` put it in.
- **Over SSH**, to a machine signed in to as root, as a rented one is: the kit and its settings
  arrived and the preflight ran. A sign-in that was refused printed what the person should type.
- **ARM** (what an Apple-chip Mac's machine and a Raspberry Pi are), in an emulated Ubuntu machine, over
  the SSH route: Docker, dokku, the tunnel's program, Node, Claude Code and the console's own services
  installed from the pinned downloads and ran. The image of the console's app built and answered its
  checks, but for one with a stopwatch in it: the emulation is some thirty times slower than a real machine.
  The same thing stopped the installer in its last step, so that step was not carried to its end, and a
  new app was not run there.
- **Google's and OpenAI's programs on ARM** were unpacked and started (`--version`) under emulation, and nothing more was done
  with them there. On x86_64 the whole install ran with each ([README](../README.md#what-was-tested)).
- **A Mac's own shell tools:** every script that runs on the person's computer was run under bash 3.2, the
  version macOS has, `install/start.sh` with it.
- **New ground:** a real Mac, and a real Windows computer (`awake` with it). The settings for both are
  written from Lima's and Microsoft's own documents. If you are on one, check each result as you go and
  tell the person they are early.

