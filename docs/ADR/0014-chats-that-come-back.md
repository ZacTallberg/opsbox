# ADR 0014: Chats come back by themselves, and carry on with another model when one runs out

**Context.** After a restart of the box, chats that were at work came back only if the page was closed.
Out of usage on the console's model, every chat stopped until someone noticed. A package upgrade
restarted the backbone through `needrestart` and ended every conversation.

**Decision.**
- The keeper remembers which chats were at work and starts them again whoever opens the session first.
- With `OPSBOX_FALLBACK_MODEL` set, a chat that is told its model is out of usage carries on with that
  one, and goes back when the first answers again. The service that decides is not the backbone, so
  changing the setting ends no conversation.
- `needrestart` is told never to restart the backbone. nginx restarts itself if it dies.

**Cost.** Work done on the fallback model is done by a different model: the chat says which. The
fallback is off until a model is named, because not every plan has a second one.

**Turned down.** Restarting every chat that existed (most were finished). A fixed second model for all.
