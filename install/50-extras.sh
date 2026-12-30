#!/usr/bin/env bash
# Step 5: what keeps the box honest when nobody is watching. Safe to run again.
#   the canary    every 15 minutes, checks that each deployed app still serves the build that was shipped
#   the backup    nightly, when OPSBOX_BACKUP_DEST is set in /etc/opsbox/opsbox.env
#   notifications optional: /etc/opsbox/ntfy.env (docs/RUNBOOK.md, "Notifications")
#   the browser   optional: --browser makes the image opsbox-shot and the console page check use (about 4 GB):
#                 Microsoft's Playwright image by its pinned digest (install/browser.Dockerfile, docs/ADR/K010)
#   --image       the browser only, with no settings yet: for a machine image (10-base.sh --image)
. "$(dirname "$0")/lib.sh"
need_root
BROWSER=0 IMAGE=0
for a in "$@"; do
  case "$a" in --browser) BROWSER=1 ;; --image) IMAGE=1 ;; *) die "unknown option $a" ;; esac
done

if [ "$IMAGE" = 1 ]; then
  say "canary, backup and notifications: not yet (--image); run this again on each machine made from the image"
else
load_conf

say "canary: /etc/cron.d/opsbox-canary"
cat > /etc/cron.d/opsbox-canary <<'CRON'
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
4,19,34,49 * * * * root /usr/local/bin/opsbox-canary >/dev/null 2>&1
CRON

if [ -n "${OPSBOX_BACKUP_DEST:-}" ]; then
  say "backup: nightly at 03:40 to $OPSBOX_BACKUP_DEST (keeps ${OPSBOX_BACKUP_KEEP:-30} nights)"
  cat > /etc/cron.d/opsbox-backup <<'CRON'
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
40 3 * * * root /usr/local/bin/opsbox-backup >> /var/log/opsbox-backup.log 2>&1
CRON
else
  say "backup: OFF (set OPSBOX_BACKUP_DEST in $CONF and run this again; until then app data exists in one place only)"
  rm -f /etc/cron.d/opsbox-backup
fi

if [ -s /etc/opsbox/ntfy.env ]; then
  chmod 640 /etc/opsbox/ntfy.env; chgrp "$AGENT" /etc/opsbox/ntfy.env 2>/dev/null || true
  say "notifications: /etc/opsbox/ntfy.env is set (the console and the canary use it)"
else
  say "notifications: off (optional; docs/RUNBOOK.md 'Notifications')"
fi
fi

if [ "$BROWSER" = 1 ]; then
  say "browser image for opsbox-shot and the page check"
  img=$(browser_image) || die "the browser image could not be made"
  note "$img: $(pin image-browser source) by its digest, Playwright $(pin image-browser version) by its sha256"
fi
say "extras done"
