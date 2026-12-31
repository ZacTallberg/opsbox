#!/usr/bin/env bash
# Ship the operator console, with the checks and the way back built in. Run on the box as the agent
# account (or any account with sudo), from a clean checkout whose HEAD is pushed to origin/main.
#   tools/ship-console.sh app   build HEAD, put it live, confirm the stamp and sign-in; restore the old image if not
#   tools/ship-console.sh kit   install the host kit (brief, launcher, services) detached; live conversations
#                               are kept unless the tmux backbone itself changed (see kit/bringup.sh)
#   tools/ship-console.sh back  the app only: if HEAD's is live, the one that was live before it again
#                               (opsbox-update, when the kit half did not go in: docs/ADR/K019)
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
what="${1:-}"; case "$what" in app|kit|back) ;; *) echo "usage: $0 app|kit|back" >&2; exit 2 ;; esac
# shellcheck disable=SC1091
. /etc/opsbox/opsbox.env
app="${OPSBOX_OPS_APP:-ops}"
host="${OPSBOX_OPS_HOST:-$app.$OPSBOX_DOMAIN}"
export OPSBOX_OPS_APP="$app"
cd "$repo"
# One ship of the console at a time: two chats shipping it together wait their turn.
# The lock is in the agent's own folder: in a folder every account can write to, another account
# could make the file first and no ship would start.
mkdir -p "$HOME/claude-control/live" 2>/dev/null || true
if [ -d "$HOME/claude-control/live" ] && [ -w "$HOME/claude-control/live" ]; then exec 9>"$HOME/claude-control/live/ship-$app.lock"; else exec 9>"/run/lock/ship-$app.lock"; fi
flock -n 9 || { echo "==> another chat is shipping the console: waiting for it to finish"; flock -w 1800 9; }
# The build the live page names. (Not the image: dokku runs one of its own made from the one it was given.)
live_build() { curl -s --max-time 20 -H "Host: $host" http://127.0.0.1/ | grep -oE 'build-[0-9a-f]{7,12}' | head -1 | cut -d- -f2 || true; }
wasfile="$HOME/.local/state/opsbox-live-before"   # "<shipped> <what was live before it>"
if [ "$what" = back ]; then
  sha=$(git rev-parse --short=7 HEAD); live=$(live_build); now="" was=""
  read -r now was < "$wasfile" 2>/dev/null || true
  [ "$live" = "$sha" ] && [ "$now" = "$sha" ] && [ -n "$was" ] || { echo "==> the live app is ${live:-not answering}: nothing to put back"; exit 0; }
  if sudo docker image inspect "$app:$was" >/dev/null 2>&1 && sudo dokku git:from-image "$app" "$app:$was" >/dev/null 2>&1 && [ "$(live_build)" = "$was" ]; then
    echo "==> the console app is build-$was again, as it was"; exit 0
  fi
  echo "the console app could not be put back to build-$was: build-$(live_build) is live" >&2; exit 1
fi
[ -z "$(git status --porcelain)" ] || { echo "commit first: the tree has changes" >&2; exit 1; }
git fetch -q origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "push first: HEAD is not origin/main (pull if someone else shipped)" >&2; exit 1; }
sha=$(git rev-parse --short=7 HEAD)
# What passed is not asked again (docs/ADR/K018). A release its makers signed passed every check before
# it was signed; a version that passed here (the `app` half of this very ship) has too. The kit's checks
# are about its code, not this box, and a slow box can fail one that waits on a clock. A version changed
# here is neither, and runs them all. The ship and the bring-up still prove what is live, on this box.
signers="${OPSBOX_SIGNERS:-/etc/opsbox/release-signers}"
signed_release() {  # the signed release HEAD is, exactly; nothing when it is not one
  local tag
  [ -s "$signers" ] || return 1
  while read -r tag; do
    [ -n "$tag" ] || continue
    git -c gpg.format=ssh -c gpg.ssh.allowedSignersFile="$signers" verify-tag "$(git rev-parse "$tag")" >/dev/null 2>&1 \
      && { echo "${tag##*/}"; return 0; }
  done < <(git for-each-ref --points-at HEAD --format='%(refname)' refs/tags/ refs/upstream-tags/)
  return 1
}
passed="$HOME/.local/state/opsbox-passed"
if release=$(signed_release); then
  echo "==> $release, signed by the kit's makers, who ran its checks: building it"
  "$repo/tools/check-console.sh" --image
elif [ "$(cat "$passed" 2>/dev/null)" = "$(git rev-parse HEAD)" ]; then
  echo "==> $sha passed the kit's checks here already"
  "$repo/tools/check-console.sh" --image
else
  "$repo/tools/check-console.sh"
  mkdir -p "$(dirname "$passed")"; git rev-parse HEAD > "$passed"
fi

if [ "$what" = app ]; then
  # check-console.sh built $app:$sha from a clean export. The pipeline puts it live, confirms the
  # stamp and that the console answers, restores the previous image if not, and records the ship.
  was=$(live_build); [ "$was" = "$sha" ] || { mkdir -p "$(dirname "$wasfile")"; echo "$sha $was" > "$wasfile"; }
  SHIP_LOCKED=1 bash "$repo/kit/ship.sh" "$app" "$repo" --image "$app:$sha" --stamp-file console/app/build_sha.txt \
    --url "https://$host/" --check "https://$host/studio/console/"
  exit $?
fi

dir=/opt/opsbox-kit-$sha
# The kit to go back to: the one whose bring-up last completed (bring-up records it), else the newest other copy.
prev=$(cat "/home/${OPSBOX_AGENT_USER:-opsagent}/claude-control/kit.dir" 2>/dev/null || true); prev=${prev%/kit}
{ [ -n "$prev" ] && [ "$prev" != "$dir" ] && [ -f "$prev/kit/bringup.sh" ]; } || prev=$(ls -1dt /opt/opsbox-kit-* 2>/dev/null | grep -vx "$dir" | head -1 || true)
sudo rm -rf "${dir:?}" && sudo mkdir -p "$dir"
git archive HEAD kit bin template install | sudo tar -x -C "$dir"
echo "$sha" | sudo tee "$dir/VERSION" >/dev/null
unit=opsbox-kit-$sha-$(date +%s)
# A bring-up runs as its own unit, never inside this chat: if it restarts the backbone, the chat that
# started it dies and the bring-up must still finish. wait_for reads its journal until it says it
# completed or the unit has stopped. The journal is read whole into a variable each time:
# `journalctl | grep -q` under pipefail fails when grep stops reading early.
run_kit() {  # <unit> <kit dir>
  sudo systemd-run --unit "$1" bash "$2/kit/bringup.sh" >/dev/null
}
wait_for() {  # <unit>: sets $log; returns 0 when the bring-up completed
  local i state
  for i in $(seq 1 600); do  # (20 minutes: a new version of the agent's program is a large download)
    log=$(sudo journalctl -u "$1" --no-pager -o cat 2>/dev/null || true)
    if grep -q "bring-up complete" <<<"$log"; then return 0; fi
    state=$(systemctl show "$1" -p ActiveState --value 2>/dev/null || true)
    case "$state" in failed|inactive)
      # It may have said so and stopped between the two looks above: read once more before judging.
      log=$(sudo journalctl -u "$1" --no-pager -o cat 2>/dev/null || true)
      if grep -q "bring-up complete" <<<"$log"; then return 0; fi
      [ "$i" -gt 2 ] && return 1 ;;
    esac
    sleep 2
  done
  return 1
}
run_kit "$unit" "$dir"
echo "==> bring-up running as $unit"
log=""; ok=0
wait_for "$unit" && ok=1
grep -E '^==>|^   |FATAL|WARN' <<<"$log" | grep -v ' : PWD=' | tail -32 || true
if [ "$ok" != 1 ]; then
  echo "FAILED: bring-up of $sha did not complete" >&2
  grep -iE 'FATAL|error' <<<"$log" | tail -5 >&2 || true
  if systemctl is-active -q "$unit" 2>/dev/null; then
    echo "it is still running as $unit: nothing is put back while it runs (journalctl -u $unit)" >&2
  elif [ -n "$prev" ] && [ -f "$prev/kit/bringup.sh" ]; then
    echo "putting back $prev" >&2
    back=opsbox-kit-back-$(date +%s)
    run_kit "$back" "$prev"
    if wait_for "$back"; then echo "restored $(basename "$prev")" >&2
    else grep -iE 'FATAL|error' <<<"$log" | tail -5 >&2 || true
      echo "the previous kit did not complete either: sudo journalctl -u $back, then sudo bash $prev/kit/bringup.sh" >&2; fi
    sudo systemctl reset-failed "$back" 2>/dev/null || true
  fi
  sudo systemctl reset-failed "$unit" 2>/dev/null || true
  exit 1
fi
sudo systemctl reset-failed "$unit" 2>/dev/null || true
echo "kit $sha installed"
# A signed release may name who signs the ones after it (docs/ADR/K022).
sudo bash "$dir/bin/opsbox-signers" adopt "$repo" || echo "NOTE: who signs the next release could not be read from this one" >&2
# Keep the newest few kit copies; each is a way back (sudo bash /opt/opsbox-kit-<sha>/kit/bringup.sh).
ls -dt /opt/opsbox-kit-* 2>/dev/null | tail -n +6 | while read -r old; do
  case "$old" in /opt/opsbox-kit-?*) sudo rm -rf "${old:?}" ;; esac
done
