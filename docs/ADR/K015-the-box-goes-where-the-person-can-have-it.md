# K015: The box goes where the person can have it

Date: 2026-12-30. Status: accepted. Widens K014's page, which asked for an Ubuntu server.

## Context
The kit asked for a machine with Ubuntu 24.04 that you can reach with SSH. The people it is given to have
a laptop: a Mac, or Windows. "Other systems" told their agent not to attempt it. The upstream owner asked
for a way in which a person's own agent builds the box according to what they have.

## Decided
- **The box stays one thing, Ubuntu 24.04 with systemd, and only its place changes.** Porting the install to
  macOS or to each Linux would mean a kit for each, none of them proven.
- **`install/place.sh` finds the place.** It looks at the computer the person sits at and says what fits:
  a sealed virtual machine inside it (`vm`), another machine over SSH (`ssh`), or this machine (`here`). It
  asks nothing itself: the agent asks the person one question, whether the apps must be up while that
  computer sleeps ([WHERE.md](../WHERE.md)).
- **`install/on-box '<command>'` runs every step on the box**, wherever it is, so INSTALL.md stays one page.
  With nothing after it, it is the person's own way in, and where they type a token or a password.
- **The sealed machine is Lima's**, from its release by sha256 (K010), into the person's own folder. It
  shares no folder, is given no keys, and **opens none of its ports on the computer**. Lima's default
  forwards every port the machine listens on to the computer's own 127.0.0.1. That would put the service
  holding the Claude sign-in (K013) and the console's two host services within reach of every program and
  account on the laptop, past the firewall rule that closes them on the box.
- **On Windows the first choice is the same sealed machine, inside WSL.** The kit straight in WSL works
  without that but is no wall: root there can open the computer's drives. The agent says so before it is
  chosen.
- The kit travels to the box as a git bundle, with its settings, so changes the
  agent makes for this computer reach the box as commits, and the box reads later releases itself.
- The first step (`install/start.sh`, K016) asks for `sudo` without a password only where the box may be that machine or WSL: not on a
  Mac, and not on a Linux with a desktop.

## Costs
- A laptop's box is offline while the laptop sleeps. The page, the prompt and `place.sh` all say it.
- Three more things to keep current: Lima, Ubuntu's image, and a page of advice about systems that change.
- What could be proven without a Mac or a Windows computer is in WHERE.md, and so is what could not.

## Turned down
- Docker on the laptop: the box runs its own Docker, systemd and firewall, and a container that may do that
  is no wall.
- Multipass, UTM, VirtualBox or Hyper-V as the way: each is an installer to click through, or is missing
  on some of the four systems. An agent whose person already uses one may use it, then `place.sh ssh`.
