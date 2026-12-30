# K010: Every download by its own sha256, the browser by its digest, and an install for an image

Date: 2026-12-23. Status: accepted.

## Context
The install took what it downloaded by version or by name, and a file changed upstream went in unseen:
- Node.js from NodeSource's setup script, piped to a root shell;
- the claude CLI by `npm install -g @anthropic-ai/claude-code@<version>`, from the registry as it answered;
- cloudflared from Cloudflare's package repository at whatever version it held that day;
- dokku from its `bootstrap.sh`, which itself runs get.docker.com's script and takes dokku's signing key
  from the web;
- the console's and the template's images from `python:3.12-slim` by tag, and their Python packages by
  name (`pip install -r requirements.txt`);
- the browser every page tool uses from Playwright 1.49's image by tag (late 2024), with
  `pip install playwright==1.49.0` on top.

The product plan asks for downloads pinned by hash and a current browser by digest (R-28, SEC-07: build
plan B1 and B23), and for the part of the install every machine shares to run with no domain, so a disk
image can be made from it (B2).

## Decided
- **`install/pins.lock`** names everything the install downloads: name, version, the sha256 of the file
  itself, the address, and for an image the day it was made. A package from a repository whose signing
  key is itself a pinned file says `apt` instead of a sum (dokku).
- **`fetch_pinned NAME FILE`** (`install/pins.sh`, read through `install/lib.sh`) is how the install
  downloads a file. It downloads beside the target, checks the sha256, and only then moves the file into
  place. A file one byte different is refused with both sums, and nothing of it is left; a name with no
  sum is never downloaded.
- **Node.js** 22.24.0 is the official tarball, into `/usr/local`; one already there of the same major
  version or newer is kept, since the CLI's package asks for 22 or later. **The claude CLI** 2.1.322 is the
  npm wrapper and the package holding its program for this machine, both checked and installed
  `--offline` from those two files at `/usr/bin/claude`, which is where the launcher, `kit/bringup.sh`
  and `opsbox-doctor` look. `OPSBOX_CLAUDE_VERSION` is no longer read. **cloudflared** 2026.12.2 is the
  .deb, checked and installed by apt, and never downgraded.
- **Docker and dokku** come from their own signed apt repositories, with both signing keys pinned files.
  dokku's `bootstrap.sh` is no longer run. `10-base.sh` does what it did: Ubuntu's universe component,
  Docker CE when there is no docker, and the same fallback for a release dokku does not publish for.
  dokku is held at 0.38.17. Docker CE is the newest in Docker's repository, as get.docker.com installed it.
- **herokuish is left out** (`herokuish-` on the apt line; dokku's other suggested packages stay). It
  pulls a 1 GB build image by its tag, and every app here builds from its own Dockerfile.
- **Images by digest**: `python:3.12-slim@sha256:…` in the console's and the template's Dockerfiles,
  `mcr.microsoft.com/playwright/python:v1.66.1-noble@sha256:…` for the browser.
- **Python packages by hash.** A `requirements.lock` sits beside each `requirements.txt`, written by
  `opsbox-pin-requirements`. It resolves the list in the pinned image, downloads every Linux wheel for
  x86_64 and aarch64, reads each wheel's sha256 and holds it against PyPI's. The Dockerfiles install
  with `--require-hashes --only-binary=:all:` from the lock alone. A build stops when
  `requirements.txt` has changed since its lock was made, and says how to make it again.
- **The browser image** is built from `install/browser.Dockerfile` and its lock, and is named after a
  hash of both (`opsbox-pagecheck:<version>-<12 hex>`). It is built by one function, `browser_image`,
  which `50-extras.sh --browser` and every tool that opens a page use: `opsbox-shot`,
  `opsbox-site-capture`, `opsbox-site-compare` and `opsbox-try`. Its confinement is as it was: nobody, no
  capabilities, no way to gain any, limits on memory and processes. `opsbox-site-capture` now writes into
  its manifest what the browser ran as and which browser it was, and the test holds it to that.
- **A browser more than 90 days old** fails `tools/test_pins.sh --release`, which also checks the made date
  against the image's own. Without `--release` it warns.
- **`10-base.sh --image`** installs everything machines share, with no domain and no settings file.
  dokku's name is `box.invalid` until then, and the firewall waits. The later run with `--domain` on each
  machine writes the settings, gives dokku the domain and turns the firewall on. `--image` refuses
  settings, and refuses a machine that already has them. `50-extras.sh --image` builds only the browser.
- **Checks**: `tools/test_pins.sh`, which check-console now runs; the browser's run record and image
  base in `tools/test_site_tools.sh`; a requirements list that has moved past its lock in
  `tools/test_template.sh`. Each fails on the tree before this change.

## What it costs
- **Nothing moves by itself.** A new Node, claude CLI, cloudflared, base image, browser or Python package
  is a deliberate edit (`docs/RUNBOOK.md`, "Moving a pin"), and an upstream security fix waits for one.
  Before, only the claude CLI stood still.
- **A browser chore at least every 90 days**, since a release refuses an older browser. The new image is
  3.85 GB. A box keeps its old 1.49 image (3.7 GB) until someone removes it.
- **Apps made from the template**: adding a package means running `opsbox-pin-requirements` (the build
  says so). A package with no wheel for both architectures cannot be locked as it is.
- **No buildpack apps**: an app without a Dockerfile does not build on a box installed this way.
- **Signed repositories are trusted by their signatures, not by our sums.** That covers apt packages from
  Ubuntu, Docker (newest at install) and dokku's repository. A poisoned file at the pinned sum is still
  poisoned: a pin is the maker's file as it was on the day it was read (`THIRD-PARTY.md`).
- **Boxes already installed** change only when `10-base.sh` and `30-agent.sh` run again. Each kit
  install brings the new `install/` folder. The `opsbox-*` commands in `/usr/local/bin`, including the
  page tools' browser, are renewed only by `10-base.sh`.
- **Not proven here.** Proven in throwaway Ubuntu 24.04 containers:
  - `30-agent.sh install` from nothing, and a second run that does nothing;
  - `20-tunnel.sh install`;
  - `10-base.sh --image --skip-dokku`, then its `--domain` run;
  - an apt simulation of Docker and dokku from the pinned keys, with herokuish absent.

  Still to prove: dokku's real install, `--image` with dokku on a real machine, and arm64, whose pins
  were read but never run. These wait for the fresh-machine proof.
