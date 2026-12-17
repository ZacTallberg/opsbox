# ADR 0018: A chat at work always says so, and "idle" needs a second opinion

**Context.** ADR 0017 mended one misreading of the screen. The reading was still the only witness: the
next Claude Code, or the next thing drawn on this one, would misread the same way, and a chat that looks
stopped while it works is the worst thing this console can do.

**Decision.**
- "Idle" read from the screen is checked against two things that do not depend on how the screen is
  drawn: whether the window is being written to under an unanswered request, and the records of the
  chat's helper agents. A screen that had to be overruled is saved in `~/claude-control/live/misread/`.
- The keeper never types into a screen that is being written to.
- Helpers are counted and shown. A chat whose own turn is over while its helpers run says so, and is
  never closed to stay under the limit.
- A message sent into a chat's work says what became of it. A chat that has stopped to ask is named on
  the page whichever chat is on screen.

**Cost.** A chat that prints for a long time with nothing to do reads as working until it stops.

**Turned down.** More patterns for more screens: that is the fix that failed.
