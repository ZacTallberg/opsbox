# ADR 0022: This kit's console files are made from the console it came out of

**Context.** This kit began as a hand-edited copy of a working console. Within a day the console was
29 commits ahead of it, security fixes included.

**Decision.** The files listed in `KIT-SOURCE` (the control service, bridge, launcher, hooks, the
`studio` app and console page, and the checks that prove them) are written by the upstream console's
own export, at the commit named there, through a scrub that removes that box's names and a gate that
refuses any it missed. `tools/check-console.sh` refuses a copy that does not match its hash. The
installer, bring-up, `ship`, settings, brief, `console_site.html` and these documents are this kit's own.

**On your box.** `opsbox-update` brings upstream's changes. To change a listed file yourself, take its
line out of `KIT-SOURCE` in the same commit and add a decision here: it is then yours, and upstream's
changes to it are merged by hand.

**Cost.** The kit trails the console until the next export. A fix you make to a listed file helps
others only if it is sent upstream.
