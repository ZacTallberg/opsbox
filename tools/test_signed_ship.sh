#!/usr/bin/env bash
# Which versions a ship may put live without the kit's own checks (docs/ADR/K018): the exact commit of a
# release signed by a key this box trusts, and nothing else.   test_signed_ship.sh <ship-console.sh>
set -euo pipefail
ship="$(readlink -f "$1")"
t="$(mktemp -d)"; trap 'rm -rf "${t:?}"' EXIT
bad=0; ok() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1 -> '$2', not '$3'"; bad=1; fi; }
export GIT_CONFIG_GLOBAL=/dev/null GIT_AUTHOR_NAME=x GIT_AUTHOR_EMAIL=x@example.test GIT_COMMITTER_NAME=x GIT_COMMITTER_EMAIL=x@example.test
for k in maker other; do ssh-keygen -q -t ed25519 -N '' -C "$k" -f "$t/$k"; done
echo "releases@example.test $(cut -d' ' -f1,2 "$t/maker.pub")" > "$t/signers"
git init -q -b main "$t/r"; cd "$t/r"
commit() { echo "$1" > f; git add f; git commit -qm "$1"; }
sign() { git -c gpg.format=ssh -c user.signingkey="$t/$1" tag -s -m "$2" "$2"; }
asked() { signers="${1:-$t/signers}" bash -c "$(sed -n '/^signed_release() {/,/^}/p' "$ship")"$'\nsigned_release || echo checks'; }
export signers
commit one; ok "a version with no tag runs the checks" "$(asked)" checks
git tag r1; ok "a tag with no signature runs them" "$(asked)" checks
sign other r2; ok "a tag signed by a key this box does not trust runs them" "$(asked)" checks
sign maker r3; ok "a release its makers signed does not" "$(asked)" r3
ok "a box that holds no list of signers runs them" "$(asked "$t/none")" checks
git update-ref refs/upstream-tags/r3 refs/tags/r3; git tag -d r3 >/dev/null
ok "a signed release an update fetched does not" "$(asked)" r3
commit two; ok "a change made on top of a signed release runs them" "$(asked)" checks
grep -q '^  "$repo/tools/check-console.sh"$' "$ship" && ! grep -q 'signed_release' "$(dirname "$ship")/check-console.sh" \
  && ok "the checks run by hand are always the whole of them" yes yes || ok "the checks run by hand are always the whole of them" no yes
exit "$bad"
