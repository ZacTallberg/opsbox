#!/usr/bin/env bash
# The third-party check (docs/ADR/K011), on scratch copies of the kit: the kit as committed passes; a
# release that carries an unlisted vendored file fails; so does one whose listed file changed, one that
# pins a version THIRD-PARTY.md does not name, and one whose install/pins.lock moved a version on while
# THIRD-PARTY.md still names the old one.
#   bash tools/test_third_party.sh <tools/check_third_party.py> <kit dir>
set -uo pipefail
check_py="${1:?usage: $0 <check_third_party.py> <kit dir>}"; kit="${2:?usage: $0 <check_third_party.py> <kit dir>}"
work=$(mktemp -d); trap 'rm -rf "${work:?}"' EXIT
bad=0
check() { if [ "$2" = ok ]; then echo "   ok    $1"; else echo "   FAIL  $1"; printf '%s\n' "$3" | head -5 | sed 's/^/         /'; bad=$((bad + 1)); fi; }
copy() { rm -rf "${work:?}/kit"; mkdir -p "$work/kit"; (cd "$kit" && tar --exclude=.git -cf - .) | tar -C "$work/kit" -xf -; }
run() { python3 -I "$check_py" "$work/kit" 2>&1; }

copy; out=$(run); code=$?
check "the kit as it is passes" "$([ $code = 0 ] && echo ok)" "$out"

copy; mkdir -p "$work/kit/console/studio/static/studio/vendor"
printf '/*! @license MIT, Chart.js */\n!function(){}();\n' > "$work/kit/console/studio/static/studio/vendor/chart.min.js"
out=$(run); code=$?
check "a release with an unlisted vendored file fails, and names it" "$([ $code != 0 ] && grep -q 'vendor/chart.min.js is someone else' <<<"$out" && echo ok)" "$out"

copy; printf '\n' >> "$work/kit/console/studio/static/studio/xterm/xterm.css"
out=$(run); code=$?
check "a listed file that changed fails until THIRD-PARTY.md says what it is now" "$([ $code != 0 ] && grep -q 'xterm.css is not the file THIRD-PARTY.md describes' <<<"$out" && echo ok)" "$out"

copy; sed -i 's/^Django==6.0.3$/Django==6.0.4/' "$work/kit/template/app/requirements.txt"
out=$(run); code=$?
check "a pin THIRD-PARTY.md does not name fails" "$([ $code != 0 ] && grep -q 'installs `Django==6.0.4`' <<<"$out" && echo ok)" "$out"

copy; sed -i '/^node-amd64 /s/ 22\.24\.0 / 22.24.1 /' "$work/kit/install/pins.lock"
out=$(run); code=$?
check "a version moved in install/pins.lock fails, naming the new one and the old one the page still says" \
  "$([ $code != 0 ] && grep -q 'installs `node-amd64 22.24.1`' <<<"$out" && grep -q 'names `node-amd64 22.24.0` and the kit installs no such version' <<<"$out" && echo ok)" "$out"

[ "$bad" = 0 ] || { echo "FAIL: $bad of the third-party check's cases"; exit 1; }
echo "   the third-party check holds (5 cases)"
