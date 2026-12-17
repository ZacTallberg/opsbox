# ADR 0013: A long press on a chat deletes it, and a deleted chat is kept for 30 days

**Context.** The chat list had no way to remove anything. An agent still running when its record is
removed writes a new one, and the chat is back.

**Decision.** A long press (a right click with a mouse) offers "Delete chat". Deleting stops the chat's
agent first, then moves its record to `~/claude-control/live/deleted/` with its name, date and any
messages held for it. Undo on the toast puts it back; after that the agent can restore one for 30 days
(`POST /restore`), then it is purged. The chat on screen can be deleted: another takes its place.

**Cost.** A deleted chat's working copy of a repository is left where it was.

**Turned down.** Deleting at once and for good. A delete button on every row (too easy to hit on a phone).
