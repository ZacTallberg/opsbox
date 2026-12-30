#!/usr/bin/env bash
# Updates from a private repository: this box gets a key of its own that can only read the kit, and
# its upstream is pointed at it over ssh. Run as the agent account (`sudo opsbox-setup updates key`
# does). It prints the key's public half: whoever owns the repository adds it there as a read-only
# deploy key (GitHub: the repository's Settings, Deploy keys, "Allow write access" left off).
#   updates-key.sh [owner/repository]     default: the one this box's upstream names now
set -euo pipefail
work="${OPSBOX_WORK:-$HOME/work/opsbox}"
key="$HOME/.ssh/opsbox_release"
alias_=github-opsbox
# GitHub's own host key (api.github.com/meta, read 2026-12-23): pinned, so the first fetch is not a
# question nobody answers and a machine in the middle is refused.
host_key='github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'

repo="${1:-}"
if [ -z "$repo" ]; then
  now="$(git -C "$work" remote get-url upstream 2>/dev/null || true)"
  repo="$(printf '%s\n' "$now" | sed -E 's#^(https://github\.com/|git@[^:]+:|ssh://git@github\.com/)##; s#\.git$##')"
fi
if ! [[ "$repo" =~ ^[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*$ ]] || [[ "$repo" == *..* ]]; then
  echo "name the repository as owner/name, not '$repo' (this box's upstream is '${now:-unset}')" >&2; exit 2
fi

mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
[ -f "$key" ] || ssh-keygen -q -t ed25519 -N '' -f "$key" -C "opsbox updates $(hostname -s)"
known="$HOME/.ssh/opsbox_known_hosts"
cfg="$HOME/.ssh/config"
touch "$cfg"; chmod 600 "$cfg"
# First in the file, so no earlier "Host *" decides these settings before it; its own known-hosts
# file, so the pin is the only key github.com can answer with here.
if ! grep -q "^Host $alias_\$" "$cfg"; then
  tmp="$cfg.opsbox.$$"
  { printf 'Host %s\n  HostName github.com\n  User git\n  IdentityFile %s\n  IdentitiesOnly yes\n  UserKnownHostsFile %s\n  HostKeyAlgorithms ssh-ed25519\n  StrictHostKeyChecking yes\n\n' "$alias_" "$key" "$known"; cat "$cfg"; } > "$tmp"
  chmod 600 "$tmp"; mv -f "$tmp" "$cfg"
fi
echo "$host_key" > "$known"; chmod 644 "$known"

url="git@$alias_:$repo.git"
if git -C "$work" remote get-url upstream >/dev/null 2>&1; then
  git -C "$work" remote set-url upstream "$url"
else
  git -C "$work" remote add upstream "$url"
fi
echo "upstream: $url"
# A key that came with an invitation (docs/ADR/K014) is on the repository already.
if GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=10" timeout 30 git -C "$work" ls-remote -q upstream HEAD </dev/null >/dev/null 2>&1; then
  echo "This box can read it already: opsbox-update --check"
  exit 0
fi
echo "Add this as a read-only deploy key on $repo, then: opsbox-update --check"
cat "$key.pub"
