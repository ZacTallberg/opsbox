#!/usr/bin/env bash
# Ship the operator console, with the checks and the way back built in. Run on the box as the agent
# account (or any account with sudo), from a clean checkout whose HEAD is pushed to origin/main.
#   tools/ship-console.sh app   build HEAD, put it live, confirm the stamp and sign-in; restore the old image if not
#   tools/ship-console.sh kit   install the host kit (brief, launcher, services) detached; live conversations
#                               are kept unless the tmux backbone itself changed (see kit/bringup.sh)
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
what="${1:-}"; [ "$what" = app ] || [ "$what" = kit ] || { echo "usage: $0 app|kit" >&2; exit 2; }
# shellcheck disable=SC1091
. /etc/opsbox/opsbox.env
app="${OPSBOX_OPS_APP:-ops}"
host="${OPSBOX_OPS_HOST:-$app.$OPSBOX_DOMAIN}"
export OPSBOX_OPS_APP="$app"
cd "$repo"
# One ship of the console at a time: two chats shipping it together wait their turn.
exec 9>"/run/lock/ship-$app.lock"
flock -n 9 || { echo "==> another chat is shipping the console: waiting for it to finish"; flock -w 1800 9; }
[ -z "$(git status --porcelain)" ] || { echo "commit first: the tree has changes" >&2; exit 1; }
git fetch -q origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "push first: HEAD is not origin/main (pull if someone else shipped)" >&2; exit 1; }
sha=$(git rev-parse --short=7 HEAD)
"$repo/tools/check-console.sh"

if [ "$what" = app ]; then
  # check-console.sh built $app:$sha from a clean export. The pipeline puts it live, confirms the
  # stamp and that the console answers, restores the previous image if not, and records the ship.
  SHIP_LOCKED=1 bash "$repo/kit/ship.sh" "$app" "$repo" --image "$app:$sha" --stamp-file console/app/build_sha.txt \
    --url "https://$host/" --check "https://$host/studio/console/"
  exit $?
fi

dir=/opt/opsbox-kit-$sha
# The kit to go back to: the one whose bring-up last completed (bring-up records it), else the newest other copy.
prev=$(cat "/home/${OPSBOX_AGENT_USER:-opsagent}/claude-control/kit.dir" 2>/dev/null || true); prev=${prev%/kit}
{ [ -n "$prev" ] && [ "$prev" != "$dir" ] && [ -f "$prev/kit/bringup.sh" ]; } || prev=$(ls -1dt /opt/opsbox-kit-* 2>/dev/null | grep -vx "$dir" | head -1 || true)
sudo rm -rf "${dir:?}" && sudo mkdir -p "$dir"
git archive HEAD kit bin template | sudo tar -x -C "$dir"
echo "$sha" | sudo tee "$dir/VERSION" >/dev/null
unit=opsbox-kit-$sha-$(date +%s)
sudo systemd-run --unit "$unit" --collect bash "$dir/kit/bringup.sh" >/dev/null
echo "==> bring-up running as $unit"
# The journal is read whole into a variable each time: `journalctl | grep -q` under pipefail fails
# when grep stops reading early, and that would read a completed bring-up as a failed one.
log=""
for _ in $(seq 1 90); do
  log=$(sudo journalctl -u "$unit" --no-pager -o cat 2>/dev/null || true)
  grep -q "bring-up complete" <<<"$log" && break
  systemctl is-failed -q "$unit" 2>/dev/null && break
  sleep 2
done
grep -E '^==>|^   |FATAL|WARN' <<<"$log" | grep -v ' : PWD=' | tail -32 || true
if ! grep -q "bring-up complete" <<<"$log"; then
  echo "FAILED: bring-up of $sha did not complete" >&2
  grep -iE 'FATAL|error' <<<"$log" | tail -5 >&2 || true
  if [ -n "$prev" ] && [ -f "$prev/kit/bringup.sh" ]; then
    echo "putting back $prev" >&2
    back=$(mktemp)
    sudo bash "$prev/kit/bringup.sh" >"$back" 2>&1 || true
    if grep -q "bring-up complete" "$back"; then echo "restored $(basename "$prev")" >&2
    else tail -5 "$back" >&2; echo "the previous kit did not complete either: run sudo bash $prev/kit/bringup.sh and read what it says" >&2; fi
    rm -f "${back:?}"
  fi
  exit 1
fi
echo "kit $sha installed"
# Keep the newest few kit copies; each is a way back (sudo bash /opt/opsbox-kit-<sha>/kit/bringup.sh).
ls -dt /opt/opsbox-kit-* 2>/dev/null | tail -n +6 | while read -r old; do
  case "$old" in /opt/opsbox-kit-?*) sudo rm -rf "${old:?}" ;; esac
done
