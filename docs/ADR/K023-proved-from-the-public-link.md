# K023: A release is proved the way a stranger meets it

Date: 2026-12-31. Status: accepted.

## Context
The checks looked at the files. What a person gets is a new computer, a public link, three makers' programs that change
by themselves, and a restart after a power cut. Those were tried by hand, sometimes.

## Decided
- **A rig** (`tools/rig/rig`) makes a new Ubuntu machine, takes the kit from the public link, installs it as the documents say,
  signs in at the console with a second step, talks to the agent, stops it, meets a spent limit, makes an app, restarts the
  computer and looks again. It does this for Claude, Gemini and ChatGPT, fresh and as an update from the release before. The
  makers' own programs run; stand-in servers answer them, so it needs no account.
- **Every release and every night.** The maker's box runs all six after a release and again each night, and tells its owner
  of a failure that comes twice.
- **The same five requests to each agent** (`tools/five-apps/five-apps`), on a real plan, with pictures of every app side by side.
  It is run when the brief, the template or an agent's version changes. No sign-in goes into the test machine: its requests
  leave through a relay on the computer that holds one.
- **What an app adds is pinned too.** The database add-ons and their images are held to a version and a digest
  (`install/pins.lock`), as everything else is ([K010](K010-every-download-by-its-own-sha256.md)).
- **nginx listens on this computer only** where the kit put nginx there, since the tunnel comes from inside. `--lan-cidr` opens
  it to a home network. An nginx that was there first keeps its own settings.
- **A licence that says what may be done.** The kit is under the Functional Source License (`LICENSE.md`): anyone may use, change
  and share it for anything except selling a competing product, and each version becomes Apache 2.0 after two years. The app template is
  under MIT-0, so the apps a person makes are theirs alone.
- **A way to say something is wrong.** `opsbox-doctor --report` prints what a maker needs to know, with names, addresses and
  keys left out, ready to paste into an issue.

## Consequences
- A rig run needs a Linux computer with `/dev/kvm`, about 7 GB of memory and 15 minutes a machine.
- A Mac or a Windows computer cannot be made this way; `tools/test_place.sh` covers what it can of theirs.
- What an agent says to a real request is judged by a person looking at pictures. No number stands for it.
