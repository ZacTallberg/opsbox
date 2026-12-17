#!/usr/bin/env bash
# Everything that must hold before the console is shipped (tools/ship-console.sh runs this first).
# Checks HEAD as committed: kit syntax, the queue/agent-reading logic, chat windows on a scratch tmux
# server, the app's sign-in, console, upload, outbox and single sign-on paths in a freshly built image,
# and the page in a real browser at phone size. Needs git, tmux, python3 and docker; no settings file.
#   tools/check-console.sh            all of it
#   SKIP_BROWSER=1 tools/check-console.sh   without the browser check (no Playwright image to pull)
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
app="${OPSBOX_OPS_APP:-ops}"
D() { if [ "$(id -u)" = 0 ] || docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
tmp="$(mktemp -d)"; trap 'rm -rf "${tmp:?}"' EXIT
git -C "$repo" archive HEAD | tar -x -C "$tmp"
echo "==> kit syntax"
for f in "$tmp"/kit/*.sh "$tmp"/install/*.sh "$tmp"/bin/* "$tmp"/tools/*.sh; do bash -n "$f"; done
for f in "$tmp"/kit/*.py; do python3 -m py_compile "$f"; done
echo "==> one model for everything (docs/ADR/0005)"
for v in CC_MODEL ANTHROPIC_SMALL_FAST_MODEL ANTHROPIC_DEFAULT_HAIKU_MODEL ANTHROPIC_DEFAULT_SONNET_MODEL \
         ANTHROPIC_DEFAULT_OPUS_MODEL CLAUDE_CODE_SUBAGENT_MODEL; do
  grep -q "$v=\$MODEL" "$tmp/kit/bringup.sh" || { echo "FAIL: bringup.sh does not set $v from OPSBOX_MODEL"; exit 1; }
done
grep -q 'disallowedTools' "$tmp/kit/claude-launch.sh" || { echo "FAIL: launcher no longer turns off the dialog tools"; exit 1; }
echo "==> what the kit must keep (docs/ADR/0009): a merge that drops one of these fails here"
b="$tmp/kit/bringup.sh"
for f in claude-launch.sh tmux-backbone.sh term_server.py console_api.py webpush.py tool-log.py git-hook.sh console-firewall.sh; do
  grep -q "for f in .*$f.*; do install" "$b" || { echo "FAIL: bringup.sh does not install $f"; exit 1; }
done
grep -q 'ship.sh /usr/local/bin/ship' "$b" && grep -q 'chatwork.sh /usr/local/bin/chatwork' "$b" || { echo "FAIL: bringup.sh does not install ship and chatwork"; exit 1; }
grep -q '^OOMPolicy=continue' "$b" || { echo "FAIL: an out-of-memory kill would stop every chat (OOMPolicy=continue is gone)"; exit 1; }
grep -q 'backbone_sig' "$b" || { echo "FAIL: bringup.sh would restart the backbone for a memory-limit change"; exit 1; }
grep -q 'export CONSOLE_CHAT=' "$tmp/kit/claude-launch.sh" || { echo "FAIL: the launcher no longer tells a chat which chat it is"; exit 1; }
if grep -n '^    ensure_session()$' "$tmp/kit/term_server.py"; then echo "FAIL: termd would start the tmux server itself"; exit 1; fi
echo "==> what the kit and the sign-in must keep (docs/ADR/0010)"
grep -q 'chattr +a "$ALOG"' "$b" || { echo "FAIL: the action log would not be append-only"; exit 1; }
grep -q 'console-firewall.sh $TERM_PORT $API_PORT' "$b" || { echo "FAIL: the console ports would not be closed to other accounts"; exit 1; }
grep -q 'second.is_on(user)' "$tmp/console/studio/views.py" || { echo "FAIL: the sign-in no longer asks for the second step"; exit 1; }
if grep -q 'django.contrib.admin' "$tmp/console/project_site/settings.py"; then echo "FAIL: the Django admin would add a second sign-in form"; exit 1; fi
if grep -n 'previewtoggle\|tabvers\|versionlist' "$tmp/console/studio/templates/studio/console.html"; then echo "FAIL: the site-studio preview or versions controls are on the operator's page"; exit 1; fi
echo "==> the screen fixtures were captured from the Claude Code this kit pins (docs/ADR/0006)"
pin=$(grep '^OPSBOX_CLAUDE_VERSION=' "$tmp/install/opsbox.env.example" | cut -d= -f2)
ls "$tmp"/tools/fixtures/claude-"$pin"-* >/dev/null 2>&1 || { echo "FAIL: install/opsbox.env.example pins Claude Code $pin and tools/fixtures has no screens from it"; exit 1; }
have=$("${CLAUDE_BIN:-claude}" --version 2>/dev/null | awk '{print $1}' || true)
if [ -n "$have" ]; then
  ls "$tmp"/tools/fixtures/claude-"$have"-* >/dev/null 2>&1 || { echo "FAIL: Claude Code here is $have and tools/fixtures has no screens from it. Capture its approval dialog as tools/fixtures/claude-$have-bash-approval.txt (tools/probe-claude.sh) and run the window tests against it before shipping."; exit 1; }
fi
echo "==> the action log hook and the commit check (docs/ADR/0010)"
python3 "$tmp/tools/test_console_hooks.py" "$tmp/kit/tool-log.py" "$tmp/kit/git-hook.sh"
if sudo -n true 2>/dev/null && command -v iptables >/dev/null 2>&1; then
  echo "==> the console's firewall rule, installed twice on scratch ports (docs/ADR/0010)"
  bash "$tmp/tools/test_console_firewall.sh" "$tmp/kit/console-firewall.sh"
else
  echo "==> the console's firewall rule: SKIPPED (needs sudo and iptables)"
fi
echo "==> the brief fills in"
sed -e 's|@@[A-Z_]*@@|x|g' "$tmp/kit/operator-CLAUDE.md.tmpl" | grep -q '^@BOX.md$' || { echo "FAIL: the brief no longer imports BOX.md"; exit 1; }
for ph in $(grep -o '@@[A-Z_]*@@' "$tmp/kit/operator-CLAUDE.md.tmpl" | sort -u); do
  grep -q -- "-e \"s|$ph|" "$tmp/kit/bringup.sh" || { echo "FAIL: bringup.sh does not fill $ph in the brief"; exit 1; }
done
echo "==> queue and agent reading"
python3 "$tmp/tools/test_console_queue.py" "$tmp/kit/console_api.py"
echo "==> one window per chat, on a scratch tmux server (docs/ADR/0006)"
python3 "$tmp/tools/test_console_windows.py" "$tmp/kit/console_api.py" "$tmp/kit/claude-launch.sh"
echo "==> ship pipeline and per-chat working copies"
bash "$tmp/tools/test_ship.sh" "$tmp/kit"
echo "==> app image: sign-in, console, upload, outbox, single sign-on"
sha=$(git -C "$repo" rev-parse --short=7 HEAD)
echo "$sha" > "$tmp/console/app/build_sha.txt"
D build -q -t "$app:$sha" "$tmp/console" >/dev/null
D run --rm -e SECRET_KEY=check -e DEBUG=0 -e APP_HOST=ops.check.test -e ALLOWED_HOSTS='*' \
  -e SSO_TARGETS=shop=https://shop.check.test/sso/ -w /app -v "$repo/tools/check_console_app.py:/check.py:ro" \
  "$app:$sha" sh -c 'PYTHONPATH=/app python /check.py'
if [ "${SKIP_BROWSER:-0}" = 1 ]; then
  echo "==> console page in a browser: SKIPPED (SKIP_BROWSER=1)"
else
  echo "==> console page in a browser at phone size"
  "$repo/tools/check_console_page.sh" "$app:$sha"
fi
echo "checks passed for $sha (image $app:$sha is built)"
