#!/usr/bin/env bash
# Foreground supervisor for the persistent Claude tmux session (run by
# claude-tmux.service, Type=simple). Creates the session if absent, applies options,
# then blocks while the session lives — exiting (so systemd Restart= recreates it) only
# if the session disappears. Runs in its OWN unit/cgroup so restarting the termd transport
# bridge never touches it; the conversation persists.
set -u
SOCK="${TERM_TMUX_SOCKET:-claude}"
SESS="${TERM_TMUX_SESSION:-ops}"
CWD="${TERM_CWD:-$HOME/work}"
WRAP="${TERM_CMD:-$HOME/claude-control/claude-launch.sh}"
# With one studio session per admin (ADR 0024) the primary session only keeps the tmux server
# (and its environment, which the admins' sessions inherit) alive; TERM_PRIMARY_CMD says what it runs.
WRAP="${TERM_PRIMARY_CMD:-$WRAP}"

if ! tmux -L "$SOCK" has-session -t "$SESS" 2>/dev/null; then
  tmux -L "$SOCK" new-session -d -s "$SESS" -c "$CWD" -x 180 -y 45 "$WRAP"
fi
tmux -L "$SOCK" set -g status off
tmux -L "$SOCK" set -g history-limit 50000
# Fixed size, never client-driven: an attaching browser (or a stray tiny client) must not
# shrink the pane. At <~50 cols the CLI wraps "esc to interrupt", which is the exact string
# the control plane keys "working" on — a narrow pane silently reads as idle forever.
# On this window only: set globally, tmux 3.4 segfaults on the next detached new-session.
tmux -L "$SOCK" set -g window-size latest
tmux -L "$SOCK" set -w -t "$SESS" window-size manual
tmux -L "$SOCK" resize-window -t "$SESS" -x 180 -y 45
tmux -L "$SOCK" set -g escape-time 10
tmux -L "$SOCK" set -g mouse off
tmux -L "$SOCK" setw -g aggressive-resize off

# Block in the foreground; exit if the session dies so systemd Restart= recreates it.
while tmux -L "$SOCK" has-session -t "$SESS" 2>/dev/null; do
  sleep 5
done
