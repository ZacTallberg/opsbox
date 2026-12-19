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
  git:from-image) [ -e "$T/refuse" ] && exit 1
    if [ -e "$T/as-dokku" ] && [ "\$(cat "$T/live" 2>/dev/null)" = "\$3" ]; then echo " !     No changes detected, skipping git commit"; exit 1; fi
    echo "\$3" > "$T/live"; echo "deploy \$3" >> "$T/events" ;;
  ps:rebuild) [ -e "$T/refuse" ] && exit 1; echo "rebuild \$2" >> "$T/events" ;;
esac
E
cat > "$T/bin/docker" <<E
#!/usr/bin/env bash
name() { echo "$T/images/\${1//[:\\/]/_}"; }
case "\$1" in
  build) cat "\$5/app/build_sha.txt" > "\$(name "\$4")"; echo "build \$4" >> "$T/events"; echo "\${4#*:}" >> "$T/order"; sleep "\${BUILD_SLEEP:-0}" ;;
  tag) [ -e "$T/as-dokku" ] && echo "tag \$2 \$3" >> "$T/events"
       [ -e "$T/live" ] || exit 1; src="\$(name "\$2")"; [ -e "\$src" ] || src="\$(name "\$(cat "$T/live")")"
       [ "\$src" = "\$(name "\$3")" ] || cp "\$src" "\$(name "\$3")" ;;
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

: > "$T/events"; touch "$T/refuse"
out=$(ship demo "$T/work/demo" 2>&1); code=$?
check "the build that is live already is not shipped again (dokku would refuse it, and the way back)" \
  '[ $code = 0 ] && grep -q "already live" <<<"$out" && ! grep -q "build\|deploy" "$T/events" && tail -1 "$T/ships.tsv" | grep -q "demo.$s1.live"' "$code: $out"
rm "$T/refuse"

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
(BUILD_SLEEP=2 ship demo "$T/work/demo" --commit "$s1" > "$T/first.out" 2>&1) &
sleep 0.7
out=$(CONSOLE_CHAT=bbbbbbbb-2222 ship demo "$T/work/demo" 2>&1); wait
check "two chats shipping the same app go one after the other, never interleaved" \
  '[ "$(tr "\n" " " < "$T/events")" = "build demo:$s1 deploy demo:$s1 build demo:$s3 deploy demo:$s3 " ] && grep -q "waiting for it to finish" <<<"$out" && [ "$(cat "$T/live")" = "demo:$s3" ]' "$(tr '\n' ' ' < "$T/events") / $out"
check "a commit not yet on the mirror is pointed out" 'grep -q "not on the mirror" <<<"$out"' "$out"
git push -q origin main

for i in 4 5 6 7 8; do echo $i > app/page.txt; git commit -q -am $i; git push -q origin main; ship demo "$T/work/demo" >/dev/null 2>&1; done
n=$(ls "$T/images" | grep -cE '^demo_[0-9a-f]{7}$')
check "old images are cleared away, the newest few kept" '[ "$n" -le 5 ] && [ -e "$T/images/demo_$(git rev-parse --short=7 HEAD)" ]' "$n: $(ls "$T/images" | tr '\n' ' ')"

# The same commit shipped again as a new build: real dokku says "No changes detected" and exits 1.
# That was read as a refusal.
s8=$(git rev-parse --short=7 HEAD)
: > "$T/events"; touch "$T/as-dokku"
out=$(ship demo "$T/work/demo" --no-stamp 2>&1); code=$?
check "an image dokku already names is built again and put live by a rebuild, not called refused" \
  '[ $code = 0 ] && [ "$(tr "\n" " " < "$T/events")" = "build demo:$s8 tag dokku/demo:latest demo:before-$s8 rebuild demo " ] && tail -1 "$T/ships.tsv" | grep -q "demo.$s8.live"' "$out / $(cat "$T/events") / $(tail -1 "$T/ships.tsv")"
: > "$T/events"; touch "$T/broken"
out=$(ship demo "$T/work/demo" 2>&1); code=$?
check "a rebuild that never serves its build is undone: the image that was live goes back under the name, and is rebuilt" \
  '[ $code = 1 ] && [ "$(tr "\n" " " < "$T/events" | sed "s/^.*rebuild demo tag/tag/")" = "tag demo:before-$s8 demo:$s8 rebuild demo " ] && tail -1 "$T/ships.tsv" | grep -q "failed.*; put back"' "$out / $(cat "$T/events") / $(tail -1 "$T/ships.tsv")"
rm -f "$T/as-dokku" "$T/broken"

# --- per-chat working copies ------------------------------------------------------------------
export CHATWORK_ROOT="$T/work"
cw() { bash "$kit/chatwork.sh" "$@"; }
a=$(CONSOLE_CHAT=aaaaaaaa-1111 cw demo 2>/dev/null); b=$(CONSOLE_CHAT=bbbbbbbb-2222 cw demo 2>/dev/null)
check "each chat gets its own copy of a repository" '[ -d "$a/app" ] && [ -d "$b/app" ] && [ "$a" != "$b" ] && [ "$(CONSOLE_CHAT=aaaaaaaa-1111 cw demo 2>/dev/null)" = "$a" ]' "$a $b"
(cd "$a" && echo from-a > a.txt && git add -A && git commit -q -m a) && (cd "$b" && echo from-b > b.txt && git add -A && git commit -q -m b)
oa=$(CONSOLE_CHAT=aaaaaaaa-1111 cw --land demo 2>&1); ob=$(CONSOLE_CHAT=bbbbbbbb-2222 cw --land demo 2>&1)
check "both chats land their work on main, the second on top of the first" \
  'git -C "$T/demo.git" cat-file -e main:a.txt && git -C "$T/demo.git" cat-file -e main:b.txt && grep -q landed <<<"$oa$ob"' "$oa / $ob"
sb=$(git -C "$b" rev-parse --short=7 HEAD); shared=$(git -C "$T/work/demo" rev-parse --short=7 HEAD)
out=$(cd "$b" && HOME="$T" ship demo 2>&1)
check "ship with no folder, run inside a chat's own copy, ships that copy and not the shared checkout behind it" \
  '[ "$sb" != "$shared" ] && [ "$(cat "$T/live")" = "demo:$sb" ]' "$sb $shared $(cat "$T/live") $out"
out=$(cd "$T" && HOME="$T" ship demo 2>&1)
check "run from anywhere else, it ships the shared checkout as before" '[ "$(cat "$T/live")" = "demo:$shared" ]' "$(cat "$T/live") $out"
(cd "$a" && git pull -q --rebase && echo a-says > app/page.txt && git commit -q -am "a edits page") && (cd "$b" && echo b-says > app/page.txt && git commit -q -am "b edits page")
CONSOLE_CHAT=aaaaaaaa-1111 cw --land demo >/dev/null 2>&1
ob=$(CONSOLE_CHAT=bbbbbbbb-2222 cw --land demo 2>&1); code=$?
check "two chats changing the same lines: the second is stopped, told, and loses nothing" \
  '[ $code = 1 ] && grep -q "same lines" <<<"$ob" && [ "$(git -C "$T/demo.git" show main:app/page.txt)" = a-says ] && [ "$(cat "$b/app/page.txt")" = b-says ] && [ -z "$(git -C "$b" status --porcelain)" ]' "$ob"
od=$(CONSOLE_CHAT=bbbbbbbb-2222 cw --done demo 2>&1); oa=$(CONSOLE_CHAT=aaaaaaaa-1111 cw --done demo 2>&1)
check "a copy with work not on main is not removed; a landed one is" '[ -d "$b" ] && grep -q "not on main" <<<"$od" && [ ! -d "$a" ]' "$od / $oa"
# A squash onto main's tip from files older than it would undo what another chat landed in between.
c=$(CONSOLE_CHAT=cccccccc-3333 cw demo 2>/dev/null); d=$(CONSOLE_CHAT=dddddddd-4444 cw demo 2>/dev/null)
(cd "$d" && echo from-d > d.txt && printf 'top\nmiddle\nbottom\n' > shared.txt && git add -A && git commit -q -m d) && CONSOLE_CHAT=dddddddd-4444 cw --land demo >/dev/null 2>&1
(cd "$c" && echo from-c > c.txt && git add -A && git commit -q -m "wip c" && git fetch -q origin && git add -A && git reset -q --soft origin/main && git commit -q -m "c, squashed")
oc=$(CONSOLE_CHAT=cccccccc-3333 cw --land demo 2>&1); code=$?
check "a squashed commit that would undo another chat's landed work is stopped, and the files are named" \
  '[ $code = 1 ] && grep -q "d.txt" <<<"$oc" && git -C "$T/demo.git" cat-file -e main:d.txt && ! git -C "$T/demo.git" cat-file -e main:c.txt 2>/dev/null' "$oc"
fix=$(grep -o 'git read-tree -u --reset [0-9a-f]*' <<<"$oc")
(cd "$c" && $fix && git commit -q --amend --no-edit); oc=$(CONSOLE_CHAT=cccccccc-3333 cw --land demo 2>&1); code=$?
check "the way on that it prints keeps both chats' work, and then it lands" \
  '[ $code = 0 ] && [ "$(git -C "$T/demo.git" show main:d.txt)" = from-d ] && [ "$(git -C "$T/demo.git" show main:c.txt)" = from-c ]' "$oc"
(cd "$d" && git pull -q --rebase && printf 'top\nmiddle, by d\nbottom\n' > shared.txt && git commit -q -am "d again") && od=$(CONSOLE_CHAT=dddddddd-4444 cw --land demo 2>&1); code=$?
check "ordinary work on top of what others landed is not mistaken for undoing it" '[ $code = 0 ] && git -C "$T/demo.git" cat-file -e main:c.txt' "$od"
(cd "$c" && git pull -q --rebase && git rm -q d.txt && git commit -q -m "c removes d's file on purpose")
oc=$(CONSOLE_CHAT=cccccccc-3333 cw --land demo 2>&1); code=$?
check "work of this chat's own that changes another chat's earlier file is its to land" '[ $code = 0 ] && ! git -C "$T/demo.git" cat-file -e main:d.txt 2>/dev/null' "$oc"

# The same undoing, when the two chats also touched the same lines (git cannot merge them, and until
# 2026-12-17 that case went through unlooked at: a whole change of another chat's came off main).
e=$(CONSOLE_CHAT=eeeeeeee-5555 cw demo 2>/dev/null); f=$(CONSOLE_CHAT=ffffffff-6666 cw demo 2>/dev/null)
(cd "$f" && printf 'one\ntwo\nthree\nfour\nfive\n' > f.txt && printf 'top\nmiddle, by f\nbottom\n' > shared.txt && git add -A && git commit -q -m f) && CONSOLE_CHAT=ffffffff-6666 cw --land demo >/dev/null 2>&1
(cd "$e" && printf 'top\nmiddle, by e\nbottom\n' > shared.txt && echo from-e > e.txt && git add -A && git commit -q -m "wip e" && git fetch -q origin && git reset -q --soft origin/main && git commit -q -m "e, squashed from older files")
oe=$(CONSOLE_CHAT=eeeeeeee-5555 cw --land demo 2>&1); code=$?
check "undoing another chat's work is stopped even when both touched the same lines" \
  '[ $code = 1 ] && grep -q "f.txt" <<<"$oe" && [ "$(git -C "$T/demo.git" show main:f.txt | wc -l)" = 5 ] && ! git -C "$T/demo.git" cat-file -e main:e.txt 2>/dev/null' "$oe"
(cd "$e" && git checkout -q origin/main -- f.txt shared.txt && printf 'top\nmiddle, by e after f\nbottom\n' > shared.txt && git add -A && git commit -q --amend --no-edit)
oe=$(CONSOLE_CHAT=eeeeeeee-5555 cw --land demo 2>&1); code=$?
check "with their files put back and its own change made again, it lands, and one changed line of theirs is not mistaken for undoing" \
  '[ $code = 0 ] && git -C "$T/demo.git" cat-file -e main:f.txt && git -C "$T/demo.git" cat-file -e main:e.txt && [ "$(git -C "$T/demo.git" show main:shared.txt | sed -n 2p)" = "middle, by e after f" ]' "$oe"
exit $((bad > 0))
