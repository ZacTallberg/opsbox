#!/usr/bin/env bash
# Step 3: the agent. The maker's own program for the agent chosen (OPSBOX_AGENT: claude, gemini or
# chatgpt), and the link to your own account with that maker. docs/HUMAN-STEPS.md step 3.
#
#   sudo install/30-agent.sh install     that program at the version pinned, with its sha256, in
#                                        install/pins.lock (`install gemini` needs no settings: for an image)
#   sudo install/30-agent.sh sign-in     HUMAN: link your account, at the terminal. Claude: paste the token that
#                                        `claude setup-token` printed. Gemini: open a link, paste back a code.
#                                        ChatGPT: open a link and type the short code shown.
#   sudo install/30-agent.sh sign-in key HUMAN: Gemini or ChatGPT with an API key, billed by use, in place of a plan
#   sudo install/30-agent.sh verify      one real request with that sign-in and the configured model
#   sudo install/30-agent.sh use <claude|gemini|chatgpt>   move this box to another agent: installs it, signs
#                                        in, and brings every chat back on it with what was said so far
#   sudo install/30-agent.sh move-chats  restart idle open chats now, for a changed model
#   sudo install/30-agent.sh release     Gemini or ChatGPT: the relay gives an API key or a ChatGPT sign-in back to
#                                        the agent's account, and leaves it there; `hold` has it taken over again
# Claude only:
#   sudo install/30-agent.sh token       the same as sign-in. Hidden; never on the command line, never echoed.
#   sudo install/30-agent.sh another <name>   HUMAN: keep a second (third...) account's token as a spare: chats
#                                        move to it by themselves when the one in force runs out, and back
#   sudo install/30-agent.sh sign-ins    every sign-in kept, in order, and which is in force (no token shown)
#   sudo install/30-agent.sh previous    go back to the token that was in use before the last `token`

# Where each sign-in is kept. Claude's is a token good for about a year, in /etc/opsbox/claude.env, which only
# root reads: a relay puts it into each request, and the agent never holds it. Google's and OpenAI's programs
# write theirs in the agent account's home (~/.gemini, ~/.codex). From there a relay of their own takes over an API
# key or a ChatGPT plan, once a question was answered through it; Google's own sign-in stays (docs/ADR/K021).
. "$(dirname "$0")/lib.sh"
need_root
cmd="${1:-}"
if [ "$cmd" != install ] || [ -e "$CONF" ]; then load_conf; else agent_facts "${2:-claude}" || exit 1; fi
case "$cmd" in install|use) [ -z "${2:-}" ] || agent_facts "$2" || exit 1 ;; esac
TOKFILE=/etc/opsbox/claude.env
[ "$cmd" != sign-in ] || [ "$AI" != claude ] || cmd=token
case "$cmd" in token|another|sign-ins|previous)
  [ "$AI" = claude ] || die "'$cmd' is Claude's; this box runs $AI_LABEL (OPSBOX_AGENT in $CONF). Its sign-in: sudo opsbox-setup agent sign-in" ;;
esac

# --- Google's and OpenAI's programs -----------------------------------------------------------------------
# They run as the agent's account, and their sign-in is in that account's home.
agent_account() {
  id "$AGENT" >/dev/null 2>&1 || useradd -m -s /bin/bash "$AGENT"
  AGENT_HOME=$(getent passwd "$AGENT" | cut -d: -f6)
  chmod 750 "$AGENT_HOME"
}
as_agent() { (cd / && exec sudo -u "$AGENT" -H env $(agent_env) PATH=/usr/local/bin:/usr/bin:/bin "$@"); }
relay() { # the relay that holds an API key or a ChatGPT plan's sign-in (kit/agent-relay.py), where it is installed
  local do=$1; shift
  [ "$AI" != claude ] && [ -r /usr/local/lib/opsbox/agent-relay.py ] && [ -f /etc/systemd/system/opsbox-agent-relay.service ] || return 1
  env OPSBOX_AGENT_USER="$AGENT" OPSBOX_MODEL="${model:-${OPSBOX_MODEL:-$AI_MODEL}}" OPSBOX_FALLBACK_MODEL="${spare-${OPSBOX_FALLBACK_MODEL:-}}" \
    OPSBOX_AGENT_RELAY_PORT="${OPSBOX_AGENT_RELAY_PORT:-7789}" /usr/bin/python3 -I /usr/local/lib/opsbox/agent-relay.py "$do" "$AI" "$@"
}
GEMINI_KEY() { echo "$AGENT_HOME/.gemini/opsbox-api-key"; }
signed_in() {
  if relay held; then systemctl start opsbox-agent-relay.service; return 0; fi
  case "$AI" in
    claude) grep -qs '^CLAUDE_CODE_OAUTH_TOKEN=.' "$TOKFILE" ;;
    gemini) [ -s "$(GEMINI_KEY)" ] || as_agent "$AI_BIN" login --status >/dev/null 2>&1 </dev/null ;;
    chatgpt) as_agent "$AI_BIN" login status >/dev/null 2>&1 </dev/null ;;
  esac
}
# Whether Google's program talks to Google with a key or with the person's own sign-in is a setting of its own.
gemini_provider() {
  as_agent python3 -I - "$1" <<'PY'
import json, os, sys
p = os.path.expanduser("~/.gemini/antigravity-cli/settings.json")
os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
try:
    d = json.load(open(p))
except (OSError, ValueError):
    d = {}
d.pop("modelProvider", None)
if sys.argv[1]:
    d["modelProvider"] = sys.argv[1]
with open(p + ".new", "w") as f:
    json.dump(d, f, indent=2)
os.replace(p + ".new", p)
PY
}
sign_in() {
  agent_account
  [ -x "$AI_BIN" ] || die "$AI_PROG is not installed: sudo opsbox-setup agent install"
  if [ "${1:-}" = key ]; then
    if [ ! -t 0 ]; then key=$(cat); else
      human "paste an API key of your own from $([ "$AI" = gemini ] && echo "Google AI Studio (aistudio.google.com, Get API key)" || echo "platform.openai.com (API keys)"). It will not be shown. Its use is billed to you by $AI_MAKER, apart from any plan."
      read -r -s -p "key: " key; echo
    fi
    key=$(printf '%s' "$key" | tr -d ' \r\n\t')
    [ "${#key}" -ge 20 ] || die "that is not an API key"
    # (through a pipe: printf is the shell's own, so the key is on no command line.)
    if [ "$AI" = gemini ]; then
      printf '%s\n' "$key" | as_agent sh -c 'umask 077; mkdir -p ~/.gemini && cat > ~/.gemini/opsbox-api-key.new && mv ~/.gemini/opsbox-api-key.new ~/.gemini/opsbox-api-key'
      gemini_provider gemini
    else
      printf '%s\n' "$key" | as_agent "$AI_BIN" login --with-api-key || { relay hold asked >/dev/null; die "$AI_PROG did not take that key (the lines above say why)"; }
    fi
    unset key
  elif [ "$AI" = gemini ]; then
    human "a Google link comes next. Open it in any browser, sign in with the account that has your Google AI plan, and paste back the code it gives you."
    # A key that is in use stays, and stays in force, until the plan's sign-in is there.
    local had=""; if [ -s "$(GEMINI_KEY)" ] || relay held; then had=1; fi
    [ -z "$had" ] || trap 'gemini_provider gemini; exit 130' INT TERM
    gemini_provider ""
    if ! as_agent "$AI_BIN" login --no-browser; then
      [ -z "$had" ] || { gemini_provider gemini; note "the API key that was in use is in force again"; }
      die "the sign-in did not finish; run this again for a new link"
    fi
    trap - INT TERM
    as_agent sh -c 'rm -f ~/.gemini/opsbox-api-key'
    relay forget >/dev/null || true
  else
    human "a link and a short code come next. Open the link in any browser, sign in with the account that has your ChatGPT plan, and type the code. If ChatGPT says device codes are off, turn on 'device code' sign-in in its Security settings and run this again."
    as_agent "$AI_BIN" login --device-auth || { relay hold asked >/dev/null; die "the sign-in did not finish; run this again for a new code"; }
  fi
  signed_in || die "$AI_PROG still says nobody is signed in"
  # (On a new box the relay comes with the console: its install takes the sign-in over at its end.)
  relay hold asked | sed 's/^/    /' || true
  if relay held; then note "signed in. It is kept where only root reads it, and the relay puts it into each request."
  else note "signed in. It is kept in $AGENT_HOME/$AI_DIR."; fi
}

install_program() {
  local arch want have dir work
  arch=$(agent_arch); want=$(pin "$AI_PIN") || die "$AI_PROG is pinned for amd64 and arm64; this machine is $arch"
  command -v curl >/dev/null || { apt-get update -qq && DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -qq ca-certificates curl >/dev/null; }
  # The console's half of it: what stands between the console and this maker's program (kit/agent-bridge.py).
  install -d -o root -g root -m 755 /usr/local/lib/opsbox /opt/opsbox-agents
  if [ -r "$OPSBOX_REPO/kit/agent-bridge.py" ]; then
    install -o root -g root -m 755 "$OPSBOX_REPO/kit/agent-bridge.py" /usr/local/lib/opsbox/agent-bridge.py
  fi
  [ ! -e /usr/local/lib/opsbox/agent-bridge.py ] || ln -sfn agent-bridge.py "$AI_BRIDGE"
  # Each version in a folder of its own, root's, with a link in front: a chat at work keeps the one it started with.
  dir=/opt/opsbox-agents/$AI_CMD-$want
  if [ ! -x "$dir/run" ]; then
    say "$AI_PROG $want, from $AI_MAKER"
    work=$(mktemp -d /opt/opsbox-agents/.new.XXXXXX)
    # shellcheck disable=SC2064
    trap "rc=\$?; rm -rf '${work:?}'; record_end \$rc" EXIT
    fetch_pinned "$AI_PIN" "$work/program.tar.gz" || exit 1
    mkdir "$work/p"; tar -xzf "$work/program.tar.gz" -C "$work/p" --no-same-owner
    chown -R root:root "$work/p"; chmod -R u+rwX,go+rX,go-w "$work/p"
    case "$AI" in
      gemini) [ -f "$work/p/antigravity" ] && chmod 755 "$work/p/antigravity" && ln -s antigravity "$work/p/run" ;;
      chatgpt) [ -x "$work/p/bin/codex" ] && ln -s bin/codex "$work/p/run" ;;
    esac || die "$AI_PROG's archive does not hold the program expected in it"
    rm -rf "${dir:?}"; mv "$work/p" "$dir"; rm -rf "${work:?}"; trap 'record_end $?' EXIT
  fi
  ln -sfn "$(readlink -f "$dir/run")" "$AI_BIN"
  have=$(as_nobody "$AI_BIN" --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
  [ "$have" = "$want" ] || die "$AI_BIN says it is version ${have:-nothing}, and the pinned one is $want"
  note "$AI_CMD $have at $AI_BIN"
  sandbox
}
as_nobody() { local d rc=0; d=$(mktemp -d); chown nobody "$d"; (cd "$d" && runuser -u nobody -- env HOME="$d" $(agent_env) "$@") || rc=$?; rm -rf "${d:?}"; return $rc; }

# Both programs keep a command they run without asking inside a sandbox made of user namespaces, which
# Ubuntu 24.04 lets only named programs use. Each maker documents the AppArmor profile that names its own;
# without it their automatic mode asks before every command, or runs none.
sandbox() {
  if [ "$AI" = chatgpt ]; then
    install -d -o root -g root -m 755 /etc/codex
    if [ ! -e /etc/codex/config.toml ] || grep -q '^# Written by opsbox' /etc/codex/config.toml; then
      cat > /etc/codex/config.toml <<'TOML'
# Written by opsbox (install/30-agent.sh): Codex's settings for this machine.
# There is no keyring on a server: the sign-in is a file in the agent's own home.
cli_auth_credentials_store = "file"
# The box's brief is longer than some of Codex's limits.
project_doc_max_bytes = 65536
check_for_update_on_startup = false
TOML
      chmod 644 /etc/codex/config.toml
    fi
    command -v bwrap >/dev/null || { apt-get update -qq && DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -qq bubblewrap >/dev/null; }
  fi
  [ "$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || echo 0)" = 1 ] || return 0
  if [ "$AI" = gemini ]; then
    cat > /etc/apparmor.d/opsbox-agy <<PROFILE
# Written by opsbox (install/30-agent.sh), as Google documents it: Antigravity CLI may make its sandbox.
abi <abi/4.0>,
include <tunables/global>

profile opsbox-agy $(dirname "$(readlink -f "$AI_BIN")" | sed 's/-[0-9.]*$/-*/')/antigravity flags=(unconfined) {
  userns,
  include if exists <local/opsbox-agy>
}
PROFILE
    apparmor_parser -r /etc/apparmor.d/opsbox-agy || warn "AppArmor did not take the profile for $AI_PROG: its automatic mode will ask before each command"
  elif [ ! -e /etc/apparmor.d/bwrap-userns-restrict ]; then
    local p=/usr/share/apparmor/extra-profiles/bwrap-userns-restrict
    [ -e "$p" ] || { apt-get update -qq; DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -qq apparmor-profiles >/dev/null; }
    if [ -e "$p" ] && install -o root -g root -m 644 "$p" /etc/apparmor.d/bwrap-userns-restrict && echo "# put here by opsbox" >> /etc/apparmor.d/bwrap-userns-restrict && apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict; then
      note "AppArmor lets Codex make its sandbox"
    else warn "AppArmor did not take the profile for Codex's sandbox: its automatic mode will ask before each command"; fi
  fi
}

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

claude_token() ( # in a shell of its own: its umask ends with it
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
)
# One word from Google's or OpenAI's agent, asked the way the console asks it: as the agent's account, with the
# sign-in it has, through the bridge. $1 is the model; the answer is in $out.
ask_other() {
  out=$(as_agent OPSBOX_AGENT_ONCE=110 timeout 130 "$AI_BRIDGE" -p "Reply with the single word READY." --model "$1" --effort low </dev/null 2>&1) \
    && printf '%s' "$out" | grep -q READY
}
verify_other() {
  local model=$1 spare=$2 said
  signed_in || die "nobody is signed in to $AI_PROG yet: sudo opsbox-setup agent sign-in"
  say "one real request: model $model"
  if ask_other "$model"; then note "$AI_LABEL answered with $model: READY"; return 0; fi
  said=$out
  printf '%s\n' "$said" | tail -5 | sed 's/^/    | /'
  if [ -n "$spare" ] && [ "$spare" != "$model" ] && ask_other "$spare"; then
    note "the sign-in works: $spare answered READY, and $model did not (the lines above say why)."
    note "If its allowance is spent, leave the settings: chats run on $spare until it is back."
    note "If your plan does not include $model, set OPSBOX_MODEL=$spare in $CONF, then: sudo opsbox-setup agent use $AI"
    return 0
  fi
  if [ "$cmd" = use ]; then
    die "the request failed: the lines above are what $AI_PROG said, and nothing was changed. If it is the sign-in, this asks for it again: sudo opsbox-setup agent use $AI sign-in (or: key)"
  fi
  die "the request failed: the lines above are what $AI_PROG said. The sign-in: sudo opsbox-setup agent sign-in. The model: OPSBOX_MODEL in $CONF"
}

case "$cmd" in
  install)
    if [ "$AI" != claude ]; then install_program; exit 0; fi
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
    trap 'rc=$?; rm -rf "${work:?}"; record_end $rc' EXIT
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
  sign-in)
    sign_in "${2:-}"
    systemctl is-active -q opsbox-tmux.service 2>/dev/null && note "a chat that was refused before carries on with this sign-in at its next message."
    exit 0
    ;;
  hold|release)
    [ "$AI" != claude ] || die "'$cmd' is for Gemini and ChatGPT: Claude's token is never in the agent's home"
    [ -f /etc/systemd/system/opsbox-agent-relay.service ] || die "the console is not installed yet (install/40-console.sh): the relay comes with it"
    agent_account
    relay "$cmd" asked
    exit
    ;;
  use)
    [ -n "${2:-}" ] || die "which one: sudo opsbox-setup agent use claude, gemini or chatgpt"
    # Everything the new agent needs is in place, and has answered, before anything of the old one is changed.
    # A third word asks for the sign-in anew, over one that is there and does not work.
    case "${3:-}" in ""|key|sign-in) ;; *) die "after the agent's name comes nothing, key (an API key) or sign-in (sign in anew)" ;; esac
    was="${OPSBOX_AGENT:-claude}"; model="${OPSBOX_MODEL:-$AI_MODEL}"; spare="${OPSBOX_FALLBACK_MODEL:-}"
    # A model of the other maker's means nothing here. One of this maker's own is the person's choice: it stays.
    [ "$was" = "$AI" ] || { model=$AI_MODEL; spare=$AI_SPARE; }
    bash "$0" install "$AI"
    agent_account
    if [ "$AI" = claude ]; then { [ -z "${3:-}" ] && signed_in; } || claude_token
    else { [ -z "${3:-}" ] && signed_in; } || sign_in "${3:-}"; verify_other "$model" "$spare"; fi
    set_conf OPSBOX_AGENT "$AI"; set_conf OPSBOX_MODEL "$model"
    if grep -q '^OPSBOX_FALLBACK_MODEL=' "$CONF" || [ -n "$spare" ]; then set_conf OPSBOX_FALLBACK_MODEL "$spare"; fi
    [ "$AI" != claude ] || bash "$0" verify || { [ "$was" = claude ] || { set_conf OPSBOX_AGENT "$was"; set_conf OPSBOX_MODEL "${OPSBOX_MODEL:-}"; set_conf OPSBOX_FALLBACK_MODEL "${OPSBOX_FALLBACK_MODEL:-}"; }; die "Claude did not answer, so nothing was changed. If it is the token, this asks for it again: sudo opsbox-setup agent use claude sign-in"; }
    kit=$(cat "$AGENT_HOME/claude-control/kit.dir" 2>/dev/null || true)
    if [ -x "$kit/bringup.sh" ] || [ -r "$kit/bringup.sh" ]; then
      say "the console moves to $AI_LABEL: its chats stop and come back with what was said in them"
      # In a unit of its own: typed in a chat, this command ends with the chats, and the bring-up must not.
      systemd-run --quiet --wait --collect --unit="opsbox-agent-use-$$" --property=StandardOutput=truncate:/var/log/opsbox-agent-use.log --property=StandardError=append:/var/log/opsbox-agent-use.log bash "$kit/bringup.sh" || { tail -15 /var/log/opsbox-agent-use.log >&2; die "the bring-up stopped there (all of it: /var/log/opsbox-agent-use.log). To go back: sudo opsbox-setup agent use $was"; }
      note "done. sudo opsbox-doctor --live asks it one question."
    else note "$CONF now names $AI_LABEL; install/40-console.sh installs the console for it"; fi
    exit 0
    ;;
  token)
    claude_token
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
    if [ "$AI" != claude ]; then agent_account; verify_other "${OPSBOX_MODEL:-$AI_MODEL}" "${OPSBOX_FALLBACK_MODEL:-}"; exit 0; fi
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
  *) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
