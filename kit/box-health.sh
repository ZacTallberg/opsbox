#!/usr/bin/env bash
# The box's own health, looked at every 30 minutes by root (ops-box-health.timer), so that a slow
# failure is said before it is an outage (ADR 0014). The canary watches the apps' pages and the
# droplet watches whether the box answers at all (homelab-deadman there); this watches what
# neither can see: the one disk wearing out or filling, a backup that stopped, a service that
# died, the tunnel's daemon, memory. Each trouble is told once, again after 24 hours if it is
# still there, and once more when it clears. Words go to the same ntfy channel as the canary.
#   box-health.sh            look, and tell what changed
#   box-health.sh status     print every check and what it found; tells nobody
#   box-health.sh tell <title> <priority> <tag> <words>    send that the way a trouble is sent
#   box-health.sh writers    who has written most to the disk since the box started
set -u
STATE="${BOX_HEALTH_STATE:-/var/lib/box-health}"
ENV_FILE="${BOX_HEALTH_ENV:-/etc/plot-canary.env}"
DISK_WARN="${DISK_WARN:-85}"; DISK_BAD="${DISK_BAD:-93}"
# BACKUP_ROOT set and empty: this box keeps no nightly copy yet, and that check is left out.
BACKUP_ROOT="${BACKUP_ROOT-/mnt/nas/appdata}"; BACKUP_MAX_H="${BACKUP_MAX_H:-36}"
# Gigabytes a day written to a disk before it is worth a word (ADR 0020). The box's usual day is 60 to 80.
WRITES_WARN="${WRITES_WARN:-120}"
SMARTCTL="${BOX_HEALTH_SMARTCTL:-smartctl}"
# Units that are failed for reasons that are not this box's health (no such hardware here).
IGNORE_UNITS="${IGNORE_UNITS:-nvidia-cdi-refresh.path nvidia-cdi-refresh.service}"
# What every site here is reached through; one that is not installed on this box is passed over.
CORE_UNITS="${CORE_UNITS:-$(systemctl list-unit-files --type=service --state=enabled --no-legend --plain 'cloudflared*' 2>/dev/null | awk '{sub(/\.service$/, "", $1); printf "%s ", $1}')nginx docker}"
# A command that looks at the other machines, one line a finding: <ok|warn|bad> <key> <words>. None: only this box.
FLEET="${BOX_HEALTH_FLEET:-}"
# Megabytes of memory still available under which it is worth a word. A small box sets its own.
MEM_WARN_MB="${MEM_WARN_MB:-3072}"
if [ "${1:-}" = writers ]; then
  # The kernel's own count for each service, on the disk the system is on. What a service that has since
  # gone wrote (a container that was removed) stays in its parent's count and is said as one line.
  root_disk=$(lsblk -nlso NAME,TYPE "$(findmnt -no SOURCE /)" 2>/dev/null | awk '$2 == "disk" {print $1; exit}')
  dev=$(cat "/sys/block/$root_disk/dev" 2>/dev/null); cg=/sys/fs/cgroup
  wrote() { awk -v d="$dev" '$1 == d {for (i = 2; i <= NF; i++) if (sub(/^wbytes=/, "", $i)) print $i}' "$1/io.stat" 2>/dev/null; }
  sum=0; rows=""
  for c in "$cg"/system.slice/*/ "$cg"/user.slice/; do
    w=$(wrote "${c%/}"); w=${w:-0}; sum=$((sum + w)); [ "$w" -ge 1000000000 ] || continue
    n=$(basename "$c"); id=${n#docker-}
    [ "$id" = "$n" ] || n=$(docker inspect -f '{{.Name}}' "${id%.scope}" 2>/dev/null || echo "$n")
    rows+=$(printf '%6d GB  %s' $((w / 1000000000)) "${n#/}")$'\n'
  done
  all=$(( $(wrote "$cg/system.slice" || echo 0) + $(wrote "$cg/user.slice" || echo 0) + 0 ))
  [ $((all - sum)) -lt 1000000000 ] || rows+=$(printf '%6d GB  services and containers that are gone now' $(((all - sum) / 1000000000)))$'\n'
  printf '%s' "$rows" | sort -rn | head -15
  awk '{printf "since the box started %.1f days ago: %.0f GB written to %s in all\n", up / 86400, $7 * 512 / 1e9, d}' \
    d="$root_disk" up="$(cut -d. -f1 /proc/uptime)" "/sys/block/$root_disk/stat" 2>/dev/null
  exit 0
fi
quiet=0; [ "${1:-}" = status ] && quiet=1
mkdir -p "$STATE"
# This look's findings, whole, for the console's page about the box.
all=""; [ "$quiet" = 1 ] || [ "${1:-}" = tell ] || { all="$STATE/.latest.new"; : > "$all"; }
# The failed services among the names on standard input: a one-off job somebody started that failed is that job's
# business and not a service of this box.
lasting() { local s; while read -r s; do case "$(systemctl show -p FragmentPath --value "$s" 2>/dev/null)" in /run/systemd/transient/*) ;; *) echo "$s" ;; esac; done; }
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && . "$ENV_FILE"
now=$(date +%s)
# Two ways out, because the first lives on the droplet: ntfy there, and the console's own Web Push,
# which goes from this box to the browser's push service (to every device with "Notify me" on).
API="${BOX_HEALTH_API-http://127.0.0.1:${API_PORT:-7796}}"
LIVE="${BOX_HEALTH_LIVE:-$(dirname "$(readlink -f "$0")")/live}"
say() { # title priority tags body
  # Its own names stay its own: `f` here once overwrote the caller's, and every warning was then
  # written into the console's "chat on screen" file and said again at every look.
  local f who
  [ "$quiet" = 1 ] && return 0
  if [ -n "${NTFY_URL:-}" ]; then
    curl -s -m 15 -o /dev/null ${NTFY_TOKEN:+-H "Authorization: Bearer $NTFY_TOKEN"} -H "Title: $1" -H "Priority: $2" -H "Tags: $3" -d "$4" "$NTFY_URL" || true
  fi
  [ -n "$API" ] || return 0
  for f in "$LIVE"/u-*.id; do
    [ -f "$f" ] || continue
    who=${f##*/u-}; who=${who%.id}
    python3 -c 'import json, sys; print(json.dumps({"title": sys.argv[1], "priority": sys.argv[2], "message": sys.argv[3]}))' "$1" "$2" "$4" \
      | curl -s -m 15 -o /dev/null -H "X-Console-User: $who" -H "Content-Type: application/json" --data-binary @- "$API/notify" || true
  done
}
if [ "${1:-}" = tell ]; then say "${2:?}" "${3:?}" "${4:?}" "${5:?}"; exit 0; fi
# report <key> <ok|warn|bad> <words>
report() {
  local key=$1 level=$2 words=$3 f="$STATE/$1" was="" at=0
  printf '%-5s %-14s %s\n' "$level" "$key" "$words"
  [ -z "$all" ] || printf '%s\t%s\t%s\n' "$level" "$key" "$words" >> "$all"
  [ "$quiet" = 1 ] && return 0
  if [ -f "$f" ]; then read -r was at < "$f" || true; fi
  if [ "$level" = ok ]; then
    if [ -n "$was" ] && [ "$was" != ok ]; then say "Box: $key is all right again" default white_check_mark "$words"; fi
    echo "ok $now" > "$f"; return 0
  fi
  if [ "$was" != "$level" ] || [ $((now - ${at:-0})) -ge 86400 ]; then
    if [ "$level" = bad ]; then say "BOX: $key" urgent rotating_light "$words"; else say "Box: $key" high warning "$words"; fi
    echo "$level $now" > "$f"
  fi
}

# --- the disk filling, and what filled it (ADR 0101) ---
# The sizes of the large folders are kept every three hours (every hour while a disk is short), for
# two days, and a warning names what grew since the reading from about a day ago.
# BOX_HEALTH_DU stands in for the measuring (the checks); it prints `<KB> <tab> <folder>` lines.
SIZES="$STATE/sizes"
DU="${BOX_HEALTH_DU:-nice -n 19 ionice -c3 du -xk --max-depth=4 / 2>/dev/null}"
sizes() { # <name> <ok|short> <command...>: keep a reading, if the last is old enough
  local name=$1 newest every=10000; shift
  [ "$1" = short ] && every=3000; shift
  [ "$quiet" = 1 ] && return 0
  mkdir -p "$SIZES"
  newest=$(ls -1 "$SIZES" | sed -n "s/^$name\.\([0-9]*\)$/\1/p" | sort -n | tail -1)
  [ $((now - ${newest:-0})) -ge "$every" ] || return 0
  "$@" 2>/dev/null </dev/null | awk '$1 >= 102400' > "$SIZES/.$name.part" || true
  if [ -s "$SIZES/.$name.part" ]; then mv -f "$SIZES/.$name.part" "$SIZES/$name.$now"; fi
  find "$SIZES" -type f -mmin +2880 -delete 2>/dev/null
}
grew() { # <name>: " In the last N hours: <folder> grew X GB." or nothing
  python3 - "$SIZES" "$1" "$now" <<'PY' 2>/dev/null || true
import os, sys
folder, name, now = sys.argv[1], sys.argv[2], int(sys.argv[3])
at = sorted(int(f.rsplit(".", 1)[1]) for f in os.listdir(folder) if f.startswith(name + "."))
old = [t for t in at if now - t <= 26 * 3600]
if len(old) > 1:
    def read(t):
        with open(f"{folder}/{name}.{t}") as f:
            return {p.rstrip("\n"): int(k) for k, p in (line.split("\t", 1) for line in f)}
    was, is_ = read(old[0]), read(at[-1])
    up = {p: k - was.get(p, 0) for p, k in is_.items() if k - was.get(p, 0) >= 3 * 1048576}
    # A folder whose growth is mostly inside one of its own folders is passed over for that one.
    inner = [p for p in up if p != "/" and not any(os.path.dirname(q) == p and up[q] >= 0.6 * up[p] for q in up)]
    if inner:
        most = sorted(inner, key=lambda p: -up[p])[:3]
        hours = max(1, round((at[-1] - old[0]) / 3600))
        print(f" In the last {hours} hours: " + ", ".join(f"{p} grew {up[p] / 1048576:.0f} GB" for p in most) + ".")
PY
}
pct=$(df --output=pcent / | tail -1 | tr -dc 0-9); free=$(df -h --output=avail / | tail -1 | tr -d ' ')
short=ok; [ "$pct" -ge "$DISK_WARN" ] && short=short
sizes here "$short" bash -c "$DU"
if [ "$pct" -ge "$DISK_BAD" ]; then report disk-space bad "The system disk is ${pct}% full ($free left). Apps stop when it fills.$(grew here)"
elif [ "$pct" -ge "$DISK_WARN" ]; then report disk-space warn "The system disk is ${pct}% full ($free left).$(grew here)"
else report disk-space ok "The system disk is ${pct}% full ($free left)."; fi

# --- the disk wearing out or failing (one disk, no second copy on the box) ---
if command -v "$SMARTCTL" >/dev/null 2>&1; then
  for dev in $(lsblk -dn -o NAME,TYPE | awk '$2 == "disk" {print $1}'); do
    out=$("$SMARTCTL" -H -A "/dev/$dev" 2>/dev/null) || true
    [ -n "$out" ] || continue
    health=$(printf '%s\n' "$out" | awk -F: '/overall-health/ {gsub(/ /, "", $2); print $2}')
    crit=$(printf '%s\n' "$out" | awk '/^Critical Warning:/ {print $3}')
    used=$(printf '%s\n' "$out" | awk '/^Percentage Used:/ {gsub(/%/, "", $3); print $3}')
    spare=$(printf '%s\n' "$out" | awk '/^Available Spare:/ {gsub(/%/, "", $3); print $3}')
    media=$(printf '%s\n' "$out" | awk -F: '/^Media and Data Integrity Errors/ {gsub(/[ ,]/, "", $2); print $2}')
    # A disk that tells nothing of itself (a rented server's virtual disk, a card reader) is passed
    # over: there is no health to read, and a line of question marks says nothing.
    [ -n "$health$used$crit" ] || continue
    words="/dev/$dev: health ${health:-?}, ${used:-?}% of its rated life used, spare ${spare:-?}%, ${media:-?} media errors."
    if [ "${health:-PASSED}" != PASSED ] || [ "${crit:-0x00}" != 0x00 ] || [ "${media:-0}" != 0 ] || [ "${spare:-100}" -lt 20 ]; then
      report "disk-$dev" bad "$words This is the only disk: copy what matters off it and replace it."
    elif [ "${used:-0}" -ge 80 ]; then report "disk-$dev" warn "$words Plan its replacement."
    else report "disk-$dev" ok "$words"; fi
    # How fast it is being written (ADR 0020). The count is the disk's own, so it holds across
    # restarts; a reading is kept each look and today's is set against the one from a day ago.
    # Wear is what ends this disk, and one service's default setting was two thirds of it.
    units=$(printf '%s\n' "$out" | awk -F: '/^Data Units Written:/ {sub(/\[.*/, "", $2); gsub(/[^0-9]/, "", $2); print $2}')
    if [ -n "$units" ]; then
      sf="$STATE/writes-$dev.samples"
      # the oldest reading from the last 26 hours, if it is at least 6 hours old: gigabytes a day, and
      # the years left at that rate, taking the rated life from what has been written and used so far
      read -r gbd years <<< "$(awk -v now="$now" -v u="$units" -v used="${used:-0}" '
        now - $1 <= 93600 && !t { t = $1; v = $2 }
        END {
          if (!t || now - t < 21600 || u < v) { print "- -"; exit }
          gbd = (u - v) * 512000 / 1e9 / ((now - t) / 86400)
          if (used >= 3 && gbd > 0) printf "%.0f %.1f\n", gbd, (u * 512000 / (used / 100) - u * 512000) / 1e9 / gbd / 365
          else printf "%.0f -\n", gbd
        }' "$sf" 2>/dev/null)"
      if [ "$quiet" = 0 ]; then echo "$now $units" >> "$sf"; tail -n 400 "$sf" > "$sf.new" && mv "$sf.new" "$sf"; fi
      life=""; [ "${years:--}" != - ] && life=" At that rate its rated life lasts about $years more years."
      if [ "${gbd:--}" = - ]; then report "writes-$dev" ok "/dev/$dev: measuring how much is written to it in a day."
      elif [ "$gbd" -ge "$WRITES_WARN" ]; then report "writes-$dev" warn "/dev/$dev: $gbd GB written in the last day, over the $WRITES_WARN that is worth a word here.$life Ask in a chat what is writing it."
      else report "writes-$dev" ok "/dev/$dev: $gbd GB written in the last day.$life"; fi
    fi
  done
else
  report disk-health warn "smartmontools is not installed, so the disk's health cannot be read."
fi

# --- the nightly copy of every app's data ---
if [ -n "$BACKUP_ROOT" ]; then
  newest=$(ls -1d "$BACKUP_ROOT"/2* 2>/dev/null | tail -1)
  if [ -z "$newest" ]; then report backup bad "No copy of the apps' data is at $BACKUP_ROOT (is the backup disk mounted?)."
  else
    age_h=$(( (now - $(stat -c %Y "$newest")) / 3600 ))
    if [ "$age_h" -gt "$BACKUP_MAX_H" ]; then report backup bad "The newest copy of the apps' data is $age_h hours old ($(basename "$newest")). The nightly copy has stopped."
    else report backup ok "The newest copy of the apps' data is $age_h hours old ($(basename "$newest"))."; fi
  fi
fi

# --- work in progress, copied every ten minutes (work-offbox.sh, ADR 0066) ---
if [ -f "$STATE/work-offbox.result" ]; then
  read -r w_level w_at w_words < "$STATE/work-offbox.result" || true
  w_age=$(( (now - ${w_at:-0}) / 60 ))
  if [ "$w_level" != ok ]; then report work-copy bad "Work in progress is not reaching the NAS: $w_words"
  elif [ "$w_age" -gt 40 ]; then report work-copy warn "Work in progress was last copied to the NAS $w_age minutes ago."
  else report work-copy ok "Work in progress copied to the NAS $w_age minutes ago."; fi
fi

# --- the droplet's own data, copied nightly (droplet-offbox.sh, ADR 0088) ---
if [ -f "$STATE/droplet-offbox.result" ]; then
  read -r d_level d_at d_words < "$STATE/droplet-offbox.result" || true
  d_age=$(( (now - ${d_at:-0}) / 3600 ))
  if [ "$d_level" != ok ]; then report droplet-copy bad "The droplet's data did not reach the NAS: $d_words"
  elif [ "$d_age" -gt "$BACKUP_MAX_H" ]; then report droplet-copy bad "The droplet's data was last copied to the NAS $d_age hours ago. The nightly copy has stopped."
  else report droplet-copy ok "The droplet's data was copied to the NAS $d_age hours ago: $d_words"; fi
fi

# --- the kit other people install, proven nightly from its public link (kit-nightly.sh, ADR 0114) ---
# Its timer is turned on by this link, whose age is how long there has been something to show.
KIT_TIMER="${KIT_TIMER:-/etc/systemd/system/timers.target.wants/ops-kit-nightly.timer}"
if [ -f "$STATE/kit-nightly.result" ]; then
  read -r k_level k_at k_words < "$STATE/kit-nightly.result" || true
  k_age=$(( (now - ${k_at:-0}) / 3600 ))
  if [ "$k_level" != ok ]; then report kit-install warn "The opsbox kit: $k_words"
  elif [ "$k_age" -gt 80 ]; then report kit-install warn "The opsbox kit's test install last ran $k_age hours ago. The nightly run has stopped."
  else report kit-install ok "The opsbox kit: $k_words"; fi
elif k_since=$(stat -c %Y "$KIT_TIMER" 2>/dev/null) && [ $((now - k_since)) -gt 93600 ]; then
  report kit-install warn "The opsbox kit's nightly test install has never finished, since it was turned on $(( (now - k_since) / 86400 )) days ago: journalctl -u ops-kit-nightly"
fi

# --- does that copy read back (backup-verify.sh, nightly after the copy) ---
if [ -f "$STATE/backup-verify.result" ]; then
  read -r v_level v_at v_words < "$STATE/backup-verify.result" || true
  v_age=$(( (now - ${v_at:-0}) / 3600 ))
  if [ "$v_level" != ok ]; then report backup-reads bad "The newest copy does not read back: $v_words"
  elif [ "$v_age" -gt 50 ]; then report backup-reads warn "The newest copy was last read back $v_age hours ago."
  else report backup-reads ok "Read back $v_age hours ago: $v_words"; fi
fi

# --- the droplet: the public sites it serves and the alert channel itself ---
DROPLET_URLS="${DROPLET_URLS-}"
if [ -n "$DROPLET_URLS" ]; then
  gone=""
  for u in $DROPLET_URLS; do
    c=$(curl -s -m 15 -o /dev/null -w '%{http_code}' "$u" || true)
    case "$c" in 2??|3??) continue ;; esac
    sleep 20
    c=$(curl -s -m 15 -o /dev/null -w '%{http_code}' "$u" || true)
    case "$c" in 2??|3??) ;; *) gone="$gone$u ($c) " ;; esac
  done
  if [ -n "$gone" ]; then report droplet bad "Not answering: $gone. The droplet serves these and the ntfy alerts, so this may reach you by the console only."
  else report droplet ok "The droplet's sites and the alert channel answer."; fi
fi

# --- the second server, where builds and tests run (ADR 0094) ---
SECOND="${BOX_HEALTH_SECOND-$(command -v second || true)}"
if [ -n "$SECOND" ]; then
  owner=$(stat -c %U "$LIVE" 2>/dev/null || id -un)
  as() { if [ "$(id -un)" = "$owner" ]; then "$@"; else sudo -n -u "$owner" -H "$@"; fi; }
  # shellcheck disable=SC2016
  got=$(as timeout 40 "$SECOND" --here 'echo "far $(df --output=pcent / | tail -1 | tr -dc 0-9) $(df -h --output=avail / | tail -1 | tr -d " ") $(($(awk "/^MemAvailable/ {print \$2}" /proc/meminfo) / 1048576)) $(sudo -n smartctl -H /dev/nvme0n1 | awk -F": *" "/overall-health/ {print \$2}") $(sudo -n smartctl -A /dev/nvme0n1 | awk "/^Percentage Used/ {print \$3}" | tr -dc 0-9) $(hostname) $(for s in $(systemctl --failed --no-legend --plain | cut -d" " -f1); do systemctl show -p FragmentPath --value "$s"; done | grep -vc ^/run/systemd/transient/)"' </dev/null 2>/dev/null | grep '^far ' || true)
  read -r _ s_pct s_free s_mem s_disk s_used s_name s_failed <<< "$got" || true
  words="${s_name:-}: disk ${s_pct:-?}% full (${s_free:-?} left), ${s_used:-?}% of the disk's rated life used, ${s_mem:-?} GB of memory free."
  if [ -z "$got" ] || [ "$s_name" = "$(hostname)" ]; then report second-server warn "The second server does not answer, so builds and tests run on this one."
  elif [ "$s_disk" != PASSED ]; then report second-server bad "$words Its disk reports ${s_disk:-nothing}: replace it."
  else
    short=ok; [ "$s_pct" -ge "$DISK_WARN" ] && short=short
    sizes second "$short" as timeout 300 "$SECOND" --here "sudo -n $DU"
    if [ "$s_pct" -ge "$DISK_WARN" ]; then report second-server warn "$words$(grew second) ${s_failed:-0} failed services."
    elif [ "${s_used:-0}" -ge 80 ] || [ "${s_failed:-0}" != 0 ]; then report second-server warn "$words ${s_failed:-0} failed services."
    else report second-server ok "$words"; fi
  fi
fi

# --- services that have died ---
failed=$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{print $1}' | grep -vxF -f <(printf '%s\n' $IGNORE_UNITS) | lasting | sort | tr '\n' ' ')
if [ -n "${failed// /}" ]; then report services warn "Failed services: $failed(systemctl status <name> says why)."
else report services ok "No failed services."; fi

# --- the tunnel's daemon, the proxy, the app platform ---
down=""
for u in $CORE_UNITS; do
  systemctl cat "$u" >/dev/null 2>&1 || continue
  systemctl is-active -q "$u" || down="$down$u "
done
if [ -n "$down" ]; then report core bad "Not running: $down. Sites are unreachable or about to be."
else report core ok "The tunnels, nginx and docker are running."; fi

# --- memory ---
avail=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1024}' /proc/meminfo)
if [ "$avail" -lt "$MEM_WARN_MB" ]; then report memory warn "Only $avail MB of memory is available."
else report memory ok "$((avail / 1024)) GB of memory available."; fi

# --- a restart the system is waiting for ---
if [ -f /var/run/reboot-required ]; then
  days=$(( (now - $(stat -c %Y /var/run/reboot-required)) / 86400 ))
  if [ "$days" -ge 14 ]; then report restart warn "The system has waited $days days for a restart to finish its security updates."
  else report restart ok "A restart is pending for updates ($days days)."; fi
else report restart ok "No restart pending."; fi

# --- the other machines and what joins them (fleet-health.sh, ADR 0106) ---
if [ -n "$FLEET" ]; then
  seen=0
  while read -r f_level f_key f_words; do
    case "$f_level" in ok|warn|bad) ;; *) continue ;; esac
    [[ "$f_key" =~ ^[a-z0-9-]+$ ]] || continue
    seen=1; report "$f_key" "$f_level" "$f_words"
  done < <(STATE="$STATE" timeout 300 $FLEET </dev/null 2>/dev/null)
  [ "$seen" = 1 ] || report fleet warn "The look at the other machines gave nothing: $FLEET"
fi
[ -z "$all" ] || { chmod 644 "$all"; mv "$all" "$STATE/latest.tsv"; }
exit 0
