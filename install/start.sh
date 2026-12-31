#!/usr/bin/env bash
# The first thing you run, on your own computer, after downloading the kit. It asks which agent you have a
# plan with (Claude, Gemini or ChatGPT), says what it is about to do, asks before each thing that changes this
# computer, and then starts that agent's program in this folder.
#   bash ~/opsbox/install/start.sh                       do it, asking first
#   bash ~/opsbox/install/start.sh gemini                the same, with the agent named: claude, gemini or chatgpt
#   bash ~/opsbox/install/start.sh --look                only say what it would do; changes nothing
# It sends nothing of yours anywhere, and it asks for no key, token or password of its own (sudo may ask
# for this computer's password, and only sudo sees it). README.md, "What happens on your computer".
# It runs on a person's own computer, so it keeps to what macOS's bash 3.2 has.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
grant=/etc/sudoers.d/opsbox-install
PATH="$HOME/.local/bin:$PATH"
look=0 who=""
for a in "$@"; do
  case "$a" in
    --look) look=1 ;;
    claude|gemini|chatgpt) who=$a ;;
    *) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
  esac
done
say() { printf '%s\n' "$*"; }
ask() {   # ask <question>: yes only when somebody types y
  local a=""
  printf '%s [y/N] ' "$1"
  read -r a || true
  case "$a" in y|Y|yes|Yes|YES) return 0 ;; *) return 1 ;; esac
}
# Each maker's own program, and the maker's own way of installing it. OpenAI's installer ends by asking
# "Start Codex now?", and a yes there opens it before step 2 has been offered: it is told not to ask.
facts() {
  case "$1" in
    claude) label=Claude maker=Anthropic prog="Claude Code" cmd=claude via=bash url=https://claude.ai/install.sh account="Claude account" ;;
    gemini) label=Gemini maker=Google prog="Antigravity CLI" cmd=agy via=bash url=https://antigravity.google/cli/install.sh account="Google account (the one with your Google AI plan)" ;;
    chatgpt) label=ChatGPT maker=OpenAI prog="Codex CLI" cmd=codex via="CODEX_NON_INTERACTIVE=1 sh" url=https://chatgpt.com/codex/install.sh account="ChatGPT account" ;;
  esac
}
here() { command -v "$cmd" >/dev/null 2>&1; }
[ "$look" = 1 ] || [ -t 0 ] || { say "Run this in a terminal window: it asks before it changes anything."; exit 2; }

say ""
say "opsbox: getting this computer ready"
say ""

if [ -z "$who" ]; then
  say "Which agent do you have a plan with? It does the install with you, and then runs your box."
  n=0
  for a in claude gemini chatgpt; do
    n=$((n + 1)); facts "$a"
    say "  $n) $label, with $maker's $prog$(here && echo ' (on this computer already)' || true)"
  done
  if [ "$look" = 1 ]; then
    say "What follows is for Claude. For another: bash $repo/install/start.sh gemini --look (or chatgpt)"
    who=claude
  fi
  while [ -z "$who" ]; do
    printf 'Type 1, 2 or 3: '
    read -r a || { say ""; exit 1; }
    case "$a" in 1|claude|Claude) who=claude ;; 2|gemini|Gemini) who=gemini ;; 3|chatgpt|ChatGPT) who=chatgpt ;; esac
  done
  say ""
fi
facts "$who"

# 1. The program, which does the install.
if here; then
  say "1. $prog is here already ($(command -v "$cmd")). Nothing to do."
else
  say "1. $prog is not on this computer. It is $maker's program, and it does the install with you."
  say "   This would run $maker's own installer, which puts it in your home folder:"
  say "       curl -fsSL $url | $via"
  if [ "$look" = 0 ]; then
    command -v curl >/dev/null 2>&1 || { say "   It needs curl, which is not here. Add it with your package manager, then run this script again."; exit 1; }
    ask "   Install $prog?" || { say "   Left as it is. Install it your own way, then run this again."; exit 1; }
    curl -fsSL "$url" | env $via
    here || { say "   $prog did not install. What is above says why."; exit 1; }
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
  say "   Installing it needs administrator rights (sudo), and $label has no way to type your password."
  say "   This would let your account, $(id -un), use sudo without a password until the install ends."
  say "   It is one line in one file, $grant:"
  say "       $(id -un) ALL=(ALL) NOPASSWD:ALL"
  say "   While it is there, anything running as you can act as administrator, $label included."
  say "   $label removes it as its last step. To remove it yourself: sudo rm $grant"
  if [ "$look" = 0 ]; then
    if ask "   Allow that during the install?"; then
      say "   sudo now asks for this computer's password. Only sudo sees it."
      echo "$(id -un) ALL=(ALL) NOPASSWD:ALL" | sudo tee "$grant" >/dev/null
      sudo chmod 440 "$grant"
    else
      say "   Left as it is. If the box turns out to be this machine, $label will stop and tell you."
    fi
  fi
fi
say ""

say "3. $prog starts in $repo. Sign in with your own $account when it asks,"
say "   then paste the prompt from step 2 of the README:"
say "       https://github.com/ZacTallberg/opsbox#2-paste-this-into-your-agent"
[ "$who" = claude ] || {
  say "   It asks before a command that needs the network or administrator rights. An install is made of those:"
  say "   read each one, and allow it."
}
say ""
if [ "$look" = 1 ]; then say "That is all it would do. Nothing was changed."; exit 0; fi
printf 'Press Enter to start %s (Ctrl+C to stop here). ' "$prog"
read -r _ || true
cd "$repo"
exec "$cmd"
