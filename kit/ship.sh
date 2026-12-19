#!/usr/bin/env bash
# Put one commit of one app live on this box, the same way every time, from any chat.
#
#   ship <app> [repo dir]            the repo's HEAD; the repo defaults to ~/work/<app>
#     --commit <ref>                 another commit
#     --image <image>                an image already built for that commit (skips the build)
#     --url <https://...>            the page that carries the build stamp (default: https://<app>.<domain>/)
#     --stamp-file <path>            where the short sha is written in the export (default app/build_sha.txt
#                                    when the commit has an app/ folder)
#     --no-stamp                     the app does not stamp its build: the page only has to answer
#     --check <url>                  another address that must answer 200 or a redirect (repeatable)
#     --keep <n>                     images of this app to keep afterwards (default 4)
#   ship --log [n]                   the last ships, newest last
#
# What it guarantees:
#   - one ship of an app at a time: a second waits its turn instead of interleaving with the first;
#   - the image is built from a clean export of the commit, never from a working folder another
#     chat may be editing;
#   - done means the live page serves this build; if it does not, the image that was live is put back.
#     A page under this box's domain is asked of nginx here, the server the tunnel hands requests to,
#     and then, once the tunnel is proven (OPSBOX_TUNNEL=1), of the public address as well;
#   - every ship, good or bad, is a line in the ledger with the chat that ran it;
#   - old images of the app are removed so the disk does not fill.
#   - a stamped ship is recorded for the canary (opsbox-canary), which keeps checking it.
# An app with its own way to ship (a repository whose rules say otherwise) keeps it: read them first.
# A new app is provisioned first: opsbox-app-deploy does that and then calls this.
set -euo pipefail
# shellcheck disable=SC1091
[ -n "${OPSBOX_DOMAIN:-}" ] || { [ -r /etc/opsbox/opsbox.env ] && . /etc/opsbox/opsbox.env; }
DOMAIN=${OPSBOX_DOMAIN:?OPSBOX_DOMAIN is not set (/etc/opsbox/opsbox.env)}
DOKKU=${SHIP_DOKKU:-sudo dokku}; DOCKER=${SHIP_DOCKER:-sudo docker}
# FETCH [curl options] <url>. A name under this box's domain is asked of nginx on this box with that
# Host header: the same answer the tunnel would carry, whether or not the tunnel is up.
fetch_default() {
  local u="${*: -1}" h p; local -a opts=("${@:1:$#-1}")
  h=$(printf '%s' "$u" | sed -E 's#^https?://([^/:]+).*#\1#'); p=$(printf '%s' "$u" | sed -E 's#^https?://[^/]+##')
  case "$h" in
    *".$DOMAIN"|"$DOMAIN") curl -s -m 20 "${opts[@]}" -H "Host: $h" -H "X-Forwarded-Proto: https" "http://127.0.0.1${p:-/}" ;;
    *) curl -s -m 20 "${opts[@]}" "$u" ;;
  esac
}
FETCH=${SHIP_FETCH:-fetch_default}
STATE=${CONSOLE_STATE_DIR:-$HOME/claude-control}; LEDGER=${SHIP_LEDGER:-$STATE/live/ships.tsv}
# Where only this account writes: in a folder every account can write, anyone could hold the lock
# and no ship would start.
LOCKS=${SHIP_LOCKS:-$HOME/claude-control/live}
[ -d "$LOCKS" ] && [ -w "$LOCKS" ] || LOCKS=/run/lock

if [ "${1:-}" = --log ]; then tail -n "${2:-15}" "$LEDGER" 2>/dev/null | column -t -s $'\t' || true; exit 0; fi
app="${1:-}"; [ -n "$app" ] && [ "${app#-}" = "$app" ] || { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
shift
repo=""; commit=HEAD; image=""; url=""; stamp_file=""; stamp=1; keep=4; checks=()
while [ $# -gt 0 ]; do
  case "$1" in
    --commit) commit="$2"; shift ;; --image) image="$2"; shift ;; --url) url="$2"; shift ;;
    --stamp-file) stamp_file="$2"; shift ;; --no-stamp) stamp=0 ;; --check) checks+=("$2"); shift ;;
    --keep) keep="$2"; shift ;; -*) echo "ship: unknown option $1" >&2; exit 2 ;; *) repo="$1" ;;
  esac
  shift
done
if [ -z "$repo" ]; then
  # Run from inside a copy of this app's repository (a chat's own copy), that copy is the one meant:
  # the shared ~/work/<app> may be commits behind it, and shipping that would put old work live.
  here="$(git rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -n "$here" ] && { [ "$(basename "$here")" = "$app" ] || [ "$(basename "$(git -C "$here" remote get-url origin 2>/dev/null || true)" .git)" = "$app" ]; }; then
    repo="$here"
  else
    repo="$HOME/work/$app"
  fi
fi
git -C "$repo" rev-parse -q --verify "$commit^{commit}" >/dev/null || { echo "ship: no commit $commit in $repo" >&2; exit 2; }
full=$(git -C "$repo" rev-parse "$commit^{commit}"); sha=${full:0:7}
who="${CONSOLE_CHAT:-}"; who="${who:0:8}"
t0=$(date +%s)
note() { mkdir -p "$(dirname "$LEDGER")"; printf '%s\t%s\t%s\t%s\t%s\t%ss\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$app" "$sha" "$1" "${who:--}" "$(( $(date +%s) - t0 ))" "${2:-}" >> "$LEDGER"; }

# One ship of this app at a time.
if [ -z "${SHIP_LOCKED:-}" ]; then
  exec 9>"$LOCKS/ship-$app.lock"
  if ! flock -n 9; then echo "==> another chat is shipping $app: waiting for it to finish"; flock -w 1800 9 || { echo "ship: gave up waiting for the other ship of $app" >&2; exit 1; }; fi
fi

if [ -z "$url" ]; then
  host=$($DOKKU domains:report "$app" --domains-app-vhosts 2>/dev/null | tr ' ' '\n' | grep -m1 -F ".$DOMAIN" || true)
  url="https://${host:-$app.$DOMAIN}/"
fi
if [ $stamp = 1 ] && [ -z "$stamp_file" ]; then
  if git -C "$repo" cat-file -e "$full:app" 2>/dev/null; then stamp_file=app/build_sha.txt; else stamp=0; fi
fi
live_stamp() { $FETCH "$url" | grep -o 'build-[0-9a-f]\{7,\}' | head -1 | cut -d- -f2 | cut -c1-7; }
answers() { case "$($FETCH -o /dev/null -w '%{http_code}' "$1")" in 200|301|302) return 0 ;; *) return 1 ;; esac; }

git -C "$repo" merge-base --is-ancestor "$full" "$(git -C "$repo" rev-parse -q --verify origin/HEAD 2>/dev/null || git -C "$repo" rev-parse -q --verify origin/main 2>/dev/null || echo "$full")" 2>/dev/null \
  || echo "   note: $sha is not on the mirror's main branch yet. Push it so the laptop can pull it."

# Dokku refuses an image it already runs ("No changes detected"), and would refuse the way back too.
if [ $stamp = 1 ] && [ "$(live_stamp)" = "$sha" ]; then
  note live "already live"; echo "==> build-$sha is already live; nothing to ship"
  if [ -z "${SHIP_FETCH:-}" ] && [ -d /var/lib/opsbox/blessed ]; then
    printf '%s %s\n' "$sha" "$url" | sudo tee "/var/lib/opsbox/blessed/$app" >/dev/null || true
  fi
  exit 0
fi

if [ -z "$image" ]; then
  image="$app:$sha"
  tmp=$(mktemp -d); trap 'rm -rf "${tmp:?}"' EXIT
  git -C "$repo" archive --format=tar "$full" | tar -x -C "$tmp"
  [ $stamp = 1 ] && { mkdir -p "$tmp/$(dirname "$stamp_file")"; echo "$sha" > "$tmp/$stamp_file"; }
  echo "==> building $image from a clean export of $sha"
  $DOCKER build -q -t "$image" "$tmp" >/dev/null || { note failed "the build failed"; echo "ship: the build failed; nothing was changed" >&2; exit 1; }
fi

# The way back: whatever image is running now, under a name of its own.
before="$app:before-$sha"
# What is running, not what was built last: a build whose deploy never went live is `latest` too.
running=$($DOCKER ps -q --filter "label=com.dokku.app-name=$app" 2>/dev/null | head -1 || true)
now=$([ -n "$running" ] && $DOCKER inspect -f '{{.Image}}' "$running" 2>/dev/null || true)
$DOCKER tag "${now:-dokku/$app:latest}" "$before" 2>/dev/null || before=""
was=$( [ $stamp = 1 ] && live_stamp || true )
echo "==> live is ${was:-unstamped}; shipping $sha"
ok=1; why=""; renamed=0
said=$($DOKKU git:from-image "$app" "$image" 2>&1) || {
  # A commit shipped before and built anew (an app with no stamp, or a stamp file added since):
  # dokku's source names this image already, so it answers "No changes detected" and exits 1. The
  # name holds the new build now, and a rebuild puts it live. It used to be read as a refusal.
  if grep -q 'No changes detected' <<<"$said"; then
    renamed=1; $DOKKU ps:rebuild "$app" >/dev/null 2>&1 || { ok=0; why="dokku could not rebuild $app from $image"; }
  else
    said=$(grep -v '^[[:space:]]*$' <<<"$said" | tail -1 | tr -d '\t' | cut -c1-100 || true)
    ok=0; why="dokku refused the image${said:+ ($said)}"
  fi
}
if [ $ok = 1 ]; then
  ok=0; why="the live page never served build-$sha"
  for _ in $(seq 1 "${SHIP_TRIES:-25}"); do
    if [ $stamp = 1 ]; then [ "$(live_stamp)" = "$sha" ] && { ok=1; break; }
    else answers "$url" && { ok=1; break; }; why="$url did not answer"; fi
    sleep "${SHIP_PAUSE:-3}"
  done
fi
if [ $ok = 1 ]; then
  for c in "${checks[@]:-}"; do [ -z "$c" ] || answers "$c" || { ok=0; why="$c did not answer"; break; }; done
fi
if [ $ok = 0 ]; then
  echo "FAILED: $why" >&2
  # After a rebuild the name dokku deploys holds the build that failed: the image that was live
  # goes back under that name and is rebuilt.
  if [ -n "$before" ] && back=$( if [ $renamed = 1 ]; then $DOCKER tag "$before" "$image" && $DOKKU ps:rebuild "$app"; else $DOKKU git:from-image "$app" "$before"; fi 2>&1 ); then
    note failed "$why; put back ${was:-the previous image}"; echo "put back ${was:+build-$was }(the image that was live)" >&2
  else
    back=$(grep -v '^[[:space:]]*$' <<<"${back:-}" | tail -1 | tr -d '\t' | cut -c1-100 || true)
    note failed "$why; NOT put back${back:+ ($back)}"; echo "could not put the previous image back: $app needs a look now${back:+ ($back)}" >&2
  fi
  exit 1
fi
# The same question asked of the public address, once the tunnel is proven. A failure here is not put
# back: this box serves the new build, and an older image would not mend the road to it.
if [ -z "${SHIP_FETCH:-}" ] && [ "${OPSBOX_TUNNEL:-0}" = 1 ]; then
  pub=""
  for _ in 1 2 3 4 5 6 7 8; do
    if [ $stamp = 1 ]; then pub=$(curl -s -m 20 "$url" | grep -o 'build-[0-9a-f]\{7,\}' | head -1 | cut -d- -f2 | cut -c1-7 || true); [ "$pub" = "$sha" ] && break
    else pub=$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$url" || true); case "$pub" in 200|301|302) pub=$sha; break ;; esac; fi
    sleep 3
  done
  if [ "$pub" != "$sha" ]; then
    note failed "this box serves build-$sha but the public address does not (got: ${pub:-nothing})"
    echo "FAILED: this box serves the new build, but $url does not through the tunnel (got: ${pub:-nothing}). Run: sudo opsbox-doctor" >&2
    exit 1
  fi
fi
note live "${was:+was $was}"
echo "live: ${url} serves $( [ $stamp = 1 ] && echo "build-$sha" || echo "$sha (unstamped, answering)" )"
if [ -z "${SHIP_FETCH:-}" ] && [ $stamp = 1 ] && [ -d /var/lib/opsbox/blessed ]; then
  printf '%s %s\n' "$sha" "$url" | sudo tee "/var/lib/opsbox/blessed/$app" >/dev/null || true
fi
# A new app's person is waiting: from its third ship within the hour, say how to waste none of it, never how to do less (K007).
born=$(awk -F'\t' -v a="$app" '$2 == a { print $1; exit }' "$LEDGER" 2>/dev/null || true)
ships=$({ awk -F'\t' -v a="$app" '$2 == a && $4 == "live" && $7 !~ /already live/' "$LEDGER" 2>/dev/null || true; } | wc -l)
age=$(( $(date +%s) - $(date -d "${born:-1970-01-01}" +%s 2>/dev/null || echo 0) ))
if [ "$ships" -ge 3 ] && [ "$age" -lt 3600 ]; then
  echo "note: $app is new (first shipped $((age / 60)) min ago) and this is its ship $ships. Its person is waiting: gather every fix this round found into the next ship. Where the trial itself was wrong, run again only its failed part; after a fix to the app, the whole look again. Never answer before every line scores 8 (DESIGN.md 6 and 7)."
fi

# Keep the newest few images of this app; the one that was live stays as the way back.
$DOCKER images "$app" --format '{{.Tag}}' 2>/dev/null | grep -E '^[0-9a-f]{7,12}$' | tail -n +"$((keep + 1))" | while read -r tag; do
  [ "$tag" = "$sha" ] || [ "$tag" = "$was" ] || $DOCKER rmi "$app:$tag" >/dev/null 2>&1 || true
done || true
$DOCKER images "$app" --format '{{.Tag}}' 2>/dev/null | grep '^before-' | grep -v "^before-$sha$" | while read -r tag; do $DOCKER rmi "$app:$tag" >/dev/null 2>&1 || true; done || true
exit 0
