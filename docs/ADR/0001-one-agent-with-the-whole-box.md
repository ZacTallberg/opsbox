# ADR 0001: One agent with the whole box, for one person, that maintains itself

**Context.** The operator wanted one place to ask for anything on the box, from anywhere, and wanted that
place to be able to improve itself without another machine.

**Decision.**
- Whole-box access exists in one place: the console app, for the account `OPERATOR_USERNAME` only,
  running the agent as its own unix account with passwordless sudo and docker.
- Other sites of the operator's may show the console in a frame (`OPERATOR_EMBED_ORIGINS`). The framing
  page cannot read or drive it; signed out, the frame offers a link to this site's own sign-in.
- How freely the agent acts is one setting (`OPSBOX_CLAUDE_FLAGS`). With no permission checks, the CLI's
  one-time notice is accepted by the operator, in the console, and by nobody on their behalf.
- The agent's brief carries the runbook for changing and shipping the console from the box.

**Cost.** The sign-in is the only gate in front of root (see 0010 for what was added to it). A site
listed as allowed to frame the console can put it in misleading surroundings; list only your own. A
self-shipped change that breaks the sign-in locks the operator out until a shell on the box puts the
previous image back, which is why every ship is checked first and restores itself.
