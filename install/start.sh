#!/usr/bin/env bash
# The first thing you run, on your own computer, after downloading the kit. It says what it is about to
# do, asks before each thing that changes this computer, and then starts Claude Code in this folder.
#   bash ~/opsbox/install/start.sh           do it, asking first
#   bash ~/opsbox/install/start.sh --look    only say what it would do; changes nothing
# It sends nothing of yours anywhere, and it asks for no key, token or password of its own (sudo may ask
# for this computer's password, and only sudo sees it). README.md, "What happens on your computer".
# It runs on a person's own computer, so it keeps to what macOS's bash 3.2 has.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
grant=/etc/sudoers.d/opsbox-install
PATH="$HOME/.local/bin:$PATH"
look=0
case "${1:-}" in "") ;; --look) look=1 ;; *) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;; esac
say() { printf '%s\n' "$*"; }
ask() {   # ask <question>: yes only when somebody types y
  local a=""
  printf '%s [y/N] ' "$1"
  read -r a || true
  case "$a" in y|Y|yes|Yes|YES) return 0 ;; *) return 1 ;; esac
}
[ "$look" = 1 ] || [ -t 0 ] || { say "Run this in a terminal window: it asks before it changes anything."; exit 2; }

say ""
say "opsbox: getting this computer ready"
say ""

# 1. Claude Code, which does the install.
need_claude=1; if command -v claude >/dev/null 2>&1; then need_claude=0; fi
if [ "$need_claude" = 0 ]; then
  say "1. Claude Code is here already ($(command -v claude)). Nothing to do."
else
  say "1. Claude Code is not on this computer. It is Anthropic's program, and it does the install with you."
  say "   This would run Anthropic's own installer, which puts it in your home folder:"
  say "       curl -fsSL https://claude.ai/install.sh | bash"
  if [ "$look" = 0 ]; then
    command -v curl >/dev/null 2>&1 || { say "   It needs curl, which is not here. Add it with your package manager, then run this script again."; exit 1; }
    ask "   Install Claude Code?" || { say "   Left as it is. Install it your own way, then run this again."; exit 1; }
    curl -fsSL https://claude.ai/install.sh | bash
    command -v claude >/dev/null 2>&1 || { say "   Claude Code did not install. What is above says why."; exit 1; }
  fi
fi
say ""

# 2. sudo, only where this machine may become the box itself: a server, or Windows' Ubuntu.
if [ "$(uname -s)" = Darwin ] || [ -e /etc/systemd/system/display-manager.service ]; then
  say "2. This computer's administrator rights stay as they are."
elif [ "$(id -u)" = 0 ] || sudo -k -n true 2>/dev/null; then
  say "2. This account can already do the install's administrator steps. Nothing to do."
else
  say "2. This looks like a server, or Ubuntu inside Windows, so the box may be this machine itself."
  say "   Installing it needs administrator rights (sudo), and Claude has no way to type your password."
  say "   This would let your account, $(id -un), use sudo without a password until the install ends."
  say "   It is one line in one file, $grant:"
  say "       $(id -un) ALL=(ALL) NOPASSWD:ALL"
  say "   While it is there, anything running as you can act as administrator, Claude included."
  say "   Claude removes it as its last step. To remove it yourself: sudo rm $grant"
  if [ "$look" = 0 ]; then
    if ask "   Allow that during the install?"; then
      say "   sudo now asks for this computer's password. Only sudo sees it."
      echo "$(id -un) ALL=(ALL) NOPASSWD:ALL" | sudo tee "$grant" >/dev/null
      sudo chmod 440 "$grant"
    else
      say "   Left as it is. If the box turns out to be this machine, Claude will stop and tell you."
    fi
  fi
fi
say ""

say "3. Claude Code starts in $repo. Sign in with your own Claude account when it asks,"
say "   then paste the prompt from step 2 of the README:"
say "       https://github.com/ZacTallberg/opsbox#2-paste-this-into-claude-code"
say ""
if [ "$look" = 1 ]; then say "That is all it would do. Nothing was changed."; exit 0; fi
printf 'Press Enter to start Claude Code (Ctrl+C to stop here). '
read -r _ || true
cd "$repo"
exec claude
