#!/usr/bin/env bash
# The action log's files (ADR 0010): one a month, so no file grows for ever and each copies off the
# box under its own name. Run as root by bring-up and before every copy to the NAS: it makes sure
# this month's and next month's files exist, owned by root, open to the agent to add to and to
# nobody else, and append-only. The hook writes to the month's file when it is there.
#   log-files.sh <agent account> [folder]
set -euo pipefail
U="$1"; DIR="${2:-/var/log/opsbox}"
install -d -o root -g "$U" -m 750 "$DIR"
this="$(date -u +%Y-%m)"; next="$(date -u -d "$(date -u +%Y-%m-01) +1 month" +%Y-%m)"
for f in "$DIR/actions.jsonl" "$DIR/actions-$this.jsonl" "$DIR/actions-$next.jsonl"; do
  [ -e "$f" ] || : > "$f"
  if [ "$(stat -c '%U:%G:%a' "$f")" != "root:$U:660" ]; then
    chattr -a "$f" 2>/dev/null || true
    chown root:"$U" "$f"; chmod 660 "$f"
  fi
  case "$(lsattr "$f" | cut -d' ' -f1)" in *a*) ;; *) chattr +a "$f" ;; esac
done
