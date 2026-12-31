#!/usr/bin/env bash
# Capture the screens the console reads from the Claude Code that is installed, for moving the pinned
# version (docs/RUNBOOK.md, "Updating the agent"). Runs a real `claude` in a scratch tmux server with
# a scratch home, asks it to run one harmless command in the mode that asks first, and saves the
# approval dialog as tools/fixtures/claude-<version>-bash-approval.txt. It also prints what the
# console's own reading makes of the idle, working and asking screens, which must be idle, working
# and needs-you. Nothing here touches the live console. Costs one short request.
#   tools/probe-claude.sh            (TOKEN_ENV=/path/to/env to read the token from somewhere else, CC_MODEL=<model> for
#                                    another model, CLAUDE_BIN=<path> for another copy of the program)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
TOKEN_ENV="${TOKEN_ENV:-/etc/opsbox/claude.env}"
CLAUDE="${CLAUDE_BIN:-$(command -v claude)}"
ver=$("$CLAUDE" --version | awk '{print $1}')
T=$(mktemp -d /tmp/probe-claude.XXXXXX); sock="probe$$"
cleanup() { tmux -L "$sock" kill-server 2>/dev/null || true; sleep 1; rm -rf "${T:?}" 2>/dev/null || { sleep 2; rm -rf "${T:?}" || true; }; }
trap cleanup EXIT
mkdir -p "$T/home/.claude" "$T/work"
python3 - "$T" "$ver" <<'PY'
import json, sys
t, ver = sys.argv[1], sys.argv[2]
json.dump({"hasCompletedOnboarding": True, "lastOnboardingVersion": ver,
           "projects": {t + "/work": {"hasTrustDialogAccepted": True}}}, open(t + "/home/.claude.json", "w"))
json.dump({"theme": "dark"}, open(t + "/home/.claude/settings.json", "w"))
PY
# The token goes from the root-only file into the scratch server's environment, never onto a command line.
sudo sh -c ". '$TOKEN_ENV'; printf 'set-environment -g CLAUDE_CODE_OAUTH_TOKEN \"%s\"\n' \"\$CLAUDE_CODE_OAUTH_TOKEN\"" > "$T/env.conf"
chmod 600 "$T/env.conf"
env -u TMUX -u TMUX_PANE tmux -L "$sock" -f /dev/null new-session -d -s keep -x 180 -y 45 "tail -f /dev/null"
tmux -L "$sock" source-file "$T/env.conf"; rm -f "$T/env.conf"
tmux -L "$sock" new-window -d -n c -c "$T/work" -e "HOME=$T/home" -e DISABLE_AUTOUPDATER=1 -e CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
  "$CLAUDE --model ${CC_MODEL:-fable} --effort low --permission-mode default --disallowedTools AskUserQuestion,EnterPlanMode,ExitPlanMode"
tmux -L "$sock" set-window-option -t c window-size manual; tmux -L "$sock" resize-window -t c -x 180 -y 45
pane() { tmux -L "$sock" capture-pane -p -t c; }
cat > "$T/classify.py" <<'PY'
import importlib.util, os, sys, tempfile
os.environ["HOME"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("console_api", sys.argv[1]); c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
p = sys.stdin.read()
print(c._classify(p) if len(sys.argv) < 3 else "yes" if (c._dialog(p) or {}).get("approve") else "no")
PY
read_as() { python3 "$T/classify.py" "$here/../kit/console_api.py"; }
until_screen() { for _ in $(seq 1 "$2"); do pane | grep -q "$1" && return 0; sleep 1; done; return 1; }
until_screen '❯' 40 || { echo "claude did not reach its prompt:"; pane | grep -v '^\s*$' | tail -15; exit 1; }
sleep 2
echo "idle screen reads as:     $(pane | read_as)"
tmux -L "$sock" send-keys -t c -l 'Use the Bash tool to run exactly: touch probe-file.txt'; sleep 0.3; tmux -L "$sock" send-keys -t c Enter
seen_working=""
for _ in $(seq 1 90); do
  s=$(pane | read_as)
  [ "$s" = working ] && [ -z "$seen_working" ] && { seen_working=1; echo "working screen reads as:  working"; }
  [ "$s" = needs-you ] && break
  sleep 1
done
[ -n "$seen_working" ] || echo "working screen reads as:  NEVER SEEN AS WORKING (the status line may have moved)"
if [ "$(pane | read_as)" != needs-you ]; then echo "the approval dialog was not recognised. The screen:"; pane | grep -v '^\s*$' | tail -25; exit 1; fi
echo "asking screen reads as:   needs-you"
# Only an approval is kept: a question of another kind (what to do about a usage limit, say) is not one.
if [ "$(pane | python3 "$T/classify.py" "$here/../kit/console_api.py" approve)" != yes ]; then echo "that question is not an approval, so nothing is saved. The screen:"; pane | grep -v '^\s*$' | tail -25; exit 1; fi
out="$here/fixtures/claude-$ver-bash-approval.txt"
pane | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}' > "$out"
tmux -L "$sock" send-keys -t c Escape
echo "saved $out ($(wc -l < "$out") lines). Next: run tools/check-console.sh; the window tests read this file."
