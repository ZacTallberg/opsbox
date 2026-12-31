#!/usr/bin/env bash
# opsbox-canary against a stand-in page: the shipped build is OK, another build is called wrong, and
# an app whose ship is under way is left alone until the ship is over (docs/ADR/K003: the watcher
# once ran in the middle of a ship and called a good app wrong).
#   tools/test_canary.sh <bin/opsbox-canary>
set -uo pipefail
cmd="$1"; bad=0; t="$(mktemp -d)"
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
trap 'kill "$srv" 2>/dev/null; find "$t" -depth -delete 2>/dev/null' EXIT
mkdir -p "$t/blessed" "$t/state" "$t/locks" "$t/www"
port=$((22000 + $$ % 20000))
echo '<meta name="build" content="build-aaa1111">' > "$t/www/index.html"
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$t/www" >/dev/null 2>&1 &
srv=$!
for _ in $(seq 1 30); do (echo > "/dev/tcp/127.0.0.1/$port") 2>/dev/null && break; sleep 0.2; done
C() { OPSBOX_CANARY_BLESSED="$t/blessed" OPSBOX_CANARY_STATE="$t/state" SHIP_LOCKS="$t/locks" bash "$cmd" "$@"; }
echo "aaa1111 http://127.0.0.1:$port/" > "$t/blessed/shop"
C; check "the shipped build on the page is OK" "$(grep -q ' OK build-aaa1111' "$t/state/shop.last" && echo ok)" "$(cat "$t/state/shop.last" 2>/dev/null)"
# A ship is under way: the page already serves the next build, the record still names the last one.
echo '<meta name="build" content="build-bbb2222">' > "$t/www/index.html"
: > "$t/locks/ship-shop.lock"
flock "$t/locks/ship-shop.lock" sleep 4 &
holder=$!; sleep 1
C; check "an app that is being shipped is left alone" "$(grep -q ' OK build-aaa1111' "$t/state/shop.last" && echo ok)" "$(cat "$t/state/shop.last")"
wait "$holder" 2>/dev/null
# The ship is over and its record was never written: now it is a page that serves the wrong build.
C; check "a page that serves another build once no ship is under way is called wrong" "$(grep -q ' FAIL .*not the shipped build-aaa1111 (it serves: build-bbb2222)' "$t/state/shop.last" && echo ok)" "$(cat "$t/state/shop.last")"
echo "bbb2222 http://127.0.0.1:$port/" > "$t/blessed/shop"
C; check "and is OK again when the record names what is served" "$(grep -q ' OK build-bbb2222' "$t/state/shop.last" && echo ok)" "$(cat "$t/state/shop.last")"
ship="$(dirname "$cmd")/../kit/ship.sh"
check "it looks for the lock where a ship holds it" "$([ ! -f "$ship" ] || { grep -q 'LOCKS=.*/claude-control/live' "$ship" && grep -q '/claude-control/live}" /run/lock' "$cmd"; } && echo ok)"
check "the watcher left the lock file as it found it" "$([ ! -s "$t/locks/ship-shop.lock" ] && echo ok)"
exit $bad
