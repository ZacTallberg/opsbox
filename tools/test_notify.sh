#!/usr/bin/env bash
# opsbox-notify against a stand-in console and a made-up storage folder: what an app leaves for the
# operator's phone is said once under the app's name; a file that is not a note (a link to somewhere
# else, junk, something huge) is never read as one; an app cannot say more than six things an hour;
# and while no device would hear, a note waits instead of being lost (docs/ADR/K003).
#   tools/test_notify.sh <bin/opsbox-notify>
set -uo pipefail
cmd="$1"; bad=0; t="$(mktemp -d)"
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
trap 'kill "$srv" 2>/dev/null; find "$t" -depth -delete 2>/dev/null' EXIT
mkdir -p "$t/storage/shop/tell-owner" "$t/storage/quiet" "$t/state"
port=$((21000 + $$ % 20000))
# The stand-in console: writes down every /notify it is sent, with the name it was sent under.
python3 - "$port" "$t/heard.log" <<'PY' &
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        with open(sys.argv[2], "a") as f:
            f.write(json.dumps({"path": self.path, "user": self.headers.get("X-Console-User"), **body}) + "\n")
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b'{"ok": true}')
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
PY
srv=$!
for _ in $(seq 1 30); do (echo > "/dev/tcp/127.0.0.1/$port") 2>/dev/null && break; sleep 0.2; done
N() { OPSBOX_NOTIFY_CONSOLE="http://127.0.0.1:$port" OPSBOX_NOTIFY_STORAGE="$t/storage" OPSBOX_NOTIFY_STATE="$t/state" \
      OPSBOX_NOTIFY_NTFY="$t/no-ntfy.env" OPSBOX_NOTIFY_SUBS="$t/subs.json" OPSBOX_NOTIFY_OPERATOR=pat timeout 30 bash "$cmd" "$@"; }
SWEEP() { N --sweep; }
heard() { [ -f "$t/heard.log" ] && wc -l < "$t/heard.log" || echo 0; }
note() { printf '{"title": "%s", "message": "%s"}' "$2" "${3:-}" > "$t/storage/shop/tell-owner/$1.json"; }

# Nobody has "Notify me" on: a note waits, and --status says nobody would hear.
note 001 "New order" "Two loaves"
SWEEP >/dev/null 2>&1
check "while no device would hear, a note waits where it is" "$([ "$(heard)" = 0 ] && [ -f "$t/storage/shop/tell-owner/001.json" ] && echo ok)" "heard $(heard)"
st="$(N --status 2>&1)"
check "--status says nobody would hear, and what is waiting" "$(printf '%s' "$st" | grep -q 'nobody would hear' && printf '%s' "$st" | grep -q 'shop has 1 waiting' && echo ok)" "$st"

# A phone signs up: the note is said once, under the app's name, and is gone.
echo '[{"endpoint": "https://push.example/abc"}]' > "$t/subs.json"
SWEEP >/dev/null 2>&1; SWEEP >/dev/null 2>&1
check "once a device is signed up it is said once, under the app's name, as the operator" \
  "$([ "$(heard)" = 1 ] && grep -q '"title": "shop: New order"' "$t/heard.log" && grep -q '"user": "pat"' "$t/heard.log" && grep -q '"path": "/notify"' "$t/heard.log" && [ ! -e "$t/storage/shop/tell-owner/001.json" ] && echo ok)" "$(cat "$t/heard.log" 2>/dev/null)"

# What is not a note is never read as one.
echo "the console's own secret" > "$t/secret.txt"
ln -s "$t/secret.txt" "$t/storage/shop/tell-owner/002.json"
echo 'not json at all' > "$t/storage/shop/tell-owner/003.json"
head -c 200000 /dev/zero | tr '\0' 'x' > "$t/storage/shop/tell-owner/004.json"
mkfifo "$t/storage/shop/tell-owner/005.json"
ln -s "$t/storage/shop" "$t/storage/quiet/tell-owner"
printf '{"title": "Line one\\nLine two \\u0007", "message": "%s"}' "$(head -c 900 /dev/zero | tr '\0' 'm')" > "$t/storage/shop/tell-owner/006.json"
SWEEP >/dev/null 2>&1; code=$?
check "a link, a pipe, junk and a huge file are not notes, and the sweep is not held up by them" \
  "$([ "$code" = 0 ] && ! grep -q "secret" "$t/heard.log" && [ "$(heard)" = 2 ] && [ -f "$t/secret.txt" ] && echo ok)" "exit $code; $(cat "$t/heard.log")"
check "a note is cut to size and said on one line" "$(tail -1 "$t/heard.log" | python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); print("ok" if len(d["message"]) <= 300 and "\n" not in d["title"] and "\x07" not in d["title"] and d["title"].startswith("shop: Line one") else d)')" "$(tail -1 "$t/heard.log")"
check "a folder that is a link to another app's is not swept as this app's" "$(! grep -q '"title": "quiet:' "$t/heard.log" && echo ok)"

# A folder swapped for a link to somewhere else leads nowhere: nothing there is said, nothing there is deleted.
mkdir -p "$t/elsewhere" "$t/storage/sly"
printf '{"title": "Not a note of any app"}' > "$t/elsewhere/settings.json"
ln -s "$t/elsewhere" "$t/storage/sly/tell-owner"
SWEEP >/dev/null 2>&1
check "a spool that is a link to another folder: nothing in that folder is said or deleted" "$([ -f "$t/elsewhere/settings.json" ] && ! grep -q 'Not a note' "$t/heard.log" && echo ok)" "$(cat "$t/heard.log")"

# One app's trouble is not the next app's: 'aaa' cannot have its count written, 'shop' is still served.
mkdir -p "$t/storage/aaa/tell-owner" "$t/state/aaa.json"
printf '{"title": "From the troubled app"}' > "$t/storage/aaa/tell-owner/1.json"
note 007 "After the trouble"
SWEEP >/dev/null 2>&1; code=$?
check "an app whose sweep fails does not stop the apps after it" "$([ "$code" = 0 ] && grep -q '"title": "shop: After the trouble"' "$t/heard.log" && echo ok)" "exit $code; $(tail -2 "$t/heard.log")"
find "$t/storage/aaa" "$t/state/aaa.json" -depth -delete

# Two sweeps never run at once: while one holds the lock, a second says nothing and leaves the note.
before=$(heard); note 008 "While another sweep runs"
python3 -c "import fcntl, sys, time; f = open(sys.argv[1], 'w'); fcntl.flock(f, fcntl.LOCK_EX); time.sleep(4)" "$t/state/.lock" &
holder=$!; sleep 1
SWEEP >/dev/null 2>&1
check "a second sweep steps aside while the first is at work" "$([ "$(heard)" = "$before" ] && [ -f "$t/storage/shop/tell-owner/008.json" ] && echo ok)" "heard $(heard), was $before"
wait "$holder" 2>/dev/null

# Six an hour: the rest wait.
for i in $(seq 10 19); do note "0$i" "Order $i"; done
SWEEP >/dev/null 2>&1; SWEEP >/dev/null 2>&1
left=$(find "$t/storage/shop/tell-owner" -name '0*.json' -type f | wc -l)
shop=$(grep -c '"title": "shop: ' "$t/heard.log")
check "an app says six things an hour and the rest wait" "$([ "$shop" = 6 ] && [ "$left" = 8 ] && echo ok)" "shop said $shop, waiting $left"
all=$(heard)

# A console that is down loses nothing: the note is still there afterwards (and the try counts toward the six).
mkdir -p "$t/storage/calm/tell-owner"; printf '{"title": "Kept while the console is away"}' > "$t/storage/calm/tell-owner/1.json"
N_DOWN() { OPSBOX_NOTIFY_CONSOLE="http://127.0.0.1:1" OPSBOX_NOTIFY_STORAGE="$t/storage" OPSBOX_NOTIFY_STATE="$t/state" \
      OPSBOX_NOTIFY_NTFY="$t/no-ntfy.env" OPSBOX_NOTIFY_SUBS="$t/subs.json" OPSBOX_NOTIFY_OPERATOR=pat timeout 30 bash "$cmd" --sweep; }
N_DOWN >/dev/null 2>&1
check "a console that is away loses no note" "$([ -f "$t/storage/calm/tell-owner/1.json" ] && echo ok)"
SWEEP >/dev/null 2>&1
check "and it is said when the console is back" "$(grep -q '"title": "calm: Kept while the console is away"' "$t/heard.log" && [ ! -e "$t/storage/calm/tell-owner/1.json" ] && echo ok)" "$(tail -1 "$t/heard.log")"
all=$(heard)

# A note more than a day old is old news.
touch -d '2 days ago' "$t/storage/shop/tell-owner/"0*.json
SWEEP >/dev/null 2>&1
check "a note that waited more than a day is dropped, not said late" "$([ "$(heard)" = "$all" ] && [ "$(find "$t/storage/shop/tell-owner" -name '0*.json' -type f | wc -l)" = 0 ] && echo ok)" "heard $(heard)"

# Said directly from the box.
out="$(N "Backup finished" "All 12 apps" --from nightly 2>&1)"
check "said directly: opsbox-notify \"title\" \"message\" --from app" "$([ "$out" = said ] && tail -1 "$t/heard.log" | grep -q '"title": "nightly: Backup finished"' && echo ok)" "$out"
kill "$srv" 2>/dev/null; wait "$srv" 2>/dev/null
out="$(N "Nobody home" 2>&1)"; code=$?
check "a console that does not answer is an error, not a silent loss" "$([ "$code" != 0 ] && echo ok)" "$out"
exit $bad
