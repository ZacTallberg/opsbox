# K018: A signed release is not checked again on the box that installs it

Date: 2026-12-31. Status: accepted.

## Context
`tools/ship-console.sh` ran the whole of `tools/check-console.sh` before the app and again before the kit, so an
install and an update each ran it twice, browsers and all: most of the time either took. A fresh install on a
busy machine then stopped with no console, because one check that waits on a clock ran out of time. The kit was
sound; the machine was slow.

## Decided
- **A ship of the exact commit of a signed release builds the image and runs no checks.** The signature is
  checked against `/etc/opsbox/release-signers`. The release passed every check before it was signed.
- **A version that passed here is not asked again:** the kit half of a ship follows the app half.
- **Everything else runs them all:** a version changed on the box, a merge with the owner's own changes, a tag
  with no signature or another's.
- **`tools/check-console.sh` run by hand is always the whole.** The releases are made from that.
- What is about the box stays on every ship: the image is built there, `ship` proves the live page and puts the
  old one back, bring-up proves its services and closed ports, and `opsbox-doctor` looks at all of it.

## Consequences
- An owner on a system the kit was not proven on runs `tools/check-console.sh` by hand (`docs/WHERE.md`).
- The install must carry the release's tags to the box's own repository; without them it runs the checks, as before.
