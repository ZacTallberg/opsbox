#!/usr/bin/env bash
# Stand up the operator agent's host services on the dokku box. Idempotent; run as root from a
# root-owned directory holding the files in kit/ (tools/ship-console.sh kit does exactly that).
#
#   tmux (own unit) <- termd (browser bridge, :TERM_PORT)    console_api (control plane, :API_PORT)
#   nginx /console-ws/ + /console-api/ on the console's host, gated by the ops app's auth_request
#   (the operator account only) and an Origin check.
#
# The agent account has passwordless sudo and docker: it is the operator's hands on this box and,
# through its SSH key, on other hosts. Nothing but the operator's sign-in reaches it.
#
# Which agent it is, Claude, Gemini or ChatGPT, is OPSBOX_AGENT there (docs/ADR/K017); what differs between
# them is in agents.sh. Settings come from /etc/opsbox/opsbox.env (see install/opsbox.env.example). The
# agent's permission mode is OPSBOX_AGENT_FLAGS there. Running with no permission checks at all
# (--dangerously-skip-permissions) makes the CLI show a one-time warning that the operator accepts
# responsibility for; that acceptance is the operator's own to give, in the console.
# Whatever the mode, what the agent does is written to a log it cannot rewrite (docs/ADR/0010).
set -euo pipefail
cd "$(dirname "$0")"
CONF=/etc/opsbox/opsbox.env
[ -r "$CONF" ] || { echo "FATAL: $CONF is missing (install/ writes it; see install/opsbox.env.example)" >&2; exit 1; }
# shellcheck disable=SC1090
. "$CONF"
# shellcheck disable=SC1091
. ./agents.sh
agent_facts "${OPSBOX_AGENT:-claude}" || exit 1
: "${OPSBOX_DOMAIN:?set OPSBOX_DOMAIN in $CONF}"
U="${OPSBOX_AGENT_USER:-opsagent}"
APP="${OPSBOX_OPS_APP:-ops}"
HOST="${OPSBOX_OPS_HOST:-$APP.$OPSBOX_DOMAIN}"
OPERATOR="${OPSBOX_OPERATOR:-operator}"
MODEL="${OPSBOX_MODEL:-$AI_MODEL}"
EFFORT="${OPSBOX_EFFORT:-high}"
# (OPSBOX_CLAUDE_FLAGS is its name in a settings file from before there was a choice of agent.)
FLAGS="${OPS_CLAUDE_FLAGS:-${OPSBOX_AGENT_FLAGS:-${OPSBOX_CLAUDE_FLAGS:---permission-mode auto}}}"
FALLBACK="${OPSBOX_FALLBACK_MODEL:-}"
ASK_WAIT="${OPSBOX_ASK_WAIT:-180}"
TERM_PORT="${OPSBOX_TERM_PORT:-7795}"
API_PORT="${OPSBOX_API_PORT:-7796}"
RELAY_PORT="${OPSBOX_RELAY_PORT:-7790}"
AGENT_RELAY_PORT="${OPSBOX_AGENT_RELAY_PORT:-7789}"
FEATURES="${OPSBOX_FEATURES-usage}"
MAX_LIVE="${OPSBOX_MAX_LIVE:-8}"
MEMORY_MAX="${OPSBOX_MEMORY_MAX:-}"
RESTRICTED="${OPSBOX_RESTRICTED_USERS:-}"
H=/home/$U
WORK=$H/work
CTRL=$H/claude-control
STORAGE=/var/lib/dokku/data/storage/$APP
ORIGIN_RE="^https://$(printf '%s' "$HOST" | sed 's/\./\\./g')\$"
[ "$API_PORT" -gt "$TERM_PORT" ] || { echo "FATAL: OPSBOX_API_PORT must be above OPSBOX_TERM_PORT" >&2; exit 1; }
if [ "$RELAY_PORT" -ge "$TERM_PORT" ] && [ "$RELAY_PORT" -le "$API_PORT" ]; then
  echo "FATAL: OPSBOX_RELAY_PORT must be outside OPSBOX_TERM_PORT to OPSBOX_API_PORT" >&2; exit 1
fi
if [ "$AGENT_RELAY_PORT" = "$RELAY_PORT" ] || { [ "$AGENT_RELAY_PORT" -ge "$TERM_PORT" ] && [ "$AGENT_RELAY_PORT" -le "$API_PORT" ]; }; then
  echo "FATAL: OPSBOX_AGENT_RELAY_PORT must be a port of its own, outside OPSBOX_TERM_PORT to OPSBOX_API_PORT" >&2; exit 1
fi

# The relay writes the model into every request, so it has to be the full name Claude's API knows: the
# short names the CLI takes would be refused there, chat by chat (docs/ADR/K013).
full_model() {
  case "$2" in
    "") ;;
    fable) echo claude-fable-5-2 ;; opus) echo claude-opus-5-6 ;; sonnet) echo claude-sonnet-5-5 ;; haiku) echo claude-haiku-5-5 ;;
    claude-*[!a-z0-9.-]*) echo "FATAL: $1=$2 in $CONF is not a model's full name (like claude-opus-5-6)" >&2; return 1 ;;
    claude-*) echo "$2" ;;
    *) echo "FATAL: $1=$2 in $CONF is not a model's full name (like claude-opus-5-6)" >&2; return 1 ;;
  esac
}
[ "$AI" = claude ] || full_model() { agent_model "$@"; }
MODEL="$(full_model OPSBOX_MODEL "$MODEL")"
FALLBACK="$(full_model OPSBOX_FALLBACK_MODEL "$FALLBACK")"

for f in *.sh *.py; do sed -i 's/\r$//' "$f"; done

echo "==> packages"
need=()
for p in tmux python3-websockets python3-cryptography acl curl git iptables rsync restic sqlite3 e2fsprogs smartmontools; do dpkg -s "$p" >/dev/null 2>&1 || need+=("$p"); done
if [ "${#need[@]}" -gt 0 ]; then apt-get update -qq && DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -qq "${need[@]}" >/dev/null; fi
# What the install steps and the opsbox-* commands read of the agents, and what stands between the console
# and Google's or OpenAI's program: here whichever agent is chosen, so that changing it needs no new kit.
install -d -o root -g root -m 755 /usr/local/lib/opsbox
install -o root -g root -m 644 agents.sh /usr/local/lib/opsbox/agents.sh
install -o root -g root -m 755 agent-bridge.py agent-hook.py agent-relay.py /usr/local/lib/opsbox/
for a in gemini chatgpt; do ln -sfn agent-bridge.py "/usr/local/lib/opsbox/agent-$a"; done
# The agent's program at the version this kit pins, so that an update brings it along and going back to the kit
# before brings that one's. A new version that cannot be had just now leaves the one here at work.
if [ -f ../install/30-agent.sh ] && [ -z "${OPSBOX_CLAUDE_BIN:-}" ]; then
  bash ../install/30-agent.sh install "$AI" | sed 's/^/   /' || { [ -x "$([ "$AI" = claude ] && echo /usr/bin/claude || echo "$AI_BIN")" ] && echo "   WARN: $AI_PROG stays at the version it has (the lines above say why)"; } || exit 1
fi
if [ "$AI" = claude ]; then
  # The pinned CLI is the one install/30-agent.sh puts at /usr/bin/claude (docs/ADR/K010). Another claude
  # earlier in PATH (an `npm install -g` whose prefix is /usr/local) is not the one the console runs.
  CLAUDE_BIN="${OPSBOX_CLAUDE_BIN:-$( [ -x /usr/bin/claude ] && echo /usr/bin/claude || command -v claude || true)}"
  [ -x "$CLAUDE_BIN" ] || { echo "FATAL: the claude CLI is not installed (install/30-agent.sh installs it)" >&2; exit 1; }
else
  # The console starts the bridge where it would start `claude`, and the bridge runs the maker's program.
  [ -x "$AI_BIN" ] || { echo "FATAL: $AI_PROG is not installed (install/30-agent.sh installs it)" >&2; exit 1; }
  CLAUDE_BIN=$AI_BRIDGE
fi
echo "   $AI_CMD: $CLAUDE_BIN ($("$CLAUDE_BIN" --version 2>/dev/null || echo '?'))"

echo "==> agent account $U (sudo without a password, docker)"
id "$U" >/dev/null 2>&1 || useradd -m -s /bin/bash "$U"
usermod -aG docker "$U"
getent group gitops >/dev/null && usermod -aG gitops "$U"
printf '%s ALL=(ALL) NOPASSWD:ALL\n' "$U" > "/etc/sudoers.d/$U"
chmod 440 "/etc/sudoers.d/$U"
visudo -cf "/etc/sudoers.d/$U" >/dev/null
chmod 750 "$H"
install -d -o "$U" -g "$U" -m 755 "$WORK"
install -d -o "$U" -g "$U" -m 700 "$H/.ssh"
[ -s "$H/.ssh/id_ed25519" ] || sudo -u "$U" ssh-keygen -q -t ed25519 -N "" -C "$U@$(hostname)" -f "$H/.ssh/id_ed25519"
sudo -u "$U" -H git config --global user.name >/dev/null 2>&1 || sudo -u "$U" -H git config --global user.name "$U"
sudo -u "$U" -H git config --global user.email >/dev/null 2>&1 || sudo -u "$U" -H git config --global user.email "$U@$(hostname)"
# Uploads are written by the app's container and read by the agent; the outbox is the reverse.
install -d -o root -g root -m 755 "$STORAGE/media" "$STORAGE/media/uploads"
install -d -o "$U" -g "$U" -m 755 "$STORAGE/media/outbox"
setfacl -m "u:$U:rx" "$STORAGE/media/uploads" 2>/dev/null || true

echo "==> control plane, bridge, launcher"
install -d -o root -g root -m 755 "$CTRL"
install -d -o "$U" -g "$U" -m 755 "$CTRL/live" "$CTRL/owners"
# The tmux backbone holds every live conversation (its ExecStop kills the tmux server), so it is only
# restarted when its own script or unit changes; the other services restart freely.
# Its memory limits are left out of that comparison: systemd applies a change to them to the running
# unit on daemon-reload, so they can be corrected without ending anyone's conversation.
backbone_sig() { { cat "$CTRL/tmux-backbone.sh" || true; grep -vE '^(#|Memory[A-Za-z]*=|OOMPolicy=|$)' /etc/systemd/system/opsbox-tmux.service || true; } 2>/dev/null | sha256sum; }
BACKBONE_BEFORE=$(backbone_sig)
for f in claude-launch.sh tmux-backbone.sh term_server.py console_api.py webpush.py tool-log.py git-hook.sh console-firewall.sh storage-gate.sh log-files.sh login-apply.sh login-switch.sh claude-relay.py box-health.sh box-tidy.sh; do install -o root -g root -m 755 "$f" "$CTRL/$f"; done
# What the console noted about the last agent's sign-in and spent models says nothing about another's.
if [ -s "$CTRL/agent" ] && [ "$(cat "$CTRL/agent")" != "$AI" ]; then rm -f "$CTRL/live/model-override" "$CTRL/live/signin" "$CTRL/live/login-now"; fi
printf '%s\n' "$AI" > "$CTRL/agent"; chmod 644 "$CTRL/agent"
# The console's own model, where the launcher and the relay read it.
printf '%s\n' "$MODEL" > "$CTRL/console-model"; chmod 644 "$CTRL/console-model"
touch "$CTRL/undo.log" && chown "$U:$U" "$CTRL/undo.log"
# What every chat ships with and works in: `ship <app>` and `chatwork <repo>` (see each file's head).
install -o root -g root -m 755 ship.sh /usr/local/bin/ship
install -o root -g root -m 755 chatwork.sh /usr/local/bin/chatwork
# `outbox <file>`: leave a file for the operator; it is on the console's Files page (docs/ADR/0037).
install -o root -g root -m 755 outbox.sh /usr/local/bin/outbox
install -d -o "$U" -g "$U" -m 755 "$STORAGE/media/outbox"
printf 'OUTBOX_DIR=%s\nOUTBOX_URL=%s\n' "$STORAGE/media/outbox" "https://$HOST/studio/console/files/" > /etc/opsbox/outbox.conf
chmod 644 /etc/opsbox/outbox.conf
ln -sfn /etc/opsbox/outbox.conf /etc/console-outbox.conf
# Keys the operator gives the box so the agent can act on another service (docs/ADR/0028). They are
# typed on the console's Keys page, which leaves each one in the app's data folder where only root
# reads; a path unit takes it in at once. They live in /etc/console-keys, which the agent's own file
# tools cannot open: it uses a key through `sudo opsbox-key run <name> -- <command>`, never shown it.
install -o root -g root -m 755 key-store.py /usr/local/bin/opsbox-key
install -d -o root -g root -m 700 /etc/console-keys
KEYS=$STORAGE/keys
install -d -o root -g root -m 755 "$KEYS"
install -d -o root -g root -m 700 "$KEYS/in" "$KEYS/tmp"
# "Your box" (docs/ADR/0034): the page that shows what runs here, whether each app serves what was
# shipped, what is waiting on the operator, an update to take and an earlier version to put back.
# Root looks at the box and writes what the page may show; the page leaves what it asks for where
# only root reads, and each request is held against what root itself found. Apps leave word for the
install -o root -g root -m 755 box-state.py /usr/local/bin/opsbox-box
BOX=$STORAGE/box
install -d -o root -g root -m 755 "$BOX"
install -d -o root -g root -m 700 "$BOX/in" "$BOX/tmp"
cat > /etc/opsbox/box.env <<ENV
BOX_BLESSED=/var/lib/opsbox/blessed
BOX_LEDGER=$CTRL/live/ships.tsv
BOX_AGENT=$U
BOX_API=http://127.0.0.1:$API_PORT
BOX_CONSOLE=$APP
BOX_CONSOLE_REPO=/srv/git/opsbox.git
BOX_DOCTOR=/usr/local/bin/opsbox-doctor
BOX_UPDATE=/usr/local/bin/opsbox-update
ENV
chmod 644 /etc/opsbox/box.env
cat > /etc/systemd/system/opsbox-box.service <<UNIT
[Unit]
Description=Operator console: look at the box for the "Your box" page, and take what it asked for

[Service]
Type=oneshot
EnvironmentFile=/etc/opsbox/box.env
ExecStart=/usr/local/bin/opsbox-box take $BOX
UNIT
cat > /etc/systemd/system/opsbox-box.path <<UNIT
[Unit]
Description=Operator console: watch for what the "Your box" page asked for

[Path]
DirectoryNotEmpty=$BOX/in
Unit=opsbox-box.service

[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/opsbox-box.timer <<UNIT
[Unit]
Description=Operator console: look at the box every quarter of an hour

[Timer]
OnBootSec=3min
OnUnitActiveSec=15min
Unit=opsbox-box.service

[Install]
WantedBy=timers.target
UNIT
cat > /etc/systemd/system/opsbox-keys.service <<UNIT
[Unit]
Description=Operator console: take in the keys the Keys page left

[Service]
Type=oneshot
ExecStart=/usr/local/bin/opsbox-key take $KEYS
UNIT
cat > /etc/systemd/system/opsbox-keys.path <<UNIT
[Unit]
Description=Operator console: watch for keys left by the Keys page

[Path]
DirectoryNotEmpty=$KEYS/in
Unit=opsbox-keys.service

[Install]
WantedBy=multi-user.target
UNIT
# A kit installed by tools/ship-console.sh carries the box commands and the app template beside it,
# so a change to them goes live the same way as a change to the kit.
if [ -d ../bin ]; then
  for f in ../bin/opsbox-*; do install -o root -g root -m 755 "$f" "/usr/local/bin/$(basename "$f")"; done
  install -d -o root -g root -m 755 /usr/local/share/opsbox /var/lib/opsbox /var/lib/opsbox/blessed /var/lib/opsbox/canary
  if [ -d ../template ]; then rm -rf /usr/local/share/opsbox/template; cp -r ../template /usr/local/share/opsbox/template; fi
  # What an app leaves for the operator's phone is passed on every minute (bin/opsbox-notify).
  if [ -f ../bin/opsbox-notify ]; then
    install -d -o root -g root -m 700 /var/lib/opsbox/notify
    printf '%s\n' 'SHELL=/bin/bash' 'PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin' \
      '* * * * * root /usr/local/bin/opsbox-notify --sweep >> /var/log/opsbox-notify.log 2>&1' > /etc/cron.d/opsbox-notify
    chmod 644 /etc/cron.d/opsbox-notify
    printf '%s\n' '/var/log/opsbox-notify.log {' '  size 1M' '  rotate 3' '  missingok' '  notifempty' '  compress' '}' > /etc/logrotate.d/opsbox-notify
  fi
  # The nightly backup's time, and where the health watch reads that it ran (bin/opsbox-backup).
  /usr/local/bin/opsbox-backup schedule || echo "   WARN: the nightly backup was not scheduled"
  # The setup steps a person runs again later (opsbox-setup): renewed with every kit.
  if [ -d ../install ]; then rm -rf /usr/local/share/opsbox/install; cp -r ../install /usr/local/share/opsbox/install; chown -R root:root /usr/local/share/opsbox/install; fi
  if [ -s ../VERSION ]; then install -o root -g root -m 644 ../VERSION /usr/local/share/opsbox/VERSION; fi
fi

echo "==> the action log: the agent adds to it and cannot rewrite it"
LOGDIR=/var/log/opsbox
# One file a month, made ahead of time by log-files.sh (the agent cannot make an append-only file).
# The log holds every command as typed: the agent and root read it, no other account on the box does.
ALOG=$LOGDIR/actions-$(date -u +%Y-%m).jsonl
if bash log-files.sh "$U" "$LOGDIR" 2>/dev/null && lsattr "$ALOG" | cut -d' ' -f1 | grep -q a; then
  APPEND_ONLY=1
else
  # Some filesystems (and some containers) have no append-only flag. The log is still written;
  # only the copy off the box then stands between the agent and a rewritten record.
  APPEND_ONLY=0; echo "   WARN: this filesystem has no append-only flag: the log on the box can be rewritten by the agent"
  install -d -o root -g "$U" -m 750 "$LOGDIR"
  for f in "$LOGDIR/actions.jsonl" "$ALOG"; do [ -e "$f" ] || : > "$f"; chown root:"$U" "$f"; chmod 660 "$f"; done
fi
# The copy off the box: --append only ever adds what is new, so the copy is never shortened by
# what is on the box. Off until OPSBOX_ACTION_LOG_COPY names a folder on another disk or a share.
cat > /etc/systemd/system/opsbox-log-offbox.service <<UNIT
[Unit]
Description=Operator console: copy the agent's action log off the box

[Service]
Type=oneshot
ExecStartPre=-/bin/bash $CTRL/log-files.sh $U $LOGDIR
ExecStart=/bin/bash -c '. $CONF; d="\$\${OPSBOX_ACTION_LOG_COPY:-}"; [ -n "\$\$d" ] || exit 0; [ "\$\$(stat -c %%d "\$\$(dirname "\$\$d")" 2>/dev/null)" != "\$\$(stat -c %%d /)" ] || exit 0; install -d -m 700 "\$\$d" && rsync -a --append --chmod=D700,F600 $LOGDIR/ "\$\$d/"'
UNIT
cat > /etc/systemd/system/opsbox-log-offbox.timer <<UNIT
[Unit]
Description=Operator console: copy the agent's action log off the box every 5 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
UNIT

echo "==> a package upgrade must not restart the backbone"
# After an upgrade, needrestart restarts any service whose processes still hold an old library. The
# chats run inside the backbone's unit, so an upgrade of anything one of them had loaded would restart
# it and end every conversation. It is never restarted for that; the next conversation picks the new
# library up by itself.
if [ -d /etc/needrestart/conf.d ]; then
  cat > /etc/needrestart/conf.d/50-opsbox-backbone.conf <<'NR'
# Written by opsbox's bring-up. The tmux backbone holds every live conversation: restarting it ends them all.
$nrconf{override_rc}{qr(^opsbox-tmux\.service$)} = 0;
NR
  perl -e 'our %nrconf = (override_rc => {}); do "/etc/needrestart/conf.d/50-opsbox-backbone.conf"; die $@ if $@;
           my ($k) = keys %{$nrconf{override_rc}}; exit(("opsbox-tmux.service" =~ /$k/ && $nrconf{override_rc}{$k} == 0 && "opsbox-api.service" !~ /$k/) ? 0 : 1)' \
    || { echo "FATAL: needrestart would still restart the backbone" >&2; exit 1; }
  echo "   needrestart leaves the backbone alone"
fi

echo "==> agent settings and brief"
install -d -o "$U" -g "$U" -m 700 "$H/.claude"
[ -s "$H/.claude/settings.json" ] || { printf '{\n  "tui": "default"\n}\n' > "$H/.claude/settings.json"; chown "$U:$U" "$H/.claude/settings.json"; }
# The log hook is in root's own settings for Claude Code on this machine (managed settings), run from
# a root-owned copy: the agent's account can neither take it out nor point it elsewhere
# (docs/SECURITY.md). It prints nothing and exits 0, so it decides nothing (docs/ADR/0010). A hook
# left in the agent's own settings by an earlier kit is taken out, so each call is written once.
install -d -o root -g root -m 755 /usr/local/lib/opsbox /etc/claude-code
install -o root -g root -m 755 tool-log.py /usr/local/lib/opsbox/tool-log.py
# Beside it, two more that the agent cannot take out either (docs/ADR/K008): a guard that refuses
# the few things that cannot be undone (ending every conversation, touching the action log, deleting
# under the backups, formatting a disk), and a word after steps spent one read at a time.
install -o root -g root -m 755 operator-guard.py /usr/local/lib/opsbox/operator-guard.py
install -o root -g root -m 755 step-nudge.py /usr/local/lib/opsbox/step-nudge.py
GUARD_KEEP="/mnt/opsbox-backup ${OPSBOX_BACKUP_DEST:-}" python3 - <<'PY'
import json, os, shlex
p = "/etc/claude-code/managed-settings.json"
try:
    d = json.load(open(p))
    d = d if isinstance(d, dict) else {}
except (OSError, ValueError):
    d = {}
pre = [g for g in d.setdefault("hooks", {}).get("PreToolUse", [])
       if not any(n in h.get("command", "") for n in ("tool-log.py", "operator-guard.py", "step-nudge.py") for h in g.get("hooks", []))]
pre.append({"matcher": "*", "hooks": [{"type": "command", "timeout": 10,
            "command": "/usr/bin/env -u OPS_TOOL_LOG -u OPS_TOOL_LOG_DIR /usr/bin/python3 /usr/local/lib/opsbox/tool-log.py"}]})
# The guard is told this console's names: its tmux unit, where the backups are (none set: that
# rule is left out), and that the log's hook is here, not in the agent's own settings.
pre.append({"matcher": "Bash|Edit|Write|MultiEdit", "hooks": [{"type": "command", "timeout": 10,
            "command": "/usr/bin/env OPERATOR_GUARD_UNIT=opsbox-tmux OPERATOR_GUARD_SETTINGS=0 OPERATOR_GUARD_KEEP=%s /usr/bin/python3 /usr/local/lib/opsbox/operator-guard.py"
                       % shlex.quote(os.environ.get("GUARD_KEEP", ""))}]})
step = [{"type": "command", "timeout": 5, "command": "/usr/bin/python3 /usr/local/lib/opsbox/step-nudge.py"}]
pre.append({"matcher": "Agent|Task|Bash", "hooks": step})
d["hooks"]["PreToolUse"] = pre
d["hooks"]["PostToolUse"] = [g for g in d["hooks"].get("PostToolUse") or []
                             if not any("step-nudge.py" in h.get("command", "") for h in g.get("hooks", []))] + [{"matcher": "*", "hooks": step}]
# Claude Code removes a conversation's record after 30 days unless told otherwise, and that record
# is the only copy of a chat: keep them a year.
d["cleanupPeriodDays"] = max(int(d.get("cleanupPeriodDays") or 0), 365)
tmp = p + ".bringup"
json.dump(d, open(tmp, "w"), indent=2)
os.chmod(tmp, 0o644)
os.replace(tmp, p)
PY
# The same log and the same guard for Google's or OpenAI's program, through its own hooks (agent-hook.py).
# OpenAI's are in root's own file for the machine. Google's program reads them only from the agent's home,
# so there the file is root's and marked unchangeable where the disk can do that.
if [ "$AI" != claude ]; then
  case "$AI_HOOKS" in
    /*) hooks=$AI_HOOKS; install -d -o root -g root -m 755 "$(dirname "$hooks")" ;;
    *) hooks=$H/$AI_HOOKS; sudo -u "$U" mkdir -p -m 700 "$H/$AI_DIR"; sudo -u "$U" mkdir -p "$(dirname "$hooks")" ;;
  esac
  chattr -i "$hooks" 2>/dev/null || true
  /usr/bin/python3 -I /usr/local/lib/opsbox/agent-hook.py --file "$AI" "/mnt/opsbox-backup ${OPSBOX_BACKUP_DEST:-}" > /etc/opsbox/agent-hooks.json
  chmod 644 /etc/opsbox/agent-hooks.json
  rm -f "$hooks"; install -o root -g root -m 444 /etc/opsbox/agent-hooks.json "$hooks"
  [ "$AI" != gemini ] || chattr +i "$hooks" 2>/dev/null || true
fi
# Google offers its automatic mode to some accounts only (not with an API key, nor to every company), and its
# sandbox mounts even the chat's own folder read-only until a rule names it. So: the work folder can be written,
# this box's own commands need no asking, and where automatic mode is withheld a command still runs in the
# sandbox by itself and asks only to leave it. (`command` rules cover leaving it on accounts that have automatic
# mode; the others go by Google's earlier rules, where that is `unsandboxed`.) What the owner has set there stays.
[ "$AI" != gemini ] || sudo -u "$U" -H python3 -I - "$WORK" <<'PY'
import json, os, sys
p = os.path.expanduser("~/.gemini/antigravity-cli/settings.json")
os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
try:
    d = json.load(open(p))
    d = d if isinstance(d, dict) else {}
except (OSError, ValueError):
    d = {}
d.setdefault("enableTerminalSandbox", True)
d.setdefault("toolPermission", "proceed-in-sandbox")
rules = d.get("permissions") if isinstance(d.get("permissions"), dict) else {}
allow = list(rules.get("allow") or [])
for r in ["write_file(%s)" % sys.argv[1]] + [f"{how}({c})" for how in ("command", "unsandboxed") for c in (
        "cd", "chatwork", "ship", "outbox", "opsbox-app-new", "opsbox-app-deploy", "opsbox-try", "opsbox-shot",
        "opsbox-notify", "opsbox-site-capture", "opsbox-site-compare")]:
    if r not in allow:
        allow.append(r)
d["permissions"] = {**rules, "allow": allow}
with open(p + ".bringup", "w") as f:
    json.dump(d, f, indent=2)
os.replace(p + ".bringup", p)
PY
sudo -u "$U" -H python3 - <<'PY'
import json, os
p = os.path.expanduser("~/.claude/settings.json")
try:
    d = json.load(open(p))
except OSError:
    d = {}
except ValueError:
    # Settings that do not parse are kept beside the new file, not silently thrown away.
    import shutil, time
    shutil.copy2(p, p + ".unreadable-%d" % time.time())
    print("   WARN: ~/.claude/settings.json did not parse; it was kept beside the new one")
    d = {}
pre = [g for g in d.get("hooks", {}).get("PreToolUse", [])
       if not any(h.get("command", "").endswith("tool-log.py") for h in g.get("hooks", []))]
if pre:
    d["hooks"]["PreToolUse"] = pre
elif "hooks" in d:
    d["hooks"].pop("PreToolUse", None)
    if not d["hooks"]:
        d.pop("hooks")
tmp = p + ".bringup"
json.dump(d, open(tmp, "w"), indent=2)
os.replace(tmp, p)
PY
# A new account's first `claude` asks for a colour theme, shows its security notes and asks whether to
# trust the folder, and the same of each folder named with --add-dir below. Those screens take the place of
# the input box, so the first message typed in the console would land in them. They are answered here for the
# agent's own work folder and the console's two (uploads, outbox), which only the console writes; what they say
# is in docs/HUMAN-STEPS.md for the operator to read. The notice for running with no permission
# checks is NOT answered here: that one is the operator's own to accept, in the console.
[ "$AI" != claude ] || sudo -u "$U" -H python3 - "$("$CLAUDE_BIN" --version 2>/dev/null | awk '{print $1}')" "$WORK" "$STORAGE/media/uploads" "$STORAGE/media/outbox" <<'PY'
import json, os, sys
version, trusted = sys.argv[1], sys.argv[2:]
p = os.path.expanduser("~/.claude.json")
try:
    d = json.load(open(p))
except (OSError, ValueError):
    d = {}
d.setdefault("hasCompletedOnboarding", True)
d.setdefault("lastOnboardingVersion", version or "0")
for folder in trusted:
    d.setdefault("projects", {}).setdefault(folder, {})["hasTrustDialogAccepted"] = True
tmp = p + ".bringup"
with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
    json.dump(d, f, indent=2)
os.replace(tmp, p)
s = os.path.expanduser("~/.claude/settings.json")
try:
    c = json.load(open(s))
except (OSError, ValueError):
    c = {}
c.setdefault("theme", "dark")
json.dump(c, open(s + ".bringup", "w"), indent=2)
os.replace(s + ".bringup", s)
PY
# Git hooks for the checkouts under the work folder only (not the repositories in /srv/git, whose own
# hooks must keep running): a commit that would take another chat's edits is refused.
install -d -o root -g root -m 755 "$CTRL/githooks"
for h in pre-commit prepare-commit-msg commit-msg post-commit pre-push pre-rebase post-checkout post-merge post-rewrite; do
  ln -sfn "$CTRL/git-hook.sh" "$CTRL/githooks/$h"
done
printf '[core]\n\thooksPath = %s/githooks\n' "$CTRL" > "$CTRL/gitconfig-work"
chmod 644 "$CTRL/gitconfig-work"
sudo -u "$U" -H git config --global "includeIf.gitdir:$WORK/.path" "$CTRL/gitconfig-work"
# The brief is replaced by every kit install. What the agent learns about this box goes in BOX.md,
# which the brief imports and which is written once and never overwritten.
# It is written once for all three agents: a part between `<!-- only claude -->` (or `gemini chatgpt`) and
# `<!-- end -->` is for those named. Claude Code reads CLAUDE.md, the other two AGENTS.md.
awk -v me="$AI" '/^<!-- only [a-z ]*-->$/ { off = (index($0, " " me " ") == 0); next } /^<!-- end -->$/ { off = 0; next } !off' operator-CLAUDE.md.tmpl \
  | sed -e "s|@@DOMAIN@@|$OPSBOX_DOMAIN|g" -e "s|@@OPS_HOST@@|$HOST|g" -e "s|@@OPS_APP@@|$APP|g" \
    -e "s|@@AGENT_USER@@|$U|g" -e "s|@@OPERATOR@@|$OPERATOR|g" -e "s|@@HOSTNAME@@|$(hostname)|g" \
    -e "s|@@AGENT_LABEL@@|$AI_LABEL|g" -e "s|@@AGENT_PROGRAM@@|$AI_PROG|g" -e "s|@@BRIEF@@|$AI_BRIEF|g" \
    -e "s|@@MODEL@@|$MODEL|g" -e "s|@@API_PORT@@|$API_PORT|g" > "$WORK/$AI_BRIEF.new"
if grep -q '@@[A-Z_]*@@' "$WORK/$AI_BRIEF.new"; then echo "FATAL: the brief has an unfilled placeholder" >&2; rm -f "$WORK/$AI_BRIEF.new"; exit 1; fi
install -o "$U" -g "$U" -m 644 "$WORK/$AI_BRIEF.new" "$WORK/$AI_BRIEF" && rm -f "$WORK/$AI_BRIEF.new"
if [ "$AI_BRIEF" = CLAUDE.md ]; then rm -f "$WORK/AGENTS.md"; else rm -f "$WORK/CLAUDE.md"; fi
[ -e "$WORK/BOX.md" ] || install -o "$U" -g "$U" -m 644 BOX.md.starter "$WORK/BOX.md"
install -d -o root -g root -m 755 /etc/opsbox
[ "$AI" != claude ] || grep -qs '^CLAUDE_CODE_OAUTH_TOKEN=.' /etc/opsbox/claude.env \
  || echo "   WARN: no token in /etc/opsbox/claude.env yet (install/30-agent.sh token; docs/HUMAN-STEPS.md step 3)"

echo "==> systemd units"
# Folders outside the work folder that the agent reads and writes as a matter of course (the
# operator's uploads, the outbox): named to Claude Code so its file tools need no permission for them.
FLAGS="$FLAGS --add-dir $STORAGE/media/uploads --add-dir $STORAGE/media/outbox"
pin=""
if [ "${OPSBOX_PIN_MODELS:-1}" = 1 ]; then
  pin="Environment=ANTHROPIC_SMALL_FAST_MODEL=$MODEL ANTHROPIC_DEFAULT_HAIKU_MODEL=$MODEL
Environment=ANTHROPIC_DEFAULT_SONNET_MODEL=$MODEL ANTHROPIC_DEFAULT_OPUS_MODEL=$MODEL
Environment=CLAUDE_CODE_SUBAGENT_MODEL=$MODEL"
fi
# "Sign out every device" starts a new generation in this file (the app's data folder). The terminal
# bridge and the control service read it, so terminals and notifications end with the sign-in.
# Set on those two services only: the backbone's unit does not change, so no conversation ends.
SIGNOUT_MARK=$STORAGE/known-gen
common="User=$U
WorkingDirectory=$WORK
Environment=HOME=$H
Environment=TERM_TMUX_SOCKET=ops TERM_TMUX_SESSION=ops
Environment=TERM_CWD=$WORK
Environment=\"TERM_PRIMARY_CMD=/usr/bin/tail -f /dev/null\"
Environment=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
Environment=DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
EnvironmentFile=-/etc/opsbox/claude.env
Environment=TERM_CMD=$CTRL/claude-launch.sh
Environment=CLAUDE_BIN=$CLAUDE_BIN
Environment=CC_MODEL=$MODEL CC_EFFORT=$EFFORT
$pin
Environment=\"CC_CLAUDE_FLAGS=$FLAGS\"
Restart=always
RestartSec=3"
# Google's and OpenAI's programs keep their own sign-in and need none of Claude's settings. They read one brief
# and not what it imports, so the bridge hands them what this box has learned (BOX.md).
if [ "$AI" != claude ]; then
  common="$(printf '%s\n' "$common" | grep -vE '^(EnvironmentFile=-/etc/opsbox/claude.env|Environment=(DISABLE_AUTOUPDATER|ANTHROPIC_|CLAUDE_CODE_).*)$')
Environment=OPSBOX_NOTES=$WORK/BOX.md"
fi
# Only the backbone holds the sign-in to Claude (docs/ADR/K013): the bridge and the control service
# hold none, so nothing they start can read it. What the control service asks of Claude goes through
# the switch, which reads the one in force as root, and live/signin names it, never the token.
services="$(printf '%s\n' "$common" | grep -vx 'EnvironmentFile=-/etc/opsbox/claude.env')"
# The switch between kept sign-ins is Claude's: without it the control service says so and offers none.
login_switch=""
if [ "$AI" = claude ]; then
  # More than one sign-in to Claude (sudo opsbox-setup agent another <name>): when the one in force
  # runs out or stops working, the service moves every chat to the next that answers, and back.
  login_switch="Environment=\"CONSOLE_LOGIN_SWITCH=sudo -n $CTRL/login-switch.sh --agent $U --note $CTRL/live/login-now\""
fi
# Every chat and every command the agents run lives in the tmux unit. OPSBOX_MEMORY_MAX is the room
# they all share. If the kernel has to kill something, it takes that one process and the rest carry
# on (OOMPolicy=continue); the default would stop the unit, and with it every conversation.
cat > /etc/systemd/system/opsbox-tmux.service <<UNIT
[Unit]
Description=Operator console: tmux backbone (holds every live conversation)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
${MEMORY_MAX:+MemoryMax=$MEMORY_MAX}
${MEMORY_MAX:+MemorySwapMax=0}
OOMPolicy=continue
$common
ExecStart=/bin/bash $CTRL/tmux-backbone.sh
ExecStop=/usr/bin/tmux -L ops kill-server

[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/opsbox-termd.service <<UNIT
[Unit]
Description=Operator console: browser <-> tmux bridge
After=network-online.target opsbox-tmux.service opsbox-firewall.service
# No rule, no port: if the firewall unit fails, this does not start.
Requires=opsbox-firewall.service

[Service]
Type=simple
$services
Environment=TERM_PORT=$TERM_PORT
Environment=CONSOLE_SIGNOUT_MARK=$SIGNOUT_MARK
ExecStart=/usr/bin/python3 $CTRL/term_server.py

[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/opsbox-api.service <<UNIT
[Unit]
Description=Operator console: control plane
After=network-online.target opsbox-tmux.service opsbox-firewall.service
Requires=opsbox-firewall.service

[Service]
Type=simple
$services
Environment=API_PORT=$API_PORT
# How much of the subscription's week is left, drawn in the console and told before it runs out: one
# small request now and then while a chat is at work (OPSBOX_FEATURES; empty turns it off).
Environment=CONSOLE_FEATURES=$FEATURES
Environment=HEALTH_HOST=$HOST APP_SLUG=$APP CONSOLE_MAX_LIVE=$MAX_LIVE
Environment=CONSOLE_SIGNOUT_MARK=$SIGNOUT_MARK
# The name nginx hands requests on under: the service answers to it and to this machine only.
Environment=CONSOLE_HOSTS=$HOST
# When the console's model runs out of usage, chats carry on with this one until it is back
# (OPSBOX_FALLBACK_MODEL; empty leaves them waiting). Set on this service only: the tmux unit is not
# touched, so no conversation ends when it changes.
Environment=CONSOLE_FALLBACK_MODEL=$FALLBACK
$login_switch
# Whose agent this is, in what the console says of it.
Environment=CONSOLE_AGENT_NAME=$AI_LABEL
# A question nobody answers: after this many seconds the console answers no, as Claude Code does
# for the chat's own agent, and the chat carries on.
Environment=CONSOLE_ASK_WAIT=$ASK_WAIT
# The box's alert channel, if one is set up, for the word that a chat needs its owner.
Environment=CONSOLE_NTFY_ENV=/etc/opsbox/ntfy.env CONSOLE_NTFY_MIN=high
ExecStart=/usr/bin/python3 $CTRL/console_api.py

[Install]
WantedBy=multi-user.target
UNIT

# nginx is the one door to every site here and its packaged unit does not start it again when it dies.
install -d /etc/systemd/system/nginx.service.d
cat > /etc/systemd/system/nginx.service.d/opsbox-restart.conf <<UNIT
[Service]
Restart=on-failure
RestartSec=2
UNIT

# Every app's data folder is closed to accounts with no business in it, now and once a day (a new
# app's folder is born open): storage-gate.sh.
cat > /etc/systemd/system/opsbox-storage-gate.service <<UNIT
[Unit]
Description=Operator console: app data folders are closed to other accounts

[Service]
Type=oneshot
Environment="STORAGE_KEEP=$U dokku"
ExecStart=/bin/bash $CTRL/storage-gate.sh
UNIT
cat > /etc/systemd/system/opsbox-storage-gate.timer <<UNIT
[Unit]
Description=Operator console: close new app data folders to other accounts, daily

[Timer]
OnBootSec=3min
OnUnitActiveSec=1d

[Install]
WantedBy=timers.target
UNIT

# The console ports listen on loopback with no login of their own; nginx reaches them only after the
# ops app confirms the operator's session. The rule lets in root, nginx and the agent and refuses
# every other account on the box, including ones added later (console-firewall.sh).
cat > /etc/systemd/system/opsbox-firewall.service <<UNIT
[Unit]
Description=Operator console: only nginx and the agent reach its ports
After=network-online.target
# In place before the ports open, at boot as well.
Before=opsbox-termd.service opsbox-api.service
# The two services require this unit, so one failed run at boot would leave the console down with
# nobody on the box to start it. A failed run is tried again, and once the rule is in the two
# services are started by it.
Upholds=opsbox-termd.service opsbox-api.service

[Service]
Type=oneshot
RemainAfterExit=yes
Restart=on-failure
RestartSec=10
ExecStart=/usr/bin/env CONSOLE_FW_CHAIN=OPSBOX CONSOLE_FW_SERVE=$U /bin/bash $CTRL/console-firewall.sh $TERM_PORT $API_PORT $U

[Install]
WantedBy=multi-user.target
UNIT

# The relay to Claude (docs/ADR/0076): every agent and helper reaches Claude through it, and it puts in
# the sign-in and the model in force at each request, so a change of either restarts nobody. It runs as
# root and the token stays with it. It is never in the tmux unit: the backbone's text is unchanged.
# The rule that makes its port the agent's alone is put in by its own unit, before it: the relay cannot
# answer without it, whatever the console's firewall unit does (an earlier kit put back rewrites that one).
cat > /etc/systemd/system/opsbox-claude-relay.service <<UNIT
[Unit]
Description=Operator console: relay to Claude with the sign-in and model in force
After=network-online.target opsbox-firewall.service
Before=opsbox-tmux.service
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStartPre=/usr/bin/env CONSOLE_FW_CHAIN=OPSBOXRELAY CONSOLE_FW_KEEP_OLD=1 CONSOLE_FW_WWW= CONSOLE_FW_SERVE=root /bin/bash $CTRL/console-firewall.sh $RELAY_PORT $RELAY_PORT $U
# Answers in place of the box's own model when that is refused as spent, so the refusal never reaches a chat.
# Empty (OPSBOX_FALLBACK_MODEL=) passes the refusal on.
Environment=RELAY_STAND_IN=$FALLBACK
ExecStart=/usr/bin/python3 -I $CTRL/claude-relay.py $RELAY_PORT /etc/opsbox/claude.env $CTRL/live/model-override $CTRL/console-model
Restart=always
RestartSec=1

[Install]
WantedBy=multi-user.target
UNIT

# The same for Google's and OpenAI's models (docs/ADR/K021): it holds an API key or a ChatGPT plan's sign-in,
# once `agent-relay.py hold` (the last step below) has had a question answered through it.
cat > /etc/systemd/system/opsbox-agent-relay.service <<UNIT
[Unit]
Description=Operator console: relay to Google's and OpenAI's models with the sign-in it holds
After=network-online.target opsbox-firewall.service
Before=opsbox-tmux.service
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStartPre=/usr/bin/env CONSOLE_FW_CHAIN=OPSBOXAGENT CONSOLE_FW_KEEP_OLD=1 CONSOLE_FW_WWW= CONSOLE_FW_SERVE=root /bin/bash $CTRL/console-firewall.sh $AGENT_RELAY_PORT $AGENT_RELAY_PORT $U
ExecStart=/usr/bin/python3 -I /usr/local/lib/opsbox/agent-relay.py serve $AGENT_RELAY_PORT
Restart=always
RestartSec=1

[Install]
WantedBy=multi-user.target
UNIT

# The sign-in to Claude is the one file /etc/opsbox/claude.env. When it changes, the backbone's
# environment follows by itself (login-apply.sh), live/signin then names the new one, and the control
# service moves each chat over once it is idle. Nobody has to restart anything by hand. No service is
# named to it: the two that used to hold the sign-in hold none (docs/ADR/K013).
cat > /etc/systemd/system/opsbox-login.service <<UNIT
[Unit]
Description=Operator console: follow a changed sign-in to Claude

[Service]
Type=oneshot
ExecStart=/bin/bash $CTRL/login-apply.sh $U ops
UNIT
cat > /etc/systemd/system/opsbox-login.path <<UNIT
[Unit]
Description=Operator console: watch the sign-in to Claude

[Path]
PathChanged=/etc/opsbox/claude.env
Unit=opsbox-login.service

[Install]
WantedBy=multi-user.target
UNIT
# The box's own health, every 30 minutes (docs/ADR/K008): the disk's wear, space and write rate, the
# newest backup, failed services, the tunnel, memory. A trouble is told once on the console's
# notifications (and ntfy, if set up), again after a day if it is still there, and when it clears.
install -d -o root -g root -m 755 /var/lib/opsbox/health
MEM_WARN=$(awk '/^MemTotal:/ {m = int($2 / 10240); print (m < 200 ? 200 : (m > 3072 ? 3072 : m))}' /proc/meminfo)
cat > /etc/systemd/system/opsbox-box-health.service <<UNIT
[Unit]
Description=Operator console: the box's own health

[Service]
Type=oneshot
Environment=BOX_HEALTH_STATE=/var/lib/opsbox/health BOX_HEALTH_ENV=/dev/null BOX_HEALTH_LIVE=$CTRL/live
Environment=API_PORT=$API_PORT MEM_WARN_MB=$MEM_WARN DROPLET_URLS=
Environment=BACKUP_ROOT=
ExecStart=/bin/bash $CTRL/box-health.sh
UNIT
cat > /etc/systemd/system/opsbox-box-health.timer <<UNIT
[Unit]
Description=Operator console: the box's own health, every 30 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=30min

[Install]
WantedBy=timers.target
UNIT
# Every night, what the box's own work left behind is cleared: kits older than the last three,
# chats' working copies that are landed and idle, docker's unused layers (box-tidy.sh).
cat > /etc/systemd/system/opsbox-box-tidy.service <<UNIT
[Unit]
Description=Operator console: clear what the box's own work left behind

[Service]
Type=oneshot
Nice=10
Environment=KIT_KINDS=opsbox-kit TMP_DAYS=10
ExecStart=/bin/bash $CTRL/box-tidy.sh
UNIT
cat > /etc/systemd/system/opsbox-box-tidy.timer <<UNIT
[Unit]
Description=Operator console: clear what the box's own work left behind, nightly

[Timer]
OnCalendar=*-*-* 04:15:00
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
UNIT
# A kernel that panics restarts the machine after ten seconds, where the default is to sit there
# until someone comes to the power button.
printf 'kernel.panic = 10\n' > /etc/sysctl.d/60-opsbox-panic.conf
sysctl -q -p /etc/sysctl.d/60-opsbox-panic.conf || true
systemctl daemon-reload
systemctl enable -q --now opsbox-box-health.timer opsbox-box-tidy.timer
systemctl enable -q --now opsbox-firewall.service
systemctl restart opsbox-firewall.service
systemctl enable -q --now opsbox-log-offbox.timer
systemctl enable -q --now opsbox-storage-gate.timer
systemctl enable -q --now opsbox-keys.path
systemctl enable -q --now opsbox-box.path opsbox-box.timer
# Word from the apps reaches the phone by opsbox-notify (docs/APPS.md, "Telling the operator"); an
# earlier kit's watcher for it is taken out so nothing is said twice.
systemctl disable -q --now opsbox-box-notices.path 2>/dev/null || true
rm -f /etc/systemd/system/opsbox-box-notices.path /etc/systemd/system/opsbox-box-notices.service
systemctl start --no-block opsbox-box.service
/usr/local/bin/opsbox-key take "$KEYS"
# The relay is up before the backbone, and is started again only when it changed: a restart cuts the
# answers on their way through it.
# (Claude's alone: with another agent there is no relay, and nothing listens on its port.)
if [ "$AI" = claude ]; then
systemctl enable -q opsbox-claude-relay.service
relay_sig="$(cat "$CTRL/claude-relay.py" "$CTRL/console-firewall.sh" /etc/systemd/system/opsbox-claude-relay.service | sha256sum)"
if [ "$(cat "$CTRL/.relay-started" 2>/dev/null)" != "$relay_sig" ] || ! systemctl is-active -q opsbox-claude-relay.service; then
  systemctl restart opsbox-claude-relay.service
  printf '%s\n' "$relay_sig" > "$CTRL/.relay-started"
fi
printf '%s\n' "$RELAY_PORT" > "$CTRL/relay-port"
else
  systemctl disable -q --now opsbox-claude-relay.service opsbox-login.path 2>/dev/null || true
  rm -f "$CTRL/relay-port" "$CTRL/.relay-started"
fi
if [ "$AI" != claude ] && /usr/bin/python3 -I /usr/local/lib/opsbox/agent-relay.py held "$AI"; then
  systemctl enable -q opsbox-agent-relay.service
  relay_sig="$(cat /usr/local/lib/opsbox/agent-relay.py "$CTRL/console-firewall.sh" /etc/systemd/system/opsbox-agent-relay.service | sha256sum)"
  if [ "$(cat /etc/opsbox/agent-relay.started 2>/dev/null)" != "$relay_sig" ] || ! systemctl is-active -q opsbox-agent-relay.service; then
    # (Not in the middle of a renewal: agent-relay.py holds this lock while it has one under way.)
    flock -w 60 /etc/opsbox/agent-signin/.renewing systemctl restart opsbox-agent-relay.service || systemctl restart opsbox-agent-relay.service
    printf '%s\n' "$relay_sig" > /etc/opsbox/agent-relay.started
  fi
else
  systemctl disable -q --now opsbox-agent-relay.service 2>/dev/null || true
fi
systemctl enable -q opsbox-tmux.service opsbox-termd.service opsbox-api.service
if [ "$(backbone_sig)" != "$BACKBONE_BEFORE" ] \
   || ! systemctl is-active -q opsbox-tmux.service; then
  systemctl restart opsbox-tmux.service; echo "   tmux backbone restarted (it changed): live conversations ended"
else
  echo "   tmux backbone unchanged: live conversations kept"
fi
sleep 2
systemctl restart opsbox-termd.service opsbox-api.service
if [ "$AI" = claude ]; then
systemctl enable -q --now opsbox-login.path
# Only the backbone holds the sign-in; this also writes live/signin, which names it to the control
# service. A sign-in file this cannot use is said, and is not a reason to leave the console half installed.
bash "$CTRL/login-apply.sh" "$U" ops 2>&1 | sed 's/^/   /' \
  || echo "   WARN: the sign-in to Claude was not applied (the line above says why); the rest is installed"
fi
sleep 2
for s in $([ "$AI" != claude ] || echo opsbox-claude-relay) opsbox-tmux opsbox-termd opsbox-api; do echo "   $s: $(systemctl is-active $s)"; done

# The routes hand requests to the app's own container, so they are written once it has one: an app
# that exists but was never deployed (a first ship that failed) is treated as not there yet, where
# it used to stop every later run of the install with "nginx rejected the config".
APP_LIVE=0; if dokku apps:exists "$APP" >/dev/null 2>&1 && [ "$(dokku ps:report "$APP" --deployed 2>/dev/null)" = true ]; then APP_LIVE=1; fi
# The page names the agent too. A changed name restarts the app, not the chats.
if dokku apps:exists "$APP" >/dev/null 2>&1 && [ "$(dokku config:get "$APP" CONSOLE_AGENT_NAME 2>/dev/null || true)" != "$AI_LABEL" ]; then
  dokku config:set --no-restart "$APP" "CONSOLE_AGENT_NAME=$AI_LABEL" >/dev/null
  [ "$APP_LIVE" = 0 ] || dokku ps:restart "$APP" >/dev/null || echo "   WARN: the console's page did not restart: it names the last agent until its next ship" >&2
fi
if [ "$APP_LIVE" = 1 ]; then
  echo "==> upload size: nginx must pass what the console accepts (25 MB per file)"
  dokku nginx:set "$APP" client-max-body-size 30m >/dev/null && dokku proxy:build-config "$APP" >/dev/null || echo "   (could not set the upload size)" >&2

  echo "==> nginx routes (gated by the ops app, Origin-checked)"
  install -d -o dokku -g dokku "/home/dokku/$APP/nginx.conf.d"
  cat > "/home/dokku/$APP/nginx.conf.d/console.conf" <<NGINX
location /console-ws/ {
    auth_request /_console_auth;
    auth_request_set \$console_user \$upstream_http_x_console_user;
    if (\$http_origin !~* "$ORIGIN_RE") { return 403; }
    proxy_pass http://127.0.0.1:$TERM_PORT/;
    proxy_set_header X-Console-User \$console_user;
    proxy_set_header Cookie "";
    proxy_http_version 1.1;
    proxy_set_header Upgrade \$http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host \$host;
    proxy_read_timeout 86400s;
    proxy_send_timeout 86400s;
    proxy_buffering off;
}

location /console-api/ {
    auth_request /_console_auth;
    auth_request_set \$console_user \$upstream_http_x_console_user;
    set \$bad_origin 0;
    if (\$http_origin != "") { set \$bad_origin 1; }
    if (\$http_origin ~* "$ORIGIN_RE") { set \$bad_origin 0; }
    if (\$bad_origin) { return 403; }
    proxy_pass http://127.0.0.1:$API_PORT/;
    proxy_set_header Host \$host;
    proxy_set_header X-Console-User \$console_user;
    proxy_set_header Cookie "";
    proxy_read_timeout 30s;
}

location = /_console_auth {
    internal;
    proxy_pass http://$APP-5000/studio/console/auth;
    proxy_pass_request_body off;
    proxy_set_header Content-Length "";
    proxy_set_header Host \$host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header Cookie \$http_cookie;
}
NGINX
  chown dokku:dokku "/home/dokku/$APP/nginx.conf.d/console.conf"
  if nginx -t >/dev/null 2>&1; then systemctl reload nginx && echo "   nginx reloaded"
  else echo "FATAL: nginx rejected the config" >&2; nginx -t; exit 1; fi
else
  rm -f "/home/dokku/$APP/nginx.conf.d/console.conf"
  echo "==> the dokku app '$APP' is not live yet: nginx routes skipped (install/40-console.sh creates it and runs this again)"
fi

echo "==> checks"
# The bridge was restarted a moment ago: wait until it answers root before judging the rule by it.
up=0
for _ in $(seq 1 20); do
  if curl -s -m 2 -o /dev/null "http://127.0.0.1:$TERM_PORT/healthz"; then up=1; break; fi
  sleep 1
done
[ "$up" = 1 ] || { echo "FATAL: the bridge on port $TERM_PORT is not answering (journalctl -u opsbox-termd); the firewall rule is left in place" >&2; exit 1; }
# nginx must still get through, or the page loses the console. Only when the bridge answers root
# and not nginx's account is the rule at fault: then it is taken out again so the operator is not
# locked out, and the install fails loudly.
if id www-data >/dev/null 2>&1 && ! sudo -u www-data curl -s -m 3 -o /dev/null "http://127.0.0.1:$TERM_PORT/healthz"; then
  iptables -D OUTPUT -o lo -p tcp -m multiport --dports "$TERM_PORT:$API_PORT" -j OPSBOX || true
  echo "FATAL: nginx's account could not reach the console with the new rule; the rule was removed" >&2; exit 1
fi
others=0
for a in $(getent passwd | awk -F: '$3 >= 1000 && $3 < 65000 {print $1}') nobody dokku $RESTRICTED; do
  [ "$a" = "$U" ] && continue
  id "$a" >/dev/null 2>&1 || continue
  others=$((others + 1))
  for port in $TERM_PORT $API_PORT $RELAY_PORT $AGENT_RELAY_PORT; do
    if sudo -u "$a" curl -s -m 3 -o /dev/null "http://127.0.0.1:$port/" 2>/dev/null; then
      echo "FATAL: the $a account can reach operator console port $port" >&2; exit 1
    fi
  done
done
# The relay holds the sign-in, so its port is the agent's and root's alone; nginx has no business there.
if id www-data >/dev/null 2>&1 && sudo -u www-data curl -s -m 3 -o /dev/null "http://127.0.0.1:$RELAY_PORT/" 2>/dev/null; then
  echo "FATAL: the www-data account can reach the relay to Claude on port $RELAY_PORT" >&2; exit 1
fi
if [ "$AI" != claude ]; then
  if ss -ltnH "sport = :$RELAY_PORT" 2>/dev/null | grep -q .; then echo "   WARN: something still listens on port $RELAY_PORT, where Claude's relay was" >&2; fi
elif sudo -u "$U" bash -c "exec 3<>/dev/tcp/127.0.0.1/$RELAY_PORT" 2>/dev/null; then echo "   the relay to Claude answers $U on port $RELAY_PORT, and no other account"
else echo "   WARN: the relay to Claude does not answer $U on port $RELAY_PORT (journalctl -u opsbox-claude-relay); chats use the sign-in directly" >&2; fi
echo "   nginx reaches ports $TERM_PORT-$API_PORT; $others other accounts on the box cannot"
printf '{"at": "bring-up check"}\n' | sudo -u "$U" tee -a "$ALOG" >/dev/null || { echo "FATAL: the agent cannot add to $ALOG" >&2; exit 1; }
if [ "$APPEND_ONLY" = 1 ]; then
  if sudo -u "$U" sh -c ": > $ALOG" 2>/dev/null; then echo "FATAL: the agent can empty $ALOG" >&2; exit 1; fi
  echo "   the agent can add to the action log and cannot empty it"
fi
sudo -u "$U" sudo -n true && echo "   $U has passwordless sudo"
STORAGE_KEEP="$U dokku" bash "$CTRL/storage-gate.sh" | sed 's/^/   /'
bash "$CTRL/storage-gate.sh" --check || { echo "FATAL: an app's data folder is still open to every account" >&2; exit 1; }
for a in nobody www-data; do
  id "$a" >/dev/null 2>&1 || continue
  for f in "$ALOG" "$STORAGE/db.sqlite3"; do
    [ -e "$f" ] || continue
    if sudo -u "$a" test -r "$f"; then echo "FATAL: the $a account can read $f" >&2; exit 1; fi
  done
done
sudo -u "$U" test -r "$ALOG" && sudo -u "$U" test -r "$STORAGE/media/uploads" \
  || { echo "FATAL: the agent lost its own reach into the log or the uploads" >&2; exit 1; }
echo "   other accounts cannot read the action log or this app's database; the agent still can"
if [ "$APP_LIVE" = 1 ]; then
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 8 -H "Host: $HOST" -H "X-Forwarded-Proto: https" http://127.0.0.1/console-api/status || true)
  echo "   /console-api/status without a session: $code (want 403)"
  [ "$code" = 403 ] || { echo "FATAL: the console's control service answered $code to a request with no sign-in" >&2; exit 1; }
fi
echo "   agent SSH public key (authorize it on other hosts and on your git host as needed):"
echo "   $(cat "$H/.ssh/id_ed25519.pub")"
pwd > "$CTRL/kit.dir"
echo "==> operator console bring-up complete"
# Last, and after the word that everything else is in place, for whoever waits for that (this can take minutes):
# an API key or a ChatGPT plan's sign-in leaves the agent's home for the relay, when one question is answered that
# way. Whatever it says, chats have a sign-in that works.
[ "$AI" = claude ] || env OPSBOX_AGENT_USER="$U" OPSBOX_MODEL="$MODEL" OPSBOX_FALLBACK_MODEL="$FALLBACK" OPSBOX_AGENT_RELAY_PORT="$AGENT_RELAY_PORT" \
  /usr/bin/python3 -I /usr/local/lib/opsbox/agent-relay.py hold "$AI" 2>&1 | sed 's/^/   /' || true
