# ADR 0010: A second step on the sign-in, a record the agent cannot rewrite, and ports closed to every other account

**Context.** A public sign-in page took a password, and behind it was an agent with root. Nothing the
agent ran was recorded anywhere it could not rewrite. Any other account on the box could reach the
console's ports and name itself the operator.

**Decision.**
- The sign-in has a second step: a six-digit authenticator code (RFC 6238) or one of eight one-time
  recovery codes. Off until the operator sets it up; `manage.py secondstep off` from a shell removes it.
  Ten wrong codes lock code entry for an hour.
- Wrong tries are counted on the data volume, so a ship does not clear them. There is one sign-in form.
- Every action is written down by a hook that prints nothing and always exits 0, so it decides nothing:
  one line per command, edit or fetch in `/var/log/opsbox/actions.jsonl`, root-owned and append-only,
  with an optional copy off the box that is never shortened.
- A commit in a shared checkout that would take another chat's edits is refused.
- The console's ports let in root, nginx and the agent; every other account is refused, including ones
  added later. Bring-up checks every account and removes the rule again if nginx cannot get through.
- A failed kit install puts the previous kit back; the checks fail if the installed Claude Code is not
  the version the fixtures came from.

**Cost.** The second step protects nothing until it is set up. The authenticator's key is kept as it is
in the app's database, which is in the backup. The agent has sudo, so the log on the box is out of its
ordinary reach, not out of root's: the off-box copy is what remains. The log holds commands as typed, so
a secret typed into a command line is in it.

**Turned down.** Approval prompts or a guard that refuses (the operator approves nothing in this
console). A passkey in place of the code (a failure in it locks the operator out; it can be added
beside the code). Cloudflare Access as the only gate (it needs the Cloudflare account; it is a good
addition in front: docs/CLOUDFLARE.md).
