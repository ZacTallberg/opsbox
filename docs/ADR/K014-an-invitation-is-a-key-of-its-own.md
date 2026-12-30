# K014: An invitation is a key of its own

Date: 2026-12-30. Status: superseded the same day by K016; no box was installed this way. Amends K009, whose Costs said a stranger could not install from
`PROMPT.md` while the repository is private.

## Context
The repository is private at its owner's choice, and its owner wants to hand the kit to a friend with one
message. GitHub's own invitation to a personal repository gives the friend the right to push. K009 has the
box make a key and its owner carry the public half back to be added, which a new person can only do
after an install they cannot start.

## Decided
- The owner makes an invitation for one person: a new ed25519 key, added to the repository as a deploy
  key that can only read, and written into a copy of `PROMPT.md`. The tool is upstream
  (`tools/invite-opsbox.sh <name>`, with `--list` and `--revoke`), because it needs the owner's GitHub
  sign-in.
- The page has two things to paste. The first goes in a terminal: it puts the key in place, pins GitHub's
  host key, clones the kit and starts Claude Code. The second is the prompt. The key is in the first
  only, so it is in no conversation's record.
- The clone's own settings name the key (`opsbox.invitekey`). `install/40-console.sh` gives a copy to the
  agent as `~/.ssh/opsbox_release` and runs `install/updates-key.sh`, so the box reads later releases with
  it and nobody has to add a key again. `updates-key.sh` says when a key is on the repository already.
- The first paste may be repeated: it keeps a clone that is there, and a newer invitation's key replaces the
  older one, on the agent's side too when `40-console.sh` runs.
- Where `sudo` asks for a password, the first paste asks once and lets that account use `sudo` without one
  until the install ends (`/etc/sudoers.d/opsbox-install`): Claude Code's commands have no terminal to
  type it in, and the other way out is a password in a chat. The prompt has it removed as the last step.
- What an update may contain is unchanged: only a signed release is taken (K005).

## Costs
- Whoever sees the message can read the kit until that key is removed. It opens nothing else: not a box,
  not the owner's account, not another repository.
- One key for each person, removed by hand when it is no longer wanted. Removing it ends that box's
  updates and changes nothing that is installed.

## Turned down
- Making the repository public again: its owner chose otherwise.
- One key in a public copy of the prompt: one leak could not be cut off alone.
