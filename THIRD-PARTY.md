# Third-party code in this repository

Vendored, unmodified, in `console/studio/static/studio/`:

- **xterm.js** and its fit addon (`xterm/`): MIT License, Copyright (c) The xterm.js authors,
  Copyright (c) 2014 SourceLair Private Company, Copyright (c) 2012-2013 Christopher Jeffrey.
  https://github.com/xtermjs/xterm.js
- **marked** v12.0.2 (`vendor/marked.min.js`): MIT License, Copyright (c) 2011-2024 Christopher Jeffrey.
  https://github.com/markedjs/marked
- **DOMPurify** 3.1.6 (`vendor/purify.min.js`): Apache License 2.0 or Mozilla Public License 2.0,
  (c) Cure53 and other contributors. https://github.com/cure53/DOMPurify

Installed by the scripts, not included here: dokku, Docker, nginx, cloudflared, Node.js, Claude Code,
tmux, Django, uvicorn, whitenoise, Playwright. Each is under its own license and terms.
Claude Code is used under your own Anthropic subscription and its terms.

## Typefaces

`console/studio/static/studio/fonts/`: **Inter** (Rasmus Andersson) and **Playfair Display** (Claus
Eggers Sørensen), both under the SIL Open Font License 1.1, served from the console itself.
