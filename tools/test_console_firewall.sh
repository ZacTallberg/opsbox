#!/usr/bin/env bash
# The console's firewall rule on two scratch ports with a stand-in listener (ADR 0010). Needs sudo.
#   tools/test_console_firewall.sh <console-firewall.sh>
# Run twice on purpose: the second run, with nothing old to remove, once exited with an error and
# failed the kit install.
set -uo pipefail
fw="$1"; chain="OPSFWT$$"; bad=0
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
# Each run takes its own two free ports: two chats' checks at once used to fight over one pair. They
# are below the kernel's ports for outgoing connections (32768 up), so the rule never meets one.
listening() { ss -Hltn "sport = :$1" | grep -q .; }
until p1=$(( 22000 + 2 * (RANDOM % 4900) )); p2=$((p1 + 1)); ! listening "$p1" && ! listening "$p2"; do :; done
# A listener is probed once it listens: a fixed second was too short on a busy box.
up() { local i; for i in $(seq 1 100); do listening "$p1" && return 0; sleep 0.1; done; return 1; }
down() { local i; for i in $(seq 1 100); do listening "$p1" || return 0; sleep 0.1; done; return 1; }
python3 -m http.server "$p1" --bind 127.0.0.1 >/dev/null 2>&1 & srv=$!
cleanup() {
  kill "$srv" 2>/dev/null
  sudo iptables -D OUTPUT -o lo -p tcp -m multiport --dports "$p1:$p2" -j "$chain" 2>/dev/null
  sudo iptables -S OUTPUT | grep -E -- "--dports $p1:$p2 " | sed 's/^-A/-D/' | while read -r r; do sudo iptables $r; done
  sudo iptables -F "$chain" 2>/dev/null; sudo iptables -X "$chain" 2>/dev/null
  sudo iptables -D OUTPUT -o lo -p tcp -m multiport --sports "$p1:$p2" -j "${chain}S" 2>/dev/null
  sudo iptables -F "${chain}S" 2>/dev/null; sudo iptables -X "${chain}S" 2>/dev/null
  [ -n "${srv2:-}" ] && kill "$srv2" 2>/dev/null
  sudo iptables -D OUTPUT -o lo -p tcp -m multiport --dports "$p2" -j "${chain}1" 2>/dev/null
  sudo iptables -F "${chain}1" 2>/dev/null; sudo iptables -X "${chain}1" 2>/dev/null
}
trap cleanup EXIT
up
me="$(id -un)"
reach() { sudo -u "$1" curl -s -m 3 -o /dev/null "http://127.0.0.1:${2:-$p1}/" 2>/dev/null && echo in || echo out; }
sudo iptables -I OUTPUT -o lo -p tcp -m multiport --dports "$p1:$p2" -m owner --uid-owner "$(id -u nobody)" -j REJECT
sudo env CONSOLE_FW_CHAIN="$chain" bash "$fw" "$p1" "$p2" "$me"; check "the rule installs over the old kind of rule" "$([ $? = 0 ] && echo ok)"
check "the old rule naming one account is gone" "$(sudo iptables -S OUTPUT | grep -qE -- "--dports $p1:$p2 .*--uid-owner" && echo no || echo ok)"
sudo env CONSOLE_FW_CHAIN="$chain" bash "$fw" "$p1" "$p2" "$me"; check "it installs again with nothing old to remove" "$([ $? = 0 ] && echo ok)"
check "the chain holds one set of rules, not two" "$([ "$(sudo iptables -S "$chain" | grep -c -- '-j REJECT')" = 1 ] && echo ok)" "$(sudo iptables -S "$chain" | wc -l) lines"
check "root, nginx's account and the agent get in" "$([ "$(reach root)$(reach www-data)$(reach "$me")" = ininin ] && echo ok)" "$(reach root) $(reach www-data) $(reach "$me")"
check "another account is refused" "$([ "$(reach nobody)" = out ] && echo ok)"
# Who may answer: a listener another account starts on the port (while the real service restarts) is
# never heard, and the service's own account still is.
kill "$srv" 2>/dev/null; down
sudo env CONSOLE_FW_CHAIN="$chain" CONSOLE_FW_SERVE="$me" bash "$fw" "$p1" "$p2" "$me"; check "the rule that says who may answer installs" "$([ $? = 0 ] && echo ok)"
sudo env CONSOLE_FW_CHAIN="$chain" CONSOLE_FW_SERVE="$me" bash "$fw" "$p1" "$p2" "$me"
check "installed twice, it holds one set of rules" "$([ "$(sudo iptables -S "${chain}S" | grep -c -- '-j REJECT')" = 1 ] && [ "$(sudo iptables -S OUTPUT | grep -c -- "-j ${chain}S")" = 1 ] && echo ok)"
sudo -u nobody python3 -m http.server "$p1" --bind 127.0.0.1 >/dev/null 2>&1 & squat=$!; up
check "another account that takes the port is never heard" "$([ "$(reach www-data)$(reach root)" = outout ] && echo ok)" "$(reach www-data) $(reach root)"
sudo kill "$squat" 2>/dev/null; sudo pkill -u nobody -f "http.server $p1" 2>/dev/null; down
python3 -m http.server "$p1" --bind 127.0.0.1 >/dev/null 2>&1 & srv=$!; up
check "the service's own account is heard as before" "$([ "$(reach www-data)$(reach "$me")" = inin ] && echo ok)" "$(reach www-data) $(reach "$me")"
# One port, as the relay's (ADR 0076): multiport refuses a range whose two ends are the same port, and
# that failed the kit install that brought the relay (2026-12-23).
sudo env CONSOLE_FW_CHAIN="${chain}1" CONSOLE_FW_KEEP_OLD=1 CONSOLE_FW_WWW= bash "$fw" "$p2" "$p2" "$me"; check "a rule for one port installs" "$([ $? = 0 ] && echo ok)"
sudo env CONSOLE_FW_CHAIN="${chain}1" CONSOLE_FW_KEEP_OLD=1 CONSOLE_FW_WWW= bash "$fw" "$p2" "$p2" "$me"
check "installed twice, one port has one rule" "$([ "$(sudo iptables -S OUTPUT | grep -c -- "--dports $p2 -j ${chain}1\$")" = 1 ] && echo ok)" "$(sudo iptables -S OUTPUT | grep -- "-j ${chain}1")"
python3 -m http.server "$p2" --bind 127.0.0.1 >/dev/null 2>&1 & srv2=$!
for _ in $(seq 1 100); do ss -Hltn "sport = :$p2" | grep -q . && break; sleep 0.1; done
check "on that port the agent gets in and an account left out is refused" "$([ "$(reach "$me" "$p2")$(reach www-data "$p2")" = inout ] && echo ok)" "$(reach "$me" "$p2") $(reach www-data "$p2")"
exit $bad
