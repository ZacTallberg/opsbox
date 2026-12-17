#!/usr/bin/env bash
# Offline checks of the ship pipeline (kit/ship.sh) and of per-chat working copies
# (kit/chatwork.sh), with stand-ins for dokku, docker and the live page.
#   tools/test_ship.sh [kit dir]
set -uo pipefail
kit="${1:-$(cd "$(dirname "$0")/../kit" && pwd)}"
T=$(mktemp -d); trap 'rm -rf "${T:?}"' EXIT
export OPSBOX_DOMAIN=example.test OPSBOX_TUNNEL=0
bad=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1 -> ${3:-}"; bad=$((bad + 1)); fi; }
mkdir -p "$T/images" "$T/bin" "$T/locks" "$T/work"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t

cat > "$T/bin/dokku" <<E
#!/usr/bin/env bash
case "\$1" in
  domains:report) echo "demo.dokku-box demo.example.test" ;;
  git:from-image) [ -e "$T/refuse" ] && exit 1; echo "\$3" > "$T/live"; echo "deploy \$3" >> "$T/events" ;;
esac
E
cat > "$T/bin/docker" <<E
#!/usr/bin/env bash
name() { echo "$T/images/\${1//[:\\/]/_}"; }
case "\$1" in
  build) cat "\$5/app/build_sha.txt" > "\$(name "\$4")"; echo "build \$4" >> "$T/events"; echo "\${4#*:}" >> "$T/order"; sleep "\${BUILD_SLEEP:-0}" ;;
  tag) [ -e "$T/live" ] && cp "\$(name "\$(cat "$T/live")")" "\$(name "\$3")" ;;
  images) { tac "$T/order" 2>/dev/null; ls "$T/images" | sed -n "s/^\$2_//p" | grep before-; } | while read -r t; do [ -e "$T/images/\$2_\$t" ] && echo "\$t"; done ;;
  rmi) rm -f "\$(name "\$2")" ;;
esac
E
cat > "$T/bin/fetch" <<E
#!/usr/bin/env bash
case " \$* " in *" -w "*) echo 200; exit 0 ;; esac
img=\$(cat "$T/live" 2>/dev/null); f="$T/images/\${img//[:\\/]/_}"
if [ -e "$T/broken" ] && [ "\${img#*:before-}" = "\$img" ]; then echo "<p>build-0000000</p>"; else echo "<p>build-\$(cat "\$f" 2>/dev/null)</p>"; fi
E
chmod +x "$T/bin/"*
export SHIP_DOKKU="$T/bin/dokku" SHIP_DOCKER="$T/bin/docker" SHIP_FETCH="$T/bin/fetch" SHIP_LEDGER="$T/ships.tsv" SHIP_LOCKS="$T/locks" SHIP_TRIES=3 SHIP_PAUSE=0 CONSOLE_CHAT=aaaaaaaa-1111
ship() { bash "$kit/ship.sh" "$@"; }

git init -q --bare "$T/demo.git"
git clone -q "$T/demo.git" "$T/work/demo" 2>/dev/null
cd "$T/work/demo" && git checkout -q -b main && mkdir app && echo one > app/page.txt && git add -A && git commit -q -m one && git push -q origin main && git remote set-head origin main
s1=$(git rev-parse --short=7 HEAD)

out=$(ship demo "$T/work/demo" 2>&1); code=$?
check "a ship builds from the commit, deploys it and sees its stamp live" '[ $code = 0 ] && [ "$(cat "$T/live")" = "demo:$s1" ] && grep -q "serves build-$s1" <<<"$out"' "$out"
check "it is written in the ledger with the chat that ran it" 'tail -1 "$T/ships.tsv" | grep -q "demo.$s1.live.aaaaaaaa"' "$(cat "$T/ships.tsv")"

echo two > app/page.txt && git commit -q -am two && git push -q origin main; s2=$(git rev-parse --short=7 HEAD)
touch "$T/broken"
out=$(ship demo "$T/work/demo" 2>&1); code=$?
check "a build the live page never serves fails the ship and the image that was live is put back" \
  '[ $code = 1 ] && [ "$(cat "$T/live")" = "demo:before-$s2" ] && [ "$(cat "$T/images/demo_before-$s2")" = "$s1" ] && grep -q "put back" <<<"$out"' "$out / live=$(cat "$T/live")"
check "the failure is in the ledger" 'tail -1 "$T/ships.tsv" | grep -q "demo.$s2.failed"' "$(tail -1 "$T/ships.tsv")"
rm "$T/broken"

echo "uncommitted" > app/page.txt
out=$(ship demo "$T/work/demo" 2>&1)
check "work that is not committed is never shipped" '[ "$(cat "$T/images/demo_$s2")" = "$s2" ] && [ "$(cat "$T/live")" = "demo:$s2" ]' "$out"
git checkout -q app/page.txt

echo three > app/page.txt && git commit -q -am three; s3=$(git rev-parse --short=7 HEAD)
: > "$T/events"
(BUILD_SLEEP=2 ship demo "$T/work/demo" --commit "$s2" > "$T/first.out" 2>&1) &
sleep 0.7
out=$(CONSOLE_CHAT=bbbbbbbb-2222 ship demo "$T/work/demo" 2>&1); wait
check "two chats shipping the same app go one after the other, never interleaved" \
  '[ "$(tr "\n" " " < "$T/events")" = "build demo:$s2 deploy demo:$s2 build demo:$s3 deploy demo:$s3 " ] && grep -q "waiting for it to finish" <<<"$out" && [ "$(cat "$T/live")" = "demo:$s3" ]' "$(tr '\n' ' ' < "$T/events") / $out"
check "a commit not yet on the mirror is pointed out" 'grep -q "not on the mirror" <<<"$out"' "$out"
git push -q origin main

for i in 4 5 6 7 8; do echo $i > app/page.txt; git commit -q -am $i; git push -q origin main; ship demo "$T/work/demo" >/dev/null 2>&1; done
n=$(ls "$T/images" | grep -cE '^demo_[0-9a-f]{7}$')
check "old images are cleared away, the newest few kept" '[ "$n" -le 5 ] && [ -e "$T/images/demo_$(git rev-parse --short=7 HEAD)" ]' "$n: $(ls "$T/images" | tr '\n' ' ')"

# --- per-chat working copies ------------------------------------------------------------------
export CHATWORK_ROOT="$T/work"
cw() { bash "$kit/chatwork.sh" "$@"; }
a=$(CONSOLE_CHAT=aaaaaaaa-1111 cw demo 2>/dev/null); b=$(CONSOLE_CHAT=bbbbbbbb-2222 cw demo 2>/dev/null)
check "each chat gets its own copy of a repository" '[ -d "$a/app" ] && [ -d "$b/app" ] && [ "$a" != "$b" ] && [ "$(CONSOLE_CHAT=aaaaaaaa-1111 cw demo 2>/dev/null)" = "$a" ]' "$a $b"
(cd "$a" && echo from-a > a.txt && git add -A && git commit -q -m a) && (cd "$b" && echo from-b > b.txt && git add -A && git commit -q -m b)
oa=$(CONSOLE_CHAT=aaaaaaaa-1111 cw --land demo 2>&1); ob=$(CONSOLE_CHAT=bbbbbbbb-2222 cw --land demo 2>&1)
check "both chats land their work on main, the second on top of the first" \
  'git -C "$T/demo.git" cat-file -e main:a.txt && git -C "$T/demo.git" cat-file -e main:b.txt && grep -q landed <<<"$oa$ob"' "$oa / $ob"
(cd "$a" && git pull -q --rebase && echo a-says > app/page.txt && git commit -q -am "a edits page") && (cd "$b" && echo b-says > app/page.txt && git commit -q -am "b edits page")
CONSOLE_CHAT=aaaaaaaa-1111 cw --land demo >/dev/null 2>&1
ob=$(CONSOLE_CHAT=bbbbbbbb-2222 cw --land demo 2>&1); code=$?
check "two chats changing the same lines: the second is stopped, told, and loses nothing" \
  '[ $code = 1 ] && grep -q "same lines" <<<"$ob" && [ "$(git -C "$T/demo.git" show main:app/page.txt)" = a-says ] && [ "$(cat "$b/app/page.txt")" = b-says ] && [ -z "$(git -C "$b" status --porcelain)" ]' "$ob"
od=$(CONSOLE_CHAT=bbbbbbbb-2222 cw --done demo 2>&1); oa=$(CONSOLE_CHAT=aaaaaaaa-1111 cw --done demo 2>&1)
check "a copy with work not on main is not removed; a landed one is" '[ -d "$b" ] && grep -q "not on main" <<<"$od" && [ ! -d "$a" ]' "$od / $oa"
exit $((bad > 0))
