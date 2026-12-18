#!/usr/bin/env bash
# The storage gate on a scratch tree (ADR 0011). Needs sudo (it tries other accounts).
#   tools/test_storage_gate.sh <storage-gate.sh>
set -uo pipefail
gate="$1"; bad=0
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
t="$(sudo mktemp -d /var/tmp/gate.XXXXXX)"; trap 'sudo find "$t" -depth -delete' EXIT
sudo chmod 755 "$t"
me="$(id -un)"
sudo mkdir -p "$t/app1" "$t/app2" "$t/closed"
echo secret | sudo tee "$t/app1/db.sqlite3" "$t/app2/db.sqlite3" "$t/closed/key" "$t/set-aside.sqlite3" >/dev/null; sudo chmod 644 "$t/set-aside.sqlite3"
sudo chmod 755 "$t/app1" "$t/app2"; sudo chmod 644 "$t"/app*/db.sqlite3; sudo chmod 750 "$t/closed"
sudo setfacl -m u:nobody:--- "$t/app1"; sudo setfacl -m u:www-data:--x "$t/app2"
sudo mkdir -p "$t/.kept-aside"; echo secret | sudo tee "$t/.kept-aside/db.sqlite3" "$t/.copy.sqlite3" >/dev/null
sudo chmod 755 "$t/.kept-aside"; sudo chmod 644 "$t/.kept-aside/db.sqlite3" "$t/.copy.sqlite3"
can() { sudo -u "$1" cat "$2" >/dev/null 2>&1 && echo yes || echo no; }
check "before: any account reads an app's database" "$([ "$(can daemon "$t/app1/db.sqlite3")" = yes ] && echo ok)"
sudo env STORAGE_ROOT="$t" bash "$gate" --check >/dev/null; check "--check reports open folders and changes nothing" "$([ $? = 1 ] && [ "$(can daemon "$t/app1/db.sqlite3")" = yes ] && echo ok)"
sudo env STORAGE_ROOT="$t" STORAGE_KEEP="$me no-such-account" bash "$gate" >/dev/null; check "the gate runs" "$([ $? = 0 ] && echo ok)"
check "an account with no business there is shut out" "$([ "$(can daemon "$t/app1/db.sqlite3")$(can daemon "$t/app2/db.sqlite3")" = nono ] && echo ok)"
check "a database left beside the folders is closed too" "$([ "$(can daemon "$t/set-aside.sqlite3")" = no ] && echo ok)"
check "a folder and a file whose names start with a dot are closed too" "$([ "$(can daemon "$t/.kept-aside/db.sqlite3")$(can daemon "$t/.copy.sqlite3")" = nono ] && echo ok)"
check "the kept account still reads" "$([ "$(can "$me" "$t/app1/db.sqlite3")" = yes ] && echo ok)"
check "an account that was named keeps exactly what it had" "$([ "$(can nobody "$t/app1/db.sqlite3")" = no ] && [ "$(can www-data "$t/app2/db.sqlite3")" = yes ] && echo ok)" "$(can nobody "$t/app1/db.sqlite3") $(can www-data "$t/app2/db.sqlite3")"
check "a folder that was already closed is not opened to the kept accounts" "$([ "$(can "$me" "$t/closed/key")" = no ] && echo ok)"
sudo env STORAGE_ROOT="$t" bash "$gate" --check >/dev/null; check "--check passes afterwards, and running again changes nothing" "$([ $? = 0 ] && sudo env STORAGE_ROOT="$t" STORAGE_KEEP="$me" bash "$gate" | grep -q closed && echo no || echo ok)"
exit $bad
