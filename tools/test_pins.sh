#!/usr/bin/env bash
# Every download is checked against its own sha256, and the browser is a recent one (docs/ADR/K010,
# R-28). No network and no docker: downloads come from a stand-in for curl.
#   tools/test_pins.sh [--release] [repo]
# --release: a browser pin more than 90 days old fails instead of warning, and its made date must be
# the image's own (that part needs docker).
set -uo pipefail
release=0
if [ "${1:-}" = --release ]; then release=1; shift; fi
root="$(cd "${1:-$(dirname "$0")/..}" && pwd)"
bad=0
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
t="$(mktemp -d)"
trap 'find "$t" -depth -delete 2>/dev/null' EXIT

# --- fetch_pinned: the pinned file is taken, a file one byte different is refused ---------------------
mkdir "$t/bin" "$t/srv"
cat > "$t/bin/curl" <<'SH'
#!/usr/bin/env bash
# Serves $SRV/<last part of the address> to wherever -o says, as curl would.
out="" url=""
while [ $# -gt 0 ]; do case "$1" in -o) out=$2; shift ;; https://*) url=$1 ;; esac; shift; done
[ -n "$url" ] && [ -f "$SRV/${url##*/}" ] || exit 22
cp "$SRV/${url##*/}" "$out"
SH
chmod 755 "$t/bin/curl"
printf 'the real thing\n' > "$t/srv/thing.tar.xz"
real_sum=$(sha256sum "$t/srv/thing.tar.xz" | cut -d' ' -f1)
{ printf 'thing   1.0  %s  https://example.invalid/dist/thing.tar.xz\n' "$real_sum"
  printf 'nohash  1.0  apt  https://example.invalid/dist/nohash.deb\n'; } > "$t/fake.lock"
fetch() {
  ( export PATH="$t/bin:$PATH" SRV="$t/srv" OPSBOX_PINS="$t/fake.lock"
    . "$root/install/pins.sh" && fetch_pinned "$@" ) 2>"$t/err"
}
fetch thing "$t/got"; rc=$?
check "fetch_pinned takes the file whose sha256 is the pinned one" "$([ "$rc" = 0 ] && cmp -s "$t/got" "$t/srv/thing.tar.xz" && echo ok)" "rc=$rc $(cat "$t/err")"
printf 'the real thinG\n' > "$t/srv/thing.tar.xz"
bad_sum=$(sha256sum "$t/srv/thing.tar.xz" | cut -d' ' -f1)
printf 'what was here\n' > "$t/kept"
fetch thing "$t/kept"; rc=$?
fetch thing "$t/new"; rc2=$?
check "fetch_pinned refuses a file one byte different, says both sums, and leaves nothing of it" \
  "$([ "$rc" != 0 ] && [ "$rc2" != 0 ] && [ "$(cat "$t/kept")" = 'what was here' ] && [ ! -e "$t/new" ] \
     && [ -z "$(find "$t" -maxdepth 1 -name '*.part.*' | head -1)" ] && grep -q "$bad_sum" "$t/err" && grep -q "$real_sum" "$t/err" && echo ok)" \
  "rc=$rc/$rc2 $(cat "$t/err") $(ls "$t")"
fetch nohash "$t/nohash"; rc=$?
fetch unknown "$t/unknown"; rc2=$?
check "a name with no sha256, or none at all, is never downloaded" "$([ "$rc" != 0 ] && [ "$rc2" != 0 ] && [ ! -e "$t/nohash" ] && [ ! -e "$t/unknown" ] && echo ok)" "rc=$rc/$rc2"

# --- the browser's age ----------------------------------------------------------------------------
# fresh LOCK: the browser pin carries the day its image was made, at most 90 days ago.
fresh() {
  local made now_s made_s
  made=$(awk '$1 == "image-browser" { print $5; exit }' "$1" 2>/dev/null)
  case "$made" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;; *) return 1 ;; esac
  now_s=$(date -u +%s); made_s=$(date -u -d "$made" +%s 2>/dev/null) || return 1
  [ "$made_s" -le "$now_s" ] && [ $(( (now_s - made_s) / 86400 )) -le 90 ]
}
browser_line() { printf 'image-browser  1.0  %s  mcr.example/playwright/python:v1.0-noble  %s\n' "$(printf '%064d' 0)" "$1"; }
browser_line "$(date -u -d '100 days ago' +%F)" > "$t/old.lock"
browser_line "$(date -u -d '10 days ago' +%F)" > "$t/new.lock"
browser_line "" > "$t/undated.lock"
check "a browser made 100 days ago fails a release; one made 10 days ago passes; one with no date fails" \
  "$(! fresh "$t/old.lock" && fresh "$t/new.lock" && ! fresh "$t/undated.lock" && echo ok)"
made=$(awk '$1 == "image-browser" { print $5; exit }' "$root/install/pins.lock" 2>/dev/null)
if fresh "$root/install/pins.lock"; then
  check "the browser pinned is $(( ( $(date -u +%s) - $(date -u -d "$made" +%s) ) / 86400 )) days old (a release needs 90 or fewer)" ok
elif [ "$release" = 1 ]; then
  check "the browser pinned is 90 days old or less" no "it was made ${made:-on no day it names}: move it (docs/RUNBOOK.md, Moving a pin)"
else
  echo "WARN the browser pinned was made ${made:-on no day it names}, over 90 days ago: a release refuses it (docs/RUNBOOK.md, Moving a pin)"
fi

# --- the real pins -------------------------------------------------------------------------------
lock="$root/install/pins.lock"
form=$(awk '/^[[:space:]]*(#|$)/ { next }
  { if (NF < 4) print "line " NR ": fewer than four fields"
    if (seen[$1]++) print "line " NR ": " $1 " twice"
    if ($3 != "apt" && $3 !~ /^git:[0-9a-f]+$/ && (length($3) != 64 || $3 ~ /[^0-9a-f]/)) print "line " NR ": " $1 " has no sha256"
    if ($3 ~ /^git:/ && length($3) != 44) print "line " NR ": " $1 " does not name a whole commit"
    if ($1 ~ /^image-/ && $5 !~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]$/) print "line " NR ": " $1 " has no made date"
    if ($1 !~ /^image-/ && $4 !~ /^https:\/\//) print "line " NR ": " $1 " is not fetched over https"
    n++ }
  END { if (!n) print "no pins at all" }' "$lock" 2>&1)
check "install/pins.lock: every line has a version, a sha256 (or a signed repository) and its source" "$([ -z "$form" ] && echo ok)" "$form"
split=""
for g in node claude-code agy codex cloudflared; do
  [ "$(awk -v g="$g" '$1 == g || $1 == g "-amd64" || $1 == g "-arm64" { print $2 }' "$lock" 2>/dev/null | sort -u | wc -l)" = 1 ] || split="$split $g"
done
check "Node.js, the three agents' programs and cloudflared are the same versions on amd64 and arm64" "$([ -z "$split" ] && echo ok)" "differ:$split"

# Where something is downloaded at install, it is by fetch_pinned or from a signed package repository.
sweep=$(cd "$root" && grep -nHE \
  -e '(curl|wget)\b.*\|[[:space:]]*(sudo[[:space:]]+)?([A-Z_]+=[^[:space:]]*[[:space:]]+)*(ba|da|z)?sh\b' \
  -e '\bwget[[:space:]]+(-|https?:)' \
  -e 'setup_[0-9]+\.x|deb\.nodesource|pkg\.cloudflare\.com|get\.docker\.com|dokku\.com/install|/releases/latest' \
  install/*.sh bin/* kit/*.sh 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#')
npm=$(cd "$root" && grep -nHE '\bnpm[[:space:]]+(install|i|ci)\b' install/*.sh bin/* kit/*.sh 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#' | grep -v -- '--offline')
pip=$(cd "$root" && grep -nHE '\bpip3?[[:space:]]+install\b' install/*.sh bin/* kit/*.sh 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#' | grep -vE -- '--require-hashes|--no-index|--dry-run')
check "the install and the tools fetch nothing unchecked: no script piped to a shell, no package by name alone" \
  "$([ -z "$sweep$npm$pip" ] && echo ok)" "$(printf '%s\n' "$sweep" "$npm" "$pip" | grep . | cut -c1-160 | head -12)"

# Images by digest, Python packages by hash.
pin_image() { awk -v n="$1" '$1 == n { print $4 "@sha256:" $3; exit }' "$lock" 2>/dev/null; }
for pair in "console/Dockerfile image-python" "template/app/Dockerfile image-python" "install/browser.Dockerfile image-browser"; do
  set -- $pair
  want="FROM $(pin_image "$2")"
  froms=$(grep -E '^[[:space:]]*FROM[[:space:]]' "$root/$1" 2>/dev/null)
  pips=$(grep -E '\bpip3?[[:space:]]+install\b' "$root/$1" 2>/dev/null)
  check "$1 starts from $2 by its digest and installs packages only by hash" \
    "$([ "$froms" = "$want" ] && [ -n "$pips" ] && ! grep -vq -- '--require-hashes' <<<"$pips" && echo ok)" "has: ${froms:-no FROM} | $pips; pinned: $want"
done
for pair in "console/requirements.txt console/requirements.lock" "template/app/requirements.txt template/app/requirements.lock" \
            "install/browser-requirements.txt install/browser-requirements.lock"; do
  set -- $pair
  rec=$(sed -nE 's/^# [^ ]+ sha256 ([0-9a-f]{64})$/\1/p' "$root/$2" 2>/dev/null | head -1)
  now=$(sha256sum "$root/$1" 2>/dev/null | cut -d' ' -f1)
  bare=$(awk '/^[A-Za-z0-9]/ { if (p != "" && !h) print p; p = $1; h = 0; n++; next }
              /--hash=sha256:[0-9a-f]/ { h = 1 }
              END { if (p != "" && !h) print p; if (!n) print "(no packages)" }' "$root/$2" 2>/dev/null || echo "(no lock)")
  check "$2 was made from $1 as it is now, and holds a sha256 for every package" "$([ -n "$rec" ] && [ "$rec" = "$now" ] && [ -z "$bare" ] && echo ok)" \
    "made from: ${rec:-nothing}, now: ${now:-missing}; without a hash: $bare (bin/opsbox-pin-requirements $1)"
done
pw=$(awk '$1 == "image-browser" { print $2; exit }' "$lock" 2>/dev/null)
check "the browser's Python package is the image's own version, $pw" "$(grep -q "^playwright==$pw " "$root/install/browser-requirements.lock" 2>/dev/null && echo ok)"

if [ "$release" = 1 ]; then
  # The made date is the image's own, not a day someone wrote in.
  . "$root/install/pins.sh"
  img=$(pin_image image-browser)
  opsbox_docker image inspect "$img" >/dev/null 2>&1 || opsbox_docker pull -q "$img" >/dev/null 2>&1
  created=$(opsbox_docker image inspect -f '{{.Created}}' "$img" 2>/dev/null | cut -c1-10)
  check "the browser's made date is the day its image says it was made" "$([ -n "$created" ] && [ "$created" = "$made" ] && echo ok)" "image: ${created:-not readable}, pins.lock: $made"
fi
exit $bad
