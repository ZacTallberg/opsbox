#!/usr/bin/env bash
# Leave a file for the operator. It appears on the console's Files page (ADR 0037), named for what
# it is and for the chat that made it, and this prints the link to give him.
#
#   outbox <file>... [--title "<what it is>"] [--note "<one line about it>"] [--as <name>] [--opens <address>]
#   outbox --list                 what is there now
#
# Files given together are forms of one thing and are kept under one name (a page and its PDF:
# report.html, report.pdf). The Files page takes a page's title from its <title>, Markdown's from
# its first heading and anything else's from its name read as words; --title says it outright, and
# --note is the line shown under it. --as gives the name to keep it under (the ending stays the
# file's own). A file left under a name that is already there replaces it.
# --opens is for a note about a link meant for someone else (a sign-in link he will send on): anyone
# who is not signed in to the console and opens the file's link is sent to that address (ADR 0107).
# So that link must not be one a stranger can guess: such a file is kept under its name with a random
# ending (ADR 0112). One left again under a name that is already there keeps it: that link was sent.
set -euo pipefail
OUTBOX_DIR_SET="${OUTBOX_DIR:-}"; OUTBOX_URL_SET="${OUTBOX_URL:-}"
conf="${OUTBOX_CONF:-/etc/console-outbox.conf}"
# shellcheck disable=SC1090
[ -r "$conf" ] && . "$conf"
dir="${OUTBOX_DIR_SET:-${OUTBOX_DIR:-}}"; url="${OUTBOX_URL_SET:-${OUTBOX_URL:-}}"
[ -n "$dir" ] || { echo "outbox: $conf does not say where the outbox is (OUTBOX_DIR)" >&2; exit 2; }
url="${url%/}/"
chat="${CONSOLE_CHAT:-}"
[ -n "$chat" ] || chat=$(tmux display-message -p -t "${TMUX_PANE:-}" '#{@conv}' 2>/dev/null || true)
as_root() { if [ -w "$dir" ] && { [ ! -e "$dir/.meta" ] || [ -w "$dir/.meta" ]; }; then "$@"; else sudo "$@"; fi; }
quote() { python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$1"; }

if [ "${1:-}" = --list ]; then
  find "$dir" -maxdepth 1 -type f ! -name '.*' -printf '%TY-%Tm-%Td %TH:%TM  %s  %f\n' 2>/dev/null | sort -r
  exit 0
fi
files=(); title=""; note=""; as=""; opens=""
while [ $# -gt 0 ]; do
  case "$1" in
    --title) title="${2:?--title needs the words}"; shift 2 ;;
    --note) note="${2:?--note needs the words}"; shift 2 ;;
    --as) as="${2:?--as needs a name}"; shift 2 ;;
    --opens) opens="${2:?--opens needs the address}"; shift 2
      case "$opens" in https://?*) ;; *) echo "outbox: --opens takes an https:// address" >&2; exit 2 ;; esac ;;
    -h|--help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "outbox: no such option: $1" >&2; exit 2 ;;
    *) files+=("$1"); shift ;;
  esac
done
[ "${#files[@]}" -gt 0 ] || { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
names=()
for f in "${files[@]}"; do
  [ -f "$f" ] || { echo "outbox: $f is not a file" >&2; exit 1; }
  base="$(basename "$f")"; ext=""
  case "$base" in ?*.*) ext=".${base##*.}" ;; esac
  name="$base"
  if [ -n "$as" ]; then stem="$as"; [ -z "$ext" ] || stem="${stem%"$ext"}"; name="$stem$ext"; fi
  if [ -n "$opens" ] && [ ! -e "$dir/$name" ]; then
    stem="$name"; case "$name" in ?*.*) stem="${name%.*}" ;; esac
    name="$stem-$(python3 -c 'import secrets; print(secrets.token_hex(12))')${name#"$stem"}"
  fi
  # A name the Files page lists and the web can ask for: said before anything is written.
  python3 -c 'import sys
n = sys.argv[1].encode("utf-8", "surrogateescape")
try: s = n.decode("utf-8")
except UnicodeError: sys.exit(1)
sys.exit(0 if s and not s.startswith(".") and len(n) <= 200 and not any(c in s for c in "/\\") and not any(ord(c) < 32 or ord(c) == 127 for c in s) else 1)' "$name" \
    || { echo "outbox: that is not a name a file can be kept under (plain text, no leading dot, no slash, 200 bytes at most): $name" >&2; exit 1; }
  for n in "${names[@]:-}"; do [ "$n" != "$name" ] || { echo "outbox: two of these would be kept as $name" >&2; exit 1; }; done
  names+=("$name")
done
tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
as_root install -d -m 755 "$dir" "$dir/.meta"
for i in "${!files[@]}"; do
  f="${files[$i]}"; name="${names[$i]}"
  was=""; [ -e "$dir/$name" ] && was=" (replaced the one that was there)"
  as_root install -m 644 "$f" "$dir/$name"
  python3 -c 'import json, sys, time; print(json.dumps({"chat": sys.argv[1], "title": sys.argv[2], "note": sys.argv[3], "at": int(time.time()), **({"opens": sys.argv[4]} if sys.argv[4] else {})}))' \
    "$chat" "$title" "$note" "$opens" > "$tmp"
  as_root install -m 644 "$tmp" "$dir/.meta/$name.json"
  case "$(printf '%s' "${name##*.}" | tr 'A-Z' 'a-z')" in
    html|htm|pdf|txt|md|csv|json|log|png|jpg|jpeg|webp|gif) how="opens in his browser"; link="$url$(quote "$name")?open=1" ;;
    *) how="downloads"; link="$url$(quote "$name")" ;;
  esac
  echo "left $name$was"
  echo "  $link   ($how)"
done
echo "all of them: $url"
