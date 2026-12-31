#!/usr/bin/env bash
# The place finder on computers this one is not (docs/ADR/K015): a Mac's answers come from stand-ins.
# It also holds the lines that keep a sealed machine sealed. No network, no virtual machine.
#   tools/test_place.sh [repo]      BASH_FOR_PLACE=<bash 3.2> runs the scripts as a Mac would
set -uo pipefail
root="$(cd "${1:-$(dirname "$0")/..}" && pwd)"; sh="${BASH_FOR_PLACE:-bash}"; bad=0
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
t="$(mktemp -d)"; trap 'find "$t" -depth -delete 2>/dev/null' EXIT
mkdir "$t/bin"
stub() { printf '#!/bin/sh\n%s\n' "$2" > "$t/bin/$1"; chmod 755 "$t/bin/$1"; }
stub uname 'case "$1" in -m) echo "$T_ARCH" ;; *) echo Darwin ;; esac'
stub sw_vers 'echo "$T_MACOS"'
stub sysctl 'case "$2" in hw.optional.arm64) echo "$T_APPLE" ;; hw.memsize) echo $((T_MEM * 1073741824)) ;; hw.ncpu) echo 8 ;; esac'
stub pmset 'echo " -InternalBattery-0 (id=1)  90%"'
stub df 'echo "Filesystem 1024-blocks Used Available Capacity Mounted"; echo "/dev/disk3 1 1 209715200 1% /"'
place() { env PATH="$t/bin:$PATH" HOME="$t" T_ARCH=arm64 T_MACOS=15.2 T_APPLE=1 T_MEM=16 "${set[@]}" "$sh" "$root/install/place.sh" "$@" 2>&1; }
set=(X=1); out=$(place)
check "a MacBook is offered a sealed machine, and told its apps sleep when it does" "$(grep -q 'a laptop' <<<"$out" && grep -q 'RECOMMENDED: a sealed' <<<"$out" && grep -q 'offline whenever' <<<"$out" && echo ok)" "$out"
set=(T_MACOS=13.4); out=$(place)
check "a Mac too old for it is sent to another machine, and told why" "$(grep -q 'needs macOS 13.5' <<<"$out" && grep -q 'RECOMMENDED: another machine' <<<"$out" && echo ok)" "$out"
set=(T_MEM=4); out=$(place vm); rc=$?
check "a computer too small is refused before anything is downloaded" "$([ "$rc" != 0 ] && grep -q '4 GB of memory' <<<"$out" && [ ! -e "$t/.opsbox" ] && echo ok)" "$out"
set=(T_ARCH=x86_64); out=$(place machine 4 8 60)
check "an Apple chip gets the ARM image, by its sha256, even from an Intel shell" "$(grep -q 'cloudimg-arm64.img' <<<"$out" && grep -Eq 'digest: "sha256:[0-9a-f]{64}"' <<<"$out" && grep -q 'arch: "aarch64"' <<<"$out" && echo ok)" "$out"
want='portForwards:
- guestIP: 0.0.0.0
  guestIPMustBeZero: false
  proto: any
  ignore: true
ssh: {loadDotSSHPubKeys: false, forwardAgent: false'
check "the machine is sealed: no folder shared, no port of it opened here, no key handed in" "$(grep -q '^mounts: \[\]$' <<<"$out" && [[ "$out" == *"$want"* ]] && echo ok)" "$out"
set=(X=1); out=$(place ssh -oProxyCommand=x); rc=$?
check "a machine's name that is an ssh option is refused" "$([ "$rc" != 0 ] && grep -q "not a machine's name" <<<"$out" && echo ok)" "$out"
out=$(HOME="$t" "$sh" "$root/install/on-box" true 2>&1); rc=$?
check "on-box says to choose a place first" "$([ "$rc" = 2 ] && grep -q 'install/place.sh' <<<"$out" && echo ok)" "$out"
# The start (docs/ADR/K016): two lines anybody can read, and a script that changes nothing unasked.
awk '/^```$/ { if (n++) exit; next } n' "$root/README.md" > "$t/paste"
check "the first paste is a download and a script, with no key in it" "$([ "$(wc -l < "$t/paste")" = 2 ] && grep -qx 'git clone https://github.com/ZacTallberg/opsbox.git ~/opsbox' "$t/paste" && grep -qx 'bash ~/opsbox/install/start.sh' "$t/paste" && echo ok)" "$(cat "$t/paste")"
before=$(find "$t" | sort); start() { env PATH="$t/bin:/usr/bin:/bin" HOME="$t" "$sh" "$root/install/start.sh" "$@" </dev/null 2>&1; }
out=$(start --look); rc=$?
check "start.sh --look says what it would do on a Mac and changes nothing" "$([ "$rc" = 0 ] && grep -q '^1. Claude Code is' <<<"$out" && grep -q 'administrator rights stay as they are' <<<"$out" && [ "$before" = "$(find "$t" | sort)" ] && echo ok)" "$out"
out=$(start chatgpt --look)
check "OpenAI's installer is told not to open its program before the script is done" "$(grep -q 'install.sh | CODEX_NON_INTERACTIVE=1 sh$' <<<"$out" && grep -qF 'curl -fsSL "$url" | env $via' "$root/install/start.sh" && echo ok)" "$out"
out=$(start); rc=$?
check "start.sh does nothing where nobody can answer it" "$([ "$rc" = 2 ] && grep -q 'terminal window' <<<"$out" && [ "$before" = "$(find "$t" | sort)" ] && echo ok)" "$out"
exit $bad
