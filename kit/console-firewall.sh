#!/usr/bin/env bash
# Who may reach the operator console's two ports (ADR 0010). Run as root by ops-console-firewall.
#
# The ports listen on loopback with no sign-in of their own: nginx reaches them only after the ops
# app has confirmed the operator's session. So the rule names who is let in, and everyone else on
# the box is refused, including accounts that do not exist yet:
#   root        bring-up's own checks
#   www-data    nginx
#   the agent   its own checks and tests
# usage: console-firewall.sh <first port> <last port> <agent account>
# The same rule guards the site studios' console ports (7791-7794), which had the same fault: their
# own units keep the site agents off them by name and left them open to every other account. A site
# agent is not let in to its own console either, so it cannot drive or answer itself.
# Safe to run again: the chain is replaced in one step, so there is no moment with no rule.
set -euo pipefail
FIRST="$1"; LAST="$2"; AGENT="$3"
CHAIN="${CONSOLE_FW_CHAIN:-OPSCONSOLE}"
PORTS="$FIRST:$LAST"; [ "$FIRST" != "$LAST" ] || PORTS="$FIRST"  # (iptables refuses a range of one port)
JUMP=(OUTPUT -o lo -p tcp -m multiport --dports "$PORTS" -j "$CHAIN")
{
  echo "*filter"
  echo ":$CHAIN - [0:0]"
  # A packet with no socket behind it is the kernel finishing a connection, never a new one.
  echo "-A $CHAIN -m owner ! --socket-exists -j RETURN"
  for who in root ${CONSOLE_FW_WWW-www-data} "$AGENT"; do
    if id "$who" >/dev/null 2>&1; then echo "-A $CHAIN -m owner --uid-owner $(id -u "$who") -j RETURN"; fi
  done
  echo "-A $CHAIN -j REJECT"
  echo "COMMIT"
} | iptables-restore --noflush
iptables -C "${JUMP[@]}" 2>/dev/null || iptables -I "${JUMP[@]}"

# Who may ANSWER on these ports (CONSOLE_FW_SERVE, the accounts the services run as). The rule above
# says who may call; it does not stop another account from listening on a port while its service is
# restarting, and nginx would then hand that account the operator's requests. An answer from any
# other account's socket is refused, so such a listener is never heard.
if [ -n "${CONSOLE_FW_SERVE:-}" ]; then
  SJUMP=(OUTPUT -o lo -p tcp -m multiport --sports "$PORTS" -j "${CHAIN}S")
  {
    echo "*filter"
    echo ":${CHAIN}S - [0:0]"
    echo "-A ${CHAIN}S -m owner ! --socket-exists -j RETURN"
    for who in $CONSOLE_FW_SERVE; do
      if id "$who" >/dev/null 2>&1; then echo "-A ${CHAIN}S -m owner --uid-owner $(id -u "$who") -j RETURN"; fi
    done
    echo "-A ${CHAIN}S -p tcp -j REJECT --reject-with tcp-reset"
    echo "COMMIT"
  } | iptables-restore --noflush
  iptables -C "${SJUMP[@]}" 2>/dev/null || iptables -I "${SJUMP[@]}"
fi
# The rules from before this one named two accounts to keep out; the chain covers them. Rules that
# belong to another unit (a site studio's own firewall) are left for that unit: CONSOLE_FW_KEEP_OLD=1.
[ "${CONSOLE_FW_KEEP_OLD:-}" = 1 ] && exit 0
old="$(iptables -S OUTPUT | grep -E -- "--dports $FIRST:$LAST .*--uid-owner [0-9]+ -j REJECT" || true)"
if [ -n "$old" ]; then
  while read -r rule; do
    # shellcheck disable=SC2086
    iptables ${rule/#-A/-D}
  done <<<"$old"
fi
