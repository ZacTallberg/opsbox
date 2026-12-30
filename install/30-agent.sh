#!/usr/bin/env bash
# Step 3: the agent. The claude CLI, and the link to a Claude subscription.
#
#   sudo install/30-agent.sh install     Node.js and the claude CLI at the versions pinned, with their sha256,
#                                        in install/pins.lock (needs no settings: a machine image runs it too)
#   sudo install/30-agent.sh token       HUMAN: store the long-lived token that `claude setup-token` printed.
#                                        Asked for at the terminal, hidden; never on the command line, never echoed.
#   sudo install/30-agent.sh another <name>   HUMAN: keep a second (third...) account's token as a spare: chats
#                                        move to it by themselves when the one in force runs out, and back
#   sudo install/30-agent.sh sign-ins    every sign-in kept, in order, and which is in force (no token shown)
#   sudo install/30-agent.sh previous    go back to the token that was in use before the last `token`
#   sudo install/30-agent.sh move-chats  restart idle open chats now, for a changed model (a changed token
#                                        reaches them by itself)
#   sudo install/30-agent.sh verify      one real request with that token and the configured model, as a
#                                        throwaway account; says exactly what the subscription answered
#
# The subscription link is a token, not a login on this box: a person runs `claude setup-token` on any
# machine with a browser (or here, pasting the link into a browser elsewhere), signs in with the account
# that has the Claude Pro/Max/Team subscription, and gets a token good for about a year. The console's
# services read it from /etc/opsbox/claude.env (root only). docs/HUMAN-STEPS.md step 3.
. "$(dirname "$0")/lib.sh"
need_root
cmd="${1:-}"
if [ "$cmd" != install ] || [ -e "$CONF" ]; then load_conf; fi
TOKFILE=/etc/opsbox/claude.env

# The sign-in is the one file $TOKFILE. The console follows a change to it by itself (a path unit runs
# kit/login-apply.sh): the tmux server that holds the conversations is given the new token without
# being restarted, the two services are restarted, and the control service moves each chat over once
# it is idle. Its answer is shown here. The token is never on a command line.
hand_over() {
  systemctl is-active -q opsbox-tmux.service 2>/dev/null || { note "the console services are not installed yet: they read the token when they are"; return 0; }
  if [ -f /etc/systemd/system/opsbox-login.service ]; then
    # The path unit has seen the file change already. Starting the same unit waits for that run,
    # or makes one more after it: never two at once.
    if systemctl start opsbox-login.service; then
      journalctl -u opsbox-login.service -o cat -n 8 --since "-2min" 2>/dev/null | grep '^login:' | sed 's/^/    /' || true
      note "new chats use this sign-in from now on. An idle chat moves to it within a minute, a chat at work when it finishes."
    else
      warn "the console did not take the new sign-in: sudo journalctl -u opsbox-login.service -n 20 says why"
    fi
    return 0
  fi
  # A kit from before the follower: hand the token over through a private file.
  local f; f=$(mktemp); chmod 600 "$f"
  sed -E 's/^CLAUDE_CODE_OAUTH_TOKEN=(.*)$/set-environment -g CLAUDE_CODE_OAUTH_TOKEN "\1"/' "$TOKFILE" > "$f"
  chown "$AGENT" "$f"
  sudo -u "$AGENT" tmux -L ops source-file "$f"; rm -f "${f:?}"
  systemctl restart opsbox-api.service
  note "new chats use this token from now on. Chats already open keep the one they started with:"
  note "sudo install/30-agent.sh move-chats restarts the idle ones (their conversations are resumed)."
}

case "$cmd" in
  install)
    # Each file is downloaded from the source pinned in install/pins.lock and checked against its sha256
    # before anything is unpacked (docs/ADR/K010). The claude version is the pin's alone.
    arch=$(dpkg --print-architecture)
    want=$(pin claude-code version)
    [ -z "${OPSBOX_CLAUDE_VERSION:-}" ] || [ "$OPSBOX_CLAUDE_VERSION" = "$want" ] \
      || warn "OPSBOX_CLAUDE_VERSION=$OPSBOX_CLAUDE_VERSION in $CONF is no longer read: the version is the one in install/pins.lock, $want"
    pin "node-$arch" >/dev/null && pin "claude-code-$arch" >/dev/null || die "Node.js and the claude CLI are pinned for amd64 and arm64; this machine is $arch"
    if ! command -v curl >/dev/null || ! command -v xz >/dev/null; then
      apt-get update -qq && DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -qq ca-certificates curl xz-utils >/dev/null
    fi
    work=$(mktemp -d); chmod 755 "$work"
    trap 'rm -rf "${work:?}"' EXIT
    # A Node.js already here is kept if it is at least the pinned one's major version (the CLI's own
    # package asks for 22 or later); otherwise the pinned one goes into /usr/local, ahead in PATH.
    need=$(pin "node-$arch" version | cut -d. -f1)
    major=$(node --version 2>/dev/null | sed 's/^v\([0-9]*\).*/\1/' || true)
    if [ -z "$major" ] || [ "$major" -lt "$need" ]; then
      say "Node.js $(pin "node-$arch") into /usr/local"
      fetch_pinned "node-$arch" "$work/node.tar.xz" || exit 1
      mkdir "$work/node"
      tar -xJf "$work/node.tar.xz" -C "$work/node" --strip-components=1 --no-same-owner
      cp -a "$work/node/bin" "$work/node/include" "$work/node/lib" "$work/node/share" /usr/local/
      hash -r
    fi
    note "node $(node --version) at $(command -v node)"
    have=$(/usr/bin/claude --version 2>/dev/null | awk '{print $1}' || true)
    if [ "$have" != "$want" ]; then
      say "claude CLI $want"
      fetch_pinned claude-code "$work/claude-code.tgz" || exit 1
      fetch_pinned "claude-code-$arch" "$work/claude-code-$arch.tgz" || exit 1
      chmod 644 "$work/claude-code.tgz" "$work/claude-code-$arch.tgz"
      # From the two files just checked and nothing else (--offline): the CLI, and beside it the package
      # holding its program for this machine, which the CLI's own install step links into place.
      # --prefix /usr keeps it at /usr/bin/claude, where the console's launcher looks.
      npm install -g --prefix /usr --offline --no-audit --no-fund --omit=optional \
        "$work/claude-code-$arch.tgz" "$work/claude-code.tgz" > "$work/npm.log" 2>&1 \
        || { tail -5 "$work/npm.log" >&2; die "npm could not install the claude CLI from its pinned files"; }
    fi
    note "claude $(/usr/bin/claude --version 2>&1 | head -1) at /usr/bin/claude"
    [ "$(/usr/bin/claude --version 2>/dev/null | awk '{print $1}')" = "$want" ] || die "/usr/bin/claude is not the pinned version $want"
    ;;
  token)
    install -d -o root -g root -m 755 /etc/opsbox
    if [ ! -t 0 ]; then tok=$(cat); else
      human "paste the token that \`claude setup-token\` printed (it starts with sk-ant-oat). It will not be shown."
      read -r -s -p "token: " tok; echo
    fi
    tok=$(printf '%s' "$tok" | tr -d ' \r\n\t')
    case "$tok" in sk-ant-oat*) ;; *) die "that is not a setup-token token (those start with sk-ant-oat). An API key (sk-ant-api...) is a different thing: docs/HUMAN-STEPS.md step 3" ;; esac
    umask 077
    # The token in use until now is kept beside the new one: going back is `30-agent.sh previous`.
    # (compared through a pipe: printf is the shell's own, so the token is on no command line.)
    if [ -s "$TOKFILE" ] && ! printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$tok" | cmp -s - "$TOKFILE"; then cp -p "$TOKFILE" "$TOKFILE.previous"; fi
    printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$tok" > "$TOKFILE"
    unset tok
    chown root:root "$TOKFILE"; chmod 600 "$TOKFILE"
    note "stored in $TOKFILE (root only)"
    hand_over
    ;;
  another|sign-ins)
    # More than one sign-in (docs/ADR/K008): kept by kit/login-switch.sh beside the one in force.
    sw="$(getent passwd "$AGENT" | cut -d: -f6)/claude-control/login-switch.sh"
    [ -x "$sw" ] || die "the console is not installed yet (install/40-console.sh): it is what keeps a second sign-in"
    if [ "$cmd" = another ]; then
      name="${2:-}"
      case "$name" in ""|*[!a-z0-9-]*) die "give it a short name of small letters, digits and dashes: sudo opsbox-setup agent another second" ;; esac
      if [ ! -t 0 ]; then tok=$(cat); else
        human "paste the token that \`claude setup-token\` printed, signed in as the OTHER account. It will not be shown."
        read -r -s -p "token: " tok; echo
      fi
      tok=$(printf '%s' "$tok" | tr -d ' \r\n\t')
      case "$tok" in sk-ant-oat*) ;; *) die "that is not a setup-token token (those start with sk-ant-oat)" ;; esac
      # (through a pipe: printf is the shell's own, so the token is on no command line.)
      "$sw" list >/dev/null
      printf '%s\n' "$tok" | "$sw" add "$name" >/dev/null || die "that sign-in was not kept (the line above says why)"
      unset tok
      note "kept as '$name'. When the sign-in in force runs out of usage or stops working, every chat moves to the next one that answers, and back when the first is good again."
    fi
    "$sw" list | sed 's/^/    /'
    ;;
  previous)
    [ -s "$TOKFILE.previous" ] || die "there is no earlier token to go back to"
    umask 077
    cp -p "$TOKFILE" "$TOKFILE.swap" && cp -p "$TOKFILE.previous" "$TOKFILE" && mv "$TOKFILE.swap" "$TOKFILE.previous"
    note "the earlier token is in use again (and the one it replaced is kept as the earlier one)"
    hand_over
    ;;
  move-chats)
    # Chats already open hold the token and model they started with. Restart each one that is idle
    # (its conversation is resumed, not lost); a chat that is working is left alone.
    systemctl is-active -q opsbox-tmux.service || die "the console is not running"
    T() { sudo -u "$AGENT" tmux -L ops "$@"; }
    T list-windows -a -F '#{session_name} #{window_id} #{@conv}' | while read -r sess w conv; do
      case "$sess" in u-*) ;; *) continue ;; esac
      [ -n "$conv" ] || continue
      if T capture-pane -p -t "$w" | tail -8 | grep -q "esc to interrupt"; then note "$w is working: left alone (run this again later)"; continue; fi
      T respawn-window -k -t "$w" -e "CC_SESSION_ID=$conv" && note "$w restarted on the current account and model"
    done
    ;;
  verify)
    grep -qs '^CLAUDE_CODE_OAUTH_TOKEN=.' "$TOKFILE" || die "no token in $TOKFILE yet: sudo install/30-agent.sh token"
    model="${OPSBOX_MODEL:-claude-fable-5-2}"; spare="${OPSBOX_FALLBACK_MODEL:-}"
    say "one real request: model $model"
    # As nobody, in an empty folder, with nothing saved: the answer says only whether the token and model work.
    d=$(mktemp -d); chmod 755 "$d"; chown nobody "$d"
    ask() { # one word from the model named, into $out and $rc
      # The token goes down in the environment, which other accounts cannot read; a command line they can.
      out=$(cd "$d" && set -a && . "$TOKFILE" && set +a && \
        runuser -u nobody -- env HOME="$d" DISABLE_AUTOUPDATER=1 \
          timeout 120 claude -p "Reply with the single word READY." --model "$1" --effort low --tools "" \
          --no-session-persistence --disable-slash-commands --strict-mcp-config 2>&1)
      rc=$?
      [ $rc = 0 ] && printf '%s' "$out" | grep -q READY
    }
    spare_ok=0
    if ask "$model"; then ok=1; else
      ok=0; said=$out; said_rc=$rc
      if [ -n "$spare" ] && [ "$spare" != "$model" ] && ask "$spare"; then spare_ok=1; fi
      out=$said; rc=$said_rc
    fi
    rm -rf "${d:?}"
    if [ $ok = 1 ]; then
      note "the subscription answered with $model: READY"
    else
      printf '%s\n' "$out" | tail -5 | sed 's/^/    | /'
      # The token works and the first model does not: either the plan has no such model, or its share
      # of the week is spent. The lines above say which, and only the first needs a setting changed.
      if [ $spare_ok = 1 ]; then
        note "the token works: $spare answered READY, and $model did not (the lines above say why)."
        note "If its usage is spent, leave the settings: chats run on $spare until it is back."
        note "If your plan does not include $model, set OPSBOX_MODEL=$spare in $CONF and run this again."
        exit 0
      fi
      die "the request failed (exit $rc). A model the plan does not include, an expired or mistyped token, or a usage limit: the lines above are what Claude Code said. Set OPSBOX_MODEL in $CONF (a model's full name: claude-opus-5-6, claude-sonnet-5-5) if the model is the problem"
    fi
    ;;
  *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
