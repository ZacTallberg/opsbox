# ADR 0021: A question nobody answers

**Context.** Even with no permission checks, Claude Code asks before a delete it cannot check, and a
helper agent's question has no time limit of its own. A chat sat on such a question for hours.

**Decision.**
- The console never answers yes. After `CONSOLE_ASK_WAIT` seconds (`OPSBOX_ASK_WAIT`, 180) it answers
  no, as Claude Code does for the chat's own agent, and the chat carries on.
- A question is announced when it appears, with who asks and what, on the page and by notification
  (and on the ntfy channel when `/etc/opsbox/ntfy.env` is set). The card shows the question in full.
- A typed "yes", "ok" or "go ahead" sent to a chat that is asking is the answer.
- The brief tells the agent how not to raise the question: delete by literal path, in its own command.

**Cost.** A delete that was wanted and not answered in time is not made; the agent says what it left.

**Turned down.** Answering yes after a wait. Waiting for ever.
