# ADR 0015: The landing guard holds when chats overlap

**Context.** ADR 0012's guard looked only at commits git could merge. Two chats that changed the same
lines went through unlooked at, and a whole change of one came off main.

**Decision.** When git cannot merge, landing still compares what the commit removes with what others
landed, stops, and names the files. Ordinary work on top of theirs, and one changed line of theirs, are
not mistaken for undoing.

**Cost.** None beyond ADR 0012's. (On the box this came from the same decision also had its backups
read back every night; here `opsbox-backup` and the doctor cover backups.)
