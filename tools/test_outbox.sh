#!/usr/bin/env bash
# `outbox` (ADR 0037) on a scratch folder: a file is kept under its name with the chat that made it
# written beside it, forms of one thing share a name, and a name the Files page would not list is refused.
#   tools/test_outbox.sh <path to outbox.sh>
set -euo pipefail
# (a pipe into grep is read to its end, never `grep -q`: that one leaves at the first match, and the
# command writing a second line then dies of the closed pipe, which pipefail counts as a failure.)
cmd="${1:?usage: $0 <outbox.sh>}"
t="$(mktemp -d)"; trap 'rm -rf "$t"' EXIT
mkdir -p "$t/box" "$t/src"
printf 'OUTBOX_DIR=%s\nOUTBOX_URL=https://console.test/studio/console/files\n' "$t/box" > "$t/conf"
run() { OUTBOX_CONF="$t/conf" CONSOLE_CHAT=0f3c9a1e-1111-4222-8333-444455556666 bash "$cmd" "$@"; }
fail() { echo "FAIL: $1"; exit 1; }
echo '<title>A report</title>' > "$t/src/draft.html"; echo '%PDF-1.4' > "$t/src/draft.pdf"; echo x > "$t/src/data.bin"
out="$(run "$t/src/draft.html" "$t/src/draft.pdf" --as "march report" --title 'The "March" report' --note "What changed, and why")"
[ -f "$t/box/march report.html" ] && [ -f "$t/box/march report.pdf" ] || fail "forms of one thing were not kept under one name: $(ls "$t/box")"
[ "$(stat -c %a "$t/box/march report.html")" = 644 ] || fail "a file left is not readable by the app"
python3 - "$t/box/.meta/march report.html.json" <<'PY' || fail "what was noted beside the file is not what was said"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["chat"] == "0f3c9a1e-1111-4222-8333-444455556666" and d["title"] == 'The "March" report' and d["note"] == "What changed, and why" and d["at"] > 0, d
PY
echo "$out" | grep -q 'https://console.test/studio/console/files/march%20report.html?open=1' || fail "the link to give was not printed: $out"
echo "$out" | grep -q 'all of them: https://console.test/studio/console/files/$' || fail "the Files page was not named: $out"
run "$t/src/data.bin" | grep 'files/data.bin   (downloads)' >/dev/null || fail "a kind no browser shows was not said to download"
run "$t/src/data.bin" | grep 'replaced the one that was there' >/dev/null || fail "replacing a file was not said"
long="$(printf 'n%.0s' $(seq 1 230))"
for bad in ".hidden" "x/y" 'back\slash' "two
lines" "$long" "$(printf 'r\351sum\351')"; do
  if run "$t/src/data.bin" --as "$bad" >/dev/null 2>&1; then fail "a file was kept under a name the Files page cannot list or open: $(printf '%s' "$bad" | head -c 30)"; fi
done
[ "$(find "$t/box" -maxdepth 1 -type f | wc -l)" = 3 ] || fail "a refused name left a file behind: $(ls -A "$t/box")"
cp "$t/src/draft.html" "$t/src/Shout.HTML"
run "$t/src/Shout.HTML" | grep 'files/Shout.HTML?open=1' >/dev/null || fail "an ending in capitals was said to download, though the page opens it"
run "$t/src/draft.html" --as invite --opens https://site.test/in/abc >/dev/null
sent="$(cd "$t/box" && ls | grep '^invite' || true)"
echo "$sent" | grep -E '^invite-[0-9a-f]{24}\.html$' >/dev/null || fail "a file that sends a stranger on was kept under a name that can be guessed: $sent"
run "$t/src/draft.html" --as "$sent" --opens https://site.test/in/def >/dev/null
[ "$(cd "$t/box" && ls | grep -c '^invite')" = 1 ] || fail "a link already sent was not kept when its file was left again"
if run "$t/src/draft.html" "$t/src/draft.html" >/dev/null 2>&1; then fail "the same name twice in one go was taken"; fi
if run "$t/src/none.txt" >/dev/null 2>&1; then fail "a file that is not there was taken"; fi
run --list | grep 'march report.pdf' >/dev/null || fail "--list does not name what is there"
[ -z "$(ls "$t/src" | grep -v '^draft\.\|^data\.bin$\|^Shout\.HTML$' || true)" ] || fail "the source folder was written to"
echo "ok   outbox: kept under its name with its chat, forms together, odd names refused"
