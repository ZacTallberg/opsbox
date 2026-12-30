#!/usr/bin/env bash
# Step 4: the console. Puts this repository on the box as the agent's own (a bare mirror in /srv/git
# and a checkout under the agent's ~/work), creates the console's dokku app, builds and ships it with
# the same script the agent will use afterwards, and installs the host kit.
#
#   sudo install/40-console.sh              all of it; safe to run again
#   sudo install/40-console.sh password     HUMAN: set the operator's console password (asked at the terminal, hidden)
#
# SKIP_BROWSER=1 skips the real-browser page check during the first ship (it pulls a 2 GB image).
. "$(dirname "$0")/lib.sh"
need_root
load_conf
command -v dokku >/dev/null 2>&1 || die "dokku is not installed: install/10-base.sh"
command -v claude >/dev/null 2>&1 || die "the claude CLI is not installed: install/30-agent.sh install"
STORAGE=/var/lib/dokku/data/storage/$APP

if [ "${1:-}" = password ]; then
  dokku apps:exists "$APP" >/dev/null 2>&1 || die "the console is not installed yet"
  human "choose the console password for '$OPERATOR': 14 characters or more. It is the only thing between the internet and this agent."
  dokku run "$APP" python manage.py changepassword "$OPERATOR"
  exit 0
fi

say "agent account and host services (first pass: no web routes yet)"
kit=/opt/opsbox-kit-bootstrap
rm -rf "${kit:?}" && mkdir -p "$kit" && cp -r "$OPSBOX_REPO/kit" "$kit/kit" && chown -R root:root "$kit"
bash "$kit/kit/bringup.sh" 2>&1 | sed 's/^/    /' || die "the kit's bring-up failed: the lines above say where"

# Who may sign a release of this kit: put in place once, by this install, and never replaced by an
# update (an update is what it is there to check).
[ -s /etc/opsbox/release-signers ] || install -o root -g root -m 644 "$OPSBOX_REPO/install/release-signers" /etc/opsbox/release-signers
say "this repository becomes the agent's: /srv/git/opsbox.git and ~$AGENT/work/opsbox"
git config --system --get-all safe.directory 2>/dev/null | grep -qx "$OPSBOX_REPO" || git config --system --add safe.directory "$OPSBOX_REPO"
[ -d /srv/git/opsbox.git ] || opsbox-mirror opsbox >/dev/null
upstream=$(git -C "$OPSBOX_REPO" remote get-url origin 2>/dev/null || true)
[ -z "$(git -C "$OPSBOX_REPO" status --porcelain)" ] || warn "this checkout has uncommitted changes: only what is committed is installed"
git -C "$OPSBOX_REPO" push -q /srv/git/opsbox.git HEAD:refs/heads/main 2>/dev/null \
  || note "the mirror already has commits this checkout does not: leaving the mirror as it is"
git --git-dir=/srv/git/opsbox.git symbolic-ref HEAD refs/heads/main
chgrp -R gitops /srv/git/opsbox.git && chmod -R g+rwX /srv/git/opsbox.git
W=/home/$AGENT/work/opsbox
if [ ! -d "$W/.git" ]; then
  sudo -u "$AGENT" -H git clone -q /srv/git/opsbox.git "$W"
else
  sudo -u "$AGENT" -H git -C "$W" pull -q --ff-only || warn "$W could not fast-forward (the agent has local work there): left as it is"
fi
case "$upstream" in
  ""|/srv/git/*) ;;
  *) sudo -u "$AGENT" -H git -C "$W" remote get-url upstream >/dev/null 2>&1 || sudo -u "$AGENT" -H git -C "$W" remote add upstream "$upstream"
     note "upstream: $upstream (where improvements to the kit come from)" ;;
esac
# Cloned with an invitation's key (docs/ADR/K014): the key becomes the agent's, so updates are read with
# it too. The clone names the key it was made with, in its own settings.
invite=$(git -C "$OPSBOX_REPO" config --local --get opsbox.invitekey 2>/dev/null || true)
if [ -n "$invite" ] && [ -s "$invite" ]; then
  key="/home/$AGENT/.ssh/opsbox_release"
  # A newer invitation (the first one was taken back) replaces the key the agent has.
  if [ ! -s "$key" ] || { [ "$invite" -nt "$key" ] && ! cmp -s "$invite" "$key"; }; then
    install -o "$AGENT" -g "$AGENT" -m 600 "$invite" "$key"; rm -f "$key.pub"
  fi
  [ -s "$key.pub" ] || sudo -u "$AGENT" -H sh -c 'umask 077; ssh-keygen -y -P "" -f "$HOME/.ssh/opsbox_release" > "$HOME/.ssh/opsbox_release.pub"'
  sudo -u "$AGENT" -H bash "$W/install/updates-key.sh" | sed 's/^/    /' || warn "updates cannot be read with the invitation's key yet: sudo opsbox-setup updates key"
fi

say "dokku app '$APP' at https://$HOST"
dokku apps:exists "$APP" >/dev/null 2>&1 || dokku apps:create "$APP" >/dev/null
dokku domains:report "$APP" 2>/dev/null | grep -q "vhosts:.*\b$HOST\b" || dokku domains:set "$APP" "$HOST" >/dev/null 2>&1
dokku ports:report "$APP" 2>/dev/null | grep -q "Ports map:.*http:80:5000" || dokku ports:set "$APP" http:80:5000 >/dev/null 2>&1
if ! dokku storage:list "$APP" 2>/dev/null | grep -q ':/app/data'; then
  install -d -m 755 "$STORAGE"
  dokku storage:mount "$APP" "$STORAGE:/app/data" >/dev/null 2>&1
fi
cfg() { [ "$(dokku config:get "$APP" "$1" 2>/dev/null || true)" = "$2" ] || dokku config:set --no-restart "$APP" "$1=$2" >/dev/null; }
opsbox-app-secret "$APP" SECRET_KEY --random 32 --keep >/dev/null
cfg APP_HOST "$HOST"
cfg OPERATOR_USERNAME "$OPERATOR"
cfg CONSOLE_NAME "${OPSBOX_NAME:-Operator}"
cfg HOST_MEDIA_DIR "$STORAGE/media"
cfg TIME_ZONE "${OPSBOX_TIME_ZONE:-UTC}"
# The agent's own folders exist before the app's container first writes beside them.
bash "$kit/kit/bringup.sh" >/dev/null 2>&1 || true

say "build, check and ship the console app (the agent's own script; the first run builds images and takes a few minutes)"
sudo -u "$AGENT" -H env SKIP_BROWSER="${SKIP_BROWSER:-0}" "$W/tools/ship-console.sh" app 2>&1 | sed 's/^/    /'
[ "${PIPESTATUS[0]}" = 0 ] || die "the console app did not ship: the lines above say which check failed"

say "host kit, now with the web routes"
sudo -u "$AGENT" -H env SKIP_BROWSER=1 "$W/tools/ship-console.sh" kit 2>&1 | sed 's/^/    /'
[ "${PIPESTATUS[0]}" = 0 ] || die "the kit did not install: the lines above say why"
rm -rf "${kit:?}"

say "console installed"
if dokku run "$APP" python manage.py shell -c "from django.contrib.auth import get_user_model as g; import sys; sys.exit(0 if g().objects.get(username='$OPERATOR').has_usable_password() else 3)" >/dev/null 2>&1; then
  note "the operator '$OPERATOR' has a password"
else
  human "set the console password: sudo $OPSBOX_REPO/install/40-console.sh password   (docs/HUMAN-STEPS.md step 4)"
fi
note "then: opsbox-doctor"
