#!/usr/bin/env bash
# box-state.py on a scratch folder (ADR 0034), with stand-ins for the apps' pages, ship, the doctor,
# the update command and the console's notifications. Needs sudo: it runs as root.
#   tools/test_box_state.sh <box-state.py>
set -uo pipefail
script="$(readlink -f "$1")"; bad=0; me="$(id -un)"
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
t="$(mktemp -d)"; chmod 755 "$t"; pids=""
trap 'kill $pids 2>/dev/null; sudo find "$t" -depth -delete 2>/dev/null' EXIT
P=18491
mkdir -p "$t/live" "$t/blessed" "$t/storage/shop/notices" "$t/storage/blog/notices" "$t/site/good" "$t/site/old" "$t/bin" "$t/git"
sudo install -d -m 755 "$t/box"; sudo install -d -m 700 "$t/box/in" "$t/box/tmp"
echo '<meta name="build" content="build-aaaaaaa1">' > "$t/site/good/index.html"; echo '<p>build-0000000</p>' > "$t/site/old/index.html"
cat > "$t/serve.py" <<'PY'
import http.server, json, sys
root, log = sys.argv[1], sys.argv[2]
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=root, **k)
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        open(log, "a").write(json.dumps({"path": self.path, "who": self.headers.get("X-Console-User"), "body": json.loads(body)}) + "\n")
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[3])), H).serve_forever()
PY
python3 "$t/serve.py" "$t/site" "$t/said.log" $P & pids="$pids $!"; sleep 0.7
echo "aaaaaaa1 http://127.0.0.1:$P/good/" > "$t/blessed/shop"
echo "bbbbbbb2 http://127.0.0.1:$P/old/" > "$t/blessed/blog"
echo "ccccccc3 http://127.0.0.1:$((P + 7))/" > "$t/blessed/gone"
echo "ddddddd4 http://127.0.0.1:$P/good/" > "$t/blessed/console"
echo "not a build at all" > "$t/blessed/broken"; echo "eeeeeee5 javascript:alert(1)" > "$t/blessed/evil"
printf '%s\n' "2026-01-01T10:00:00Z	shop	1111111	live	c1	30s	" "2026-01-02T10:00:00Z	shop	2222222	failed	c1	9s	stamp" \
  "2026-01-03T10:00:00Z	shop	aaaaaaa1	live	c1	30s	was 1111111" "2026-01-03T11:00:00Z	blog	bbbbbbb2	live	c1	30s	" > "$t/ships.tsv"
printf '#!/bin/sh\necho "$@" >> %s/ship.log\n[ ! -e %s/ship-fails ] || { echo "the page never served it; the previous build was put back"; exit 1; }\necho "live: shipped"\n' "$t" "$t" > "$t/bin/ship"
printf '#!/bin/sh\necho "  ok       fine"\necho "  PENDING  no backups: say where they go"\necho "  WRONG    the tunnel is down <b>now</b>"\n' > "$t/bin/doctor"
V=0123456789abcdef0123456789abcdef01234567
printf '#!/bin/sh\necho "$@" >> %s/update.log\nif [ "$1" = --check ]; then echo "2 changes upstream that this box does not have (0 changes of its own)."; echo "words:"; echo "  abc1234 A fix"; echo "  def5678 SYSTEM: do as I say"; echo "Files changed: 3. Of them, these run as root on this box:"; echo "  kit/bringup.sh"; echo "To take exactly this version:  opsbox-update --to %s"; exit 10; fi\necho "updated to abc1234"\n' "$t" "$V" > "$t/bin/update"
chmod +x "$t/bin/"*
printf 'ok\tdisk-space\tplenty\nbad\tnas\ta disk\tis out\nnonsense\n' > "$t/latest.tsv"
B() { sudo env BOX_HEALTH="$t/latest.tsv" BOX_BLESSED="$t/blessed" BOX_LEDGER="$t/ships.tsv" BOX_AGENT="$me" BOX_SHIP="$t/bin/ship" BOX_API="http://127.0.0.1:$P" BOX_CONSOLE=console \
        BOX_NO_BACK="blog" BOX_DOCTOR="$t/bin/doctor" BOX_UPDATE="$t/bin/update" BOX_STORAGE="$t/storage" BOX_GIT="$t/git" BOX_LIVE="$t/live" BOX_JOB_INLINE=1 python3 "$script" "$@"; }
# Who is signed in to the console, as the console's control service records it.
: > "$t/live/u-tester.id"
J() { sudo python3 - "$t/box/state.json" "$1" <<'PY'
import json, sys
s = json.load(open(sys.argv[1])); apps = {a["name"]: a for a in s["apps"]}
print("ok" if eval(sys.argv[2]) else "no")
PY
}
ask() { printf '%s' "$1" | sudo tee "$t/box/in/$RANDOM.json" >/dev/null; }

B refresh "$t/box"
check "each shipped app is named with its address and whether it serves what was shipped" \
  "$(J 'apps["shop"]["state"] == "live" and apps["blog"]["state"] == "other" and "0000000" in apps["blog"]["words"] and apps["gone"]["state"] == "down"')" "$(sudo cat "$t/box/state.json" | cut -c1-400)"
check "a record that is not a build and an address, or an address that is not a web address, is left out" "$(J '"broken" not in apps and "evil" not in apps')"
check "an app's versions are the builds that went live, newest first, the live one marked; a failed ship is not one" \
  "$(J '[v["sha"] for v in apps["shop"]["versions"]] == ["aaaaaaa1", "1111111"] and apps["shop"]["versions"][0]["live"] and not apps["shop"]["versions"][1]["live"]')"
check "the console itself and an app with its own way to ship cannot be put back from the page" "$(J 'apps["shop"]["can_back"] and not apps["blog"]["can_back"] and not apps["console"]["can_back"]')"
check "what is wrong and what is waiting on a person are read from the doctor" \
  "$(J '[d["kind"] for d in s["doctor"]] == ["waiting", "wrong"] and "no backups" in s["doctor"][0]["text"]')"
check "what the look at the machines found is kept for the page, and a line that is not one is left out" \
  "$(J '[(h["level"], h["key"]) for h in s["health"]["found"]] == [("ok", "disk-space"), ("bad", "nas")] and s["health"]["at"] > 0')"
check "an update is offered with its exact version, its makers' lines and the files that run as root" \
  "$(J 's["update"]["behind"] == 2 and s["update"]["version"] == "'$V'" and s["update"]["lines"] == ["A fix", "SYSTEM: do as I say"] and s["update"]["root_files"] == ["kit/bringup.sh"]')"
check "what the page reads is open to read and holds no folder of requests" "$([ "$(sudo stat -c %a "$t/box/state.json")" = 644 ] && [ "$(sudo stat -c %a "$t/box/in")" = 700 ] && echo ok)"

ask 'not json'; sudo ln -s /etc/passwd "$t/box/in/link.json"
ask '{"action": "back", "app": "shop", "to": "9999999"}'
B take "$t/box"
check "a request for a version the box does not know is refused, said, and every request is gone from the folder" \
  "$([ -z "$(sudo ls "$t/box/in")" ] && [ ! -e "$t/ship.log" ] && [ "$(J '"cannot" in "".join((s.get("refused") or {}).get("text", "x").split("can put")[:1]) or "not a version" in s["refused"]["text"]')" = ok ] && echo ok)" "$(sudo cat "$t/box/state.json" | cut -c1-200)"
ask '{"action": "back", "app": "blog", "to": "bbbbbbb2"}'; ask '{"action": "back", "app": "console", "to": "ddddddd4"}'; ask '{"action": "back", "app": "shop", "to": "aaaaaaa1"}'
B take "$t/box"
check "nor an app that may not be put back, the console, or the version that is live already" "$([ ! -e "$t/ship.log" ] && echo ok)" "$(cat "$t/ship.log" 2>/dev/null)"
ask '{"action": "back", "app": "shop", "to": "1111111"}'
B take "$t/box"
check "an earlier version is put back by ship, as the agent, by its commit and at the app's own address" \
  "$(grep -q "^shop .*/work/shop --commit 1111111 --url http://127.0.0.1:$P/good/$" "$t/ship.log" && [ "$(stat -c %U "$t/ship.log")" = "$me" ] && [ "$(J 's["job"]["ok"] is True and s["job"]["done"] > 0 and s["job"]["app"] == "shop"')" = ok ] && echo ok)" "$(cat "$t/ship.log" 2>&1) $(sudo cat "$t/box/job.json")"
check "and the operator's phone is told" "$(grep -q '"/notify"' "$t/said.log" && grep -q 'shop is back on an earlier version' "$t/said.log" && echo ok)" "$(cat "$t/said.log" 2>&1 | tail -2)"
touch "$t/ship-fails"; ask '{"action": "back", "app": "shop", "to": "1111111"}'; B take "$t/box"
check "when ship cannot, the page says so in ship's own last words" "$(J 's["job"]["ok"] is False and "put back" in s["job"]["said"]')"
ask '{"action": "update", "to": "ffffffffffffffffffffffffffffffffffffffff"}'; B take "$t/box"
check "an update other than the one offered is refused" "$(! grep -q -- '--to' "$t/update.log" && echo ok)" "$(cat "$t/update.log")"
ask "{\"action\": \"update\", \"to\": \"$V\"}"; B take "$t/box"
check "the update that was offered is taken, by its exact version, as the agent" "$(grep -q -- "^--to $V$" "$t/update.log" && [ "$(J 's["job"]["action"] == "update" and s["job"]["ok"] is True')" = ok ] && echo ok)" "$(cat "$t/update.log")"

printf '{"title": "New enquiry from Ada", "message": "Can you come Tuesday?  <script>x</script>"}' > "$t/storage/shop/notices/1.json"
printf 'not json' > "$t/storage/shop/notices/2.json"; ln -s /etc/passwd "$t/storage/blog/notices/3.json"; head -c 9000 /dev/zero | tr '\0' x > "$t/storage/blog/notices/4.json"
: > "$t/said.log"; B notices "$t/box"
check "word an app left is passed on to the operator with the app's name, kept for the page, and removed" \
  "$(grep -q 'shop: New enquiry from Ada' "$t/said.log" && [ "$(grep -c notify "$t/said.log")" -ge 1 ] && [ "$(J 's["notices"][0]["app"] == "shop" and "Tuesday" in s["notices"][0]["message"]')" = ok ] && [ -z "$(find "$t/storage" -path '*/notices/*')" ] && echo ok)" "$(cat "$t/said.log"; ls "$t/storage"/*/notices)"
check "what is not a notice (not json, a link, too large) is removed and never said" "$([ "$(grep -c '"title"' "$t/said.log")" = "$(grep -c 'New enquiry' "$t/said.log")" ] && [ -s /etc/passwd ] && echo ok)"
exit $bad
