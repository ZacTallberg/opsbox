#!/usr/bin/env bash
# The sign-in to Claude is one file (CLAUDE_LOGIN_ENV, default /etc/opsbox/claude.env). This
# makes a console follow it, as root, whenever the file changes (a path unit runs it) and at every
# bring-up:
#   login-apply.sh <account> <tmux socket> <unit>...
# - the tmux backbone's environment is given the file's token, so every chat started from now on
#   uses it. The backbone is not restarted and no conversation ends.
# - live/signin beside this script, when there is a live/ folder here, then says which sign-in that
#   is: its kind and its mark, never the token (ADR 0071). It is written only once the backbone
#   holds it, so a chat started again because the mark changed starts on the new sign-in.
# - each named service still holding another token is restarted (they read the file at start).
# The control service then starts each idle chat again on the new sign-in by itself (login_step);
# a chat at work is moved when it finishes. The token is never printed or put on a command line.
set -euo pipefail
U="${1:?account}"; SOCK="${2:?tmux socket}"; shift 2
ENVF="${CLAUDE_LOGIN_ENV:-/etc/opsbox/claude.env}"
[ -s "$ENVF" ] || { echo "login: $ENVF is missing or empty; nothing changed"; exit 0; }
tok="$(sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$ENVF" | tail -n 1 | tr -d "\"'\r")"
[ -n "$tok" ] || { echo "login: $ENVF holds no CLAUDE_CODE_OAUTH_TOKEN; nothing changed"; exit 0; }
case "$tok" in *[!A-Za-z0-9_.~+/=-]*) echo "login: the token in $ENVF has characters a token does not have; nothing changed" >&2; exit 1 ;; esac
want="$(printf %s "$tok" | sha256sum | cut -c1-12)"
as() { runuser -u "$U" -- "$@"; }
if as tmux -L "$SOCK" list-sessions >/dev/null 2>&1; then
  # A backbone started before there was a sign-in holds none: tmux then answers with an error,
  # which is "none", not a reason to stop.
  have="$({ as tmux -L "$SOCK" show-environment -g CLAUDE_CODE_OAUTH_TOKEN 2>/dev/null || true; } | sed 's/^[^=]*=//' | tr -d '\n' | sha256sum | cut -c1-12)"
  if [ "$have" != "$want" ]; then
    conf="$(mktemp /run/console-login.XXXXXX)"
    trap 'rm -f "$conf"' EXIT
    chown "$U" "$conf"; chmod 600 "$conf"
    printf 'set-environment -g CLAUDE_CODE_OAUTH_TOKEN "%s"\n' "$tok" > "$conf"
    as tmux -L "$SOCK" source-file "$conf"
    echo "login: the $SOCK backbone now starts chats on sign-in $want (was $have)"
  else
    echo "login: the $SOCK backbone already starts chats on sign-in $want"
  fi
else
  echo "login: no $SOCK backbone is running; it reads the file when it starts"
fi
# Written as the account, into its own folder: root writing there could be led by a link it placed.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -d "$here/live" ] && ! grep -qs "^{\"kind\": \"plan\", \"mark\": \"$want\"," "$here/live/signin"; then
  if printf '{"kind": "plan", "mark": "%s", "at": %d}\n' "$want" "$(date +%s)" \
    | as sh -c 'cat > "$1.tmp" && chmod 644 "$1.tmp" && mv -f "$1.tmp" "$1"' - "$here/live/signin"; then
    echo "login: live/signin now names sign-in $want"
  else
    echo "login: live/signin could not be written" >&2
  fi
fi
for unit in "$@"; do
  pid="$(systemctl show -p MainPID --value "$unit" 2>/dev/null || true)"
  [ -n "$pid" ] && [ "$pid" != 0 ] || continue
  # The service may be restarted under this look (the path unit and a person can both run this):
  # a process that has gone holds nothing, and is not a reason to stop either.
  has="$({ tr '\0' '\n' < "/proc/$pid/environ" || true; } 2>/dev/null | sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' | tr -d '\n' | sha256sum | cut -c1-12)"
  if [ "$has" != "$want" ]; then
    systemctl restart "$unit"
    echo "login: restarted $unit (it held sign-in $has)"
  fi
done
