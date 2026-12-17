# ADR 0009: Chats that keep going, one way to ship, and word when something happens

**Context.** Nothing picked a chat up after it was cut off; chats shared one checkout and wrote over each
other; shipping an app was hand-typed commands with the check left to each chat; an out-of-memory kill
of one process stopped every conversation; nobody was told when a chat finished.

**Decision.**
- A keeper restarts a chat whose record ends on an unanswered request while its screen is idle: after 45
  seconds, then 1, 5 and 20 minutes, then it gives up and says so. After an API error or a usage limit
  it keeps trying for hours. It never touches a chat the operator stopped or one showing a dialog.
- After the tmux server or the box restarts, the chats that were at work come back and are carried on.
- An out-of-memory kill takes one process, not the unit (`OOMPolicy=continue`), and memory limits can be
  corrected without restarting the conversations.
- Only the backbone starts the tmux server.
- Each chat works in its own copy (`chatwork <repo>`: a git worktree on its own branch; `--land`
  rebases and pushes, and stops with both versions kept when two chats changed the same lines).
- One way to ship (`ship <app>`): one ship per app at a time, built from a clean export of the commit,
  done only when the live page serves the stamp, the previous image put back if not, a ledger line every
  time, old images removed.
- Notifications go to the operator's own browser by Web Push; ntfy still works where configured.

**Cost.** A restarted chat sees "Continue from where you stopped." as a message, and a step that is not
safe to repeat is the agent's to notice. Web Push needs the operator to allow it once per device.
