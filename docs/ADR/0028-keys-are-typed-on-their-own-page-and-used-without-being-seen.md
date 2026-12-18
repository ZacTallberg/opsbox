# ADR 0028: Keys to other services are typed on their own page, and used without being seen

**Context.** The only way to hand the agent a Cloudflare or DigitalOcean token was to paste it into a
chat, where it stays in the record for good and is read by the model. A key on a command line is in
the process list and, through sudo, in the system log.

**Decision.**
- `/studio/console/keys/` (the menu's Keys): operator only, no script, loads nothing, never shows a key
  back. It writes each request into a folder in the app's data that only root reads on the host.
- `opsbox-keys.path` runs `opsbox-key take` at once: the key goes to `/etc/console-keys/<name>.key`
  (root, 600), the request is removed whatever it was, and what may be shown (names, dates, what the
  service said) is written back. For Cloudflare, DigitalOcean and GitHub the key is checked against
  the service when saved, and the page says what it reaches.
- `sudo opsbox-key run <name> -- <command>` runs the command as the caller with the key in its
  variable and strikes the key out of everything it prints (as it stands, in an address, as base64).
- The brief: never ask for or accept a key in a chat; send the operator to the page.

**Cost.** Root can read every key and the agent has sudo: this keeps keys out of chats, records, logs
and command lines and away from other accounts, not from an agent that has been turned
([SECURITY.md](../SECURITY.md)). Keys are in the nightly backup.

**Turned down.** Typing it in the chat and deleting the message. An uploaded file. Saving through the
control service, which runs as the agent's account. The app's database, which faces the internet.
