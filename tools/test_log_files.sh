#!/usr/bin/env bash
# The action log's monthly files on a scratch folder (ADR 0010). Needs sudo (root makes the files).
#   tools/test_log_files.sh <log-files.sh> <tool-log.py>
set -uo pipefail
mk="$1"; hook="$2"; bad=0; me="$(id -un)"
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
t="$(sudo mktemp -d /var/tmp/oplog.XXXXXX)"
trap 'sudo chattr -a "$t"/log/* 2>/dev/null; sudo find "$t" -depth -delete' EXIT
sudo chmod 755 "$t"
sudo bash "$mk" "$me" "$t/log"; check "the files are made" "$([ $? = 0 ] && echo ok)"
sudo bash "$mk" "$me" "$t/log"; check "running it again changes nothing and does not fail" "$([ $? = 0 ] && echo ok)"
this="$t/log/actions-$(date -u +%Y-%m).jsonl"
next="$t/log/actions-$(date -u -d "$(date -u +%Y-%m-01) +1 month" +%Y-%m).jsonl"
check "this month's and next month's files exist, append-only" "$([ -e "$this" ] && [ -e "$next" ] && lsattr "$this" "$next" | cut -d' ' -f1 | grep -c a | grep -qx 2 && echo ok)"
echo '{"tool_name":"Bash","session_id":"c","tool_input":{"command":"echo one"}}' | OPS_TOOL_LOG= OPS_TOOL_LOG_DIR="$t/log" python3 "$hook"
check "the hook writes to this month's file" "$(grep -q 'echo one' "$this" && echo ok)"
(: > "$this") 2>/dev/null; check "the agent cannot empty it" "$(grep -q 'echo one' "$this" && echo ok)"
rm -f "$this" 2>/dev/null; check "or remove it" "$([ -e "$this" ] && echo ok)"
check "another account cannot read it" "$(sudo -u nobody cat "$this" >/dev/null 2>&1 && echo no || echo ok)"
exit $bad
