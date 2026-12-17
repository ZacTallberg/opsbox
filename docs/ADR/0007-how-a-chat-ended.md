# ADR 0007: The chat says how it ended, and coming back to the page is quiet

**Decision.**
- Only what the operator typed is shown as theirs: Claude Code's own summaries and reminders are not.
- A finished answer says when and how long. A request with no finished answer and an idle agent is
  shown as stopped, with Continue. Time away is marked where it began: "since you left · 37 steps".
- The line to the server has three plain states: catching up, reconnecting, signed out.
- The last view is kept on the device and painted at once when the page reopens, then brought up to
  date; it is removed when the sign-in ends.

**Cost.** Chat text rests in the browser's storage on the operator's devices until sign-out.
