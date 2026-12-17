#!/usr/bin/env bash
# The console's firewall rule on two scratch ports with a stand-in listener (docs/ADR/0010). Needs sudo.
#   tools/test_console_firewall.sh <console-firewall.sh>
# Run twice on purpose: the second run, with nothing old to remove, once exited with an error and
# failed the kit install.
set -uo pipefail
fw="$1"; chain="OPSFWT$$"; p1=17795; p2=17796; bad=0
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
python3 -m http.server "$p1" --bind 127.0.0.1 >/dev/null 2>&1 & srv=$!
cleanup() {
  kill "$srv" 2>/dev/null
  sudo iptables -D OUTPUT -o lo -p tcp -m multiport --dports "$p1:$p2" -j "$chain" 2>/dev/null
  sudo iptables -S OUTPUT | grep -E -- "--dports $p1:$p2 " | sed 's/^-A/-D/' | while read -r r; do sudo iptables $r; done
  sudo iptables -F "$chain" 2>/dev/null; sudo iptables -X "$chain" 2>/dev/null
}
trap cleanup EXIT
sleep 1
me="$(id -un)"
reach() { sudo -u "$1" curl -s -m 3 -o /dev/null "http://127.0.0.1:$p1/" 2>/dev/null && echo in || echo out; }
sudo iptables -I OUTPUT -o lo -p tcp -m multiport --dports "$p1:$p2" -m owner --uid-owner "$(id -u nobody)" -j REJECT
sudo env CONSOLE_FW_CHAIN="$chain" bash "$fw" "$p1" "$p2" "$me"; check "the rule installs over the old kind of rule" "$([ $? = 0 ] && echo ok)"
check "the old rule naming one account is gone" "$(sudo iptables -S OUTPUT | grep -qE -- "--dports $p1:$p2 .*--uid-owner" && echo no || echo ok)"
sudo env CONSOLE_FW_CHAIN="$chain" bash "$fw" "$p1" "$p2" "$me"; check "it installs again with nothing old to remove" "$([ $? = 0 ] && echo ok)"
check "the chain holds one set of rules, not two" "$([ "$(sudo iptables -S "$chain" | grep -c -- '-j REJECT')" = 1 ] && echo ok)" "$(sudo iptables -S "$chain" | wc -l) lines"
check "root, nginx's account and the agent get in" "$([ "$(reach root)$(reach www-data)$(reach "$me")" = ininin ] && echo ok)" "$(reach root) $(reach www-data) $(reach "$me")"
check "another account is refused" "$([ "$(reach nobody)" = out ] && echo ok)"
exit $bad
