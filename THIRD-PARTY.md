# Third-party notices

This kit carries a few files that are other people's work, and its installers put other people's
software on the box. Each is named here with the licence it comes under, and the full texts are in
the `licenses/` folder. On a box, the console shows this page and those texts to anyone who uses it:
**Notices and licences** in its menu, at `/notices/`.

A release is held to this page (`tools/check_third_party.py`, docs/ADR/K011). It fails when the kit
carries a file this page does not list, when a listed file has changed, when an installer or an image
pins a version this page does not name, when this page names a version the kit no longer pins, or when
a licence text named here is missing.

## Carried in the kit

| File | What it is | Licence | Full text |
|---|---|---|---|
| `console/studio/static/studio/xterm/xterm.js` | xterm.js 5.5.0 (`@xterm/xterm`), its `lib/xterm.js` with the source-map comment taken out | MIT. Copyright (c) 2017-2019, The xterm.js authors; Copyright (c) 2014-2016, SourceLair Private Company; Copyright (c) 2012-2013, Christopher Jeffrey | [`licenses/xterm.js.txt`](licenses/xterm.js.txt) |
| `console/studio/static/studio/xterm/xterm.css` | xterm.js 5.5.0, its `css/xterm.css` as published | MIT, as above | [`licenses/xterm.js.txt`](licenses/xterm.js.txt) |
| `console/studio/static/studio/xterm/addon-fit.js` | `@xterm/addon-fit` 0.10.0, its `lib/addon-fit.js` with the source-map comment taken out | MIT. Copyright (c) 2019, The xterm.js authors | [`licenses/xterm-addon-fit.txt`](licenses/xterm-addon-fit.txt) |
| `console/studio/static/studio/vendor/marked.min.js` | marked 12.0.2, its `marked.min.js` as published | MIT. Copyright (c) 2018+, MarkedJS; Copyright (c) 2011-2018, Christopher Jeffrey. The same file carries the licence of the original Markdown | [`licenses/marked.md`](licenses/marked.md) |
| `console/studio/static/studio/vendor/purify.min.js` | DOMPurify 3.1.6, its `dist/purify.min.js` with the source-map comment taken out | Apache-2.0. DOMPurify is offered under the Apache License 2.0 or the Mozilla Public License 2.0, and the kit takes the Apache License. Copyright 2024 Dr.-Ing. Mario Heiderich, Cure53 | [`licenses/dompurify.txt`](licenses/dompurify.txt) (both licences) |
| `console/studio/static/studio/fonts/inter.woff2` | Inter 4.001, Latin characters only | SIL Open Font License 1.1. Copyright 2016 The Inter Project Authors (https://github.com/rsms/inter) | [`licenses/OFL-inter.txt`](licenses/OFL-inter.txt) |
| `console/studio/static/studio/fonts/playfair.woff2` | Playfair Display 1.203, Latin characters only | SIL Open Font License 1.1. Copyright 2017 The Playfair Display Project Authors (https://github.com/clauseggers/Playfair-Display), with Reserved Font Name "Playfair Display" | [`licenses/OFL-playfair-display.txt`](licenses/OFL-playfair-display.txt) |
| `console/studio/static/studio/fonts/playfair-italic.woff2` | Playfair Display 1.203 italic, Latin characters only | As above | [`licenses/OFL-playfair-display.txt`](licenses/OFL-playfair-display.txt) |
| `template/app/app/static/app/fonts/inter.woff2` | Inter 4.001, in every app made from the template | SIL Open Font License 1.1. Copyright 2016 The Inter Project Authors (https://github.com/rsms/inter) | [`licenses/OFL-inter.txt`](licenses/OFL-inter.txt); each app also carries its licence beside its fonts |
| `template/app/app/static/app/fonts/fraunces.woff2` | Fraunces 1.000 | SIL Open Font License 1.1. Copyright 2020 The Fraunces Project Authors (github.com/undercasetype/Fraunces) | [`licenses/OFL-fraunces.txt`](licenses/OFL-fraunces.txt) |
| `template/app/app/static/app/fonts/fraunces-italic.woff2` | Fraunces 1.000 italic | As above | [`licenses/OFL-fraunces.txt`](licenses/OFL-fraunces.txt) |
| `template/app/app/static/app/fonts/bricolage.woff2` | Bricolage Grotesque 1.001 | SIL Open Font License 1.1. Copyright 2022 The Bricolage Grotesque Project Authors (https://github.com/ateliertriay/bricolage) | [`licenses/OFL-bricolage-grotesque.txt`](licenses/OFL-bricolage-grotesque.txt) |

## Installed on the box, and not part of this repository

The installers fetch these from those who publish them. The versions taken, with the sha256 of each
file or the digest of each image, are in `install/pins.lock` and the `requirements.lock` files, and each
is named below as that file names it (a line of `install/pins.lock` as its name and version): what is
trusted is the maker's file as it was on the day it was pinned (K010). What apt installs is checked
against the signing key of the repository it comes from: dokku's version is held, and Docker's packages
are the newest in Docker's repository when the box is installed.

| What | Where from, and the version the kit asks for | Licence | Full text |
|---|---|---|---|
| Claude Code | npm's `@anthropic-ai/claude-code` and the package holding its program for the machine, the files `claude-code 2.1.358`, `claude-code-amd64 2.1.358` and `claude-code-arm64 2.1.358` (`install/30-agent.sh`), installed as Anthropic publishes them, on a box whose agent is Claude. `opsbox-claude-verify` compares the installed program with the checksum Anthropic publishes for that version | Anthropic's own: "© Anthropic PBC. All rights reserved. Use is subject to the Legal Agreements outlined here: https://code.claude.com/docs/en/legal-and-compliance." It runs under the box owner's own Anthropic account | [`licenses/claude-code.md`](licenses/claude-code.md) |
| Antigravity CLI | Google's own archives, `agy-amd64 1.6.7` and `agy-arm64 1.6.7` (`install/30-agent.sh`), installed as Google publishes them, on a box whose agent is Gemini. The console talks to it over the Agent Client Protocol, which Google's terms name as a permitted way to put another interface in front of it | Google's own: the Google Terms of Service and the Google Antigravity Additional Terms of Service, https://antigravity.google/terms. It runs under the box owner's own Google account | [`licenses/antigravity-cli.md`](licenses/antigravity-cli.md) |
| Codex CLI | OpenAI's own packages from its releases on GitHub, `codex-amd64 0.180.0` and `codex-arm64 0.180.0` (`install/30-agent.sh`), installed as OpenAI publishes them, on a box whose agent is ChatGPT. The package also holds ripgrep, bubblewrap and a voice helper (unused here), whose notices are in its own folder under `/opt/opsbox-agents`. The console talks to it over its app server, the interface OpenAI documents for that | Apache-2.0. Copyright 2025 OpenAI. It runs under the box owner's own ChatGPT account | [`licenses/codex.txt`](licenses/codex.txt) and [`licenses/codex-NOTICE.txt`](licenses/codex-NOTICE.txt) |
| dokku | `dokku 0.38.34` from dokku's package repository, trusted by its signing key (`dokku-apt-key 0027A6FCE4DEB304104D2D13F1FF6851288B3315`), with the packages it depends on and recommends, among them nginx and dokku's own helpers (sshcommand, plugn, gliderlabs-sigil, dokku-update, dokku-event-listener). herokuish, which it also recommends, is left out (`install/10-base.sh`) | MIT. Copyright (C) 2014 Jeff Lindsay | [`licenses/dokku.txt`](licenses/dokku.txt) |
| dokku's database add-ons | on a box where an app asked for a database: `dokku-postgres 2.8.1` and `dokku-redis 2.8.1` from dokku's repositories, each at its pinned commit, and the helper program they share, `dokku-datastore-amd64 v0.16.1` and `dokku-datastore-arm64 v0.16.1` (`bin/opsbox-app-deploy`) | MIT. Copyright (C) 2020 and 2025 Jose Diaz-Gonzalez | [`licenses/dokku-databases.txt`](licenses/dokku-databases.txt), [`licenses/dokku-datastore.txt`](licenses/dokku-datastore.txt) |
| PostgreSQL | the `postgres` image by its pinned digest, `image-postgres 19.0`, for an app that asked for it | the PostgreSQL Licence. The image also carries Debian's packages, each with its licence inside it | [`licenses/postgres.txt`](licenses/postgres.txt) |
| Redis | the `redis` image by its pinned digest, `image-redis 8.12.2`, for an app that asked for it | AGPL-3.0, one of the three licences Redis offers | [`licenses/redis.txt`](licenses/redis.txt) (all three) |
| BusyBox | the `busybox` image by its pinned digest, `image-busybox 1.37.0-uclibc`, which dokku's database add-ons use | GPL-2.0 | [`licenses/busybox.txt`](licenses/busybox.txt) |
| docker-wait | dokku's `dokku/wait` image by its pinned digest, `image-dokku-wait 0.9.3`, which its database add-ons use to wait for a database to start | its repository (github.com/dokku/docker-wait) names none; it is one short script on Alpine Linux | in the image |
| Docker | `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin` and `docker-compose-plugin` from Docker's package repository, trusted by its signing key (`docker-apt-key 9DC858229FC7DD38854AE2D88D81803C0EBFCD88`), when the box has no Docker (`install/10-base.sh`). They are the newest there, as get.docker.com would install them: on 2026-12-23, Docker Engine and its CLI 29.10.2, containerd 2.4.3 with runc 1.5.3, Buildx 0.39.1 and Compose 5.8.1. The engine's package also carries tini 0.19.0 as `docker-init` | Apache-2.0: each project's licence, and its notice where it has one (Moby, which is the engine, Docker's CLI, containerd, runc, Buildx and Compose). tini is MIT. Each program is built with Go modules that keep their own licences | [`licenses/docker-moby.txt`](licenses/docker-moby.txt), [`licenses/docker-moby-NOTICE.txt`](licenses/docker-moby-NOTICE.txt), [`licenses/docker-cli.txt`](licenses/docker-cli.txt), [`licenses/docker-cli-NOTICE.txt`](licenses/docker-cli-NOTICE.txt), [`licenses/containerd.txt`](licenses/containerd.txt), [`licenses/containerd-NOTICE.txt`](licenses/containerd-NOTICE.txt), [`licenses/runc.txt`](licenses/runc.txt), [`licenses/runc-NOTICE.txt`](licenses/runc-NOTICE.txt), [`licenses/docker-buildx.txt`](licenses/docker-buildx.txt), [`licenses/docker-compose.txt`](licenses/docker-compose.txt), [`licenses/docker-compose-NOTICE.txt`](licenses/docker-compose-NOTICE.txt), [`licenses/tini.txt`](licenses/tini.txt) |
| nginx | Ubuntu's package, which dokku's package depends on | BSD-2-Clause. Copyright (C) 2002-2021 Igor Sysoev; Copyright (C) 2011-2026 Nginx, Inc. | [`licenses/nginx.txt`](licenses/nginx.txt) |
| cloudflared | Cloudflare's own package from its releases on GitHub, the files `cloudflared-amd64 2026.12.2` and `cloudflared-arm64 2026.12.2` (`install/20-tunnel.sh`). A cloudflared already on the box at that version or newer is kept | Apache-2.0 | [`licenses/cloudflared.txt`](licenses/cloudflared.txt) |
| Node.js | nodejs.org's own build, the files `node-amd64 22.24.0` and `node-arm64 22.24.0`, into `/usr/local` for the claude CLI (`install/30-agent.sh`). A Node.js 22 or later already on the box is kept | MIT, with the licences of the code Node.js includes, all in one text | [`licenses/nodejs.txt`](licenses/nodejs.txt) |
| tmux | Ubuntu's `tmux` package | ISC; each source file names its authors | [`licenses/tmux.txt`](licenses/tmux.txt) |
| Lima | the project's own build from its releases on GitHub, the files `lima-macos-arm64 2.3.2`, `lima-macos-amd64 2.3.2`, `lima-linux-arm64 2.3.2` and `lima-linux-amd64 2.3.2` (`install/place.sh`), into the person's own `~/.opsbox`, only when the box is a sealed machine inside their computer. The kit downloads it and does not carry it | Apache-2.0, with the licences of the code it includes | in the download, `share/doc/lima/LICENSE` |
| Ubuntu 24.04 | Canonical's own cloud disk image, `ubuntu-disk-amd64 24.04-20261213` and `ubuntu-disk-arm64 24.04-20261213`, which Lima downloads by that sha256 for the same case | each package under its own licence | on the machine, `/usr/share/doc/<package>/copyright` |
| Python | the `python:3.12-slim` image by its pinned digest, `image-python 3.12-slim` (Python 3.12.16 on the day it was pinned), which the console's image and every app's image start from | Python Software Foundation License Version 2. The image also carries Debian's packages, each with its licence in `/usr/share/doc/<package>/copyright` inside the image | [`licenses/python.txt`](licenses/python.txt) |
| Django | `Django==6.0.3`, in the console and every app | BSD-3-Clause, with Python's licence for the parts taken from Python | [`licenses/django.txt`](licenses/django.txt), [`licenses/django-LICENSE.python.txt`](licenses/django-LICENSE.python.txt) |
| Uvicorn | `uvicorn[standard]==0.52.3`, in the console and every app | BSD-3-Clause. Copyright © 2017-present, Encode OSS Ltd. | [`licenses/uvicorn.md`](licenses/uvicorn.md) |
| WhiteNoise | `whitenoise==6.8.2`, in the console and every app | MIT. Copyright (c) 2013 David Evans | [`licenses/whitenoise.txt`](licenses/whitenoise.txt) |
| Pillow | `pillow==13.0.0`, in every app | MIT-CMU, the licence of the Python Imaging Library | [`licenses/pillow.txt`](licenses/pillow.txt) |
| Playwright | Microsoft's image `mcr.microsoft.com/playwright/python:v1.66.1-noble` by its pinned digest, `image-browser 1.66.1`, with `playwright==1.66.1` (`install/browser.Dockerfile`), for pictures of pages and site captures. The console's own page check (`tools/check_console_page.sh`) still makes its browser from `mcr.microsoft.com/playwright/python:v1.49.0-noble` with `playwright==1.49.0`, by their tags | Apache-2.0, with Microsoft's notice. Playwright's package also carries the licence of the Node.js it bundles, and beside each script it bundles the licences of the code put into it. The image also carries Ubuntu's packages and the browsers Playwright drives, each under its own licence | [`licenses/playwright-python.txt`](licenses/playwright-python.txt), [`licenses/playwright.txt`](licenses/playwright.txt), [`licenses/playwright-NOTICE.txt`](licenses/playwright-NOTICE.txt) |

**What those Python packages bring with them.** Installing them also installs the packages they
depend on, each at the version and by the sha256 its `requirements.lock` gives. In the console and
every app: `anyio==4.17.0` (MIT), `asgiref==3.14.0` (BSD-3-Clause), `click==8.5.1` (BSD-3-Clause),
`h11==0.16.0` (MIT), `httptools==0.9.0` (MIT), `idna==3.22` (BSD-3-Clause), `python-dotenv==1.2.5`
(BSD-3-Clause), `PyYAML==6.0.5` (MIT), `sqlparse==0.6.1` (BSD), `typing-extensions==4.16.0`
(PSF-2.0), `uvloop==0.24.0` (MIT and Apache-2.0), `watchfiles==1.3.0` (MIT) and `websockets==17.4`
(BSD-3-Clause). Beside Playwright in the browser image: `greenlet==3.5.6` (MIT and PSF-2.0). Each
licence is the one the package's own metadata gives, and each package keeps its licence text in its
own `.dist-info` folder inside the image.

**Ubuntu's packages.** Besides `tmux` above, `install/10-base.sh`, `install/30-agent.sh` and
`kit/bringup.sh` install `ca-certificates`, `curl`, `wget`, `git`, `acl`, `jq`, `rsync`, `restic`,
`sqlite3`, `zstd`,
`python3`, `python3-websockets`, `python3-cryptography`, `ufw`, `iptables`, `e2fsprogs`,
`smartmontools` and `xz-utils` from Ubuntu's archive, `bubblewrap` and `apparmor-profiles` for Codex CLI's sandbox, `procps` in the container of `tools/check-agents.sh`, `qemu-system-x86`, `qemu-utils` and `cloud-image-utils` in the `debian:12-slim` container of `tools/rig/rig`, and `software-properties-common`, which turns on
the archive's universe component, where some of dokku's dependencies are. Each is under its own
licence, with the full text on the box in `/usr/share/doc/<package>/copyright`. On a Linux computer that will
hold a sealed machine, `install/place.sh` installs that distribution's own QEMU and its firmware (on
Ubuntu `qemu-system-x86`, `ovmf` and `qemu-utils`, or `qemu-system-arm`, `qemu-efi-aarch64` and `qemu-utils`), and
`install/on-box` installs `git` on a box that has none.

## Checksums

The carried files above, as the kit has them (sha256). When one changes, the release check fails
until this page says what it now is.

    7607354f1c7c3affaa83d5efbc70b35528d5f4a9d2976f5537c21a5ffc9caa90  console/studio/static/studio/fonts/inter.woff2
    54af24bd0f911f0fd7399d5445ea2023ff501d6a69f2d728f1213072f977ab14  console/studio/static/studio/fonts/playfair-italic.woff2
    e0c764a8e9e1cce92163c55bac4b2ad6cd4cf8c696ce2289ab5c41565e65b7e2  console/studio/static/studio/fonts/playfair.woff2
    15fabce5b65898b32b03f5ed25e9f891a729ad4c0d6d877110a7744aa847a894  console/studio/static/studio/vendor/marked.min.js
    aaf5b285046aa3a9ac0c70611ed7f01fd0177b9b57fcadfc2a677518b6aa4e42  console/studio/static/studio/vendor/purify.min.js
    3e9ae6f6965ee1269d5574b905cf1bf559c2f44c784255b0034a71387e7719c9  console/studio/static/studio/xterm/addon-fit.js
    ba8e6985669488981ccf40c0cefe3aba80722cb6c92de7ad628b0bd717faf2b6  console/studio/static/studio/xterm/xterm.css
    7a88e46a58847d3f17109e3d48cc8aa056a01997d00ceb76035f63370712d858  console/studio/static/studio/xterm/xterm.js
    20f86df672b3645e1e46987c1302aa211c819d5408dfc8e7fe04f019d4353db5  template/app/app/static/app/fonts/bricolage.woff2
    fbf8f5190c2a31bde7659c2aee6bc9239b233c0f9389c523a08ee2a961f867ed  template/app/app/static/app/fonts/fraunces-italic.woff2
    ad0dde72dc41b778da73a3c7b39a643f5f40dede7085a7e559841ad37cf5c851  template/app/app/static/app/fonts/fraunces.woff2
    e37fa017da67dca8feb476bda186f85cd2b081b9f21a59431cd9d51b5cfde319  template/app/app/static/app/fonts/inter.woff2
