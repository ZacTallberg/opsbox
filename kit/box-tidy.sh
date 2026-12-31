#!/usr/bin/env bash
# The box clears away what its own work leaves behind, every night as root (ops-box-tidy.timer), so
# that the one disk does not fill by itself again (it did on 7 and 8 December; ADR 0014, amendment).
# It removes only what can be made again and nobody is using:
#   - kit folders under /opt beyond the newest three of each kind (each is a way back);
#   - a chat's copy of a repository with nothing uncommitted and nothing that is not on main, once
#     its chat is deleted or the copy has not been touched for three days (`chatwork` makes it again);
#   - a test machine's disk that no machine is running from and nothing has written for two days;
#   - an entry of the temporary folder nothing has written into for two days and no process holds;
#   - the record of a scheduled job's helper two days old, once the NAS holds the same bytes (a week's
#     refresh of Every Open Mic leaves 6 GB, most of it pictures; ADR 0089). Chats' records stay;
#   - and it packs a chat's helpers' records once they are two days old, to about a quarter of their
#     size: the console unpacks one when its line is opened (ADR 0101);
#   - image layers no image names any more, and build layers two days old.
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
TMPD="${BOX_TIDY_TMP:-/tmp}"; TMP_DAYS="${TMP_DAYS:-2}"
DOCKER="${BOX_TIDY_DOCKER-docker}"   # empty: leave docker alone (the tests)
# Folders of ~/.claude/projects whose conversations a timer starts and nobody opens again.
JOB_RECORDS="${JOB_RECORDS:-openmic-weekly}"; RECORD_DAYS="${RECORD_DAYS:-2}"
PACK_DAYS="${PACK_DAYS:-2}"
RECORDS_COPY="${BOX_TIDY_RECORDS_COPY:-/mnt/nas/work-live/claude-projects}"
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
    [ -z "$(as_user git --no-optional-locks -C "$d" status --porcelain 2>/dev/null || echo x)" ] || continue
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

for job in $JOB_RECORDS; do
  dir="$U_HOME/.claude/projects/$(printf '%s' "$U_HOME/$job" | tr -c 'A-Za-z0-9\n' -)"
  [ -d "$dir" ] && [ ! -L "$dir" ] || continue
  n=0; mb=0
  while IFS= read -r -d '' f; do
    cmp -s -- "$f" "$RECORDS_COPY/$(basename "$dir")/${f#"$dir"/}" || continue
    n=$((n + 1)); mb=$((mb + $(stat -c %s "$f") / 1048576))
    [ "$mode" = dry ] || as_user rm -f -- "$f"
  done < <(find "$dir" -xdev -type f -mtime +"$((RECORD_DAYS - 1))" -print0)
  [ "$n" = 0 ] || gone "$n records of $job" "$mb MB, the same on the NAS" || true
done

# Helpers' records (<chat>/subagents/agent-<id>.jsonl) hold every picture a helper looked at, twice:
# 11 GB of the disk on 2026-12-31, and a few more each day. The original goes only after its packed
# copy has been read back and is the same.
if command -v zstd >/dev/null 2>&1 && [ -d "$U_HOME/.claude/projects" ]; then
  n=0; was=0; is=0
  while IFS= read -r -d '' f; do
    size=$(stat -c %s "$f" 2>/dev/null) || continue
    if [ "$mode" != dry ]; then
      # shellcheck disable=SC2016
      as_user bash -c 'p="$1.zst.part"
        zstd -q -f -3 --long=27 -T0 -o "$p" -- "$1" && zstd -dcq -- "$p" | cmp -s - "$1" && touch -r "$1" "$p" && mv -f -- "$p" "$1.zst" && rm -f -- "$1" && exit 0
        rm -f -- "$p"; exit 1' _ "$f" || continue
      is=$((is + $(stat -c %s "$f.zst")))
    fi
    n=$((n + 1)); was=$((was + size))
  done < <(find "$U_HOME/.claude/projects" -xdev -type f -path '*/subagents/agent-*.jsonl' -size +64k -mtime +"$((PACK_DAYS - 1))" -print0)
  if [ "$n" != 0 ]; then
    if [ "$mode" = dry ]; then echo "would pack $n helpers' records ($((was / 1048576)) MB)"
    else echo "packed $n helpers' records ($((was / 1048576)) MB, now $((is / 1048576)) MB)"; fi
  fi
fi

# What chats leave in the temporary folder (42 GB in 4,900 entries on 2026-12-23, the disk at 99%):
# an entry nothing has written into for TMP_DAYS days and no process has open or stands in.
if [ -d "$TMPD" ]; then
  held=$( { lsof -w -Fn 2>/dev/null | sed -n "s|^n$TMPD/\([^/]*\).*|\1|p"; for p in /proc/[0-9]*/cwd; do readlink "$p" 2>/dev/null | sed -n "s|^$TMPD/\([^/]*\).*|\1|p"; done; } | sort -u)
  find "$TMPD" -mindepth 1 -maxdepth 1 -print0 2>/dev/null | while IFS= read -r -d '' e; do
    name=${e##*/}
    case "$name" in tmux-*|.*-unix|systemd-private-*|snap-private-tmp|claude-*) continue ;; esac
    [ -z "$(find "$e" -xdev -newermt "-$TMP_DAYS days" -print -quit 2>/dev/null)" ] || continue
    grep -qxF -- "$name" <<<"$held" && continue
    gone "$e" "temporary, nothing written for $TMP_DAYS days" || continue
    find "$e" -xdev -depth -delete 2>/dev/null || true
  done
  [ "$mode" = dry ] || echo "temporary folder: $(find "$TMPD" -mindepth 1 -maxdepth 1 | wc -l) entries left"
fi

# The second server keeps the copies chats sent it. One whose chat has no folder here any more, that
# no container there uses and nothing there wrote into for two days, goes (ADR 0094).
SECOND="${BOX_TIDY_SECOND-$(command -v second || true)}"
if [ -n "$SECOND" ] && [ -n "$DOCKER" ]; then
  as_user HOME="$U_HOME" "$SECOND" --here "ls -1 $WORK/.chats 2>/dev/null" </dev/null 2>/dev/null | grep -E '^[0-9a-z]{8}$' | while read -r id; do
    [ -e "$WORK/.chats/$id" ] && continue
    d="$WORK/.chats/$id"
    as_user HOME="$U_HOME" "$SECOND" --here "[ \"\$(hostname)\" != \"$(hostname)\" ] && [ -z \"\$(find $d -newermt '-2 days' -print -quit)\" ] && ! docker ps -aq | xargs -r docker inspect -f '{{range .Mounts}}{{.Source}} {{end}}' | grep -q $d" </dev/null >/dev/null 2>&1 || continue
    gone "$d on the second server" "its chat has no copy here" || continue
    as_user HOME="$U_HOME" "$SECOND" --here "sudo -n find $d -xdev -depth -delete" </dev/null >/dev/null 2>&1 || echo "  (not all of it went)"
  done
  [ "$mode" = dry ] || as_user HOME="$U_HOME" "$SECOND" --here "[ \"\$(hostname)\" != \"$(hostname)\" ] && docker image prune -f --filter until=48h && docker builder prune -f --filter until=168h" </dev/null >/dev/null 2>&1 || true
fi

if [ -n "$DOCKER" ] && [ "$mode" = tidy ]; then $DOCKER builder prune -f --filter until=48h >/dev/null 2>&1 || true; $DOCKER image prune -f >/dev/null 2>&1 || true; fi
[ "$mode" = dry ] || echo "box-tidy: $(free_gb) GB free on the system disk ($before before)"
