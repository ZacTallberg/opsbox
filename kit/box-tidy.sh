#!/usr/bin/env bash
# The box clears away what its own work leaves behind, every night as root (ops-box-tidy.timer), so
# that the one disk does not fill by itself again (it did on 7 and 8 December; ADR 0014, amendment).
# It removes only what can be made again and nobody is using:
#   - kit folders under /opt beyond the newest three of each kind (each is a way back);
#   - a chat's copy of a repository with nothing uncommitted and nothing that is not on main, once
#     its chat is deleted or the copy has not been touched for three days (`chatwork` makes it again);
#   - a test machine's disk that no machine is running from and nothing has written for two days;
#   - image layers no image names any more.
# Images of the apps are `ship`'s to keep (the newest four, the live one and the way back among them).
#   box-tidy.sh          tidy; one line for each thing removed
#   box-tidy.sh dry      the same lines, and nothing is removed
#   box-tidy.sh room     is there room to start a test machine? Exit 1, with the reason, under 40 GB free
set -u
CTRL=$(dirname "$(readlink -f "$0")")
U_HOME="${BOX_TIDY_HOME:-$(dirname "$CTRL")}"
U=$(stat -c %U "$U_HOME")
OPT="${BOX_TIDY_OPT:-/opt}"; KEEP_KITS="${KEEP_KITS:-3}"
KIT_KINDS="${KIT_KINDS:-opsbox-kit}"
WORK="${BOX_TIDY_WORK:-$U_HOME/work}"; LIVE="${BOX_TIDY_LIVE:-$CTRL/live}"; COPY_DAYS="${COPY_DAYS:-3}"
VMS="${BOX_TIDY_VMS:-$U_HOME/vmtest}"; VM_DAYS="${VM_DAYS:-2}"
ROOM_GB="${ROOM_GB:-40}"
DOCKER="${BOX_TIDY_DOCKER-docker}"   # empty: leave docker alone (the tests)
CHATWORK="${BOX_TIDY_CHATWORK:-/usr/local/bin/chatwork}"
mode="${1:-tidy}"

free_gb() { df --output=avail -BG / | tail -1 | tr -dc 0-9; }
if [ "$mode" = room ]; then
  free=$(free_gb)
  [ "$free" -ge "$ROOM_GB" ] && exit 0
  echo "box-tidy: the system disk has $free GB free and a test machine is not started under $ROOM_GB." >&2
  echo "  'sudo bash $CTRL/box-tidy.sh' clears what nobody is using; 'df -h /' says what is left." >&2
  exit 1
fi
case "$mode" in tidy|dry) ;; *) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;; esac
gone() { if [ "$mode" = dry ]; then echo "would remove $1 ($2)"; return 1; fi; echo "removed $1 ($2)"; }
# What belongs to the operator's account is removed as that account, never as root.
as_user() { if [ "$(id -u)" = 0 ]; then sudo -u "$U" env "$@"; else env "$@"; fi; }
before=$(free_gb)

# Kit folders: <kind>-<sha>, newest first by when each was installed. One a process is running from stays.
for kind in $KIT_KINDS; do
  ls -1dt "$OPT/$kind"-* 2>/dev/null | grep -E "^$OPT/$kind-[0-9a-f]{7,40}\$" | tail -n +"$((KEEP_KITS + 1))" | while read -r d; do
    [ -d "$d" ] && [ ! -L "$d" ] || continue
    pgrep -f "$d/" >/dev/null 2>&1 && continue
    gone "$d" "an old kit" && rm -rf -- "$d"
  done
done

# Chats' copies. `chatwork --done` is the one way a copy is removed: it looks again, under the
# repository's lock, and refuses a copy with anything uncommitted or not on main.
if [ -d "$WORK/.chats" ]; then
  now=$(date +%s)
  for d in "$WORK"/.chats/*/*/; do
    [ -d "$d" ] || continue
    d=${d%/}; repo=$(basename "$d"); id=$(basename "$(dirname "$d")")
    [ -z "$(as_user git -C "$d" status --porcelain 2>/dev/null || echo x)" ] || continue
    [ "$(as_user git -C "$d" rev-list --count '@{upstream}..HEAD' 2>/dev/null || echo x)" = 0 ] || continue
    why=""
    if ls "$LIVE/deleted/$id"*.json >/dev/null 2>&1; then why="its chat is deleted"
    else
      # Touched: the newest of the copy's folder and git's own notes of it (a commit, a checkout, an add).
      adm=$(as_user git -C "$d" rev-parse --absolute-git-dir 2>/dev/null || true)
      newest=$(stat -c %Y "$d" ${adm:+"$adm/HEAD" "$adm/index" "$adm/logs/HEAD"} 2>/dev/null | sort -n | tail -1)
      [ -n "$newest" ] && [ $((now - newest)) -ge $((COPY_DAYS * 86400)) ] && why="landed, and not touched for $COPY_DAYS days"
    fi
    [ -n "$why" ] || continue
    gone "$d" "$why" || continue
    as_user CONSOLE_CHAT="$id" CHATWORK_ROOT="$WORK" "$CHATWORK" --done "$repo" >/dev/null 2>&1 || echo "  (chatwork would not remove $d; left)"
    rmdir "$WORK/.chats/$id" 2>/dev/null || true
    [ -z "$DOCKER" ] || $DOCKER rmi "opscheck-$id:wip" >/dev/null 2>&1 || true
  done
fi

# Test machines' disks (the base picture they are made from stays: it is small and slow to fetch).
for f in "$VMS"/*.qcow2; do
  [ -f "$f" ] || continue
  pgrep -f "file=$f" >/dev/null 2>&1 && continue
  [ -n "$(find "$f" -mmin +"$((VM_DAYS * 1440))" 2>/dev/null)" ] || continue
  gone "$f" "a test machine's disk, not running and not written for $VM_DAYS days, $(du -h "$f" | cut -f1)" && rm -f -- "$f"
done

if [ -n "$DOCKER" ] && [ "$mode" = tidy ]; then $DOCKER image prune -f >/dev/null 2>&1 || true; fi
[ "$mode" = dry ] || echo "box-tidy: $(free_gb) GB free on the system disk ($before before)"
