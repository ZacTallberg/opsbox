# ADR 0024: What a second independent review found, and what was done

**Context.** A second agent was asked to find defects in a day's work on the console. Every finding
here was reproduced before it was fixed, and each fix has a check that fails on the old behaviour.

**Decision.**
- **A new sign-in to Claude reaches the console by itself.** The sign-in is one file,
  `/etc/opsbox/claude.env`, but the tmux backbone holds the token it was started with. A path unit
  (`opsbox-login.path`) runs `kit/login-apply.sh` when the file changes, and bring-up runs it too: the
  backbone is given the token without a restart, the two services are restarted, and the control
  service starts each idle chat again on the new sign-in (its conversation resumes). A chat at work
  moves when it finishes.
- **"Sign out every device" also ends what is not a browser session:** terminals opened before it close
  within 15 seconds, and notifications subscribed to before it are dropped (`CONSOLE_SIGNOUT_MARK`, set
  on the two services only, so the backbone's unit is unchanged).
- **Wrong tries are counted before the password or the code is looked at,** under a lock, so guesses
  sent together each take a place. A try that was right gives its place back.
- **The storage gate closes dot-named folders and files too.**
- **The firewall unit tries again** after a failed run and starts the two services that require it.
- **A message is not typed into a chat that is still starting, nor twice.**
- **Versions:** the live one is marked, Restore counts from it, and "none back" is refused.
- **Shipping:** a bring-up that completed between two looks is read as completed.

**Left as it is.** Two usernames that reduce to the same 16 characters would share a session: the
console has one account. The keeper stops asking a cut-off chat to continue after 13 tries over about
ten hours: that is the intent (0007).

**Cost.** A message sent in the first seconds of a new chat can show as held for a second or two.
Idle chats restart once after a new sign-in.
