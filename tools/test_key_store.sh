#!/usr/bin/env bash
# The key store on a scratch folder (ADR 0028). Needs sudo: the store is root's.
#   tools/test_key_store.sh <key-store.py>
set -uo pipefail
script="$(readlink -f "$1")"; bad=0; me="$(id -un)"
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
t="$(mktemp -d)"; chmod 755 "$t"
trap 'sudo find "$t" -depth -delete 2>/dev/null' EXIT
K() { sudo env KEYSTORE_DIR="$t/keys" python3 "$script" "$@"; }
S="tok-4f9a1c7e2b8d4a61b3c5d7e9f0a1b2c3"   # a made-up key

out="$(printf '%s\n' "$S" | K put mailgun MAILGUN_API_KEY 2>&1)"
check "a key is saved from stdin and its value is not in what is printed" "$(grep -q '^saved' <<<"$out" && ! grep -q "$S" <<<"$out" && echo ok)" "$out"
check "only root can read it: the folder and the file are closed" \
  "$([ "$(sudo stat -c '%a %U' "$t/keys")" = "700 root" ] && [ "$(sudo stat -c '%a %U' "$t/keys/mailgun.key")" = "600 root" ] && ! cat "$t/keys/mailgun.key" 2>/dev/null && echo ok)" "$(sudo stat -c '%a %U' "$t/keys" "$t/keys/mailgun.key" 2>&1)"
out="$(K list 2>&1; K list --json 2>&1)"
check "the list names the key and its variable and never the key itself" "$(grep -q 'mailgun' <<<"$out" && grep -q 'MAILGUN_API_KEY' <<<"$out" && ! grep -q "$S" <<<"$out" && echo ok)" "$out"

out="$(K run mailgun -- sh -c 'printf "%s:%s\n" "$(id -un)" "${#MAILGUN_API_KEY}"' 2>&1)"
check "a command gets the key in its variable and runs as whoever asked, not as root" "$([ "$out" = "$me:${#S}" ] && echo ok)" "$out"
out="$(K run mailgun -- sh -c 'echo "Authorization: Bearer $MAILGUN_API_KEY"; echo "$MAILGUN_API_KEY" | base64; echo "$MAILGUN_API_KEY" >&2' 2>&1)"
check "the key is struck out of what the command prints: as it is, as base64, on either stream" \
  "$(! grep -q "$S" <<<"$out" && ! grep -q "$(printf '%s' "$S" | base64 | cut -c1-24)" <<<"$out" && [ "$(grep -c 'the mailgun key' <<<"$out")" -ge 2 ] && echo ok)" "$out"
out="$(K run mailgun -- python3 -c '
import os, sys, time
k = os.environ["MAILGUN_API_KEY"]
sys.stdout.write("x" * 70000 + k[:9]); sys.stdout.flush(); time.sleep(0.3); sys.stdout.write(k[9:] + " end\n")' 2>&1)"
out2="$(K run mailgun -- sh -c 'printf "user:%s" "$MAILGUN_API_KEY" | base64 -w0; echo; printf "%s\n\n" "$MAILGUN_API_KEY" | base64 -w0; echo; printf "ab%s" "$MAILGUN_API_KEY" | base64 -w0' 2>&1)"
mid="$(printf '%s' "$S" | base64 -w0 | cut -c9-28)"; mid1="$(printf 'user:%s' "$S" | base64 -w0 | cut -c13-32)"; mid2="$(printf 'ab%s' "$S" | base64 -w0 | cut -c9-28)"
check "and as base64 wherever it starts in what was encoded (after a user name, before a newline)" \
  "$(! grep -q -e "$mid" -e "$mid1" -e "$mid2" <<<"$out2" && [ "$(grep -c 'the mailgun key' <<<"$out2")" = 3 ] && echo ok)" "$out2"
check "also when it arrives in two pieces" "$(! grep -q "${S:9}" <<<"$out" && grep -q 'the mailgun key\] end' <<<"$out" && echo ok)" "$(tail -c 120 <<<"$out")"
K run mailgun -- sh -c 'exit 7' >/dev/null 2>&1; rc=$?
check "the command's own result is passed on" "$([ "$rc" = 7 ] && echo ok)" "rc=$rc"
out="$(K run nothere -- true 2>&1)"; rc=$?
check "a key that is not there is said, and nothing runs" "$([ "$rc" = 3 ] && grep -q 'no key called nothere' <<<"$out" && echo ok)" "rc=$rc $out"

for badname in "../etc" "A" "x" "has space"; do printf 'v1234567\n' | K put "$badname" >/dev/null 2>&1 && bad=1 && echo "FAIL a name like '$badname' is refused"; done
check "names that are not plain are refused" "$([ -z "$(sudo ls "$t/keys" | grep -v '^mailgun\.')" ] && echo ok)" "$(sudo ls "$t/keys")"
printf 'v1234567\n' | K put danger LD_PRELOAD >/dev/null 2>&1; a=$?; printf 'v1234567\n' | K put danger PATH >/dev/null 2>&1; b=$?
check "a variable that changes how programs run cannot hold a key" "$([ "$a" != 0 ] && [ "$b" != 0 ] && echo ok)" "$a $b"
printf 'two words\n' | K put spaced >/dev/null 2>&1; a=$?; printf 'line1\nline2\n' | K put lines >/dev/null 2>&1; b=$?
check "a key with a space or a second line in it is refused" "$([ "$a" != 0 ] && [ "$b" != 0 ] && echo ok)" "$a $b"

# What the Keys page leaves, and what root takes in.
sudo install -d -m 755 "$t/spool"; sudo install -d -m 700 "$t/spool/in" "$t/spool/tmp"
put_req() { printf '%s' "$2" | sudo tee "$t/spool/in/$1.json" >/dev/null; }
put_req a '{"action": "save", "name": "other-service", "var": "OTHER_SERVICE_KEY", "value": "'"$S"'"}'
put_req b 'not json at all'
put_req c '{"action": "save", "name": "../../etc/passwd", "value": "'"$S"'"}'
put_req d '{"action": "save", "name": "bad-var", "var": "LD_PRELOAD", "value": "'"$S"'"}'
K take "$t/spool"
st="$(sudo cat "$t/spool/state.json")"
check "a request the page left is taken in, and every request is gone from the folder afterwards" \
  "$([ -z "$(sudo ls "$t/spool/in")" ] && sudo test -s "$t/keys/other-service.key" && echo ok)" "$(sudo ls "$t/spool/in" "$t/keys")"
check "what the page may show names the keys and never holds one" "$(grep -q '"other-service"' <<<"$st" && ! grep -q "$S" <<<"$st" && [ "$(sudo stat -c '%a' "$t/spool/state.json")" = 644 ] && echo ok)" "$st"
check "a request with a name or variable that is not plain saves nothing, and the reason goes back" \
  "$(! sudo test -e "$t/keys/bad-var.key" && grep -q '"bad-var"' <<<"$st" && [ "$(sudo sh -c "ls $t/keys | wc -l")" = 4 ] && echo ok)" "$st $(sudo ls "$t/keys")"
put_req e '{"action": "remove", "name": "other-service"}'
K take "$t/spool"
check "a key is removed when the page asks" "$(! sudo test -e "$t/keys/other-service.key" && ! grep -q 'other-service' "$t/spool/state.json" && echo ok)"
sudo ln -s /etc/passwd "$t/spool/in/link.json"; K take "$t/spool"
check "a link left in the folder is removed and not followed" "$([ -z "$(sudo ls "$t/spool/in")" ] && [ -s /etc/passwd ] && echo ok)"
exit $bad
