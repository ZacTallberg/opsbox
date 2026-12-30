#!/usr/bin/env bash
# The Claude Code checksum check (bin/opsbox-claude-verify, docs/ADR/K011) on a stand-in binary and a
# saved manifest, with no network: the file the manifest lists passes, and one byte more fails.
#   bash tools/test_claude_verify.sh <opsbox-claude-verify>
set -uo pipefail
v="${1:?usage: $0 <opsbox-claude-verify>}"
t="$(mktemp -d)"; trap 'rm -rf "${t:?}"' EXIT
head -c 300000 /dev/urandom > "$t/claude"
python3 -I - "$t/claude" "$t/manifest.json" <<'PY'
import hashlib, json, sys
b = open(sys.argv[1], "rb").read()
p = {"binary": "claude", "checksum": hashlib.sha256(b).hexdigest(), "size": len(b)}
plats = ("linux-x64", "linux-arm64", "linux-x64-musl", "linux-arm64-musl")
json.dump({"version": "9.9.9", "platforms": {k: p for k in plats}}, open(sys.argv[2], "w"))
PY
bad=0
run() { bash "$v" --binary "$t/claude" --version 9.9.9 --manifest "$t/manifest.json" 2>&1; }
out=$(run); code=$?
if [ $code = 0 ]; then echo "   ok    the binary Anthropic's manifest lists passes"
else echo "   FAIL  the binary Anthropic's manifest lists passes"; echo "$out" | sed 's/^/         /'; bad=1; fi
printf 'x' >> "$t/claude"
out=$(run); code=$?
if [ $code = 1 ] && printf '%s' "$out" | grep -q "is not the binary Anthropic published"; then echo "   ok    a binary one byte longer fails, and says so"
else echo "   FAIL  a binary one byte longer fails, and says so (exit $code)"; echo "$out" | sed 's/^/         /'; bad=1; fi
[ $bad = 0 ] && echo "   the Claude Code checksum check holds (2 cases)" || { echo "FAIL: the Claude Code checksum check"; exit 1; }
