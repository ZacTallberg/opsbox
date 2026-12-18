# ADR 0025: A step is said in plain words, and opens whole

**Context.** The chat showed each step the agent took as the first 140 characters of the command it
ran. Nearly nine steps in ten are commands, so a person following along read the start of shell code.
Measured on the box this came from: 83% of commands already carried a one-line description the agent
writes with the command, and the chat's record holds the whole of every step (the command, what it
printed, an edit as numbered hunks). The console was showing neither.

**Decision.**
- A step's line is plain words and never its code: a command by its description, an edit or a read by
  its file, a search by what was looked for, a helper by what it was asked. A command with no
  description is said by what it ran ("Ran git pull and docker build"), or "Looked through files".
  The brief tells the agent to give every command a description written for you.
- The line says how the step went: "failed", or the lines it changed ("+3 −1").
- A tap opens the whole step in a sheet: the command as it was run, what it printed, a change line by
  line with line numbers, a picture the agent looked at, what a helper was asked and what came back.
  Before and After walk the steps; Close, Escape, a tap outside, a drag down or the phone's Back
  closes it. Long output shows its start with "Show all"; anything cut says by how much.
- Up to three steps in a row are shown as they are. A longer run folds under a line that counts them,
  and the run being worked on keeps its newest three in view.
- The line under "Working…" names the step in the same words, and says under it how long it has been on it.

**Costs.** The line is the agent's own word for what a command does; the command is one tap away,
which is the check on it. A step older than the newest 600 messages of a chat keeps only its line.

**Turned down.** Asking a model to summarise each step: a request and a wait for every step, and a
second account of what happened that nothing checks.

**What an independent review found before this shipped.** No way to read another person's chat or a
file outside the records, and thirteen defects, each fixed with a check: an open sheet that went stale
or covered a question, a wording routine that could take 20 seconds on one huge command while every
chat waited, a refused edit drawn as a change, a long change cut without saying so, and steps that
could vanish on an oddly shaped record.
