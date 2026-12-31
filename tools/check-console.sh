#!/usr/bin/env bash
# Everything that must hold before the console is shipped (tools/ship-console.sh runs this first).
# Checks HEAD as committed: kit syntax, the queue/agent-reading logic, chat windows on a scratch tmux
# server, the app's sign-in, console, upload, outbox and single sign-on paths in a freshly built image,
# and the page in a real browser at phone size. Needs git, tmux, python3 and docker; no settings file.
#   tools/check-console.sh            all of it
#   tools/check-console.sh --image    no checks: only the image, for a version that has passed them (docs/ADR/K018)
#   SKIP_BROWSER=1 tools/check-console.sh   without the browser check (no Playwright image to pull)
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
app="${OPSBOX_OPS_APP:-ops}"
D() { if [ "$(id -u)" = 0 ] || docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
tmp="$(mktemp -d)"; trap 'rm -rf "${tmp:?}"' EXIT
at=$(git -C "$repo" rev-parse HEAD)   # what is checked, whatever is committed while this runs
git -C "$repo" archive "$at" | tar -x -C "$tmp"
sha=$(git -C "$repo" rev-parse --short=7 "$at")
build_image() {
  echo "$sha" > "$tmp/console/app/build_sha.txt"
  mkdir -p "$tmp/console/notices" && cp "$tmp/THIRD-PARTY.md" "$tmp/console/notices/" && cp -R "$tmp/licenses" "$tmp/console/notices/"
  D build -q -t "$app:$sha" "$tmp/console" >/dev/null
}
if [ "${1:-}" = --image ]; then build_image; echo "image $app:$sha is built"; exit 0; fi
echo "==> the files made from the upstream console are as they were made (KIT-SOURCE)"
n=0
while read -r sum f; do
  [ "$(sha256sum < "$tmp/$f" 2>/dev/null | cut -d' ' -f1)" = "$sum" ] || { echo "FAIL: $f was edited here. It is made upstream (see KIT-SOURCE): change it there, or say in docs/ADR why this kit now owns it and take it out of KIT-SOURCE."; exit 1; }
  n=$((n + 1))
done < <(awk 'NF==2 && length($1)==64' "$tmp/KIT-SOURCE")
[ "$n" -gt 20 ] || { echo "FAIL: KIT-SOURCE lists $n files"; exit 1; }
echo "   $n files, from upstream commit $(awk '/^commit /{print $2}' "$tmp/KIT-SOURCE")"
echo "==> kit syntax"
for f in "$tmp"/kit/*.sh "$tmp"/install/*.sh "$tmp"/bin/* "$tmp"/tools/*.sh; do bash -n "$f"; done
for f in "$tmp"/kit/*.py; do python3 -m py_compile "$f"; done
echo "==> what the kit carries and installs is what THIRD-PARTY.md names, with each licence's text (docs/ADR/K011)"
python3 -I "$tmp/tools/check_third_party.py" "$tmp"
bash "$tmp/tools/test_third_party.sh" "$tmp/tools/check_third_party.py" "$tmp"
echo "==> the Claude Code checksum check, on a stand-in binary (docs/ADR/K011)"
bash "$tmp/tools/test_claude_verify.sh" "$tmp/bin/opsbox-claude-verify"
echo "==> one model for everything (docs/ADR/0005)"
for v in CC_MODEL ANTHROPIC_SMALL_FAST_MODEL ANTHROPIC_DEFAULT_HAIKU_MODEL ANTHROPIC_DEFAULT_SONNET_MODEL \
         ANTHROPIC_DEFAULT_OPUS_MODEL CLAUDE_CODE_SUBAGENT_MODEL; do
  grep -q "$v=\$MODEL" "$tmp/kit/bringup.sh" || { echo "FAIL: bringup.sh does not set $v from OPSBOX_MODEL"; exit 1; }
done
grep -q 'disallowedTools' "$tmp/kit/claude-launch.sh" || { echo "FAIL: launcher no longer turns off the dialog tools"; exit 1; }
echo "==> what the kit must keep (docs/ADR/0009): a merge that drops one of these fails here"
b="$tmp/kit/bringup.sh"
for f in claude-launch.sh tmux-backbone.sh term_server.py console_api.py webpush.py tool-log.py git-hook.sh console-firewall.sh storage-gate.sh log-files.sh; do
  grep -q "for f in .*$f.*; do install" "$b" || { echo "FAIL: bringup.sh does not install $f"; exit 1; }
done
# The box's watch, tidy, guard, nudge and spare sign-in (docs/ADR/K008).
for f in login-switch.sh claude-relay.py box-health.sh box-tidy.sh; do
  grep -q "for f in .*$f.*; do install" "$b" || { echo "FAIL: bringup.sh does not install $f"; exit 1; }
done
grep -q 'enable -q --now opsbox-box-health.timer opsbox-box-tidy.timer' "$b" && grep -q 'kernel.panic = 10' "$b" && grep -q 'CONSOLE_LOGIN_SWITCH=sudo -n' "$b" \
  || { echo "FAIL: bringup.sh does not start the box's watch and tidy, restart on a panic, or name the sign-in switcher"; exit 1; }
# The relay to Claude (docs/ADR/K013): it holds the sign-in, so its port is the agent's alone, it is up
# before the backbone, and it is never in the backbone's own text.
grep -q 'claude-relay.py $RELAY_PORT /etc/opsbox/claude.env $CTRL/live/model-override $CTRL/console-model' "$b" && grep -q 'enable -q opsbox-claude-relay.service' "$b" \
  && grep -q '"$CTRL/relay-port"' "$b" && grep -q '> "$CTRL/console-model"' "$b" || { echo "FAIL: bringup.sh does not start the relay, or does not tell the launcher its port and the console's model"; exit 1; }
grep -q '^ExecStartPre=.*CONSOLE_FW_CHAIN=OPSBOXRELAY .*CONSOLE_FW_WWW= CONSOLE_FW_SERVE=root .*console-firewall.sh $RELAY_PORT $RELAY_PORT $U' "$b" || { echo "FAIL: another account could use the operator's Claude sign-in through the relay"; exit 1; }
# The relay for the other two (docs/ADR/K021): the same, and it takes a sign-in over only when all else is done.
grep -q '^ExecStartPre=.*CONSOLE_FW_CHAIN=OPSBOXAGENT .*CONSOLE_FW_WWW= CONSOLE_FW_SERVE=root .*console-firewall.sh $AGENT_RELAY_PORT $AGENT_RELAY_PORT $U' "$b" || { echo "FAIL: another account could use the operator's Gemini or ChatGPT sign-in through the relay"; exit 1; }
[ "$(tail -5 "$b" | grep -c 'agent-relay.py hold "$AI"')" = 1 ] || { echo "FAIL: bringup.sh does not take the sign-in over as its last step"; exit 1; }
# A short name the CLI takes ("opus") would be refused by Claude's API in every chat once the relay writes it.
fm() { CONF=opsbox.env bash -c "$(sed -n '/^full_model() {/,/^}/p' "$b")"$'\nfull_model "$@"' _ OPSBOX_MODEL "$1" 2>/dev/null || echo refused; }
[ "$(fm opus) $(fm claude-fable-5-2) $(fm opusplan) $(fm 'claude-opus-5-6[1m]') [$(fm '')]" = "claude-opus-5-6 claude-fable-5-2 refused refused []" ] \
  && grep -q '^MODEL="$(full_model OPSBOX_MODEL' "$b" || { echo "FAIL: bringup.sh lets a model name reach the relay that Claude's API does not take"; exit 1; }
python3 "$tmp/tools/test_claude_relay.py" "$tmp/kit/claude-relay.py"
python3 "$tmp/tools/test_operator_guard.py" "$tmp/kit/operator-guard.py"
python3 "$tmp/tools/test_step_nudge.py" "$tmp/kit/step-nudge.py"
# The guard as this kit sets it: its own tmux unit is kept, and the agent's settings are its own.
gk() { printf '%s' "$1" | env OPERATOR_GUARD_UNIT=opsbox-tmux OPERATOR_GUARD_SETTINGS=0 OPERATOR_GUARD_KEEP= python3 "$tmp/kit/operator-guard.py"; }
gk '{"tool_name": "Bash", "tool_input": {"command": "sudo systemctl stop opsbox-tmux"}}' | grep -q '"deny"' || { echo "FAIL: the kit's guard lets the console's tmux unit be stopped"; exit 1; }
[ -z "$(gk '{"tool_name": "Write", "tool_input": {"file_path": "~/.claude/settings.json", "content": "{}"}}')" ] || { echo "FAIL: the kit's guard refuses the agent its own settings, where no hook lives"; exit 1; }
grep -q 'OPERATOR_GUARD_UNIT=opsbox-tmux OPERATOR_GUARD_SETTINGS=0' "$b" || { echo "FAIL: bringup.sh does not tell the guard this kit's names"; exit 1; }
grep -q 'ship.sh /usr/local/bin/ship' "$b" && grep -q 'chatwork.sh /usr/local/bin/chatwork' "$b" || { echo "FAIL: bringup.sh does not install ship and chatwork"; exit 1; }
grep -q '^OOMPolicy=continue' "$b" || { echo "FAIL: an out-of-memory kill would stop every chat (OOMPolicy=continue is gone)"; exit 1; }
grep -q 'backbone_sig' "$b" || { echo "FAIL: bringup.sh would restart the backbone for a memory-limit change"; exit 1; }
grep -q 'export CONSOLE_CHAT=' "$tmp/kit/claude-launch.sh" || { echo "FAIL: the launcher no longer tells a chat which chat it is"; exit 1; }
if grep -n '^    ensure_session()$' "$tmp/kit/term_server.py"; then echo "FAIL: termd would start the tmux server itself"; exit 1; fi
echo "==> what the kit and the sign-in must keep (docs/ADR/0010)"
grep -q 'bash log-files.sh "$U" "$LOGDIR"' "$b" && grep -q 'chattr +a "$f"' "$tmp/kit/log-files.sh" || { echo "FAIL: the action log would not be append-only"; exit 1; }
grep -q 'chmod 660 "$f"' "$tmp/kit/log-files.sh" || { echo "FAIL: the action log would be readable by every account"; exit 1; }
grep -q 'storage-gate.sh" --check' "$b" || { echo "FAIL: bring-up no longer proves the apps' data folders are closed to other accounts"; exit 1; }
grep -q 'Requires=opsbox-firewall.service' "$b" || { echo "FAIL: the console's services would start without the rule that closes their ports"; exit 1; }
grep -q 'console-firewall.sh $TERM_PORT $API_PORT' "$b" || { echo "FAIL: the console ports would not be closed to other accounts"; exit 1; }
grep -q 'second.is_on(user)' "$tmp/console/studio/views.py" || { echo "FAIL: the sign-in no longer asks for the second step"; exit 1; }
if grep -q 'django.contrib.admin' "$tmp/console/project_site/settings.py"; then echo "FAIL: the Django admin would add a second sign-in form"; exit 1; fi
grep -q 'OwnPagesOnlyMiddleware' "$tmp/console/project_site/settings.py" || { echo "FAIL: pages would be served without HSTS and a content policy"; exit 1; }
echo "==> what keeps chats going must stay"
grep -q 'reconcile(born)' "$tmp/kit/console_api.py" || { echo "FAIL: after a restart, chats would come back only when the page is closed"; exit 1; }
grep -q 'model-override' "$tmp/kit/claude-launch.sh" && grep -q 'CONSOLE_FALLBACK_MODEL=' "$b" || { echo "FAIL: a chat out of usage could no longer carry on with another model"; exit 1; }
grep -q 'CONSOLE_ASK_WAIT=' "$b" || { echo "FAIL: a question nobody answers would hold its chat for good"; exit 1; }
grep -q "for f in .*login-apply.sh.*; do install" "$b" && grep -q 'opsbox-login.path' "$b" || { echo "FAIL: a changed sign-in to Claude would no longer reach the console by itself"; exit 1; }
grep -q 'CONSOLE_SIGNOUT_MARK=' "$b" || { echo "FAIL: signing out every device would leave open terminals and notifications behind"; exit 1; }
if { sed -n '/^common="/,/^RestartSec=[0-9]*"$/p' "$b"; sed -n '/opsbox-tmux.service <<UNIT/,/^UNIT$/p' "$b"; } | grep -n 'SIGNOUT_MARK\|ASK_WAIT\|NTFY'; then echo "FAIL: a setting of the two services was put in the text the backbone's unit shares: installing it would end every conversation"; exit 1; fi
echo "==> what the security review closed must stay closed (docs/SECURITY.md)"
[ "$(grep -c 'proxy_set_header Cookie "";' "$b")" = 2 ] || { echo "FAIL: nginx would pass the operator's session cookie to the two host services again"; exit 1; }
grep -q 'REQUIRE_SECOND_STEP", "1")' "$tmp/console/project_site/settings.py" || { echo "FAIL: a fresh console would open on a password alone"; exit 1; }
grep -q 'install -o root -g root -m 755 key-store.py /usr/local/bin/opsbox-key' "$b" && grep -q 'install -d -o root -g root -m 700 /etc/console-keys' "$b" \
  && grep -q 'install -d -o root -g root -m 700 "$KEYS/in" "$KEYS/tmp"' "$b" && grep -q 'DirectoryNotEmpty=$KEYS/in' "$b" && grep -q 'enable -q --now opsbox-keys.path' "$b" \
  || { echo "FAIL: the Keys page would leave keys where nothing takes them in, or where more than root can read"; exit 1; }
for f in bin/opsbox-site-capture bin/opsbox-site-compare bin/opsbox-shot; do
  grep -q -- '--user 65534:65534 --cap-drop ALL --security-opt no-new-privileges' "$tmp/$f" || { echo "FAIL: $f would run its browser as root again"; exit 1; }
  if grep -n 'D run' "$tmp/$f" | grep -q -- '--network host'; then echo "FAIL: $f would always put its browser on the box's own network"; exit 1; fi
done
if grep -n 'CLAUDE_CODE_OAUTH_TOKEN="\$' "$tmp"/bin/* "$tmp"/install/*.sh | grep -v '^\S*:[0-9]*:\s*#'; then echo "FAIL: the Claude token would be on a command line, where every account can read it"; exit 1; fi
bash "$tmp/tools/test_update.sh" "$tmp/bin/opsbox-update"
bash "$tmp/tools/test_updates_key.sh" "$tmp/install/updates-key.sh"
bash "$tmp/tools/test_backup.sh" "$tmp/bin/opsbox-backup"
grep -q '/etc/claude-code/managed-settings.json' "$b" && grep -q 'env -u OPS_TOOL_LOG -u OPS_TOOL_LOG_DIR /usr/bin/python3 /usr/local/lib/opsbox/tool-log.py' "$b" \
  || { echo "FAIL: the action log's hook would be back in a file the agent's own account can change"; exit 1; }
[ -s "$tmp/install/release-signers" ] && grep -q 'install/release-signers" /etc/opsbox/release-signers' "$tmp/install/40-console.sh" && grep -q 'opsbox-signers" newest' "$tmp/bin/opsbox-update" && grep -q 'verify-tag' "$tmp/bin/opsbox-signers" \
  || { echo "FAIL: an update would take whatever was pushed upstream, signed or not"; exit 1; }
grep -q 'sudo bash "$dir/bin/opsbox-signers" adopt "$repo"' "$tmp/tools/ship-console.sh" || { echo "FAIL: a box would go on trusting a key its makers have put away, and refuse the one that took its place"; exit 1; }
grep -q 'outbox.sh /usr/local/bin/outbox' "$b" && grep -q 'OUTBOX_DIR=%s' "$b" || { echo "FAIL: bringup.sh does not install outbox, or does not say where the outbox is"; exit 1; }
bash "$tmp/tools/test_outbox.sh" "$tmp/kit/outbox.sh"
grep -q 'CONSOLE_FW_SERVE=$U' "$b" || { echo "FAIL: another account could answer on the console's ports while a service restarts"; exit 1; }
grep -q 'Environment=CONSOLE_HOSTS=$HOST' "$b" || { echo "FAIL: the control service would answer under any name a web page gave this machine"; exit 1; }
grep -q 'studio.passwords.EndSignInsOnChange' "$tmp/console/project_site/settings.py" || { echo "FAIL: a changed password would leave the old sign-ins open"; exit 1; }
grep -q 'install -o root -g root -m 755 box-state.py /usr/local/bin/opsbox-box' "$b" && grep -q 'install -d -o root -g root -m 700 "$BOX/in" "$BOX/tmp"' "$b" \
  && grep -q 'enable -q --now opsbox-box.path opsbox-box.timer' "$b" \
  || { echo "FAIL: the Your box page would show nothing, or leave what it asks for where nothing takes it in"; exit 1; }
grep -q 'Upholds=opsbox-termd.service opsbox-api.service' "$b" || { echo "FAIL: one failed run of the firewall unit at boot would leave the console down"; exit 1; }
grep -q 'git archive HEAD kit bin template install' "$tmp/tools/ship-console.sh" && grep -q 'cp -r ../install /usr/local/share/opsbox/install' "$b" || { echo "FAIL: an update would leave the box with the setup scripts it was first installed with (opsbox-setup)"; exit 1; }
grep -q 'opsbox-tmux' "$b" && grep -q '50-opsbox-backbone.conf' "$b" || { echo "FAIL: a package upgrade could restart the backbone and end every chat"; exit 1; }
echo "==> every download by its own sha256, and a browser under 90 days old (docs/ADR/K010)"
bash "$tmp/tools/test_pins.sh" "$tmp"
echo "==> the place finder, on computers this one is not (docs/ADR/K015)"
bash "$tmp/tools/test_place.sh" "$tmp"
echo "==> the screen fixtures were captured from the Claude Code this kit pins (docs/ADR/0006)"
pin=$(awk '$1 == "claude-code" { print $2; exit }' "$tmp/install/pins.lock")
[ -n "$pin" ] && ls "$tmp"/tools/fixtures/claude-"$pin"-* >/dev/null 2>&1 || { echo "FAIL: install/pins.lock pins Claude Code ${pin:-(none)} and tools/fixtures has no screens from it"; exit 1; }
[ -f "$tmp/tools/fixtures/claude-$pin-helpers-working.txt" ] || { echo "FAIL: tools/fixtures has no screen of Claude Code $pin at work with helper agents listed under its mode line (docs/ADR/0017). Start six helpers in a scratch chat, save 'tmux capture-pane -p' as tools/fixtures/claude-$pin-helpers-working.txt and point tools/test_console_queue.py at it."; exit 1; }
have=$("${CLAUDE_BIN:-claude}" --version 2>/dev/null | awk '{print $1}' || true)
if [ -n "$have" ]; then
  ls "$tmp"/tools/fixtures/claude-"$have"-* >/dev/null 2>&1 || { echo "FAIL: Claude Code here is $have and tools/fixtures has no screens from it. Capture its approval dialog as tools/fixtures/claude-$have-bash-approval.txt (tools/probe-claude.sh) and run the window tests against it before shipping."; exit 1; }
fi
echo "==> the action log hook and the commit check (docs/ADR/0010)"
python3 "$tmp/tools/test_console_hooks.py" "$tmp/kit/tool-log.py" "$tmp/kit/git-hook.sh"
if sudo -n true 2>/dev/null && command -v iptables >/dev/null 2>&1; then
  echo "==> the console's firewall rule, installed twice on scratch ports (docs/ADR/0010)"
  bash "$tmp/tools/test_console_firewall.sh" "$tmp/kit/console-firewall.sh"
  echo "==> app data folders close to other accounts, on a scratch tree"
  bash "$tmp/tools/test_storage_gate.sh" "$tmp/kit/storage-gate.sh"
  echo "==> the action log's monthly files"
  bash "$tmp/tools/test_log_files.sh" "$tmp/kit/log-files.sh" "$tmp/kit/tool-log.py"
  echo "==> a changed sign-in to Claude reaches the backbone without restarting it"
  bash "$tmp/tools/test_login_apply.sh" "$tmp/kit/login-apply.sh"
  echo "==> keys the operator gives the box: root's alone, used without being seen (docs/ADR/0028)"
  bash "$tmp/tools/test_key_store.sh" "$tmp/kit/key-store.py"
  echo "==> the Your box page's watcher: what it finds, what it takes, what it refuses (docs/ADR/0034)"
  bash "$tmp/tools/test_box_state.sh" "$tmp/kit/box-state.py"
else
  echo "==> the console's firewall rule: SKIPPED (needs sudo and iptables)"
fi
echo "==> Claude, Gemini or ChatGPT: one list of facts, the same log and guard, a brief for each (docs/ADR/K017)"
bash "$tmp/tools/test_agent_hook.sh"
for a in claude gemini chatgpt; do
  ( . "$tmp/kit/agents.sh"; agent_facts "$a" && [ "$(agent_model OPSBOX_MODEL "$AI_MODEL")" = "$AI_MODEL" ] && [ "$(agent_model OPSBOX_FALLBACK_MODEL "$AI_SPARE")" = "$AI_SPARE" ] \
      && [ -z "$(agent_model OPSBOX_MODEL llama-4 2>/dev/null)" ] && awk -v n="$AI_PIN" '$1 == n || index($1, n "-") == 1 { f = 1 } END { exit !f }' "$tmp/install/pins.lock" ) \
    || { echo "FAIL: kit/agents.sh does not hold together for $a (its own models, its pin)"; exit 1; }
  grep -q "^    $a) label=" "$tmp/install/start.sh" || { echo "FAIL: install/start.sh does not offer $a"; exit 1; }
done
# (their own programs, run for real against stand-in servers: tools/check-agents.sh, by hand when a pin moves)
grep -q 'AI_BRIDGE' "$b" && grep -q 'agent-hook.py --file' "$b" || { echo "FAIL: bringup.sh does not put Gemini or ChatGPT behind the bridge, or leaves their steps out of the log"; exit 1; }
echo "==> the brief fills in"
sed -e 's|@@[A-Z_]*@@|x|g' "$tmp/kit/operator-CLAUDE.md.tmpl" | grep -q '^@BOX.md$' || { echo "FAIL: the brief no longer imports BOX.md"; exit 1; }
for ph in $(grep -o '@@[A-Z_]*@@' "$tmp/kit/operator-CLAUDE.md.tmpl" | sort -u); do
  grep -q -- "-e \"s|$ph|" "$tmp/kit/bringup.sh" || { echo "FAIL: bringup.sh does not fill $ph in the brief"; exit 1; }
done
echo "==> queue and agent reading"
python3 "$tmp/tools/test_console_queue.py" "$tmp/kit/console_api.py"
python3 "$tmp/tools/test_console_chats.py" "$tmp/kit/console_api.py"
echo "==> one window per chat, on a scratch tmux server (docs/ADR/0006)"
python3 "$tmp/tools/test_console_windows.py" "$tmp/kit/console_api.py" "$tmp/kit/claude-launch.sh"
echo "==> only a release its makers signed is shipped without these checks (docs/ADR/K018)"
bash "$tmp/tools/test_signed_ship.sh" "$tmp/tools/ship-console.sh"
echo "==> ship pipeline and per-chat working copies"
bash "$tmp/tools/test_ship.sh" "$tmp/kit"
echo "==> app image: sign-in, console, upload, outbox, single sign-on"
build_image
# With COOKIE_PREFIX=__Host-, as a box whose console takes cookies no neighbour can set (docs/ADR/K012).
D run --rm -e SECRET_KEY=check -e DEBUG=0 -e APP_HOST=ops.check.test -e ALLOWED_HOSTS='*' -e REQUIRE_SECOND_STEP=0 -e COOKIE_PREFIX=__Host- \
  -e SSO_TARGETS=shop=https://shop.check.test/sso/ -w /app -v "$repo/tools/check_console_app.py:/check.py:ro" \
  "$app:$sha" sh -c 'PYTHONPATH=/app python /check.py'
echo "==> the notices and licence texts, served to anyone from the image (docs/ADR/K011)"
D run --rm -e SECRET_KEY=check -e DEBUG=0 -e APP_HOST=ops.check.test -e ALLOWED_HOSTS='*' -e REQUIRE_SECOND_STEP=0 \
  -w /app -v "$tmp/tools/check_notices.py:/check.py:ro" "$app:$sha" sh -c 'PYTHONPATH=/app python /check.py'
if [ "${SKIP_BROWSER:-0}" = 1 ]; then
  echo "==> console page in a browser: SKIPPED (SKIP_BROWSER=1)"
else
  echo "==> console page in a browser at phone size"
  CONSOLE_CHECK_SIGNIN=1 CONSOLE_MENU_ROWS=boxrow,files,secondstep,keys,notices,signout "$repo/tools/check_console_page.sh" "$app:$sha"
  echo "==> the Files page, run for real and driven in a browser (docs/ADR/0037)"
  "$repo/tools/check_files_page.sh" "$app:$sha"
  echo "==> two boxes under one parent domain: the console takes none of a neighbour's cookies or forms (docs/ADR/K012)"
  APP_HOST=ops.check.test "$repo/tools/check_two_boxes.sh" "$app:$sha"
  echo "==> an existing site is taken down, and a rebuild is held against it (docs/SITES.md)"
  bash "$tmp/tools/test_site_tools.sh" "$tmp/bin/opsbox-site-capture" "$tmp/bin/opsbox-site-compare"
fi
echo "==> the app template: it builds, its tests pass, it carries its stamp, and the operator arrives signed in (opsbox-try)"
bash "$tmp/tools/test_template.sh" "$tmp/template/app" "$tmp/bin/opsbox-try"
echo "==> what an app leaves for the operator's phone is passed on once, and only what is a note (opsbox-notify)"
bash "$tmp/tools/test_notify.sh" "$tmp/bin/opsbox-notify"
echo "==> the watcher: the shipped build is OK, another is wrong, and an app being shipped is left alone (opsbox-canary)"
bash "$tmp/tools/test_canary.sh" "$tmp/bin/opsbox-canary"
# A release asks for this line (all of the checks, on just these files): what every box runs as it installs
# must have passed before the kit is published.
if [ "${SKIP_BROWSER:-0}" != 1 ]; then
  seen="${XDG_STATE_HOME:-$HOME/.local/state}/opsbox-checked"
  mkdir -p "$(dirname "$seen")"; git -C "$repo" rev-parse "$at^{tree}" >> "$seen"
fi
echo "checks passed for $sha (image $app:$sha is built)"
