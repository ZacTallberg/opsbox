#!/usr/bin/env bash
# Close each app's data folder to accounts that have no business in it (ADR 0011). Run as root.
#
# Every app's folder under /var/lib/dokku/data/storage was open to "other": any account on the box
# (a kiosk, a service, a site agent not named in a deny entry) could read every app's database,
# the operator console's included, with its sign-in sessions in it. The apps themselves run as
# root in their containers and nginx reads nothing here, so nobody needs that door.
#
# For each folder still open to other: the accounts that used that door for good reason are
# named (the operator's agent, the operator's own login, dokku), then other is closed. A folder
# already closed is left exactly as it is. Entries that name an account stay as they were, so a
# site agent keeps its own site and stays shut out of the rest.
#   storage-gate.sh            close what is open; prints what it did
#   storage-gate.sh --check    change nothing; exit 1 if any folder is open to other
set -euo pipefail
ROOT="${STORAGE_ROOT:-/var/lib/dokku/data/storage}"
KEEP="${STORAGE_KEEP:-dokku}"
check=0; [ "${1:-}" = --check ] && check=1
open=0
shopt -s dotglob nullglob  # a folder or file whose name starts with a dot is closed like any other
for d in "$ROOT"/*/; do
  d="${d%/}"
  [ -d "$d" ] && [ ! -L "$d" ] || continue
  perm="$(stat -c %A "$d")"
  [ "${perm:7:3}" = "---" ] && continue
  open=$((open + 1))
  if [ "$check" = 1 ]; then echo "open to every account: $d"; continue; fi
  for who in $KEEP; do
    if id "$who" >/dev/null 2>&1; then setfacl -m "u:$who:r-x" "$d"; fi
  done
  setfacl -m "o::---" "$d"
  echo "closed: $d"
done
# A file left directly in the storage root (a database someone set aside) is closed the same way.
for f in "$ROOT"/*; do
  [ -f "$f" ] && [ ! -L "$f" ] || continue
  perm="$(stat -c %A "$f")"
  [ "${perm:7:3}" = "---" ] && continue
  open=$((open + 1))
  if [ "$check" = 1 ]; then echo "open to every account: $f"; continue; fi
  chmod o-rwx "$f"
  echo "closed: $f"
done
if [ "$check" = 1 ] && [ "$open" -gt 0 ]; then exit 1; fi
exit 0
