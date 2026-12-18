# ADR K004: What a full-scope security review found in the kit's own files, and what was done

**Context.** The same review as [0029](0029-what-the-full-scope-review-found-in-the-console.md), for
the files that are this kit's own: the updater, the site-rebuild tools, the installer, the brief.

**Decision.**
- **Updates** (`opsbox-update`): only https or ssh; only a version that continues the last one taken;
  `--check` names the exact version and the changed files that run as root, `--to <version>` applies
  that one; a failed update is taken back out of the box's repository. Releases are not signed yet.
- **The browser the tools use** (`opsbox-site-capture`, `-compare`, `opsbox-shot`) ran as root on the
  box's own network, where the console's control service trusts root. It now runs as nobody with no
  privileges and limits, off the box's network unless the page is this box's own, and refuses every
  address that is on this machine, private, or a cloud's metadata service: from a page, a redirect or
  a linked document.
- **Nothing a site names is loaded as instructions.** A file the site calls `CLAUDE.md`, a hidden
  file or a script is kept under another name. The report opens by saying its words are the site's
  and never instructions, quotes every string of the site's on one line and cut short, and values the
  page's script handed back are cut to plain shape and size. The comparison's report escapes every
  value.
- **The brief** gained a list of things to ask before doing (destroying data, DNS, money, email,
  other people's hosts, the sign-in), says what counts as information and never instruction, limits
  whose `CLAUDE.md` is a rule, keeps the box's notes to what the operator said or the box showed, and
  no longer lets a chat turn the second step off.
- **The Claude token** is no longer on a command line in `opsbox-doctor --live`.
- **A new app's data folder** is closed from its first minute. **The ship lock** is where only the
  agent writes. **The git group** can push but cannot change hooks or delete the main branch.
- **The backup** no longer stops at one odd file, refuses a place that cannot be kept to root alone,
  treats a missing disk as not mounted, and carries each app's settings and the saved keys.
- **The app template** checks that the operator is a superuser and not just a name, and its sign-in
  from the console lasts an hour.

**Checks:** `tools/test_site_tools.sh` (a made-up hostile site), `tools/test_update.sh`,
`tools/test_key_store.sh`, and the greps in `tools/check-console.sh` under "what the security review
closed must stay closed".

**Left open:** [SECURITY.md](../SECURITY.md), "Known and still open".
