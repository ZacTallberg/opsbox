# K022: The keys that sign releases can change

Date: 2026-12-31. Status: accepted.

## Context
A box took the list of keys that may sign a release at install and kept it for good. A key that was lost, or moved
somewhere safer, would have left every box unable to take another release.

## Decided
- **A release hands on to the next.** Once a signed release is in, the box trusts the keys in that release's own
  `install/release-signers`. The list is read from the signed commit, never from the box's working copy.
- **Dropping the key that signed is said in the signed words.** Such a release carries the line `Signers: changed` in
  its tag. Without it the list stays as it is, so a mistaken file shuts no box out.
- **Only forwards.** `/etc/opsbox/release-signers.from` names the release the list came from; one that does not continue
  it changes nothing. The list before is kept as `release-signers.before`.
- **A box far behind goes straight to the newest.** `opsbox-update` follows the releases from the keys it has to the
  keys they name.

## Consequences
- A signed release already runs as root on the box, so this gives its signer no power they did not have.
- A box that has not yet taken the release that hands on still trusts the key before it. A key believed stolen is
  replaced on such a box by hand, as root, in `/etc/opsbox/release-signers`.
- `bin/opsbox-signers` holds all of it; `tools/ship-console.sh` runs it after the kit is in.
