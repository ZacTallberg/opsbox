#!/usr/bin/env bash
# install/updates-key.sh: a box whose kit repository went private reads it again with a key of its
# own, over ssh, with GitHub's host key pinned; run twice it changes nothing more.
#   tools/test_updates_key.sh <updates-key.sh>
set -uo pipefail
tool="$(readlink -f "$1")"; bad=0; t="$(mktemp -d)"; trap 'rm -rf "${t:?}"' EXIT
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
export HOME="$t/home"; mkdir -p "$HOME/work"
git -c init.defaultBranch=main init -q "$HOME/work/opsbox"
git -C "$HOME/work/opsbox" remote add upstream https://github.com/Owner/opsbox
mkdir -p "$HOME/.ssh"; printf 'Host *\n  StrictHostKeyChecking no\n' > "$HOME/.ssh/config"

out="$(bash "$tool" 2>&1)"; rc=$?
check "the repository is read from the old https upstream and reached over ssh with the box's own key" \
  "$([ "$rc" = 0 ] && [ "$(git -C "$HOME/work/opsbox" remote get-url upstream)" = git@github-opsbox:Owner/opsbox.git ] && grep -q 'IdentityFile .*opsbox_release' "$HOME/.ssh/config" && echo ok)" "rc=$rc $out"
check "it prints the public half to add as a deploy key, never the private one" \
  "$(grep -qxF "$(cat "$HOME/.ssh/opsbox_release.pub")" <<<"$out" && ! grep -q PRIVATE <<<"$out" && echo ok)" "$out"
check "GitHub's host key is pinned and a stranger's is refused" \
  "$([ "$(cat "$HOME/.ssh/opsbox_known_hosts")" = "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" ] && [ "$(head -1 "$HOME/.ssh/config")" = "Host github-opsbox" ] && [ "$(ssh -G -F "$HOME/.ssh/config" github-opsbox | grep -E '^(stricthostkeychecking|userknownhostsfile|hostkeyalgorithms) ' | sort | tr '\n' ' ')" = "hostkeyalgorithms ssh-ed25519 stricthostkeychecking true userknownhostsfile $HOME/.ssh/opsbox_known_hosts " ] && echo ok)" "$(ssh -G -F "$HOME/.ssh/config" github-opsbox | grep -E '^(stricthost|userknown|hostkeyalg)')"
pub1="$(cat "$HOME/.ssh/opsbox_release.pub")"
bash "$tool" >/dev/null 2>&1
check "run again it keeps the key and writes nothing twice" \
  "$([ "$(cat "$HOME/.ssh/opsbox_release.pub")" = "$pub1" ] && [ "$(grep -c '^Host github-opsbox$' "$HOME/.ssh/config")" = 1 ] && [ "$(grep -c '^github.com ' "$HOME/.ssh/opsbox_known_hosts")" = 1 ] && echo ok)"
out="$(bash "$tool" 'evil/../x' 2>&1)"; rc1=$?
out2="$(bash "$tool" 'a;b' 2>&1)"; rc2=$?
check "a repository name that is not owner/name is refused" "$([ "$rc1" != 0 ] && [ "$rc2" != 0 ] && echo ok)" "$rc1 $rc2"
# A key that came with an invitation is on the repository already: it is kept, and nobody is asked to add it.
git init -q --bare "$t/kit.git"
git config --global url."file://$t/kit.git".insteadOf git@github-opsbox:Owner/opsbox.git
out="$(bash "$tool" Owner/opsbox 2>&1)"; rc=$?
check "a box whose key reads the repository already is not told to add it" \
  "$([ "$rc" = 0 ] && grep -q 'can read it already' <<<"$out" && ! grep -q 'deploy key' <<<"$out" && [ "$(cat "$HOME/.ssh/opsbox_release.pub")" = "$pub1" ] && echo ok)" "rc=$rc $out"
exit $bad
