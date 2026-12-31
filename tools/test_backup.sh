#!/usr/bin/env bash
# opsbox-backup against a made-up box: a real restic and real SQLite, with stand-ins for dokku, docker,
# the page and the phone. A copy is unreadable without its key and refused with another; it is read back;
# an app is put back over changed data and beside itself; a failed restore leaves the app as it was; and
# an empty box gets its files back (docs/ADR/K020).
#   tools/test_backup.sh <bin/opsbox-backup>
set -uo pipefail
cmd="$(readlink -f "$1")"; bad=0; t="$(mktemp -d)"; disk="$(mktemp -d /dev/shm/opsbox-backup.XXXXXX)"
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
has() { grep -qF -- "$2" <<<"$1" && echo ok; }
trap 'chmod -R u+rwX "$t" "$disk" 2>/dev/null; find "$t" "$disk" -depth -delete 2>/dev/null' EXIT
mkdir -p "$t/bin" "$t/deb"
if ! command -v restic >/dev/null; then
  (cd "$t/deb" && apt-get download restic >/dev/null 2>&1 && dpkg -x restic_*.deb x && cp x/usr/bin/restic "$t/bin/") || { echo "FAIL this check needs the restic package"; exit 1; }
fi

# --- the stand-ins: an app is a folder under $BOX/fake/<app>, a postgres database a text file ---
cat > "$t/bin/dokku" <<'SH'
#!/usr/bin/env bash
F="$OPSBOX_BACKUP_ROOT/fake"; mkdir -p "$F"; echo "$*" >> "$F/.said"
[ "$1" != --quiet ] || shift
case "$1" in
  apps:list) ls "$F" ;;
  apps:exists) [ -d "$F/$2" ] ;;
  apps:create) mkdir -p "$F/$2"; echo '{"NO_VHOST": "1"}' > "$F/$2/settings" ;;
  config:export) [ "$2 $3" = "--format json" ] && cat "$F/$4/settings" ;;
  config:import) [ "$2 $3 $4 $5 $7" = "--no-restart --replace --format json -" ] && cat > "$F/$6/settings" ;;&
  config:clear) echo '{}' > "$F/$3/settings" ;;
  ports:report) cat "$F/$2/ports" 2>/dev/null ;;
  ports:set) echo "$3" > "$F/$2/ports" ;;
  domains:report) cat "$F/$2/domains" 2>/dev/null ;;
  domains:set) echo "$3" > "$F/$2/domains" ;;
  postgres:*|redis:*) [ -e "$OPSBOX_BACKUP_ROOT/addon" ] || { echo " !     \`$1\` is not a dokku command." >&2; exit 1; } ;;&
  postgres:list) echo "=====> Postgres services"; for f in "$OPSBOX_BACKUP_ROOT"/pg-*; do echo "${f##*/pg-}"; done ;;
  postgres:app-links) if [ -f "$F/$2/pg" ]; then cat "$F/$2/pg"; else echo " !     nothing here" >&2; fi ;;
  postgres:create) echo empty > "$OPSBOX_BACKUP_ROOT/pg-$2" ;;
  postgres:link) echo "$2" > "$F/$3/pg" ;;
  config:import) if [ -e "$OPSBOX_BACKUP_ROOT/slow" ]; then sleep 3; fi ;;
  ps:stop) [ ! -e "$F/$2/stuck" ] && echo stopped > "$F/$2/state" ;;
  ps:start|ps:restart) echo running > "$F/$2/state" ;;
  git:from-image) echo "$3" > "$F/$2/image"; echo running > "$F/$2/state" ;;
esac
SH
cat > "$t/bin/docker" <<'SH'
#!/usr/bin/env bash
R="$OPSBOX_BACKUP_ROOT"
case "$1" in
  ps) for f in "$R"/pg-*; do [ -f "$f" ] && [ ! -e "$R/down-${f##*/pg-}" ] && echo "dokku.postgres.${f##*/pg-}"; done; exit 0 ;;
  image) exit 1 ;;
  exec) shift; [ "$1" != -i ] || shift; s=${1#dokku.postgres.}; shift; [ ! -e "$R/down-$s" ] || exit 1
    case "$*" in
      *pg_dump*) echo DUMP; cat "$R/pg-$s" ;;
      *"pg_restore --list"*) grep -q DUMP ;;
      *pg_restore*) in=$(cat); [ "${in%%$'\n'*}" = DUMP ] || exit 1; echo "${in#*$'\n'}" ;;
      *"select datname"*) echo "${s//-/_}" ;;
      *psql*) [ ! -e "$R/pg-broken" ] || exit 3; tail -n +2 > "$R/pg-$s" ;;
    esac ;;
esac
SH
cat > "$t/bin/curl" <<'SH'
#!/usr/bin/env bash
R="$OPSBOX_BACKUP_ROOT"; h=$(printf '%s\n' "$@" | sed -n 's/^Host: //p'); a=${h%%.*}
# The page answers while the app runs and its data is not of the kind that breaks it.
if [ "$(cat "$R/fake/$a/state" 2>/dev/null)" = running ] && [ ! -e "$R/var/lib/dokku/data/storage/$a/breaks-the-page" ]; then echo 200; else echo 502; fi
SH
printf '#!/usr/bin/env bash\n[ ! -e "$OPSBOX_BACKUP_ROOT/offline" ] || exit 1\necho "$1 | $2" >> "$OPSBOX_BACKUP_ROOT/told"\n' > "$t/bin/opsbox-notify"
# dokku's own account has the number the box says it has; giving files to it is written down, as only root can do it.
cat > "$t/bin/id" <<'SH'
#!/usr/bin/env bash
if [ "$*" = "-u dokku" ]; then cat "$OPSBOX_BACKUP_ROOT/dokku-number" 2>/dev/null || /usr/bin/id -u; else exec /usr/bin/id "$@"; fi
SH
for x in chown chgrp; do printf '#!/usr/bin/env bash\nif [ "$1" = -h ]; then echo "%s $*" >> "$OPSBOX_BACKUP_ROOT/given"; else exec /usr/bin/%s "$@"; fi\n' $x $x > "$t/bin/$x"; done
printf '#!/usr/bin/env bash\ntouch "$OPSBOX_BACKUP_ROOT/shipped"; echo "$PWD $*" >> "$OPSBOX_BACKUP_ROOT/shipped"; [ "$2" != bad ] || exit 1; echo running > "$OPSBOX_BACKUP_ROOT/fake/$2/state"\n' > "$t/bin/opsbox-app-deploy"
chmod +x "$t"/bin/*
export PATH="$t/bin:$PATH" OPSBOX_BACKUP_WAIT=1

box() {  # <folder>: a box with the kit's settings and no apps
  mkdir -p "$1"/{etc/opsbox,etc/console-keys,srv/git,var/lib/dokku/data/storage,fake,var/lib/opsbox/blessed}
  printf 'OPSBOX_DOMAIN=example.net\nOPSBOX_AGENT_USER=no-such-agent\nOPSBOX_OPS_APP=ops\nOPSBOX_BACKUP_DEST=\nOPSBOX_BACKUP_KEEP=30\n' > "$1/etc/opsbox/opsbox.env"
}
B() { OPSBOX_BACKUP_ROOT="$box" bash "$cmd" "$@" 2>&1 < /dev/null; }
q() { sqlite3 "$1" "$2" 2>&1; }
box="$t/one"; box "$box"; D="$box/var/lib/dokku/data/storage"
mkdir -p "$D/shop/media" "$D/ops" "$box/fake/shop" "$box/fake/ops" "$box/home/no-such-agent/.claude/projects/p" "$box/home/no-such-agent/work" "$box/etc/cloudflared"
q "$D/shop/it's 100% [new] #1.sqlite3" "create table t(x); insert into t values('odd name');"
q "$D/shop/db.sqlite3" "pragma journal_mode=wal; create table t(x); insert into t values('PLAINWORD first');" >/dev/null
echo "a photo PLAINWORD" > "$D/shop/media/a.jpg"; echo "not a database" > "$D/shop/media/Thumbs.db"
q "$D/ops/db.sqlite3" "create table u(x); insert into u values('owner');"
touch "$box/addon"; echo "table rows one" > "$box/pg-shop-db"; echo shop-db > "$box/fake/shop/pg"
echo shop.example.net > "$box/fake/shop/domains"; echo http:80:5000 > "$box/fake/shop/ports"; echo running > "$box/fake/shop/state"
cat > "$box/fake/shop/settings" <<'JS'
{"COLOR": "red", "DATABASE_URL": "postgres://u:p@dokku-postgres-shop-db:5432/shop_db", "NOTE": "two\nlines \"$HOME\"", "SSO_KEY": "old-pass", "DOKKU_X": "then"}
JS
echo '{"SECRET_KEY": "console-secret"}' > "$box/fake/ops/settings"
echo "abc1234 https://shop.example.net/" > "$box/var/lib/opsbox/blessed/shop"
git init -q --bare "$box/srv/git/shop.git"; echo saved > "$box/etc/console-keys/k"; echo '{"id":1}' > "$box/etc/cloudflared/x.json"
echo '{"said":"hello"}' > "$box/home/no-such-agent/.claude/projects/p/c.jsonl"; echo notes > "$box/home/no-such-agent/work/BOX.md"
echo TOKEN=x > "$box/etc/opsbox/claude.env"

# --- places it will not write to ---
out=$(B setup --to "$t/same-disk"); check "a folder on this computer's own disk is refused" "$(has "$out" "not mounted")" "$out"
out=$(B setup --to "$disk/a b"); check "a place with a space is refused" "$(has "$out" "without spaces")" "$out"

# --- a box from before: a dated folder, a place in its settings and no key ---
place="$disk/copies"; mkdir -p "$place/20260101T0340Z/x"
sed -i "s#^OPSBOX_BACKUP_DEST=.*#OPSBOX_BACKUP_DEST=$place#" "$box/etc/opsbox/opsbox.env"
B schedule >/dev/null; check "its last dated folder counts until the first new run" "$([ -e "$box/var/lib/opsbox/backup-runs/20260101T0340Z" ] && echo ok)"
check "the night's job is set, and the health watch reads the runs" "$(grep -q 'opsbox-backup nightly' "$box/etc/cron.d/opsbox-backup" && grep -q 'BACKUP_ROOT=.*/backup-runs' "$box/etc/systemd/system/opsbox-box-health.service.d/backup.conf" && echo ok)"
out=$(B); rc=$?
check "its first run copies everything" "$([ $rc = 0 ] && has "$out" "3 sqlite databases, 1 postgres dumps")" "$rc $out"
check "  says the old folders are left, and leaves them" "$([ -d "$place/20260101T0340Z/x" ] && has "$out" "left as they are")" "$out"
check "  leaves a dated marker" "$([ "$(ls "$box/var/lib/opsbox/backup-runs" | wc -l)" = 2 ] && echo ok)"
check "  cleans up its working files" "$([ ! -e "$box/var/lib/opsbox/backup-staging" ] && echo ok)"
key=$(cat "$box/etc/opsbox/backup.key" 2>/dev/null)
check "the key is six groups, and root's alone" "$([[ "$key" =~ ^([A-Z0-9]{5}-){5}[A-Z0-9]{5}$ ]] && [ "$(stat -c %a "$box/etc/opsbox/backup.key")" = 600 ] && echo ok)"
check "the key is not said by a run" "$([ -n "$key" ] && ! grep -qF "$key" <<<"$out" && echo ok)"
check "nothing at the place can be read without it" "$(! grep -rqa -e PLAINWORD -e shop -e console-secret "$place/opsbox-encrypted" && echo ok)"
out=$(RESTIC_PASSWORD=wrong restic -r "$place/opsbox-encrypted" --no-cache snapshots 2>&1); check "another key opens nothing" "$(has "$out" "wrong password")" "$out"
out=$(B); check "a second run does not speak of the old folders again" "$(! grep -q "left as they are" <<<"$out" && echo ok)" "$out"

# --- the key is shown in a terminal only, and typed back ---
out=$(B key); check "the key is not shown to an agent" "$(has "$out" "terminal only" >/dev/null && ! grep -qF "$key" <<<"$out" && echo ok)" "$out"
out=$( (sleep 1; echo wrong; sleep 0.3; echo "${key##*-}" | tr A-Z a-z; sleep 0.5) | OPSBOX_BACKUP_ROOT="$box" script -qec "bash '$cmd' key" /dev/null 2>&1)
check "in a terminal it is shown, and typed back" "$(grep -qF "$key" <<<"$out" && has "$out" "not the last five" >/dev/null && [ -s "$box/var/lib/opsbox/backup-key-kept" ] && echo ok)" "$out"

# --- reading back ---
out=$(B list); check "the copies are listed" "$([ "$(grep -cE '^[0-9a-f]{8} 20[0-9-]{8} [0-9:]{5}$' <<<"$out")" -ge 1 ] && echo ok)" "$out"
out=$(B check); check "a check restores every database as practice" "$(has "$out" "3 sqlite databases and 1 postgres dumps came back whole")" "$out"
first=$(B list | tail -1 | cut -d' ' -f1)

# --- an app put back over changed data ---
q "$D/shop/db.sqlite3" "delete from t; insert into t values('spoiled');"; rm "$D/shop/media/a.jpg"; echo later > "$D/shop/later"; echo "table rows two" > "$box/pg-shop-db"
sed -i "s/red/blue/; s/u:p@/u:NEW@/; s/old-pass/new-pass/; s/then/now/" "$box/fake/shop/settings"
B run >/dev/null
out=$(B restore shop --run "$first"); rc=$?; env=$(cat "$box/fake/shop/settings")
check "the app is back and its page answers" "$([ $rc = 0 ] && has "$out" "its page answers")" "$rc $out"
check "  its database, files and postgres are of that copy" "$([ "$(q "$D/shop/db.sqlite3" 'select x from t')" = "PLAINWORD first" ] && [ -f "$D/shop/media/a.jpg" ] && [ ! -e "$D/shop/later" ] && [ "$(cat "$box/pg-shop-db")" = "table rows one" ] && echo ok)" "$(ls -R "$D/shop"; cat "$box/pg-shop-db")"
check "  a database with an odd name, and a file that only looks like one, too" "$([ "$(q "$D/shop/it's 100% [new] #1.sqlite3" 'select x from t')" = "odd name" ] && [ "$(cat "$D/shop/media/Thumbs.db")" = "not a database" ] && echo ok)" "$(ls "$D/shop")"
check "  its settings are too, but not what this box gave it" "$(has "$env" '"COLOR": "red"' >/dev/null && has "$env" '"DOKKU_X": "now"' >/dev/null && has "$env" "u:NEW@" >/dev/null && has "$env" "new-pass" >/dev/null && has "$env" 'two\nlines \"$HOME\"')" "$env"
kept=$(ls -d "$box"/var/lib/dokku/data/before-restore/shop-* | tail -1)
check "  what was there is kept beside it" "$([ "$(q "$kept/storage/db.sqlite3" 'select x from t')" = spoiled ] && [ -f "$kept/shop-db.shop_db.dump" ] && echo ok)" "$(ls -R "$kept")"

# --- a restore that does not work leaves the app as it was ---
touch "$D/shop/breaks-the-page"; B run >/dev/null; rm "$D/shop/breaks-the-page"; echo now > "$D/shop/now"; echo "table rows three" > "$box/pg-shop-db"
out=$(B restore shop); rc=$?
check "data that breaks the page is taken out again" "$([ $rc = 1 ] && [ -f "$D/shop/now" ] && [ ! -e "$D/shop/breaks-the-page" ] && [ "$(cat "$box/pg-shop-db")" = "table rows three" ] && [ "$(cat "$box/fake/shop/state")" = running ] && echo ok)" "$rc $out"
touch "$box/pg-broken"; out=$(B restore shop --run "$first"); rc=$?; find "$box/pg-broken" -delete
check "a database that will not go in changes nothing" "$([ $rc = 1 ] && [ -f "$D/shop/now" ] && [ "$(cat "$box/pg-shop-db")" = "table rows three" ] && [ "$(cat "$box/fake/shop/state")" = running ] && echo ok)" "$rc $out"
out=$(B restore nothere); check "an app no copy has is said, with the ones it has" "$(has "$out" "It has: ops shop")" "$out"

# --- a restore that is cut off half way, as by a closed terminal ---
touch "$box/slow"; sed -i "s/red/green/" "$box/fake/shop/settings"; OPSBOX_BACKUP_ROOT="$box" bash "$cmd" restore shop --run "$first" > "$t/cut" 2>&1 < /dev/null & cut=$!
for _ in $(seq 100); do [ ! -e "$D/shop/now" ] && break; sleep 0.1; done; sleep 0.5; kill -TERM "$cut"; wait "$cut"; rc=$?; sleep 3; find "$box/slow" -delete
check "a restore cut off half way puts the app back and starts it" "$([ $rc = 1 ] && [ -f "$D/shop/now" ] && [ "$(cat "$box/pg-shop-db")" = "table rows three" ] && [ "$(cat "$box/fake/shop/state")" = running ] && grep -q green "$box/fake/shop/settings" && echo ok)" "$rc $(cat "$t/cut" "$box/pg-shop-db" "$box/fake/shop/state")"
# --- an account with another number than the copy's ---
echo 4242 > "$box/dokku-number"; out=$(B restore shop); find "$box/dokku-number" -delete
check "restored files go to the account's number on this computer" "$(grep -q "^chown -h 4242 .*/shop/media" "$box/given" 2>/dev/null && grep -q "^chgrp -h 4242" "$box/given" && echo ok)" "$out"

# --- a database service that is stopped ---
touch "$box/down-shop-db"; echo "rows of the other" > "$box/pg-other"; out=$(B); rc=$?
check "a stopped database is said and counted, and the rest is copied" "$([ $rc = 3 ] && has "$out" "postgres service shop-db does not answer" >/dev/null && has "$out" "1 postgres dumps")" "$rc $out"
find "$box/down-shop-db" "$box/pg-other" -delete

# --- beside itself ---
out=$(B restore shop --run "$first" --as shop-look); rc=$?; env=$(cat "$box/fake/shop-look/settings" 2>/dev/null)
check "a copy runs beside the app under its own name" "$([ $rc = 0 ] && [ "$(q "$D/shop-look/db.sqlite3" 'select x from t')" = "PLAINWORD first" ] && [ "$(cat "$box/pg-shop-look-db")" = "table rows one" ] && echo ok)" "$rc $out"
check "  with its own address and no pass from the console" "$(has "$env" '"APP_HOST": "shop-look.example.net"' >/dev/null && ! grep -q "SSO_KEY\|shop-db" <<<"$env" && echo ok)" "$env"
check "  and the app itself is untouched" "$([ -f "$D/shop/now" ] && [ "$(cat "$box/pg-shop-db")" = "table rows three" ] && echo ok)"
out=$(B restore shop --as shop-look); check "a name that is taken is refused" "$(has "$out" "already")" "$out"

# --- the night: the owner hears of a failure once ---
mv "$place" "$place-gone"; mkdir "$disk/x"; find "$disk/x" -delete; sed -i "s#^OPSBOX_BACKUP_DEST=.*#OPSBOX_BACKUP_DEST=$t/unplugged/copies#" "$box/etc/opsbox/opsbox.env"
touch "$box/offline"; B nightly >/dev/null; [ -s "$box/var/lib/opsbox/backup-failed" ] && [ ! -e "$box/told" ]; quiet=$?; find "$box/offline" -delete
B nightly >/dev/null; B nightly >/dev/null
check "a failure nobody could hear is said the next night" "$([ $quiet = 0 ] && grep -q "needs you" "$box/told" && echo ok)"
check "a disk that is not there is told once, not every night" "$([ "$(grep -c "needs you" "$box/told")" = 1 ] && [ ! -e "$t/unplugged" ] && echo ok)" "$(cat "$box/told")"
mv "$place-gone" "$place"; sed -i "s#^OPSBOX_BACKUP_DEST=.*#OPSBOX_BACKUP_DEST=$place#" "$box/etc/opsbox/opsbox.env"
find "$box/var/lib/opsbox/backup-checked" -delete; out=$(B nightly)
check "and once when it works again, with the week's practice restore" "$([ "$(grep -c "works again" "$box/told")" = 1 ] && has "$out" "practice restore of copy")" "$(cat "$box/told") $out"

mv "$place" "$place-gone"; out=$(B); rc=$?
check "a known place that is empty is not taken for a new one" "$([ $rc = 1 ] && has "$out" "not at $place any more" >/dev/null && [ ! -e "$place" ] && echo ok)" "$rc $out"
find "$place" -delete 2>/dev/null; mv "$place-gone" "$place"

# --- a box whose apps never needed a database: dokku has no such command there ---
one="$box"; box="$t/plain"; box "$box"; mkdir -p "$box/fake/notes" "$box/var/lib/dokku/data/storage/notes"; echo '{"A": "1"}' > "$box/fake/notes/settings"; echo running > "$box/fake/notes/state"
out=$(B setup --to "$disk/plain"); rc=$?; out2=$(B restore notes); rc2=$?
check "a box without the database add-on is copied and restored" "$([ "$rc $rc2" = "0 0" ] && has "$out" "backups are on")" "$rc $out $rc2 $out2"
box="$one"

# --- a new computer ---
mv "$box" "$t/lost"; box "$box";      # the same folder: a real box is always at /
mkdir -p "$box/fake/ops" "$box/var/lib/dokku/data/storage/ops"; D="$box/var/lib/dokku/data/storage"
touch "$box/addon"; echo '{"SECRET_KEY": "fresh"}' > "$box/fake/ops/settings"; echo empty > "$box/pg-shop-db"
out=$(B setup --to "$place"); check "a new box does not take over another's copies" "$(has "$out" "another recovery key" >/dev/null && grep -q '^OPSBOX_BACKUP_DEST=$' "$box/etc/opsbox/opsbox.env" && echo ok)" "$out"
echo AAAAA-BBBBB > "$t/wrong"; out=$(B restore-box --from "$place" --key-file "$t/wrong"); check "a whole box is refused with another key" "$(has "$out" "not the key")" "$out"
tr 'A-Z-' 'a-z ' <<<"$key" > "$t/key"
out=$(B restore-box --from "$place" --run "$first" --key-file "$t/key"); rc=$?
check "with its key, typed in small letters, the box comes back" "$([ $rc = 0 ] && has "$out" "Back: ops")" "$rc $out"
check "  repositories, saved keys, conversations and notes" "$([ -d "$box/srv/git/shop.git" ] && [ -f "$box/etc/console-keys/k" ] && [ -f "$box/home/no-such-agent/.claude/projects/p/c.jsonl" ] && [ -f "$box/home/no-such-agent/work/BOX.md" ] && [ -f "$box/etc/opsbox/claude.env" ] && [ -f "$box/etc/cloudflared/x.json" ] && echo ok)" "$out"
check "  the app's data and settings, without the old database address" "$([ "$(q "$D/shop/db.sqlite3" 'select x from t')" = "PLAINWORD first" ] && grep -q '"COLOR": "red"' "$box/fake/shop/settings" && ! grep -q DATABASE_URL "$box/fake/shop/settings" && echo ok)" "$(cat "$box/fake/shop/settings")"
check "  the app shipped at the commit that was live, its postgres filled" "$(grep -q 'work/shop --app shop --port 5000 --postgres --public --commit abc1234' "$box/shipped" && [ "$(cat "$box/pg-shop-db")" = "table rows one" ] && echo ok)" "$(cat "$box/shipped") $(cat "$box/pg-shop-db")"
check "  the console has its owner back" "$([ "$(q "$D/ops/db.sqlite3" 'select x from u')" = owner ] && grep -q console-secret "$box/fake/ops/settings" && echo ok)"
echo TOKEN=newer > "$box/etc/opsbox/claude.env"; echo newer > "$box/etc/console-keys/k"; echo '{"id":2}' > "$box/etc/cloudflared/x.json"; echo '{"said":"newer"}' > "$box/home/no-such-agent/.claude/projects/p/c.jsonl"
out=$(B restore-box --from "$place" --run "$first" --key-file "$t/key"); had=$(grep -rl newer "$box/var/lib/dokku/data/before-restore" | sed 's#.*/box-[^/]*/##' | sort | tr '\n' ' ')
check "  run again, what it replaces is kept: settings, keys and conversations" "$([ "$had" = "console-keys/k home/.claude/projects/p/c.jsonl settings/claude.env " ] && echo ok)" "$had $out"
check "  and the tunnel this computer has stays" "$(grep -q 2 "$box/etc/cloudflared/x.json" && has "$out" "tunnel of its own")" "$out"
out=$(B); rc=$?; check "and it goes on with the same copies" "$([ $rc = 0 ] && [ "$(B list | wc -l)" -ge 1 ] && echo ok)" "$rc $out"

# --- the owner at a terminal: a place typed in, and the key of the copies already there ---
box="$t/three"; box "$box"
out=$( (sleep 1; echo "$place"; sleep 3; echo "$key"; sleep 1) | OPSBOX_BACKUP_ROOT="$box" script -qec "bash '$cmd' setup" /dev/null 2>&1)
check "setup in a terminal takes a place and an earlier key, and ends with backups on" "$(has "$out" "practice restore of copy" >/dev/null && has "$out" "backups are on" >/dev/null && [ "$(cat "$box/etc/opsbox/backup.key")" = "$key" ] && ! grep -q "WAITING" <<<"$out" && ! grep -q "$key" <<<"${out#*will not be shown}" && [ -f "$box/etc/cron.d/opsbox-backup" ] && echo ok)" "$(sed "s/$key/<key>/" <<<"$out")"
[ "$bad" = 0 ] && echo "backup: all good"
exit "$bad"
