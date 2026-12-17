# ADR 0002: Messages wait their turn, and the console ships itself safely

**Context.** Messages sent while the agent worked were lost or interleaved, and installing the kit from
inside the console ended the conversation doing the installing.

**Decision.**
- The service, not the page, decides whether a message goes now or waits. Held messages live on disk,
  survive a closed page and a restart, and go out in order, one turn at a time, to the chat they were
  written in. The page keeps a message until the server answers; the same message twice is delivered
  once. "Send now" cuts in at the next step.
- An error is only what Claude Code itself prints as an error, at the start of a line. A reply that
  merely talks about rate limits is not one.
- Bring-up restarts the tmux server only when its own script or unit changed.
- Shipping is scripted: `tools/check-console.sh`, then `tools/ship-console.sh app|kit`, which refuses
  uncommitted or unpushed work, proves the live stamp, and restores the previous version on failure.

**Cost.** "Working" is read from the terminal. A turn that ended while a background job it started is
still running reads as idle.
