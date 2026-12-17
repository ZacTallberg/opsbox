# ADR 0006: Every chat runs in its own window; state is read only where Claude Code draws it

**Context.** Opening another chat killed the one that was running. The console told working from asking
by searching the screen for phrases, which the agent's own output can contain, so it showed approval
cards with nothing behind them.

**Decision.**
- One tmux window per chat in the operator's session; the window carries its conversation id. Opening a
  chat selects its window or starts one that resumes it. Nothing stops a chat because another is opened.
- At most `CONSOLE_MAX_LIVE` chats stay running; the ones that finished longest ago are closed and
  resume when opened. A chat that is working, asking, holding messages or on screen is never closed.
- Working is "esc to interrupt" under the input box, or the spinner at the left edge. A question is the
  dialog that replaces the input box. Allow is offered only for a yes/no dialog with the cursor on
  "1. Yes", and reported as given only once the dialog has gone.
- The tools that open a dialog the page cannot answer are off (`AskUserQuestion`, plan mode): the agent
  asks in plain words.
- `tools/test_console_windows.py` proves this on a scratch tmux server with a stand-in CLI, and
  `tools/fixtures/` holds a real dialog from the pinned Claude Code.

**Cost.** Screen reading depends on Claude Code's layout: a CLI update needs a new fixture first
(`tools/probe-claude.sh`). Each running chat holds a few hundred megabytes.
