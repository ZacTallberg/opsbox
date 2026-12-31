# Shared by the install scripts. Source it; do not run it.
set -euo pipefail
OPSBOX_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF=/etc/opsbox/opsbox.env
# pin, fetch_pinned, browser_image: every download is checked against its sha256 (docs/ADR/K010).
. "$OPSBOX_REPO/install/pins.sh"
# agent_facts, agent_model, agent_env: what differs between Claude, Gemini and ChatGPT (docs/ADR/K017).
# Beside this checkout, or where the bring-up put it for the copy `opsbox-setup` runs.
if [ -r "$OPSBOX_REPO/kit/agents.sh" ]; then . "$OPSBOX_REPO/kit/agents.sh"; else . /usr/local/lib/opsbox/agents.sh; fi
say()  { printf '==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
die()  { printf 'FATAL: %s\n' "$*" >&2; exit 1; }
human() { printf '\nHUMAN STEP: %s\n' "$*"; }
need_root() { [ "$(id -u)" = 0 ] || die "run this with sudo"; }
load_conf() {
  [ -r "$CONF" ] || die "$CONF is missing: run install/10-base.sh first"
  # shellcheck disable=SC1090
  . "$CONF"
  : "${OPSBOX_DOMAIN:?OPSBOX_DOMAIN is not set in $CONF}"
  APP="${OPSBOX_OPS_APP:-ops}"
  HOST="${OPSBOX_OPS_HOST:-$APP.$OPSBOX_DOMAIN}"
  AGENT="${OPSBOX_AGENT_USER:-opsagent}"
  OPERATOR="${OPSBOX_OPERATOR:-operator}"
  agent_facts "${OPSBOX_AGENT:-claude}" || exit 1
}
# set_conf KEY VALUE: replace or append one setting, keeping the comments around it.
set_conf() {
  local k=$1 v=$2 q
  # This file is read as shell by root, every time: a value may not carry anything the shell acts on.
  case "$v" in *'$'*|*'`'*|*'"'*|*'\'*|*$'\n'*) die "the value for $k may not contain \$, a backtick, a double quote, a backslash or a line break" ;; esac
  case "$v" in *[!A-Za-z0-9._:/@%+=,-]*|"") q="\"$v\"" ;; *) q=$v ;; esac
  if grep -q "^$k=" "$CONF"; then
    local tmp; tmp=$(mktemp)
    awk -v k="$k" -v line="$k=$q" 'index($0, k"=") == 1 { print line; next } { print }' "$CONF" > "$tmp"
    cat "$tmp" > "$CONF"; rm -f "$tmp"
  else
    printf '%s=%s\n' "$k" "$q" >> "$CONF"
  fi
}
