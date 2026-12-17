# ADR 0012: Ship tells the canary what is live, and landing refuses to undo another chat's work

**Context.** The canary compared each live page with a record nobody updated, so every ship read as
drift a quarter of an hour later. Separately, a chat squashed its commits onto main's tip from files
older than main, and the commit quietly removed what another chat had landed in between.

**Decision.**
- `ship` writes the record after the live page has served the new stamp, and after a failed ship the
  record is the build that was put back. The stamp may be anywhere on the page or in a health answer.
- `chatwork --land` compares what a commit removes with what other chats landed since its files were
  made. A commit that would undo their work is stopped, the files are named, and the way on is printed.
  It also acts when both touched the same lines.

**Cost.** A deliberate removal of another chat's file has to be made as its own commit on top of theirs.

**Turned down.** Trusting the rebase: git merges such a commit without complaint.
