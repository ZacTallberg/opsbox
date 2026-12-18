# ADR 0023: A chat that says working must be moving

**Context.** 0018 gave "idle" a second witness and left "working" with one. An agent whose process
freezes with its spinner on screen read as working for ever: the keeper left it alone, messages were
held for it, and the page said "Working… On a long step for 2h". Measured on the box this came from:
a chat at work has its window written to every second, whatever the step; a chat at rest does not.

**Decision.**
- A window that reads working and has not been written to for 45 seconds is named: the page says "Not
  responding" and when it will be started again, the header and the chat list say the same.
- At 3 minutes the keeper starts that agent again in the same window, on the same conversation, ends
  what is left of the old process, and sends its usual "Continue from where you stopped.". Not twice
  in ten minutes, three times at most in one turn; then you are told it needs you. Every restart is a
  line in `keeper.log` and a notification, and the screen is kept in `live/frozen/`.
- A still screen with no input box may be a question the console cannot read: it is never restarted,
  it is yours at once.
- Stop on a frozen chat starts it afresh at its prompt and leaves it; a message sent to it is held for
  the agent started in its place. Any Stop is your decision: nothing tells that chat to carry on.

**Cost.** A restart ends whatever that process held: its helper agents and a command in the middle.
They were frozen with it; the brief tells the agent that picks up to check what was half done. The
rule rests on Claude Code writing its screen every second while it works: after moving the pinned
version, watch `tmux -L ops list-windows -a -F '#{@conv} #{window_activity}'` beside a chat at work
before trusting it ([RUNBOOK](../RUNBOOK.md), "Updating Claude Code").

**Turned down.** Restarting at 45 seconds (a restart throws away a turn's helpers). Only saying so (a
frozen process reads no keys, and you are often not looking). Calling it idle (held messages would be
typed into a process that cannot read them).
