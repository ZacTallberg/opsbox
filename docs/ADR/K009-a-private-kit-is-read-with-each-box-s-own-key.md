# K009: A private kit is read with each box's own key

Date: 2026-12-23. Status: accepted; the kit is public again since K016. The command stays, for a copy of the kit kept private.

## Context
Zac made the kit's GitHub repository private on 2026-12-22 ("make it private from my GitHub").
Every installed box takes its updates from that address over https with no login, so from that day
`opsbox-update` on the two boxes then installed failed closed with "could not reach".

## Decided
- A box reads a private kit with a key of its own that can only read: `sudo opsbox-setup updates key
  [owner/repository]` (`install/updates-key.sh`, run as the agent account) makes
  `~/.ssh/opsbox_release`, pins GitHub's host key (read from api.github.com/meta on 2026-12-23),
  points the box's upstream at `git@github-opsbox:<owner/repository>.git`, and prints the public half.
  The repository's owner adds it as a deploy key with write access off. Run again it changes nothing.
- `opsbox-update`, when it cannot reach its upstream, says so.
- Signed releases are checked as before: where the code comes from changes, what is trusted does not.
- The family box was moved this way the same day (key "family box updates (read-only)") and took
  r2026.12.22.

## Costs
- Each box is one key in the repository's deploy keys, added by the owner's hand, and removed there
  when a box goes away.
- A box that is out of reach cannot fetch this command until it can update: its first key is made by hand (the same
  four steps, written out for its owner).
- A new install needs read access to the repository.

## Turned down
- Serving the kit at an address of our own with no login: it would undo the owner's choice to make
  it private.
- One key shared by every box: one leaked box could not be cut off alone.
